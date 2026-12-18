#!/usr/bin/env python3
"""Video left, render right, plus colour ratios for matching patches.

    python compare.py sheet  work/renders work/frames out.jpg 4 13 67 --width 400
    python compare.py colour work/renders work/frames patches.json

patches.json: {"cream wall": [[13, 420, 350, 600, 600]], "floor": [[13, 250, 1050, 400, 1130]]}
(frame, x0, y0, x1, y1 in video pixels). Pick matt, evenly lit areas away from lamps and haze.
"""
import argparse, json, os
import numpy as np
from PIL import Image

p = argparse.ArgumentParser(); s = p.add_subparsers(dest='c', required=True)
q = s.add_parser('sheet'); q.add_argument('renders'); q.add_argument('frames'); q.add_argument('out'); q.add_argument('ids', nargs='+', type=int); q.add_argument('--width', type=int, default=400); q.add_argument('--cols', type=int, default=4)
q = s.add_parser('colour'); q.add_argument('renders'); q.add_argument('frames'); q.add_argument('patches'); a = p.parse_args()
vid = lambda f: Image.open(os.path.join(a.frames, f'f_{f:03d}.jpg')).convert('RGB'); ren = lambda f: Image.open(os.path.join(a.renders, f'r_{f:03d}.png')).convert('RGB')
if a.c == 'sheet':
    w = a.width; v0 = vid(a.ids[0]); h = round(w * v0.height / v0.width); c = min(a.cols, len(a.ids)); S = Image.new('RGB', (c * (2 * w + 18) - 14, -(-len(a.ids) // c) * (h + 14) - 14), 'white')
    for i, f in enumerate(a.ids): x, y = i % c * (2 * w + 18), i // c * (h + 14); S.paste(vid(f).resize((w, h), Image.LANCZOS), (x, y)); S.paste(ren(f).resize((w, h), Image.LANCZOS), (x + w + 4, y))
    S.save(a.out, quality=92); print(a.out, S.size)
else:
    lin = lambda x: np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)
    print(f"{'patch':18s} frame   video r/g  b/g    render r/g  b/g    multiply albedo by (hue only)   brightness video/render")
    for n, L in json.load(open(a.patches)).items():
        for f, *b in L:
            if not os.path.exists(os.path.join(a.renders, f'r_{f:03d}.png')): continue
            V = vid(f); m = [lin(np.asarray(i.resize(V.size).crop(b)).astype(float) / 255).reshape(-1, 3).mean(0) for i in (V, ren(f))]; v, r = m; hue = (v / v[1]) / np.maximum(r / max(r[1], 1e-4), 1e-4)
            print(f'{n:18s} {f:5d}   {v[0] / v[1]:6.2f} {v[2] / v[1]:6.2f}   {r[0] / max(r[1], 1e-4):6.2f} {r[2] / max(r[1], 1e-4):6.2f}      {np.round(hue, 2)}              {v[1] / max(r[1], 1e-4):.2f}')
