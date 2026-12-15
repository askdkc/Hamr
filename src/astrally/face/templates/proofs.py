"""Assemble only rendered views, and encode exact 60/120 Hz sample grids."""

import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from astrally.movie import media
from astrally.movie.project import sha256

HERE = Path(__file__).resolve().parent
ANGLES = ["Front", "-45", "+45", "-90", "+90", "High", "High  +45", "Low", "Low  -45"]
POSES = [
    "Neutral",
    "Smile",
    "Blink",
    "Anger",
    "Sadness",
    "Surprise",
    "Asymmetric",
    "A",
    "I",
    "U",
    "E",
    "O",
    "Closed smile",
    "Wink + gaze",
    "Anger + E",
]


def font(size):
    for name in ["/System/Library/Fonts/SFNS.ttf", "DejaVuSans.ttf"]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def sheet(out, title, label, items, cols, size):
    pad, gap = 32, 10
    width = cols * (size + gap) - gap + pad * 2
    height = 100 + ((len(items) + cols - 1) // cols) * (size + 48) + 16
    result = Image.new("RGB", (width, height), "#faf9f5")
    draw = ImageDraw.Draw(result)
    draw.text((pad, 21), title, font=font(32), fill="#152536")
    draw.text((pad, 63), label, font=font(16), fill="#526878")
    for j, (path, caption) in enumerate(items):
        x = pad + j % cols * (size + gap)
        y = 100 + j // cols * (size + 48)
        with Image.open(path) as pic:
            result.paste(pic.resize((size, size), Image.Resampling.LANCZOS), (x, y))
        draw.text((x + 2, y + size + 7), caption, font=font(17), fill="#1a3240")
    result.save(out, quality=94, subsampling=0, optimize=True)


def plates(root, out, assets):
    for key, title in [("A0", "Head studies"), ("common", "Geometry"), ("B0", "Alternate hair")]:
        slug = {"A0": "index", "common": "common", "B0": "alternate"}[key]
        label = (
            "Matched skin and irises   /   Hair hidden"
            if key == "common"
            else "JAPANIMATION     /     Studio Head     /     85 mm"
        )
        items = [(root / id_ / (key + ".png"), id_ + "    " + name) for id_, name in assets.items()]
        sheet(out / (slug + ".jpg"), title, label, items, 5, 320)
    for id_, name in assets.items():
        src = root / id_
        dest = out / id_
        dest.mkdir(exist_ok=True)
        for style, label in [("A", "Primary"), ("B", "Alternate"), ("bare", "Hair hidden")]:
            items = [(src / f"{style}{j}.png", cap) for j, cap in enumerate(ANGLES)]
            sheet(
                dest / (style + ".jpg"),
                id_ + "    " + name,
                label + "    /    85 mm    /    Elevation  +22,  -22",
                items,
                3,
                418,
            )
        sheet(
            dest / "expressions.jpg",
            id_ + "    " + name,
            "Acting    /    Vowels    /    Combinations",
            [(src / f"pose{j:02d}.png", cap) for j, cap in enumerate(POSES)],
            5,
            335,
        )
        items = [
            (root / "Studio" / "bare0.png", "Source  /  Studio"),
            (src / "bare0.png", "Derived"),
            (src / "wire.png", "Cage  /  triangulated shading"),
            (root / "Studio" / "bare2.png", "Source  /  +45"),
            (src / "bare2.png", "Derived  /  +45"),
            (src / "stress.png", "30 mm  /  stress"),
        ]
        sheet(
            dest / "compare.jpg",
            id_ + "    " + name,
            "Source in clay    /    Template    /    Diagnostics",
            items,
            3,
            455,
        )
        with Image.open(src / "detail.png") as image:
            image.save(dest / "detail.jpg", quality=96, subsampling=0)


def clips(root, out, assets):
    for id_ in assets:
        dest = out / id_
        dest.mkdir(exist_ok=True)
        src = root / id_
        hashes = [sha256(src / f"frame-{i:06d}.png") for i in range(1, 241)]
        report = {
            "source": sha256(HERE / "data" / (id_ + ".blend")),
            "unique_renders": len(set(hashes)),
            "fps": {},
        }
        for fps in (120, 60):
            target = dest / f"{fps}.mp4"
            # t = i / fps. Native frames start at f1 = 0 s. No optical flow or retiming.
            stride = 120 // fps
            args = [
                *media._FFMPEG,
                "-framerate",
                "120",
                "-start_number",
                "1",
                "-i",
                str(src / "frame-%06d.png"),
                "-vf",
                f"select=not(mod(n\\,{stride})),setpts=N/({fps}*TB)",
                "-r",
                str(fps),
                "-fps_mode",
                "cfr",
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "15",
                "-movflags",
                "+faststart",
                str(target),
            ]
            subprocess.run(args, check=True)
            probe = subprocess.check_output(
                [
                    "ffprobe",
                    "-loglevel",
                    "error",
                    "-show_entries",
                    "frame=best_effort_timestamp_time",
                    "-of",
                    "json",
                    str(target),
                ]
            )
            frames = json.loads(probe)["frames"]
            if len(frames) != fps * 2 or any(
                abs(float(f["best_effort_timestamp_time"]) - i / fps) > 1e-5
                for i, f in enumerate(frames)
            ):
                raise ValueError(f"Bad decoded clock {target}")
            report["fps"][fps] = dict(
                sha256=sha256(target), frames=len(frames), step=stride, first=1, last=241 - stride
            )
        (dest / "timing.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plates", "clips"))
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    specs = [json.loads(p.read_text()) for p in sorted((HERE / "data").glob("J??.json"))]
    assets = {s["id"]: s["design"]["name"] for s in specs if not args.ids or s["id"] in args.ids}
    (clips if args.mode == "clips" else plates)(args.source, args.out, assets)
