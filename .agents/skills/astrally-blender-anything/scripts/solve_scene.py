#!/usr/bin/env python3
"""Solve camera poses and scene geometry together from marked points.

    python solve_scene.py scene.json solution.json

A scene is any set of flat surfaces (ground, walls, facades, ceilings, sloped roofs) plus points. A point can
sit on up to three surfaces or on none, so the same solver does a bedroom, a street corner or a lone object.
Cameras join one at a time, each from points that are already placed, and every result carries a standard
error. Config format: references/scene-config.md. Needs numpy only.
"""
import argparse, json, math, sys
import numpy as np

UP = np.array([0.0, 0.0, 1.0])


# ------------------------------------------------------------------ camera model (shared with measure.py)
def cam_R(a):
    """(..., 3) yaw, pitch, roll -> rows are the camera's right, down, forward in the world. yaw 0 = +x, 90 deg = +y."""
    a = np.asarray(a, float); y, p, r = a[..., 0], a[..., 1], a[..., 2]; cy, sy, cp, sp, cr, sr = np.cos(y), np.sin(y), np.cos(p), np.sin(p), np.cos(r), np.sin(r); z = np.zeros_like(y)
    fw = np.stack([cy * cp, sy * cp, sp], -1); rt = np.stack([sy, -cy, z], -1); up = np.cross(rt, fw)
    return np.stack([cr[..., None] * rt + sr[..., None] * up, sr[..., None] * rt - cr[..., None] * up, fw], -2)


def project(f, k1, size, pos, R, X):
    X = np.atleast_2d(X); R = np.asarray(R); c = np.einsum('...ij,...j->...i', R, X - pos); z = np.maximum(c[..., 2], .05); uv = c[..., :2] / z[..., None]
    return np.array([size[0] / 2, size[1] / 2]) + f * uv * (1 + k1 * (uv ** 2).sum(-1, keepdims=True))


def ray(f, k1, size, pos, R, p):
    u, v = (p[0] - size[0] / 2) / f, (p[1] - size[1] / 2) / f; a, b = u, v
    for _ in range(6): k = 1 + k1 * (a * a + b * b); a, b = u / k, v / k
    d = np.asarray(R).T @ np.array([a, b, 1.0]); return np.asarray(pos, float), d / np.linalg.norm(d)


# ------------------------------------------------------------------ surfaces
class Surfaces:
    """Planes n.x = d. vertical: angle, d. level: height. plane: azimuth, elevation, d. ground is fixed at z = 0."""

    def __init__(self, cfg, scale):
        spec = {}; self.room = None
        if 'room' in cfg:
            C = np.array(cfg['room']['corners'], float); n = len(C); names = cfg['room']['names']
            if np.sum(C[:, 0] * np.roll(C[:, 1], -1) - np.roll(C[:, 0], -1) * C[:, 1]) < 0: sys.exit('room corners must run counter-clockwise seen from above; reverse "corners" and "names"')
            for i, nm in enumerate(names): spec[nm] = {'type': 'vertical', 'from': C[i].tolist(), 'to': C[(i + 1) % n].tolist()}
            spec['ceiling'] = {'type': 'level', 'z': cfg['room'].get('height', 2.8)}; self.room = list(names); self.corner0 = C[0]
        spec.update(cfg.get('surfaces', {})); self.names, self.kind, self.sl, self.org = ['ground'], ['ground'], [slice(0, 0)], [np.zeros(3)]; x, sig = [], []
        first = next((k for k, s in spec.items() if s['type'] == 'vertical'), None)
        for k, s in spec.items():
            i = len(x); t = s['type']; sa = math.radians(s.get('angle_sigma_deg', 4)); so = s.get('offset_sigma', .6 * scale)
            if t == 'vertical':
                a, b = np.array(s['from'], float), np.array(s['to'], float); g = math.atan2(*(b - a)[::-1]); x += [g, -math.sin(g) * a[0] + math.cos(g) * a[1]]; o = np.array([*a, 0.0])
                sig += [1e-5, 1e-5] if s.get('fixed', k == first) else [sa, so]         # something has to hold the world still
            elif t == 'level': x.append(float(s['z'])); sig.append(1e-5 if s.get('fixed') else so); o = np.array([0, 0, s['z']], float)
            elif t == 'plane':
                P = np.array(s['points'], float); m = np.cross(P[1] - P[0], P[2] - P[0]); m /= np.linalg.norm(m); x += [math.atan2(m[1], m[0]), math.asin(m[2]), m @ P[0]]; sig += [sa, sa, so]; o = P[0]
            else: sys.exit(f'surface "{k}": unknown type {t}')
            self.names.append(k); self.kind.append(t); self.sl.append(slice(i, len(x))); self.org.append(o)
        self.x0, self.sig = np.array(x, float), np.array(sig, float)

    def index(self, n):
        n = 'ground' if n in ('floor', 'ground') else n
        if n not in self.names: sys.exit(f'unknown surface "{n}" (have {self.names})')
        return self.names.index(n)

    def planes(self, x):
        N, D = np.zeros((len(self.names), 3)), np.zeros(len(self.names)); N[0] = UP
        for i, (k, s) in enumerate(zip(self.kind, self.sl)):
            q = x[s]
            if k == 'vertical': N[i] = -math.sin(q[0]), math.cos(q[0]), 0; D[i] = q[1]
            elif k == 'level': N[i] = UP; D[i] = q[0]
            elif k == 'plane': N[i] = math.cos(q[0]) * math.cos(q[1]), math.sin(q[0]) * math.cos(q[1]), math.sin(q[1]); D[i] = q[2]
        return N, D

    def frame(self, N, D, i):
        """Origin and in-plane axes, so positions can be read as metres along (u) and up (v)."""
        n = N[i]; u = np.array([1.0, 0, 0]) if abs(n[2]) > .999 else np.cross(n, UP) * (1 if self.kind[i] == 'vertical' else -1); u /= np.linalg.norm(u); o = self.org[i]; return o - (n @ o - D[i]) * n, u, np.cross(n, u) if abs(n[2]) > .999 else np.cross(n, u) * np.sign(np.cross(n, u)[2])


class Points:
    """Any point is a free 3-vector projected onto its surfaces; no special cases for edges and corners."""

    def __init__(self, cfg, S):
        self.names = list(cfg); self.on, self.off = [], []
        for n in self.names:
            o = cfg[n].get('on', []); o = [p.strip() for p in o.split('+')] if isinstance(o, str) else o; o = [p for p in o if p and p != 'free']
            if len(o) > 3: sys.exit(f'point "{n}" is on more than three surfaces')
            self.on.append([S.index(p) for p in o]); self.off.append(cfg[n].get('offset', 0.0))
        self.off = np.array(self.off, float); self.groups = [(m, np.array([i for i, o in enumerate(self.on) if len(o) == m], int)) for m in (1, 2, 3)]; self.groups = [(m, g, np.array([self.on[i] for i in g])) for m, g in self.groups if len(g)]

    def xyz(self, Y, N, D):
        X = Y.copy()
        for m, g, o in self.groups:
            A = N[o]; b = D[o].copy(); b[:, 0] += self.off[g]; r = np.einsum('nij,nj->ni', A, Y[g]) - b; G = np.einsum('nij,nkj->nik', A, A) + 1e-9 * np.eye(m)
            X[g] = Y[g] - np.einsum('nij,ni->nj', A, np.linalg.solve(G, r[..., None])[..., 0])
        return X


# ------------------------------------------------------------------ robust least squares with a grouped numeric Jacobian
def colour(S):
    """Columns that never touch the same residual can be nudged together, which makes the Jacobian cheap."""
    g = -np.ones(S.shape[1], int); used = []
    for c in np.argsort(-S.sum(0)):
        for k, u in enumerate(used):
            if not (u & S[:, c]).any(): g[c] = k; u |= S[:, c]; break
        else: g[c] = len(used); used.append(S[:, c].copy())
    return g, len(used)


def minimise(fun, x, steps, pattern=None, iters=60, tol=1e-5):
    r = fun(x)
    if pattern is None:
        rng = np.random.default_rng(0); y = x + steps * 50 * rng.uniform(.5, 1, len(x)); q = fun(y); pattern = np.zeros((len(r), len(x)), bool)
        for c in range(len(x)): z = y.copy(); z[c] += steps[c] * 40; pattern[:, c] = fun(z) != q
    grp, n = colour(pattern); rows, cols = np.nonzero(pattern); gc = grp[cols]; lam = 1e-3; cost = lambda r: 2 * (np.sqrt(1 + r * r) - 1).sum(); c0 = cost(r); H = None
    for it in range(iters):
        d = np.stack([fun(x + steps * (grp == k)) - r for k in range(n)], 1); J = np.zeros(pattern.shape); J[rows, cols] = d[rows, gc] / steps[cols]
        w = 1 / np.sqrt(1 + r * r); JW = J * w[:, None]; H = J.T @ JW; g = JW.T @ r; dg = np.maximum(np.diag(H), 1e-9); ok = False
        for _ in range(8):
            s = np.linalg.solve(H + np.diag(lam * dg), -g); r2 = fun(x + s); c2 = cost(r2)
            if np.isfinite(c2) and c2 < c0: ok = True; break
            lam *= 6
        if not ok: break
        x, r, gain, c0, lam = x + s, r2, (c0 - c2) / max(c0, 1e-12), c2, max(lam / 5, 1e-9)
        if gain < tol: break
    return x, r, H, pattern


# ------------------------------------------------------------------ the solver
class Solver:
    def __init__(self, cfg, log=print):
        self.cfg, self.log = cfg, log; self.size = cfg['image_size']; self.sc = float(cfg.get('scale_hint', 1.0)); self.S = Surfaces(cfg, self.sc); pc = cfg['points']; self.P = Points(pc, self.S); self.pn = self.P.names
        self.f0 = float(cfg.get('focal_guess', .72 * max(self.size))); self.grids = cfg.get('grids', []); self.rel = cfg.get('relations', [])
        self.marks = [(i, int(f), np.array(uv, float)) for i, n in enumerate(self.pn) for f, uv in pc[n].get('obs', {}).items()]
        self.gmarks = [(g, int(o['frame']), np.array([o['i'], o['j']], float), np.array(o['px'], float)) for g, G in enumerate(self.grids) for o in G['obs']]
        self.frames = sorted({m[1] for m in self.marks} | {m[1] for m in self.gmarks}); self.sx = self.S.x0.copy(); self.f, self.k1 = self.f0, 0.0
        self.gx = np.array([[*G.get('origin', [0, 0]), math.radians(G.get('angle_deg', 0))] for G in self.grids], float).reshape(-1, 3); self.Y = np.full((len(self.pn), 3), np.nan); self.cam = {}; N, D = self.S.planes(self.sx); self.guessed = set()
        for i, n in enumerate(self.pn):
            if 'init' in pc[n]: self.Y[i] = pc[n]['init']; self.guessed.add(i)
            elif len(self.P.on[i]) == 3: self.Y[i] = 0
        k = ~np.isnan(self.Y[:, 0]); T = np.where(np.isnan(self.Y), 0, self.Y); self.Y[k] = self.P.xyz(T, N, D)[k]; self.Y0 = self.Y.copy()

    def known(self, fr):
        """Placed points this frame has marks on, and its grid joints: their spacing is exact, which makes them the best start there is."""
        N, D = self.S.planes(self.sx); X = self.P.xyz(np.nan_to_num(self.Y), N, D); out = [(X[i], uv) for i, f, uv in self.marks if f == fr and not np.isnan(self.Y[i, 0])]
        q = [m for m in self.gmarks if m[1] == fr and 'origin' in self.grids[m[0]]]
        if q: out += list(zip(self.grid_xyz(N, D, self.gx, np.array([m[0] for m in q]), np.array([m[2] for m in q])), [m[3] for m in q]))
        return out

    def resect(self, fr):
        """Pose of one camera from placed points. Screens many headings, then refines the most promising."""
        K = self.known(fr); g = self.cfg.get('cameras', {}).get(str(fr)); near = sorted(self.cam, key=lambda q: abs(q - fr))[:3]; pos = []
        if g: pos.append(np.array([*g[:3], *np.radians(g[3:5]), math.radians(g[5]) if len(g) > 5 else 0.0]))
        pos += [self.cam[q] for q in near]
        if len(K) < (3 if g and len(self.cam) > 5 else 4) or not pos: return None                 # three points need a guess to choose between mirror answers
        X, uv = np.array([p for p, _ in K]), np.array([u for _, u in K]); st = np.array([1e-5 * self.sc] * 3 + [1e-6] * 3); G = pos[0] if g else None
        off = lambda c: np.linalg.norm(project(self.f, self.k1, self.size, c[:3], cam_R(c[3:]), X) - uv, axis=1); starts = []
        for b in pos:
            for dy in np.radians([0, -15, 15, -30, 30, -50, 50, -75, 75, -110, 110, 180] if self.cam else [0, -15, 15, -30, 30]):
                for pt in (b[4], b[4] - .25, b[4] + .25, 0.0): c = np.array([*b[:3], b[3] + dy, pt, b[5]]); starts.append((np.minimum(off(c), 400).mean(), c))
        best = None
        for _, c0 in sorted(starts, key=lambda q: q[0])[:8]:
            fun = lambda c: np.concatenate([((project(self.f, self.k1, self.size, c[:3], cam_R(c[3:]), X) - uv) / 12).ravel(), (c[:3] - c0[:3]) * .15 / self.sc, [c[5] * 1.5]]); x, *_ = minimise(fun, c0.copy(), st, np.ones((2 * len(K) + 4, 6), bool), 40)
            e = np.median(off(x)) + ((12 if len(K) < 5 else 4) * np.linalg.norm(x[:3] - G[:3]) / self.sc if g else 0)
            if best is None or e < best[1]: best = (x, e)
        return best

    def repair(self):
        """Undo early mistakes: lift out what disagrees with its neighbours and put it back from the rest."""
        miss = self.miss(); cams, pts = {}, {}
        for (i, f), e in miss.items(): cams.setdefault(f, []).append(e); pts.setdefault(i, []).append(e)
        lim = max(8.0, 4 * np.median(list(miss.values()))); bad = [f for f, e in cams.items() if np.median(e) > lim or len(e) < 4]; n = 0
        for f in sorted(bad, key=lambda f: -len(cams[f]))[:max(1, len(self.cam) // 3)]:
            old = self.cam.pop(f); r = self.resect(f); self.cam[f] = old if r is None else r[0]; n += 1
        for i, e in pts.items():
            if np.median(e) > lim: self.Y[i] = np.nan; n += 1
        self.place(); return n

    def miss(self):
        X = self.P.xyz(np.nan_to_num(self.Y), *self.S.planes(self.sx)); return {(i, f): float(np.linalg.norm(project(self.f, self.k1, self.size, self.cam[f][:3], cam_R(self.cam[f][3:]), X[i]) - uv)) for i, f, uv in self.marks if f in self.cam and not np.isnan(self.Y[i, 0])}

    def place(self):
        """Give a position to every point that enough solved cameras can see."""
        N, D = self.S.planes(self.sx); new = 0
        for i in range(len(self.pn)):
            if not np.isnan(self.Y[i, 0]): continue
            R = [ray(self.f, self.k1, self.size, self.cam[f][:3], cam_R(self.cam[f][3:]), uv) for j, f, uv in self.marks if j == i and f in self.cam]; X = None
            if not R: continue
            if self.P.on[i]:
                h = []; s = self.P.on[i][0]
                for o, d in R:
                    t = (D[s] + self.P.off[i] - N[s] @ o) / (N[s] @ d) if abs(N[s] @ d) > .03 else -1
                    if .05 * self.sc < t < 60 * self.sc: h.append(o + t * d)
                if h: X = np.median(h, 0)
            elif len(R) > 1:
                if max(math.degrees(math.acos(np.clip(a[1] @ b[1], -1, 1))) for a in R for b in R) < 1.5: continue
                A = sum(np.eye(3) - np.outer(d, d) for _, d in R); X = np.linalg.solve(A + 1e-9 * np.eye(3), sum((np.eye(3) - np.outer(d, d)) @ o for o, d in R))
                if any((X - o) @ d < .05 * self.sc for o, d in R): X = None
            if X is not None: self.Y[i] = X; new += 1
        return new

    def bundle(self, sig, iters, pw=.02, final=False):
        """Refine everything placed so far."""
        fr = sorted(self.cam); ci = {f: k for k, f in enumerate(fr)}; pid = [i for i in range(len(self.pn)) if not np.isnan(self.Y[i, 0])]; pi = {i: k for k, i in enumerate(pid)}; M = [(pi[i], ci[f], uv) for i, f, uv in self.marks if i in pi and f in ci]; Q = [m for m in self.gmarks if m[1] in ci]
        mi, mc, mu = np.array([m[0] for m in M]), np.array([m[1] for m in M]), np.array([m[2] for m in M]); ns, ng, npt, nc = len(self.sx), self.gx.size, len(pid), len(fr); Yfull = np.nan_to_num(self.Y); Y0 = self.Y[pid].copy(); C0 = np.array([self.cam[f] for f in fr])
        if Q: qg, qc, qij, quv = np.array([m[0] for m in Q]), np.array([ci[m[1]] for m in Q]), np.array([m[2] for m in Q]), np.array([m[3] for m in Q])
        rel = [r for r in self.rel if all(self.pn.index(p) in pi for p in r.get('points', []))]; idx = [[self.pn.index(p) for p in r.get('points', [])] for r in rel]; anchor = np.array([self.cam[f][:3] for f in fr]).mean(0)
        held = [i for i in pid if i in self.guessed]; g0 = self.S.x0[self.S.sl[self.S.kind.index('vertical')]][0] if 'vertical' in self.S.kind else 0.0; along = np.array([math.cos(g0), math.sin(g0), 0.0])
        x0 = np.concatenate([self.sx, [self.f / self.f0, self.k1], self.gx.ravel(), self.Y[pid].ravel(), C0.ravel()]); a, b = ns + 2, ns + 2 + ng
        steps = np.concatenate([np.full(ns, 1e-6), [1e-6, 1e-6], np.full(ng, 1e-6), np.full(3 * npt, 1e-6 * self.sc), np.tile([1e-6 * self.sc] * 3 + [1e-7] * 3, nc)]); kind = np.array(self.S.kind)

        def parts(x):
            N, D = self.S.planes(x[:ns]); Y = Yfull.copy(); Y[pid] = x[b:b + 3 * npt].reshape(-1, 3); return N, D, self.P.xyz(Y, N, D), x[b + 3 * npt:].reshape(-1, 6)

        def fun(x):
            N, D, X, C = parts(x); R = cam_R(C[:, 3:]); f, k = x[ns] * self.f0, x[ns + 1]; out = [((project(f, k, self.size, C[mc, :3], R[mc], X[pid][mi]) - mu) / sig).ravel()]
            if Q: out.append(((project(f, k, self.size, C[qc, :3], R[qc], self.grid_xyz(N, D, x[a:b].reshape(-1, 3), qg, qij)) - quv) / (.7 * sig)).ravel())
            out += [(x[:ns] - self.S.x0) / self.S.sig, [(x[ns] - 1) / (.3 if nc > 5 else .03), k / (.1 if nc > 5 else .01)], (x[b:b + 3 * npt] - Y0.ravel()) * pw / self.sc, (C[:, :3] - C0[:, :3]).ravel() * pw / self.sc, C[:, 5] * .4]
            # the world may slide along the first wall (or anywhere, with no walls) without changing a single mark: pin that
            if 'vertical' not in kind: out += [(C[:, :3].mean(0) - anchor) * 100 / self.sc, [(C[:, 3].mean() - C0[:, 3].mean()) * 100]]
            elif self.S.room: w = self.S.index(self.S.room[-1]); out.append([(N[w][:2] @ self.S.corner0 - D[w]) * 1e4 / self.sc])
            elif held: out.append([((X[held] - self.Y0[held]) @ along).mean() * 1e3 / self.sc])
            z = []
            for r, q in zip(rel, idx):
                s, t, A = r.get('sigma', .02 * self.sc), r['type'], X[q]
                if t == 'same_z': z += list((A[:, 2] - A[:, 2].mean()) / s)
                elif t == 'same_xy': z += list(((A[:, :2] - A[:, :2].mean(0)) / s).ravel())
                elif t == 'distance': z.append((np.linalg.norm(A[0] - A[1]) - r['value']) / s)
                elif t == 'z': z += list((A[:, 2] - r['value']) / s)
                elif t == 'from_surface': i = self.S.index(r['surface']); z += list((A @ N[i] - D[i] - r['value']) / s)
                else: sys.exit(f'unknown relation "{t}"')
            return np.concatenate([np.asarray(o, float) for o in out] + [np.array(z, float)])

        x, r, H, _ = minimise(fun, x0, steps, None, iters); N, D, X, C = parts(x); self.sx = x[:ns]; self.f, self.k1 = x[ns] * self.f0, x[ns + 1]; self.gx = x[a:b].reshape(-1, 3)
        for k, i in enumerate(pid): self.Y[i] = X[i]
        for k, f in enumerate(fr): self.cam[f] = C[k]
        e = np.linalg.norm(project(self.f, self.k1, self.size, C[mc, :3], cam_R(C[mc, 3:]), X[pid][mi]) - mu, axis=1)
        if not final: return e
        # standard errors: marks are good to about the typical miss, never better than a pixel
        px = max(1.0, float(np.median(e)) / 1.18); Cv = np.linalg.pinv(H, hermitian=True) * (px / sig) ** 2; se = np.zeros((len(self.pn), 3)); dX = np.zeros((len(self.pn), 3, ns))
        for c in range(ns): y = x.copy(); y[c] += 1e-6; dX[:, :, c] = (parts(y)[2] - X) / 1e-6
        for k, i in enumerate(pid):
            A = N[self.P.on[i]]; Pm = np.eye(3) - (A.T @ np.linalg.solve(A @ A.T + 1e-9 * np.eye(len(A)), A) if len(A) else 0); j = list(range(ns)) + list(range(b + 3 * k, b + 3 * k + 3)); B = np.hstack([dX[i], Pm]); se[i] = np.sqrt(np.maximum(np.diag(B @ Cv[np.ix_(j, j)] @ B.T), 0))
        ge = np.linalg.norm(project(self.f, self.k1, self.size, C[qc, :3], cam_R(C[qc, 3:]), self.grid_xyz(N, D, self.gx, qg, qij)) - quv, axis=1) if Q else None
        return e, M, pid, fr, X, se, N, D, ge, Cv[:ns, :ns]

    def enrol(self):
        """Frames that could not join early often can once everything else is firm."""
        for _ in range(3):
            n = len(self.cam)
            for f in sorted((f for f in self.frames if f not in self.cam), key=lambda f: -len(self.known(f))):
                r = self.resect(f)
                if r is not None and r[1] < 25: self.cam[f] = r[0]; self.place(); self.bundle(8, 30)
            if len(self.cam) == n: break
        self.repair(); self.bundle(6, 40)
        gone = [f for f in self.frames if f not in self.cam]
        if gone: self.log(f'not solved, too few marks shared with the rest: frames {gone}')

    def grid_xyz(self, N, D, gx, g, ij):
        out = np.zeros((len(g), 3))
        for k, G in enumerate(self.grids):
            o, u, v = self.S.frame(N, D, self.S.index(G.get('surface', 'ground'))); m = g == k; p = np.broadcast_to(np.asarray(G['pitch'], float), 2); c, s = math.cos(gx[k, 2]), math.sin(gx[k, 2]); q = ij[m] * p
            out[m] = o + np.outer(gx[k, 0] + c * q[:, 0] - s * q[:, 1], u) + np.outer(gx[k, 1] + s * q[:, 0] + c * q[:, 1], v)
        return out

    def run(self):
        todo = list(self.frames); step = 0
        if all(len(self.known(f)) < 4 for f in todo): sys.exit('no frame sees 4 points with a starting position. Add "init" (rough metres are fine) to a few points seen together in one sharp frame, and a camera guess for it.')
        while todo:
            todo.sort(key=lambda f: (-min(len(self.known(f)), 10), str(f) not in self.cfg.get('cameras', {}), min((abs(f - q) for q in self.cam), default=0)))
            for k, f in enumerate(todo):
                r = self.resect(f)
                if r is not None and (r[1] < 40 or not self.cam): break
            else: break
            todo.pop(k); self.cam[f] = r[0]; self.place(); step += 1
            if step in (2, 3, 4, 6, 8) or step % 5 == 0: self.bundle(15 if step < 8 else 10, 25); self.place()
        for sig in (40, 25, 15, 10, 8, 6): self.bundle(sig, 50); self.repair()
        self.enrol()
        self.bundle(5, 60); return self.result(*self.bundle(3, 120, .005, True))

    def result(self, e, M, pid, fr, X, se, N, D, ge, Cs):
        S = self.S; nobs = {f: 0 for f in fr}; miss = {f: [] for f in fr}
        for (k, c, _), v in zip(M, e): nobs[fr[c]] += 1; miss[fr[c]].append(v)
        surf = {}
        for i, n in enumerate(S.names): o, u, v = S.frame(N, D, i); surf[n] = {'type': S.kind[i], 'normal': N[i].tolist(), 'd': float(D[i]), 'origin': o.tolist(), 'u': u.tolist(), 'v': v.tolist()}
        out = {'image_size': self.size, 'extract_fps': self.cfg.get('extract_fps'), 'f': float(self.f), 'k1': float(self.k1), 'surfaces': surf, 'median_px': float(np.median(e)), 'p90_px': float(np.percentile(e, 90)),
               'points': {self.pn[i]: X[i].tolist() for i in pid}, 'stderr': {self.pn[i]: se[i].round(4).tolist() for i in pid}, 'seen_in': {self.pn[i]: sum(1 for m in M if pid[m[0]] == i) for i in pid},
               'cameras': {str(f): {'pos': self.cam[f][:3].tolist(), 'yaw': float(self.cam[f][3]), 'pitch': float(self.cam[f][4]), 'roll': float(self.cam[f][5]), 'R': cam_R(self.cam[f][3:]).tolist(), 'n_marks': nobs[f], 'median_px': float(np.median(miss[f])) if miss[f] else None} for f in fr},
               'grids': [{'surface': G.get('surface', 'ground'), 'pitch': G['pitch'], 'origin': self.gx[k, :2].tolist(), 'angle': float(self.gx[k, 2])} for k, G in enumerate(self.grids)]}
        if S.room:
            w = [S.names.index(n) for n in S.room]; C = [np.linalg.solve(np.stack([N[w[k - 1]][:2], N[w[k]][:2]]), [D[w[k - 1]], D[w[k]]]) for k in range(len(w))]; out['room'] = {'names': S.room, 'corners': [c.tolist() for c in C], 'height': float(D[S.index('ceiling')])}
        self.report(out, M, pid, fr, e, ge); return out

    def report(self, s, M, pid, fr, e, ge):
        L = self.log; L(f"\n{len(fr)}/{len(self.frames)} cameras, {len(pid)}/{len(self.pn)} points. Marks miss by {s['median_px']:.1f}px median, {s['p90_px']:.1f}px p90. Focal {s['f']:.0f}px, k1 {s['k1']:+.3f}")
        if ge is not None: L(f'grid joints miss by {np.median(ge):.1f}px median')
        if 'room' in s:
            C = np.array(s['room']['corners']); L(f"room height {s['room']['height']:.3f}")
            for k, n in enumerate(s['room']['names']): L(f"  {n:16s} length {np.linalg.norm(C[(k + 1) % len(C)] - C[k]):.3f}")
        sized = lambda r: r['type'] in ('distance', 'z') or (r['type'] == 'from_surface' and abs(r['value']) > .25)    # wall to wall sets scale too
        if not self.grids and not any(map(sized, self.rel)): L('SCALE IS A GUESS: add a grid (tiles, bricks, paving) or a known distance, or say so when you report sizes')
        g = [self.pn[i] for i in pid if max(s['stderr'][self.pn[i]]) > .1 * self.sc]
        if g: L('poorly placed (standard error over %.2g): ' % (.1 * self.sc) + ', '.join(g))
        lost = [n for n in self.pn if n not in s['points']]
        if lost: L('never placed (free points need two clearly different viewpoints): ' + ', '.join(lost))
        L('worst marks, re-check these on the frame first:'); [L(f'  {self.pn[pid[M[k][0]]]:20s} frame {fr[M[k][1]]:<5d} {e[k]:6.1f}px') for k in np.argsort(-e)[:10] if e[k] > 2.5 * s['median_px']]
        thin = [f for f in s['cameras'] if s['cameras'][f]['n_marks'] < 5]
        if thin: L('cameras held by fewer than 5 marks, do not measure from these: ' + ', '.join(thin))


def solve(cfg, log=print):
    """Phone focal lengths are guesses, and a wrong one can send an early camera astray, so try a few and keep the best."""
    best = None; f0 = cfg.get('focal_guess', .72 * max(cfg['image_size']))
    for m in (1, .88, 1.14, .78, 1.28):
        said = []; s = Solver({**cfg, 'focal_guess': f0 * m}, said.append)
        try: out = s.run()
        except np.linalg.LinAlgError: continue
        score = (len(out['cameras']) / len(s.frames), -out['median_px'])
        if best is None or score[0] > best[0][0] + .02 or (score[0] > best[0][0] - .02 and score[1] > best[0][1] + .3): best = (score, out, said)
        if best[0][0] == 1 and best[0][1] > -2.5: break
    if best is None: sys.exit('no solution from any starting focal length; check the marks in the first few frames')
    for line in best[2]: log(line)
    return best[1]


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('config'); ap.add_argument('out'); a = ap.parse_args(); s = solve(json.load(open(a.config, encoding='utf-8'))); json.dump(s, open(a.out, 'w', encoding='utf-8'), indent=1); print('wrote', a.out)
