#!/usr/bin/env python3
"""Use a 3D scan (phone LiDAR or photogrammetry) next to the video. Read references/scans.md.

    python scan.py prepare scan.ply work/scan                        # clean it, find the flat surfaces, draw plan.png
    python scan.py align   work/scan work/solution.json              # lay it on the solve and say where they disagree
    python scan.py feed    work/scan work/scene.json work/solution.json work/scene_scan.json
    python scan.py cameras work/scan cameras.csv work/solution.json --frames work/frames    # RealityScan's own cameras

Reads PLY, OBJ and LAS; turn anything else into PLY with blender/convert_scan.py. Needs numpy, scipy and pillow.
"""
import argparse, csv, glob, itertools, json, math, os, re, sys
import numpy as np
from scipy import ndimage
from scipy.optimize import least_squares
from scipy.spatial import cKDTree

UP = np.array([0.0, 0.0, 1.0])
PLY = {'char': 'i1', 'int8': 'i1', 'uchar': 'u1', 'uint8': 'u1', 'short': 'i2', 'int16': 'i2', 'ushort': 'u2', 'uint16': 'u2', 'int': 'i4', 'int32': 'i4', 'uint': 'u4', 'uint32': 'u4', 'float': 'f4', 'float32': 'f4', 'double': 'f8', 'float64': 'f8'}


# ------------------------------------------------------------------ reading
def fan(F):
    """Polygons of one size -> triangles."""
    return np.concatenate([F[:, [0, k, k + 1]] for k in range(1, F.shape[1] - 1)])


def read_ply(path):
    """-> vertices (n, 3), triangles (m, 3) or None, header text. ASCII or binary; other elements are skipped."""
    with open(path, 'rb') as f:
        head, els = [], []
        while True:
            line = f.readline()
            if not line: sys.exit(f'{path}: not a PLY file')
            t = line.decode('ascii', 'replace').split(); head.append(' '.join(t))
            if not t: continue
            if t[0] == 'format': fmt = t[1]
            elif t[0] == 'element': els.append((t[1], int(t[2]), []))
            elif t[0] == 'property': els[-1][2].append((t[-1], t[2:4] if t[1] == 'list' else t[1]))
            elif t[0] == 'end_header': break
        V = F = None; end = '>' if 'big' in fmt else '<'
        for name, n, props in els:
            lists = [p for p in props if isinstance(p[1], list)]
            if fmt == 'ascii':
                rows = [f.readline().split() for _ in range(n)]
                if name == 'vertex': names = [p[0] for p in props]; V = np.array(rows, float)[:, [names.index(c) for c in 'xyz']]
                elif name == 'face' and n: F = np.concatenate([fan(np.array([r[1:1 + int(r[0])]], int)) for r in rows])
                continue
            start = f.tell(); fields = []
            for p, t in props:                                                  # list lengths are taken from the first record and checked
                if isinstance(t, list):
                    f.seek(start + np.dtype(fields).itemsize if fields else start); k = int(np.fromfile(f, end + PLY[t[0]], 1)[0]) if n else 3
                    fields += [('n_' + p, end + PLY[t[0]]), (p, end + PLY[t[1]], (k,))]
                else: fields.append((p, end + PLY[t]))
            d = np.dtype(fields); f.seek(start)
            if name == 'vertex': A = np.fromfile(f, d, n); V = np.stack([A[c] for c in 'xyz'], 1)
            elif name == 'face' and n:
                A = np.fromfile(f, d, n); p = lists[0][0]
                if any((A['n_' + q] != A['n_' + q][0]).any() for q, _ in lists): sys.exit(f'{path}: faces of mixed size; export triangles')
                F = fan(A[p].astype(np.int64))
            else: f.seek(start + n * d.itemsize)
    return V.astype(np.float32), F, '\n'.join(head)


def read_obj(path):
    V, F, head = [], [], []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if line.startswith('v '): V.append(line.split()[1:4])
            elif line.startswith('f '):
                q = [int(t.split('/')[0]) for t in line.split()[1:]]; q = [i - 1 if i > 0 else len(V) + i for i in q]
                F += [(q[0], q[k], q[k + 1]) for k in range(1, len(q) - 1)]
            elif line.startswith('#'): head.append(line.strip())
    return np.array(V, np.float32), np.array(F, np.int64) if F else None, '\n'.join(head)


def read_las(path):
    with open(path, 'rb') as f: h = f.read(375)
    u = lambda t, o: np.frombuffer(h, t, 1, o)[0]; off, size, n = int(u('<u4', 96)), int(u('<u2', 105)), int(u('<u4', 107)) or int(u('<u8', 247))
    A = np.memmap(path, np.dtype({'names': ['X'], 'formats': [('<i4', 3)], 'offsets': [0], 'itemsize': size}), 'r', off, (n,))
    X = A['X'] * np.frombuffer(h, '<f8', 3, 131) + np.frombuffer(h, '<f8', 3, 155)
    return X, None, ''                                                          # doubles: survey coordinates can be far from zero


def read(path):
    ext = os.path.splitext(path)[1].lower(); fn = {'.ply': read_ply, '.obj': read_obj, '.las': read_las}.get(ext)
    if not fn: sys.exit(f'cannot read {ext} here. Convert it first: blender -b -P blender/convert_scan.py -- {path} scan.ply')
    return fn(path)


def load(path):
    with open(path, encoding='utf-8') as f: return json.load(f)


def save(path, data):
    with open(path, 'w', encoding='utf-8') as f: json.dump(data, f, indent=1)


def write_ply(path, V, F=None):
    with open(path, 'wb') as f:
        h = ['ply', 'format binary_little_endian 1.0', f'element vertex {len(V)}', 'property float x', 'property float y', 'property float z']
        if F is not None: h += [f'element face {len(F)}', 'property list uchar int vertex_indices']
        f.write(('\n'.join(h + ['end_header']) + '\n').encode()); V.astype('<f4').tofile(f)
        if F is not None: A = np.empty(len(F), [('n', 'u1'), ('i', '<i4', 3)]); A['n'] = 3; A['i'] = F; A.tofile(f)


# ------------------------------------------------------------------ clouds and planes
def rz(a): return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1.0]])


def turn(a, b):
    """Smallest rotation that takes direction a to direction b."""
    v = np.cross(a, b); c = float(a @ b); K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]); return np.eye(3) + K + K @ K / (1 + c)


def voxel(P, size, N=None):
    """One point per cube of side `size`: the mean of what fell in it."""
    k = np.floor(P / size).astype(np.int64); k -= k.min(0); m = k.max(0) + 1
    _, inv, cnt = np.unique((k[:, 0] * m[1] + k[:, 1]) * m[2] + k[:, 2], return_inverse=True, return_counts=True)
    mean = lambda A: np.stack([np.bincount(inv, A[:, i]) / cnt for i in range(3)], 1)
    if N is None: return mean(P), inv
    n = mean(N); return mean(P), n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def normals(P, k=24):
    """For point clouds: neighbourhood normals, turned to face the middle of the scan, which suits rooms."""
    tree = cKDTree(P); N = np.empty_like(P); mid = np.median(P, 0)
    for i in range(0, len(P), 100_000):
        _, j = tree.query(P[i:i + 100_000], k); Q = P[j] - P[j].mean(1, keepdims=True); N[i:i + 100_000] = np.linalg.eigh(np.einsum('nki,nkj->nij', Q, Q))[1][:, :, 0]
    N[np.einsum('ij,ij->i', N, mid - P) < 0] *= -1; return N


def fit_plane(P, sigma, iters=8):
    w = np.ones(len(P))
    for _ in range(iters):
        c = (w[:, None] * P).sum(0) / w.sum(); Q = P - c; n = np.linalg.eigh((Q * w[:, None]).T @ Q)[1][:, 0]; w = np.clip(1 - (Q @ n / (3 * sigma)) ** 2, 0, 1) ** 2 + 1e-6
    return n, float(n @ c)


def planes(P, N, tol=.025, min_points=1000, most=40, seed=0):
    """Large flat regions, biggest first. P is assumed thinned to an even spacing."""
    rng = np.random.default_rng(seed); left = np.arange(len(P)); out = []
    while len(left) >= min_points and len(out) < most:
        probe = left[rng.choice(len(left), min(len(left), 6000), False)]; seeds = left[rng.choice(len(left), min(len(left), 600), False)]
        hit = (np.abs(P[probe] @ N[seeds].T - np.einsum('ij,ij->i', P[seeds], N[seeds])) < tol) & (N[probe] @ N[seeds].T > .94)
        k = seeds[hit.sum(0).argmax()]; n, d = N[k], P[k] @ N[k]
        for _ in range(3):
            m = left[(np.abs(P[left] @ n - d) < tol) & (N[left] @ n > .9)]
            if len(m) < min_points: break
            n2, d2 = fit_plane(P[m], tol / 2); n, d = (n2, d2) if n2 @ n > 0 else (-n2, -d2)
        if len(m) < min_points:
            left = left[left != k]
            if hit.sum(0).max() / len(probe) * len(left) < min_points / 2: break
            continue
        out.append({'n': n, 'd': float(d), 'idx': m}); left = np.setdiff1d(left, m, assume_unique=True)
    return out


def axes(n):
    """u along the surface, v up it. For a wall, going along u has the side the normal points to on the left,
    which is how solve_scene.py wants "from" and "to"."""
    u = np.array([1.0, 0, 0]) if abs(n[2]) > .97 else np.array([n[1], -n[0], 0]) / math.hypot(n[0], n[1]); v = np.cross(n, u)
    return u, v if v[2] >= 0 or abs(n[2]) > .97 else -v


def patches(P, found, min_points, cell=.1):
    """Points that merely happen to lie in one plane are not one surface: keep each connected patch, and fit it alone."""
    out = []
    for q in found:
        u, v = axes(q['n']); ij = np.floor(np.stack([P[q['idx']] @ u, P[q['idx']] @ v], 1) / cell).astype(int); ij -= ij.min(0) - 2
        G = np.zeros(ij.max(0) + 3, bool); G[ij[:, 0], ij[:, 1]] = True
        label = ndimage.label(ndimage.binary_dilation(G, np.ones((3, 3))), np.ones((3, 3)))[0][ij[:, 0], ij[:, 1]]
        for k in np.unique(label):
            m = q['idx'][label == k]
            if len(m) < min_points: continue
            n, d = fit_plane(P[m], .012); out.append({'n': n if n @ q['n'] > 0 else -n, 'd': d if n @ q['n'] > 0 else -d, 'idx': m})
    return out


def facing_pairs(P, S, apart=.5, cell=.15):
    """Surfaces that look at each other, with a spot between them where a tape measure could really be held:
    both are there and nothing stands in the way."""
    tree = cKDTree(P); out = []
    for a, b in itertools.combinations(S, 2):
        na, nb = np.array(S[a]['n']), np.array(S[b]['n'])
        if na @ nb > -.97: continue
        A, B = P[S[a]['idx']], P[S[b]['idx']]; n = na - nb; n /= np.linalg.norm(n)
        if (B.mean(0) - A.mean(0)) @ n < apart: continue
        u, v = axes(n); cells = lambda Q: set(map(tuple, np.floor(np.stack([Q @ u, Q @ v], 1) / cell).astype(int))); both = np.array(sorted(cells(A) & cells(B)))
        if len(both) < 8: continue
        for c in both[np.argsort(np.linalg.norm(both - np.median(both, 0), axis=1))][::max(1, len(both) // 40)]:
            base = ((c[0] + .5) * u + (c[1] + .5) * v) * cell; ta, tb = (S[a]['d'] - na @ base) / (na @ n), (S[b]['d'] - nb @ base) / (nb @ n)
            line = base + np.arange(ta + .12, tb - .12, .04)[:, None] * n
            if tb - ta < apart or (len(line) and max(len(q) for q in tree.query_ball_point(line, .05)) > 3): continue
            out.append({'a': a, 'b': b, 'value': float(tb - ta), 'dir': n.tolist(), 'at': (base + n * (ta + tb) / 2).tolist()}); break
    return out


def gap(pair, a, b):
    """Distance between planes a and b, each (n, d), along the pair's direction through its spot."""
    n, p = np.array(pair['dir']), np.array(pair['at']); t = lambda q: (q[1] - q[0] @ p) / (q[0] @ n); return abs(t(b) - t(a))


# ------------------------------------------------------------------ prepare
def classify(P, found, cell):
    """Name the planes the way a person would: floor, ceiling, wall-1 (biggest) ..."""
    for q in found:
        X = P[q['idx']]; u, v = axes(q['n']); uv = np.stack([X @ u, X @ v], 1); lo, hi = np.percentile(uv, 1, 0), np.percentile(uv, 99, 0)
        q.update(area=len(X) * cell ** 2, u=u, v=v, lo=lo, hi=hi, height=float(np.ptp(np.percentile(X[:, 2], [1, 99]))), z=float(X[:, 2].mean()))
    def biggest(side):
        c = [q for q in found if q['n'][2] * side > .95]; return [q for q in c if q['area'] >= .3 * max(r['area'] for r in c)] if c else []
    floor = min(biggest(1), key=lambda q: q['z'], default=None); ceil = max(biggest(-1), key=lambda q: q['z'], default=None)
    if ceil and floor and ceil['z'] - floor['z'] < 1.7: ceil = None
    S, count = {}, {}
    for q in sorted(found, key=lambda q: -q['area']):
        nz = q['n'][2]
        if q is floor: kind = name = 'floor'
        elif q is ceil: kind = name = 'ceiling'
        else:
            kind = 'top' if nz > .95 else 'under' if nz < -.95 else ('wall' if q['height'] >= 1 and q['area'] >= .7 else 'side') if abs(nz) < .17 else 'slope'
            count[kind] = count.get(kind, 0) + 1; name = f'{kind}-{count[kind]}'
        q['type'] = kind; S[name] = q
    return S


def draw_plan(path, P, S):
    """Looking straight down, ceiling left out. Grid lines every metre, walls named."""
    from PIL import Image, ImageDraw
    top = S['ceiling']['z'] - .25 if 'ceiling' in S else np.inf; X = P[P[:, 2] < top]; lo = np.percentile(X[:, :2], .2, 0) - .4; hi = np.percentile(X[:, :2], 99.8, 0) + .4
    ppm = 1400 / max(hi - lo); W, H = (np.ceil((hi - lo) * ppm)).astype(int); at = lambda p: (float((p[0] - lo[0]) * ppm), float(H - (p[1] - lo[1]) * ppm))
    hist = np.histogram2d(X[:, 1], X[:, 0], (H, W), ((lo[1], hi[1]), (lo[0], hi[0])))[0][::-1]
    I = Image.fromarray((255 - np.clip(np.log1p(hist) / max(1e-9, np.log1p(np.percentile(hist[hist > 0], 98))), 0, 1) * 200).astype('uint8')).convert('RGB'); d = ImageDraw.Draw(I)
    for axis in (0, 1):
        for m in range(math.ceil(lo[axis]), math.floor(hi[axis]) + 1):
            if axis == 0: x = at((m, lo[1]))[0]; d.line((x, 0, x, H), fill=(170, 200, 230)); d.text((x + 3, H - 14), f'x={m}', fill=(40, 90, 160))
            else: y = at((lo[0], m))[1]; d.line((0, y, W, y), fill=(170, 200, 230)); d.text((3, y - 13), f'y={m}', fill=(40, 90, 160))
    for name, q in S.items():
        if q['type'] != 'wall': continue
        a, b = (q['n'] * q['d'] + q['u'] * t for t in (q['lo'][0], q['hi'][0])); d.line((at(a), at(b)), fill=(210, 60, 40), width=3); m = (a + b) / 2
        d.line((at(m), at(m + q['n'] * .2)), fill=(210, 60, 40), width=2); x, y = at(m + q['n'] * .35); d.text((x - 18, y - 6), name, fill=(150, 20, 0))
    I.save(path)


def scene_block(S):
    """Starting surfaces for scene.json, in the scan's own coordinates."""
    out = {}
    for name, q in S.items():
        if q['type'] == 'wall':
            a, b = (q['n'] * q['d'] + q['u'] * t for t in (q['lo'][0], q['hi'][0])); out[name] = {'type': 'vertical', 'from': np.round(a[:2], 3).tolist(), 'to': np.round(b[:2], 3).tolist()}
        elif name == 'ceiling': out[name] = {'type': 'level', 'z': round(q['z'], 3)}
    return out


def prepare(a):
    os.makedirs(a.out, exist_ok=True)
    for f in ('aligned.json', 'aligned.ply', 'aligned.npz', 'check.txt'):       # they belong to the scan as it was
        if os.path.exists(os.path.join(a.out, f)): os.remove(os.path.join(a.out, f))
    V, F, head = read(a.scan); photo = bool(re.search('RealityScan|RealityCapture', head)); kind = a.kind or ('photo' if photo else 'lidar')
    up = a.up or ('y' if a.scan.lower().endswith('.obj') and not photo else 'z')
    base = np.median(V[::max(1, len(V) // 100_000)], 0).astype(float); V = (V - base).astype(np.float32)
    Rup = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float) if up == 'y' else np.eye(3); V = V @ Rup.T.astype(np.float32)
    dropped = 0.0; area = None
    if F is not None:
        F = F.astype(np.int32); longest, area = np.empty(len(F), np.float32), np.empty(len(F), np.float32)
        for i in range(0, len(F), 2_000_000):
            T = V[F[i:i + 2_000_000]]; e = T[:, [1, 2, 0]] - T; longest[i:i + len(T)] = np.sqrt((e ** 2).sum(-1).max(1)); area[i:i + len(T)] = np.linalg.norm(np.cross(e[:, 0], -e[:, 2]), axis=1) / 2
        if a.filler > 0:                                                        # photogrammetry closes unseen space with triangles metres wide
            keep = longest <= a.filler * np.median(longest); dropped = float(area[~keep].sum() / area.sum()); F, area = F[keep], area[keep]
        del longest; used = V[F[::max(1, len(F) // 100_000), 0]]
    else: used = V[::max(1, len(V) // 100_000)]
    extent = float(np.ptp(np.percentile(used, [1, 99], 0), axis=0).max())
    to_scale = a.scale is not None or kind == 'lidar'; unit = a.scale if a.scale is not None else 1.0 if to_scale else 8.0 / extent   # no size yet: pretend it is 8 m across
    V = V * np.float32(unit); cell = a.voxel
    if F is not None:
        area = area.astype(float) * unit ** 2; rng = np.random.default_rng(0); n = int(min(3_000_000, max(20_000, area.sum() / (cell / 2) ** 2)))
        i = np.searchsorted(np.cumsum(area), rng.random(n) * area.sum()).clip(0, len(F) - 1); i.sort(); T = V[F[i]].astype(float); s, t = rng.random((2, n)); over = s + t > 1; s[over], t[over] = 1 - s[over], 1 - t[over]
        N = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]); N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12; P, N = voxel(T[:, 0] + s[:, None] * (T[:, 1] - T[:, 0]) + t[:, None] * (T[:, 2] - T[:, 0]), cell, N)
    else:                                                                       # a station scan can hold tens of millions of points
        P = voxel(np.concatenate([voxel(V[i:i + 4_000_000].astype(float), cell)[0] for i in range(0, len(V), 4_000_000)]), cell)[0]; N = normals(P)
    least = int(.5 / cell ** 2 * .7); found = patches(P, planes(P, N, tol=a.tol, min_points=least), least)
    if not found: sys.exit('no flat surfaces found. Is the scan in metres? Try --scale or --voxel.')
    S = classify(P, found, cell)
    # level on the floor, stand it at z = 0, and turn the biggest wall square to the axes
    Rl = turn(S['floor']['n'], UP) if 'floor' in S and S['floor']['n'][2] > .985 else np.eye(3); walls = [q for q in S.values() if q['type'] == 'wall']
    if walls: m = Rl @ walls[0]['n']; g = math.atan2(m[1], m[0]); Rl = rz(round(g / (math.pi / 2)) * math.pi / 2 - g) @ Rl
    P, N = P @ Rl.T, N @ Rl.T; drop = np.array([0, 0, -float(np.median(P[S['floor']['idx'], 2])) if 'floor' in S else 0.0]); P = P + drop
    for q in found: q['n'] = Rl @ q['n']; q['d'] = float(q['d'] + q['n'] @ drop)
    S = classify(P, found, cell); pairs = facing_pairs(P, {k: q for k, q in S.items() if q['type'] in ('floor', 'ceiling', 'wall')})
    A = unit * Rl @ Rup; t = drop - A @ base                                    # file coordinates -> scan coordinates: A x + t
    s = 1.0
    if a.known:
        what, value = a.known.rsplit('=', 1); p, q = what.split(':')
        if ',' in p: now = float(np.linalg.norm(np.array(p.split(','), float) - np.array(q.split(','), float)))
        else:
            if p not in S or q not in S: sys.exit(f'--known: no surface "{p}" or "{q}" (have {", ".join(S)})')
            hit = [r for r in pairs if {r['a'], r['b']} == {p, q}]; now = hit[0]['value'] if hit else abs(S[p]['d'] + S[q]['d'])
        s = float(value) / now; to_scale = True
    A, t, P, cell = A * s, t * s, P * s, cell * s
    for q in S.values(): q.update(d=q['d'] * s, z=q['z'] * s, height=q['height'] * s, area=q['area'] * s * s, lo=q['lo'] * s, hi=q['hi'] * s)
    for r in pairs: r.update(value=r['value'] * s, at=(np.array(r['at']) * s).tolist())
    if F is not None:                                                           # a light mesh to look at and model against
        W = (V.astype(float) @ (s * Rl).T + s * drop); C, inv = voxel(W, cell); G = inv[F]; G = G[(G[:, 0] != G[:, 1]) & (G[:, 1] != G[:, 2]) & (G[:, 2] != G[:, 0])]
        if len(C) < 2 ** 21: o = np.sort(G, 1); G = G[np.unique((o[:, 0] * len(C) + o[:, 1]) * len(C) + o[:, 2], return_index=True)[1]]
        used_, G = np.unique(G, return_inverse=True); write_ply(os.path.join(a.out, 'mesh.ply'), C[used_], G.reshape(-1, 3))
    else: write_ply(os.path.join(a.out, 'mesh.ply'), P)
    size = np.ptp(np.percentile(P, [.5, 99.5], 0), axis=0); corners = lambda q: [(q['n'] * q['d'] + q['u'] * u + q['v'] * v).round(3).tolist() for u, v in ((q['lo'][0], q['lo'][1]), (q['hi'][0], q['lo'][1]), (q['hi'][0], q['hi'][1]), (q['lo'][0], q['hi'][1]))]
    info = {'source': os.path.basename(a.scan), 'kind': kind, 'to_scale': to_scale, 'up_axis_in_file': up, 'voxel': cell, 'filler_share': round(dropped, 3), 'size': size.round(3).tolist(), 'A': A.tolist(), 't': t.tolist(),
            'surfaces': {k: {'type': q['type'], 'n': q['n'].round(5).tolist(), 'd': round(q['d'], 4), 'area': round(q['area'], 2), 'corners': corners(q)} for k, q in S.items()}, 'distances': pairs}
    save(os.path.join(a.out, 'scan.json'), info); np.savez_compressed(os.path.join(a.out, 'cloud.npz'), P=P.astype(np.float32), N=N.astype(np.float32))
    save(os.path.join(a.out, 'scene_surfaces.json'), scene_block(S)); draw_plan(os.path.join(a.out, 'plan.png'), P, S)
    what = 'photogrammetry' if kind == 'photo' else 'LiDAR'
    print(f'{info["source"]}: {what} scan, {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f}' + (' m' if to_scale else ' (NOT TO SCALE: it has no size until you give --known or --scale)'))
    print(f'up axis in the file: {up}' + (f'; dropped {dropped:.0%} of the surface as filler triangles' if dropped > .005 else ''))
    if to_scale and not .8 < max(size) < 150: print('that size is unlikely for a place: check the units (an FBX or OBJ can be 100x out) and pass --scale')
    if 'floor' not in S: print('NO FLOOR FOUND: heights are not from the ground. Check --up.')
    for k, q in S.items():
        if q['type'] in ('floor', 'ceiling', 'wall', 'slope'): print(f"  {k:10s} {q['area']:6.1f} m2" + (f"  {q['hi'][0] - q['lo'][0]:5.2f} long, {q['height']:.2f} high" if q['type'] == 'wall' else f"  at height {q['z']:.2f}"))
    for r in pairs: print(f"  {r['a']} to {r['b']}: {r['value']:.3f}")
    print(f'wrote {a.out}: scan.json, mesh.ply, plan.png (look at it), scene_surfaces.json')


# ------------------------------------------------------------------ align
def load_scan(folder):
    with np.load(os.path.join(folder, 'cloud.npz')) as z: return load(os.path.join(folder, 'scan.json')), z['P'].astype(float), z['N'].astype(float)


def read_cameras(path):
    """RealityScan's "Internal/External camera parameters" export -> {frame number: row}."""
    with open(path, encoding='utf-8-sig') as f: text = f.read().splitlines()
    if not text or not text[0].startswith('#name,x,y,alt,yaw,pitch,roll'): sys.exit(f'{path} is not an "Internal/External Camera Parameters" export. In RealityScan: Alignment tab, Export, Registration, pick that file type.')
    out = {}
    for r in csv.DictReader([text[0][1:], *text[1:]]):
        m = re.search(r'(\d+)\D*$', os.path.splitext(r['name'])[0])
        if m: out[int(m.group(1))] = {k: float(v) for k, v in r.items() if k != 'name'}
    return out


def rs_rotation(r):
    """RealityScan yaw, pitch, roll -> rows are the camera's right, down, forward in the export's world."""
    y, p, q = (math.radians(r[k]) for k in ('yaw', 'pitch', 'roll'))
    rx = np.array([[1, 0, 0], [0, math.cos(p), -math.sin(p)], [0, math.sin(p), math.cos(p)]]); ry = np.array([[math.cos(q), 0, math.sin(q)], [0, 1, 0], [-math.sin(q), 0, math.cos(q)]])
    return np.diag([1.0, -1, -1]) @ (rz(-y) @ rx @ ry).T


def umeyama(A, B):
    """scale, rotation, shift that best take points A onto B."""
    a, b = A - A.mean(0), B - B.mean(0); U, D, Vt = np.linalg.svd(b.T @ a); S = np.diag([1, 1, np.linalg.det(U @ Vt)]); R = U @ S @ Vt
    k = np.trace(np.diag(D) @ S) / (a ** 2).sum(); return k, R, B.mean(0) - k * R @ A.mean(0)


def into_scan(X, T): k, R, t = T; return (X - t) @ R / k                         # solve coordinates -> scan coordinates


def plane_in_solve(q, T): k, R, t = T; n = R @ np.array(q['n']); return n, k * q['d'] + float(n @ t)


def solved_surfaces(sol):
    """Solved planes, turned to face the cameras, with the solved points that lie on each."""
    X = np.array(list(sol['points'].values())).reshape(-1, 3); eye = np.mean([c['pos'] for c in sol['cameras'].values()], 0); out = {}
    for name, q in sol['surfaces'].items():
        n, d = np.array(q['normal'], float), float(q['d']); on = X[np.abs(X @ n - d) < 2e-3]
        if n @ eye - d < 0: n, d = -n, -d
        out[name] = {'n': n, 'd': d, 'type': q['type'], 'on': on}
    return out


def candidates(solved, info, fixed):
    """Every way of laying two scan walls onto two solved walls that the angles allow."""
    sw = [(k, q) for k, q in solved.items() if q['type'] == 'vertical' and len(q['on'])]; cw = [(k, q) for k, q in info['surfaces'].items() if q['type'] == 'wall']; ang = lambda n: math.atan2(n[1], n[0]); wrap = lambda a: math.atan2(math.sin(a), math.cos(a))
    if fixed: sw = [(k, q) for k, q in sw if k in fixed]; cw = [(k, q) for k, q in cw if k in fixed.values()]
    sizes = [1.0] if info['to_scale'] else []                                    # size factors worth trying
    if 'ceiling' in info['surfaces'] and 'ceiling' in solved: sizes.append(solved['ceiling']['d'] * np.sign(solved['ceiling']['n'][2]) / (info['surfaces']['ceiling']['d'] * info['surfaces']['ceiling']['n'][2]))
    for (i, a), (j, b) in itertools.combinations(sw, 2):
        if a['n'] @ b['n'] > -.9: continue
        ds = abs(a['d'] + b['d'])
        sizes += [ds / abs(p['d'] + q['d']) for (_, p), (_, q) in itertools.combinations(cw, 2) if np.dot(p['n'], q['n']) < -.9 and abs(p['d'] + q['d']) > .5]
    sizes = sorted(k for k in sizes if .2 < k < 5); sizes = [k for i, k in enumerate(sizes) if not i or k / sizes[i - 1] > 1.02] or [1.0]
    for (i, a), (j, b) in itertools.permutations(sw, 2):
        M = np.stack([a['n'][:2], b['n'][:2]])
        if abs(np.linalg.det(M)) < .5: continue
        for (p, A), (q, B) in itertools.permutations(cw, 2):
            if fixed and (fixed[i] != p or fixed[j] != q): continue
            y1, y2 = ang(a['n']) - ang(A['n']), ang(b['n']) - ang(B['n'])
            if abs(wrap(y1 - y2)) > math.radians(10): continue
            R = rz(y1 + wrap(y2 - y1) / 2)
            for k in sizes: yield k, R, np.array([*np.linalg.solve(M, [a['d'] - k * A['d'], b['d'] - k * B['d']]), 0.0])


def refine(T, X, P, N, tree, solved, info, match):
    """Turn, shift and size, against the solved points and the matched walls."""
    k0, R0, t0 = T; p = np.array([0.0, *t0, math.log(k0)]); walls = []
    for name, other in match.items():
        q = solved[name]
        if len(q['on']): c = q['on'].mean(0); u = axes(q['n'])[0]; walls += [(c + s * u, info['surfaces'][other]) for s in (-.5, .5)]
    unpack = lambda p: (math.exp(p[4]), rz(p[0]) @ R0, p[1:4])
    for gate in (.3, .2, .12, .08, .06, .05):
        T = unpack(p); d, j = tree.query(into_scan(X, T)); m = d * T[0] < gate
        if m.sum() + len(walls) < 6: break
        def res(p):
            k, R, t = unpack(p); out = [k * np.einsum('ij,ij->i', into_scan(X[m], (k, R, t)) - P[j[m]], N[j[m]]) / .03, [(p[4] - math.log(k0)) / .2, p[3] / .05]]
            for w, A in walls: n, d_ = plane_in_solve(A, (k, R, t)); out.append([(n @ w - d_) / .02])
            return np.concatenate(out)
        p = least_squares(res, p, loss='soft_l1', x_scale=[.02, .05, .05, .05, .01]).x
    return unpack(p)


SAME = {'vertical': ('wall', 'side'), 'level': ('ceiling', 'top'), 'ground': ('floor',), 'plane': ('slope',)}    # solved type -> scan types


def picked(picks, sol):
    """--pick solve=scan pairs -> the similarity that joins them."""
    at = lambda v: sol['points'][v.strip()] if v.strip() in sol['points'] else [float(x) for x in v.split(',')]
    try: A, B = (np.array([at(p.split('=')[k]) for p in picks], float) for k in (1, 0))
    except (ValueError, IndexError): sys.exit('--pick wants solve=scan, each side x,y,z (the solve side may be a point name)')
    if len(picks) < 3 or np.linalg.matrix_rank(A - A.mean(0), tol=.3) < 2: sys.exit('--pick needs three or more points that are not in a line')
    return umeyama(A, B)


def matches(solved, info, T, fixed):
    out = dict(fixed)
    for name, q in solved.items():
        if name in out or not len(q['on']): continue
        c = q['on'].mean(0); best = None
        for other, A in info['surfaces'].items():
            if A['type'] not in SAME[q['type']]: continue
            n, d = plane_in_solve(A, T); off = abs(n @ c - d)
            if n @ q['n'] > math.cos(math.radians(15)) and off < .3 and (best is None or off < best[0]): best = (off, other)
        if best: out[name] = best[1]
    return out


def align(a):
    info, P, N = load_scan(a.scan); sol = load(a.solution); solved = solved_surfaces(sol); tree = cKDTree(P)
    X = np.array(list(sol['points'].values())).reshape(-1, 3); fixed = {('ground' if k == 'floor' else k): v for k, v in (m.split('=', 1) for m in a.match)}
    for k, v in fixed.items():
        if k not in solved or v not in info['surfaces']: sys.exit(f'--match {k}={v}: solved surfaces are {", ".join(solved)}; scan surfaces are {", ".join(info["surfaces"])}')
    score = lambda T: float(np.clip(1 - tree.query(into_scan(X, T))[0] * T[0] / .12, 0, 1).mean())
    if a.pick:
        T = picked(a.pick, sol); second = 0
    elif a.cameras:
        cams = read_cameras(a.cameras); common = sorted(f for f in cams if str(f) in sol['cameras'])
        if len(common) < 3: sys.exit('fewer than three frames are in both the RealityScan export and the solve')
        A = np.array(info['A']); C = np.array([A @ [cams[f][c] for c in ('x', 'y', 'alt')] + info['t'] for f in common]); Ct = np.array([sol['cameras'][str(f)]['pos'] for f in common]); T = umeyama(C, Ct)
        print(f'lined up on {len(common)} camera positions, typical miss {np.median(np.linalg.norm(T[0] * C @ T[1].T + T[2] - Ct, axis=1)) * 100:.1f} cm'); second = 0
    else:
        tried = sorted(((score(T), T) for T in candidates(solved, info, fixed)), key=lambda q: -q[0])
        if not tried: sys.exit('cannot line them up from walls: it needs two walls that are not parallel, found in both. Name them with --match north=wall-2 (see plan.png), give three points with --pick, or if the scan was made from these frames use --cameras.')
        best = max((refine(T, X, P, N, tree, solved, info, {}) for _, T in tried[:40]), key=score); T = best
        far = lambda U: np.linalg.norm(U[2] - T[2]) > .4 or np.trace(U[1] @ T[1].T) < 1 + 2 * math.cos(math.radians(15))
        second = max((score(refine(U, X, P, N, tree, solved, info, {})) for U in [U for _, U in tried if far(U)][:12]), default=0)
    match = matches(solved, info, T, fixed)
    if not (a.pick or a.cameras): T = refine(T, X, P, N, tree, solved, info, match)    # picks and camera positions are kept as given:
    match = matches(solved, info, T, fixed); k, R, t = T                                # snapping points to surfaces can drag them off
    lines = []; say = lambda s='': lines.append(s)
    limit = lambda d: max(.02, .012 * d) if info['kind'] == 'lidar' else .05
    say(f"scan: {info['source']} ({'LiDAR' if info['kind'] == 'lidar' else 'photogrammetry'})")
    if second > .93 * score(T): say(f'AMBIGUOUS: the scan fits another way about as well ({second:.2f} against {score(T):.2f}). Check plan.png and name two walls with --match, or three points with --pick, before trusting this.')
    if sol.get('to_scale') is False: say(f"SIZE: the solve has none of its own; going by this scan, one of its units is {1 / k:.3f} m. Run prepare on its scan with --known or --scale.")
    elif info['to_scale']: say(f'SIZE: the solve is {(k - 1) * 100:+.1f}% against the scan' + ('  (within what a scan gets wrong)' if abs(k - 1) < .015 else '  <-- check the scale'))
    else: say(f'SIZE: the scan has none of its own; going by the solve, one of its units is {k:.3f} m')
    say('SURFACES (after taking out any difference in size)')
    for name, other in match.items():
        q = solved[name]; n, d = plane_in_solve(info['surfaces'][other], T)
        if not len(q['on']): continue
        off = q['on'] @ n - d; ang = math.degrees(math.acos(min(1, abs(float(n @ q['n'])))))
        say(f"  {name:14s} = {other:9s} turned {ang:4.1f} deg, off by {np.mean(off) * 100:+5.1f} cm (worst point {np.max(np.abs(off)) * 100:.1f}, {len(off)} points)" + ('  <-- check' if abs(np.mean(off)) > limit(2) or ang > 2 else ''))
    lost = [n for n, q in solved.items() if len(q['on']) and n not in match]
    if lost: say('  no matching surface in the scan: ' + ', '.join(lost))
    inverse = {v: k_ for k_, v in match.items()}; rows = []
    for r in info['distances']:
        if r['a'] not in inverse or r['b'] not in inverse: continue
        pair = {'dir': (R @ r['dir']).tolist(), 'at': (k * R @ r['at'] + t).tolist()}; A, B = inverse[r['a']], inverse[r['b']]
        mine = gap(pair, (solved[A]['n'], solved[A]['d']), (solved[B]['n'], solved[B]['d'])); theirs = r['value'] * (1 if info['to_scale'] else k); rows.append((A, B, mine, theirs))
    if rows:
        say('DISTANCES (solve against scan, as they are)')
        for A, B, mine, theirs in rows: say(f"  {A} to {B}: {mine:.3f} m, scan {theirs:.3f} m, {(mine - theirs) * 100:+.1f} cm ({(mine / theirs - 1) * 100:+.1f}%)" + ('  <-- check' if abs(mine - theirs) > limit(theirs) else ''))
    dist = tree.query(into_scan(X, T))[0] * k; say(f'POINTS: {len(X)} solved points are {np.median(dist) * 100:.1f} cm from the scan (median), {np.mean(dist < .05):.0%} within 5 cm')
    say(f"Differences under {'max(2 cm, 1.2% of the distance)' if info['kind'] == 'lidar' else 'about 5 cm'} are within what this kind of scan gets wrong itself. A tape measure beats both.")
    out = lambda f: os.path.join(a.scan, f)
    save(out('aligned.json'), {'scale': k, 'R': R.tolist(), 't': t.tolist(), 'match': match, 'solution': os.path.basename(a.solution)})
    V, F, _ = read_ply(out('mesh.ply')); write_ply(out('aligned.ply'), k * V @ R.T + t, F); np.savez_compressed(out('aligned.npz'), P=(k * P @ R.T + t).astype(np.float32))
    with open(out('check.txt'), 'w', encoding='utf-8') as f: f.write('\n'.join(lines) + '\n')
    print('\n'.join(lines)); print(f'wrote {a.scan}: check.txt, aligned.ply (the scan on top of the solve)')


# ------------------------------------------------------------------ feed
def feed(a):
    info, _, _ = load_scan(a.scan); al = load(os.path.join(a.scan, 'aligned.json')); cfg = load(a.scene); sol = load(a.solution)
    if al['solution'] != os.path.basename(a.solution): sys.exit(f"the scan was aligned to {al['solution']}, not {os.path.basename(a.solution)}: run align on this solution first")
    if not info['to_scale']: sys.exit('the scan has no size of its own: give it one with prepare --known, or it cannot help the solve')
    k, R, t = al['scale'], np.array(al['R']), np.array(al['t']); c = 1 / k; match = al['match']             # the new world is the old solve, resized to the scan
    plane = {n: plane_in_solve(info['surfaces'][m], (1.0, R, t * c)) for n, m in match.items()}
    onto = lambda p, q: p - (q[0] @ p - q[1]) * q[0]
    if 'room' in cfg:
        names = cfg['room']['names']; old = lambda n: (np.array(sol['surfaces'][n]['normal']), sol['surfaces'][n]['d'] * c); line = lambda n: plane.get(n) or old(n)
        C = [np.linalg.solve(np.stack([line(names[i - 1])[0][:2], line(names[i])[0][:2]]), [line(names[i - 1])[1], line(names[i])[1]]) for i in range(len(names))]
        cfg['room']['corners'] = [np.round(p, 3).tolist() for p in C]
        h = plane['ceiling'][1] / plane['ceiling'][0][2] if 'ceiling' in plane else sol['room']['height'] * c; cfg['room']['height'] = round(float(h), 3)
    for name, s in cfg.get('surfaces', {}).items():
        if name not in plane: continue
        n, d = plane[name]
        if s['type'] == 'vertical': s['from'], s['to'] = (np.round(onto(np.array([*s[e], 0.0]) * c, (n, d))[:2], 3).tolist() for e in ('from', 'to'))
        elif s['type'] == 'level': s['z'] = round(float(d / n[2]), 3)
        else: s['points'] = [np.round(onto(np.array(p, float) * c, (n, d)), 3).tolist() for p in s['points']]
    cfg['cameras'] = {f: [*(np.array(q['pos']) * c).round(3).tolist(), *(round(math.degrees(q[e]), 2) for e in ('yaw', 'pitch', 'roll'))] for f, q in sol['cameras'].items()}
    cfg['focal_guess'] = round(sol['f'], 1)
    for n, p in cfg['points'].items():
        if n in sol['points']: p['init'] = (np.array(sol['points'][n]) * c).round(3).tolist()
    cfg['relations'] = [r for r in cfg.get('relations', []) if r.get('source') != 'scan']
    known = cfg.get('grids') or any(r['type'] in ('distance', 'z') for r in cfg['relations'])
    added = []
    if not known or a.size:
        inverse = {v: n for n, v in match.items()}
        for r in info['distances']:
            if r['a'] not in inverse or r['b'] not in inverse: continue
            A, B = inverse[r['a']], inverse[r['b']]
            for A, B in ((A, B), (B, A)):
                on = lambda p: [('ground' if q.strip() == 'floor' else q.strip()) for q in (p.get('on', '').split('+') if isinstance(p.get('on', ''), str) else p['on'])]
                pts = [n for n, p in cfg['points'].items() if A in on(p) and B not in on(p) and n in sol['points']]
                if pts: break
            else: continue
            pts = pts[::max(1, len(pts) // 4)][:4]
            for n in pts:
                X = onto(np.array(sol['points'][n]) * c, plane[A]); nb, db = plane[B]; value = float(np.sign(np.array(sol['surfaces'][B]['normal']) @ nb) * (nb @ X - db))
                sd = max(.02, .012 * abs(value)) if info['kind'] == 'lidar' else .05
                cfg['relations'].append({'type': 'from_surface', 'points': [n], 'surface': B, 'value': round(value, 4), 'sigma': round(sd * math.sqrt(len(pts)), 4), 'source': 'scan'}); added.append(f'{A}-{B}')
    save(a.out, cfg)
    print(f'wrote {a.out}: starting positions from the scan (size x{c:.3f})')
    if known and not a.size: print('scene.json already has a known size, which wins over a scan, so no scan distances were added (--size adds them anyway)')
    elif added: print(f"added {len(added)} scan distances: " + ', '.join(sorted(set(added))))
    else: print('NO DISTANCES ADDED: mark points "on" two facing surfaces that the scan also found (or floor and ceiling)')


# ------------------------------------------------------------------ cameras from RealityScan
def cameras(a):
    """A solution.json built from RealityScan's cameras and the scan's surfaces, with no hand marking."""
    from PIL import Image
    info, P, _ = load_scan(a.scan); rows = read_cameras(a.csv); frames = sorted(glob.glob(os.path.join(a.frames, 'f_*.jpg')))
    if not frames: sys.exit(f'no f_*.jpg in {a.frames}')
    if not rows: sys.exit(f'{a.csv} has no cameras for frames named like f_001.jpg')
    with Image.open(frames[0]) as im: W, H = im.size
    side = max(W, H); A = np.array(info['A']); unit = np.linalg.norm(A[:, 0]); Rl = A / unit
    med = {k: float(np.median([r[k] for r in rows.values()])) for k in ('f_35mm', 'px_norm', 'py_norm', 'k1', 'k2', 'k3', 'k4', 't1', 't2')}
    f0 = med['f_35mm'] / 36 * side; r = np.linspace(0, math.hypot(W, H) / 2 / f0, 200); target = f0 * r * (1 + med['k1'] * r ** 2 + med['k2'] * r ** 4 + med['k3'] * r ** 6 + med['k4'] * r ** 8)
    (f, fk), *_ = np.linalg.lstsq(np.stack([r, r ** 3], 1), target, rcond=None)                             # the solver's model has one distortion term
    shift = np.array([med['px_norm'] * side, med['py_norm'] * side]); z = np.array([*(shift / f), 1.0]); Q = turn(UP, z / np.linalg.norm(z))   # off-centre lens, as a small turn
    cams = {}
    for n, q in sorted(rows.items()):
        R = Q @ rs_rotation(q) @ Rl.T; pos = A @ [q[c] for c in ('x', 'y', 'alt')] + info['t']
        cams[str(n)] = {'pos': pos.round(5).tolist(), 'yaw': math.atan2(R[2][1], R[2][0]), 'pitch': math.asin(float(np.clip(R[2][2], -1, 1))), 'R': R.round(7).tolist(), 'n_marks': 0, 'median_px': None}
        c = cams[str(n)]; y = c['yaw']; level = np.array([math.sin(y), -math.cos(y), 0]); c['roll'] = math.atan2(float(R[0] @ np.cross(level, R[2])), float(R[0] @ level))
    surf = {'ground': {'type': 'ground', 'normal': [0, 0, 1], 'd': 0.0, 'origin': [0, 0, 0], 'u': [1, 0, 0], 'v': [0, 1, 0]}}
    for name, q in info['surfaces'].items():
        if q['type'] not in ('wall', 'ceiling') and not (q['type'] == 'slope' and q['area'] >= 2): continue    # small slopes are mostly clutter
        n = np.array(q['n']); d = q['d']; kind = {'wall': 'vertical', 'ceiling': 'level', 'slope': 'plane'}[q['type']]
        if kind == 'level': n, d = -n, -d                                        # level surfaces keep an upward normal, as the solver writes them
        u, v = axes(n); origin = np.array(q['corners'][0], float)
        surf[name] = {'type': kind, 'normal': n.tolist(), 'd': d, 'origin': origin.tolist(), 'u': u.tolist(), 'v': v.tolist()}
    points = {}                                                                 # scan points stand in for marks: align and flatten.py use them
    for name, q in surf.items():
        other = 'floor' if name == 'ground' else name
        if other not in info['surfaces']: continue
        m = info['surfaces'][other]; ns, ds = np.array(m['n']), m['d']; C = np.array(m['corners']); lo, hi = C.min(0) - .02, C.max(0) + .02
        on = P[(np.abs(P @ ns - ds) < .02) & (P >= lo).all(1) & (P <= hi).all(1)]; on = on[::max(1, len(on) // 80)]; on = on - np.outer(on @ ns - ds, ns)
        points.update({f'{name} scan {i}': p.round(4).tolist() for i, p in enumerate(on)})
    save(a.out, {'image_size': [W, H], 'extract_fps': a.fps, 'f': float(f), 'k1': float(fk / f), 'surfaces': surf, 'points': points, 'stderr': {}, 'cameras': cams, 'grids': [], 'median_px': None, 'to_scale': info['to_scale'], 'source': 'RealityScan cameras, ' + info['source']})
    write_ply(os.path.join(a.scan, 'aligned.ply'), *read_ply(os.path.join(a.scan, 'mesh.ply'))[:2]); np.savez_compressed(os.path.join(a.scan, 'aligned.npz'), P=P.astype(np.float32))
    spread = np.ptp(np.percentile([q['f_35mm'] for q in rows.values()], [5, 95]))
    print(f'{len(cams)}/{len(frames)} frames have a camera. Focal {f:.0f}px, k1 {fk / f:+.3f}' + (f' (focal varied by {spread:.1f} mm across frames; one value is used)' if spread > 1 else ''))
    if not info['to_scale']: print('SCALE IS A GUESS: the scan has no size. Run prepare again with --known, then this again.')
    if len(cams) < .8 * len(frames): print('many frames missing: RealityScan lost them. Film slower with more overlap, or solve with marks instead.')
    print('wrote', a.out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0]); s = p.add_subparsers(dest='cmd', required=True)
    e = s.add_parser('prepare'); e.add_argument('scan'); e.add_argument('out'); e.add_argument('--up', choices=['y', 'z'], help='up axis in the file (guessed: y for phone-app OBJ, else z)'); e.add_argument('--scale', type=float, help='metres per file unit')
    e.add_argument('--known', help='a tape-measured size: wall-1:wall-3=4.20, floor:ceiling=2.6, or x,y,z:x,y,z=1.2'); e.add_argument('--kind', choices=['lidar', 'photo']); e.add_argument('--filler', type=float, default=60, help='drop triangles with an edge this many times the typical one; 0 keeps all')
    e.add_argument('--voxel', type=float, default=.02); e.add_argument('--tol', type=float, default=.025, help='how far off a plane a point may be and still belong to it'); e.set_defaults(f=prepare)
    e = s.add_parser('align'); e.add_argument('scan'); e.add_argument('solution'); e.add_argument('--match', nargs='+', default=[], help='solved=scan surface names, e.g. north=wall-2'); e.add_argument('--cameras', help='RealityScan camera export made from these same frames'); e.add_argument('--pick', nargs='+', help='three or more matching points, solve=scan, as x,y,z (the solve side may be a point name)'); e.set_defaults(f=align)
    e = s.add_parser('feed'); e.add_argument('scan'); e.add_argument('scene'); e.add_argument('solution'); e.add_argument('out'); e.add_argument('--size', action='store_true', help='add scan distances even if scene.json already has a known size'); e.set_defaults(f=feed)
    e = s.add_parser('cameras'); e.add_argument('scan'); e.add_argument('csv'); e.add_argument('out'); e.add_argument('--frames', required=True); e.add_argument('--fps', type=float, default=4); e.set_defaults(f=cameras)
    argv = sys.argv[1:] if argv is None else argv
    a = p.parse_args([' ' + v if re.match(r'-\.?\d', v) else v for v in argv]); a.f(a)    # "-1.2,0,3" is a point, not an option


if __name__ == '__main__':
    main()
