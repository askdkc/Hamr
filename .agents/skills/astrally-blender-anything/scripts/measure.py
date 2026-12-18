#!/usr/bin/env python3
"""Turn pixels into metres with a solved scene. Import it from a small script:

    from measure import Scene
    s = Scene('solution.json')
    s.tri('lamp', {12: (410, 220), 40: (255, 310)})          # seen from two or more places
    s.on('switch', 12, 'north', (300, 500))                  # on a surface; out=0.1 is 10 cm in front of it
    s.at_height('desk corner', 12, 0.76, (110, 960))         # known height
    s.radius('round table', 12, (1.2, -0.4), (468, 760))     # distance from a vertical axis, and height
    s.sun('pole', tip=(2, 1, 2.5), shadow=(3.1, 2.2, 0))     # sun direction from an object and its shadow
    s.use_scan('work/scan'); s.scan('wall foot', 12, (300, 900))   # what a 3D scan has there (after scan.py align)

Rays that are nearly parallel give a triangulation that looks precise and is not, so tri() prints the
widest angle between them. Below about 5 degrees, use on() or at_height() instead.
"""
import json, math, os
import numpy as np
from solve_scene import project, ray


class Scene:
    def __init__(self, path):
        self.s = json.load(open(path, encoding='utf-8')); self.f, self.k1, self.size = self.s['f'], self.s['k1'], self.s['image_size']
        self.cam = {int(k): (np.array(c['pos']), np.array(c['R'])) for k, c in self.s['cameras'].items()}

    def px(self, frame, X): o, R = self.cam[frame]; return project(self.f, self.k1, self.size, o, R, np.array(X, float))[0]

    def ray(self, frame, p): return ray(self.f, self.k1, self.size, *self.cam[frame], p)

    def tri(self, name, obs):
        R = [self.ray(f, p) for f, p in obs.items()]; w = np.ones(len(R)); X = None
        for _ in range(8):                                                    # reweighted, so one bad mark cannot drag the answer
            A = sum(k * (np.eye(3) - np.outer(d, d)) for k, (_, d) in zip(w, R)); X = np.linalg.solve(A + 1e-9 * np.eye(3), sum(k * (np.eye(3) - np.outer(d, d)) @ o for k, (o, d) in zip(w, R)))
            e = np.array([np.linalg.norm(self.px(f, X) - np.array(p, float)) for f, p in obs.items()]); w = 1 / np.sqrt(1 + (e / 4) ** 2) / np.array([max(.1, np.linalg.norm(X - o)) ** 2 for o, _ in R])
        a = max((math.degrees(math.acos(np.clip(p[1] @ q[1], -1, 1))) for p in R for q in R), default=0)
        print(f'{name:20s} {np.round(X, 3)}  miss px {np.round(e, 1)}  ray angle {a:.0f} deg' + ('  WEAK DEPTH' if a < 5 else '')); return X

    def _plane(self, name, frame, n, d, pts, tag):
        out = []
        for p in pts: o, r = self.ray(frame, p); out.append(o + (d - n @ o) / (n @ r) * r)
        print(f'{name:20s} {tag}', ' '.join(str(np.round(v, 3)) for v in out)); return out

    def at_height(self, name, frame, z, *pts): return self._plane(name, frame, np.array([0, 0, 1.0]), z, pts, f'z={z}')

    def on(self, name, frame, surface, *pts, out=0.0):
        q = self.s['surfaces']['ground' if surface == 'floor' else surface]; return self._plane(name, frame, np.array(q['normal']), q['d'] + out, pts, f'{surface}+{out}')

    def along(self, surface, X):
        """(u, v, out) of a world position on a surface, the numbers kit.Surface.at() takes."""
        q = self.s['surfaces']['ground' if surface == 'floor' else surface]; d = np.array(X, float) - q['origin']; return tuple(round(float(d @ np.array(q[k])), 3) for k in ('u', 'v', 'normal'))

    def use_scan(self, folder):
        """The cloud scan.py laid on the solve, for things with nothing to mark: a plain wall, an empty corner."""
        self.cloud = np.load(os.path.join(folder, 'aligned.npz'))['P'].astype(float)

    def scan(self, name, frame, *pts, within=.03):
        """The first surface of the scan along the ray through each pixel. None where the scan has nothing."""
        out = []
        for p in pts:
            o, d = self.ray(frame, p); q = self.cloud - o; t = q @ d; T = np.sort(t[(t > .1) & (np.einsum('ij,ij->i', q, q) - t * t < within ** 2)]); X = None
            first = next((i for i in range(len(T) - 3) if T[i + 3] - T[i] < .05), None)
            if first is not None: X = o + np.median(T[(T >= T[first]) & (T < T[first] + .05)]) * d
            out.append(X)
        print(f'{name:20s} scan', ' '.join('nothing there' if v is None else str(np.round(v, 3)) for v in out)); return out

    def radius(self, name, frame, xy, *pts):
        out = []
        for p in pts: o, d = self.ray(frame, p); h = d[:2]; X = o + (np.array(xy) - o[:2]) @ h / (h @ h) * d; out.append((round(float(np.linalg.norm(X[:2] - xy)), 3), round(float(X[2]), 3)))
        print(f'{name:20s} (radius, z)', out); return out

    def sun(self, name, tip, shadow):
        d = np.array(tip, float) - shadow; el, az = math.degrees(math.atan2(d[2], math.hypot(d[0], d[1]))), math.degrees(math.atan2(d[1], d[0])); print(f'{name:20s} sun elevation {el:.1f} deg, direction {az:.1f} deg from +x'); return el, az
