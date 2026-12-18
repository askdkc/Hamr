#!/usr/bin/env python3
"""Frames from a video, and the sheets used to read them.

    python frames.py extract video.mp4 work/frames --fps 4     # f_001.jpg ... plus when it was filmed
    python frames.py sheet  work/frames out.jpg --every 4      # contact sheet for an overview
    python frames.py grid   work/frames out.jpg 12 40          # pixel grid, for marking points
    python frames.py crop   work/frames out.jpg 12:100,680,620,1280 --scale 2   # close-up with rulers

Needs ffmpeg/ffprobe on PATH, and Pillow.
"""
import argparse, glob, json, os, subprocess
from PIL import Image, ImageDraw


def load(d, n): return Image.open(os.path.join(d, f'f_{int(n):03d}.jpg')).convert('RGB')


def extract(a):
    os.makedirs(a.dir, exist_ok=True)
    j = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', a.video], capture_output=True, text=True, check=True).stdout)
    v = next(s for s in j['streams'] if s['codec_type'] == 'video')
    # round=up: frame k is the one at (k - 1) / fps seconds. ffmpeg's default hands back a frame about 0.1 s later.
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', a.video, '-vf', f'fps={a.fps}:round=up', '-q:v', '2', os.path.join(a.dir, 'f_%03d.jpg')], check=True)
    n = len(glob.glob(os.path.join(a.dir, 'f_*.jpg'))); im = load(a.dir, 1)
    print(f"{n} frames, {im.width}x{im.height} after rotation, {float(j['format']['duration']):.1f}s, colour transfer {v.get('color_transfer')}")
    print('filmed (UTC, convert to local time before assuming daylight):', j['format'].get('tags', {}).get('creation_time', 'unknown'))


def tile(ims, cols, gap=4):
    w, h = max(i.width for i in ims), max(i.height for i in ims); S = Image.new('RGB', (cols * (w + gap), -(-len(ims) // cols) * (h + gap)))
    for k, i in enumerate(ims): S.paste(i, (k % cols * (w + gap), k // cols * (h + gap)))
    return S


def sheet(a):
    out = []
    for n in range(1, len(glob.glob(os.path.join(a.dir, 'f_*.jpg'))) + 1, a.every):
        i = load(a.dir, n); i.thumbnail((a.width, a.width * 2)); ImageDraw.Draw(i).text((4, 4), f'#{n}', fill=(255, 255, 0)); out.append(i)
    per = a.cols * 3
    for p in range(0, len(out), per):
        f = a.out if p == 0 else a.out.replace('.', f'_{p // per + 1}.'); tile(out[p:p + per], a.cols).save(f, quality=92); print(f)


def grid(a):
    out = []
    for n in a.items:
        im = load(a.dir, n); g = im.copy(); d = ImageDraw.Draw(g)
        for x in range(0, im.width, 100): d.line((x, 0, x, im.height), fill=(0, 255, 255))
        for y in range(0, im.height, 100): d.line((0, y, im.width, y), fill=(0, 255, 255))
        im = Image.blend(im, g, .35); d = ImageDraw.Draw(im)
        for x in range(100, im.width, 100): d.text((x + 2, 2), str(x), fill=(255, 255, 0)); d.text((x + 2, im.height - 14), str(x), fill=(255, 255, 0))
        for y in range(100, im.height, 100): d.text((2, y + 1), str(y), fill=(255, 255, 0)); d.text((im.width - 30, y + 1), str(y), fill=(255, 255, 0))
        d.rectangle((0, 0, 50, 14), fill=0); d.text((4, 2), f'#{n}', fill=(255, 255, 255)); out.append(im)
    tile(out, len(out), 10).save(a.out, quality=93); print(a.out, 'pixel x in the k-th panel = sheet x - k * (frame width + 10)')


def crop(a):
    out = []
    for it in a.items:
        n, b = it.split(':'); x0, y0, x1, y1 = map(int, b.split(',')); k = a.scale
        im = load(a.dir, n).crop((x0, y0, x1, y1)).resize((int((x1 - x0) * k), int((y1 - y0) * k)), Image.LANCZOS); d = ImageDraw.Draw(im)
        for x in range((x0 // 50 + 1) * 50, x1, 50): d.line(((x - x0) * k, 0, (x - x0) * k, 6), fill=(255, 255, 0)); d.text(((x - x0) * k + 2, 0), str(x), fill=(255, 255, 0))
        for y in range((y0 // 50 + 1) * 50, y1, 50): d.line((0, (y - y0) * k, 6, (y - y0) * k), fill=(0, 255, 255)); d.text((8, (y - y0) * k - 5), str(y), fill=(0, 255, 255))
        d.text((im.width - 40, im.height - 14), f'#{n}', fill=(255, 60, 60)); out.append(im)
    tile(out, len(out)).save(a.out, quality=93); print(a.out)


if __name__ == '__main__':
    p = argparse.ArgumentParser(); s = p.add_subparsers(dest='c', required=True)
    e = s.add_parser('extract'); e.add_argument('video'); e.add_argument('dir'); e.add_argument('--fps', type=float, default=4); e.set_defaults(f=extract)
    e = s.add_parser('sheet'); e.add_argument('dir'); e.add_argument('out'); e.add_argument('--every', type=int, default=4); e.add_argument('--cols', type=int, default=6); e.add_argument('--width', type=int, default=340); e.set_defaults(f=sheet)
    e = s.add_parser('grid'); e.add_argument('dir'); e.add_argument('out'); e.add_argument('items', nargs='+'); e.set_defaults(f=grid)
    e = s.add_parser('crop'); e.add_argument('dir'); e.add_argument('out'); e.add_argument('items', nargs='+'); e.add_argument('--scale', type=float, default=2); e.set_defaults(f=crop)
    a = p.parse_args(); a.f(a)
