#!/usr/bin/env python3
"""Fit the phone's auto-exposure (per frame) and lens haze (once) from raw renders.

    python fit_look.py work/raw work/frames look.json

Renders come from render_views.py --raw. Exposure is the median mid-tone ratio; haze is a non-negative
least-squares fit of blurred highlights. A believable result looks like a phone: exposure drops when a
lamp is in view and rises when looking away. If it jumps around, the materials or lights are wrong.
"""
import argparse, glob, json, os
import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter as blur
from scipy.optimize import nnls

p = argparse.ArgumentParser(); p.add_argument('raw'); p.add_argument('frames'); p.add_argument('out'); p.add_argument('--threshold', type=float, default=6.0); p.add_argument('--clamp', type=float, default=600.0); a = p.parse_args()
lin = lambda x: np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4); lum = np.array([.2126, .7152, .0722])
R = {int(os.path.basename(f)[2:5]): np.load(f).astype(float) for f in sorted(glob.glob(os.path.join(a.raw, 'r_*.npy')))}
h, w = next(iter(R.values())).shape[:2]; V = {f: lin(np.asarray(Image.open(os.path.join(a.frames, f'f_{f:03d}.jpg')).convert('RGB').resize((w, h), Image.BOX)).astype(float) / 255) for f in R}
S = [.0125, .044, .14, .34]                                             # blur widths as a share of image height
B = {f: [np.stack([blur(np.clip(R[f][..., c], 0, a.clamp) * (R[f][..., c] > a.threshold), s * h, mode='constant') for c in range(3)], -1) for s in S] for f in R}
lit = [f for f in R if (R[f].max(-1) > a.threshold).sum() > h * w * 2e-4]; K = np.zeros((len(S), 3)); E = dict.fromkeys(R, 0.0)


def expose():
    for f in R:
        v, r = V[f] @ lum, (R[f] + sum(K[i] * B[f][i] for i in range(len(S)))) @ lum; m = (v > .02) & (v < .85) & (r > 1e-4)
        if m.sum() < 50: continue
        e = np.median(np.log2(v[m] / r[m])); m &= r * 2 ** e < .9; E[f] = float(np.median(np.log2(v[m] / r[m])))


for _ in range(12 if lit else 1):
    expose()
    for c in range(3):
        A, y = [], []
        for f in lit:
            g = 2 ** E[f]; v, r = blur(V[f][..., c], h / 128), blur(R[f][..., c], h / 128) * g; m = (v < .9) & (r < .75); X = np.stack([blur(B[f][i][..., c], h / 128)[m] * g for i in range(len(S))], 1); d = v[m] - r[m]; q = 1 / np.maximum(.08, v[m]); u = q / np.maximum(.05, abs(d - X @ K[:, c]) * q) ** .5; A.append(X * u[:, None]); y.append(d * u)
        if A: K[:, c] = nnls(np.concatenate(A), np.concatenate(y))[0]
expose(); tone = {}
for f in R: t = np.clip((R[f] + sum(K[i] * B[f][i] for i in range(len(S)))) * 2 ** E[f], 0, 1); tone[f] = float(np.abs(blur(t ** (1 / 2.2), (h / 100, h / 100, 0)) - blur(V[f] ** (1 / 2.2), (h / 100, h / 100, 0))).mean() * 255)
json.dump({'exposure': {str(f): round(e, 2) for f, e in E.items()}, 'threshold': a.threshold, 'clamp': a.clamp, 'haze': [{'sigma': s, 'rgb': [round(float(x), 5) for x in k]} for s, k in zip(S, K)]}, open(a.out, 'w'), indent=1)
print('exposure (stops):', {f: round(e, 2) for f, e in E.items()}); print('frames with a light in view:', lit or 'none, so no haze was fitted'); print('tone error out of 255: mean %.1f' % np.mean(list(tone.values())), ' worst', sorted(((round(v, 1), f) for f, v in tone.items()), reverse=True)[:5])
