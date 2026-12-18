#!/usr/bin/env python3
"""Look straight at any solved surface: floor joints from above, a facade head-on, a poster without perspective.

    python flatten.py solution.json work/frames out.png 13 22 61                       # the ground
    python flatten.py solution.json work/frames out.png 40 --surface north --colour     # a wall, in colour
    python flatten.py solution.json work/frames --mark 13:-2.18,-2.70                   # position -> pixel

Ticks are solved metres along (u) and up (v) the surface. Measure joint spacing here: the ratio to the real
size of the tile, brick or slab is your scale error. --mark gives pixels ready for a "grids" entry.
"""
import argparse, os
import numpy as np
from PIL import Image, ImageDraw
from measure import Scene
from solve_scene import project


def smooth(a, r):
    """Box blur, three passes: close enough to a gaussian, and needs nothing but numpy."""
    for ax in (0, 1):
        for _ in range(3): p = np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in range(a.ndim)], mode='edge').cumsum(ax); n = p.shape[ax]; a = (np.take(p, range(2 * r + 1, n), ax) - np.take(p, range(0, n - 2 * r - 1), ax)) / (2 * r + 1)
    return a


p = argparse.ArgumentParser(); p.add_argument('solution'); p.add_argument('frames'); p.add_argument('out', nargs='?'); p.add_argument('ids', nargs='*', type=int); p.add_argument('--surface', default='ground')
p.add_argument('--box', nargs=4, type=float, metavar=('U0', 'U1', 'V0', 'V1')); p.add_argument('--ppm', type=float, default=200, help='pixels per metre'); p.add_argument('--colour', action='store_true'); p.add_argument('--mark', nargs='*', default=[]); a = p.parse_args()
s = Scene(a.solution); q = s.s['surfaces']['ground' if a.surface == 'floor' else a.surface]; O, U, V = (np.array(q[k]) for k in ('origin', 'u', 'v')); at = lambda u, v: O + np.multiply.outer(u, U) + np.multiply.outer(v, V)
for m in a.mark: f, t = m.split(':'); print(m, np.round(s.px(int(f), at(*map(float, t.split(',')))), 1).tolist())
if a.ids:
    if a.box: u0, u1, v0, v1 = a.box
    else:
        P = np.array([X for X in s.s['points'].values() if abs((np.array(X) - O) @ np.array(q['normal'])) < .05]); P = P if len(P) > 2 else np.array([[*c, 0] for c in s.s.get('room', {}).get('corners', [])])
        if len(P) < 2: raise SystemExit('nothing solved on this surface yet, give --box')
        uu, vv = (P - O) @ U, (P - O) @ V; u0, u1, v0, v1 = uu.min() - .2, uu.max() + .2, vv.min() - .2, vv.max() + .2
    W, H = int((u1 - u0) * a.ppm), int((v1 - v0) * a.ppm); X = at(*np.meshgrid(np.linspace(u0, u1, W), np.linspace(v1, v0, H))).reshape(-1, 3); out = []
    for f in a.ids:
        o, R = s.cam[f]; uv = project(s.f, s.k1, s.size, o, R, X); im = np.asarray(Image.open(os.path.join(a.frames, f'f_{f:03d}.jpg')).convert('RGB')).astype(float); x, y = np.floor(uv).astype(int).T; ok = ((X - o) @ R[2] > .3 * np.linalg.norm(X - o, axis=1)) & (x >= 0) & (x < im.shape[1] - 1) & (y >= 0) & (y < im.shape[0] - 1); x, y = np.where(ok, x, 0), np.where(ok, y, 0); fx, fy = (uv - np.floor(uv)).T[..., None]
        g = ((im[y, x] * (1 - fx) + im[y, x + 1] * fx) * (1 - fy) + (im[y + 1, x] * (1 - fx) + im[y + 1, x + 1] * fx) * fy).reshape(H, W, 3); k = ok.reshape(H, W, 1)
        if not a.colour: g = g.mean(2, keepdims=True) * k; g = np.repeat(np.clip((g - smooth(g, 12) / np.maximum(smooth(k.astype(float), 12), .05)) * 6 + 128, 0, 255), 3, 2)   # local contrast makes faint joints readable
        I = Image.fromarray((g * k).astype('uint8')); d = ImageDraw.Draw(I)
        for t in np.arange(np.ceil(u0 * 2) / 2, u1, .5): c = (t - u0) * a.ppm; d.line((c, 0, c, 8), fill=(255, 255, 0)); d.text((c + 2, 0), f'{t:.1f}', fill=(255, 255, 0))
        for t in np.arange(np.ceil(v0 * 2) / 2, v1, .5): c = (v1 - t) * a.ppm; d.line((0, c, 8, c), fill=(0, 255, 255)); d.text((10, c - 5), f'{t:.1f}', fill=(0, 255, 255))
        d.text((W - 40, H - 14), f'#{f}', fill=(255, 80, 80)); out.append(I)
    c = min(3, len(out)); S = Image.new('RGB', ((W + 6) * c, (H + 6) * -(-len(out) // c)), (60, 0, 60))
    for i, t in enumerate(out): S.paste(t, (i % c * (W + 6), i // c * (H + 6)))
    S.save(a.out); print(a.out, S.size)
