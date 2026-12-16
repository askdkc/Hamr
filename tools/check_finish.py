"""Generate reproducible calibration plates and exercise independent finishing stages."""

import argparse
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from astrally.finish import delivery, paint, render
from astrally.finish.composite import display, read
from astrally.finish.storage import write


def patterns(root, fps):
    ink = Image.new("L", (320, 180))
    draw = ImageDraw.Draw(ink)
    draw.ellipse((112, 42, 208, 138), outline=255, width=2)
    draw.line((160, 43, 160, 137), fill=255, width=2)
    ink.save(root / "ink.png")
    light = Image.new("L", ink.size)
    ImageDraw.Draw(light).ellipse((132, 62, 188, 118), fill=255)
    light.save(root / "light.png")
    write(
        root / "paint.json",
        dict(
            line="ink.png",
            end=1,
            regions=dict(
                left=dict(id=11, fill="left.base", ink="ink", seeds={"0": [145, 80]}),
                right=dict(id=12, fill="right.base", ink="ink", seeds={"0": [180, 80]}),
            ),
            palette={"left.base": "#ed8a68", "right.base": "#e7c695", "ink": "#192335"},
            script=[dict(start=0, name="test", intent="registration")],
        ),
    )
    paint.run(root / "paint.json", root / "paint")
    # Sample the analytic phase at the requested rate. No interpolated media.
    for i in range(fps * 5 + fps // 4):
        frame = Image.new("RGB", ink.size, (31, 47, 66))
        g = ImageDraw.Draw(frame)
        for k in range(0, 320, 20):
            g.line((k, 0, k, 180), fill=(52, 71, 91))
        for k in range(0, 180, 20):
            g.line((0, k, 320, k), fill=(52, 71, 91))
        x = round((i / fps * 104) % 320)
        g.rectangle((x, 0, x + 2, 179), fill=(91, 184, 175))
        g.text((10, 10), f"{fps} fps    {i:04}", fill="white")
        frame.save(root / f"plate-{i:06}.png")
    t = np.arange(48000) / 48000
    with wave.open(str(root / "cue.wav"), "wb") as out:
        out.setparams((1, 2, 48000, 48000, "NONE", ""))
        out.writeframes(
            (np.sin(t * 440 * np.pi * 2) * np.exp(-10 * t) * 5000).astype("<i2").tobytes()
        )


def exercise(root, fps, font, profiles):
    root.mkdir(parents=True, exist_ok=False)
    patterns(root, fps)
    clips = []
    audio = []
    titles = []
    effects = ["transmission", "contact", "diffusion", "halation", "bloom", "rays"]
    transitions = ["cut", "dissolve", "wipe", "dip", "cut", "dissolve"]
    black = []
    for i, (op, transition) in enumerate(zip(effects, transitions, strict=True)):
        start = i * 5 * fps
        overlap = 0 if transition == "cut" else fps // 4
        nodes = [
            dict(id="grid", op="source", source="plate-{frame:06d}.png"),
            dict(id="paint", op="source", source="paint/frame-000000.png"),
            dict(id="plate", op="over", base="grid", layer="paint"),
            dict(
                id="finish",
                op=op,
                base="plate",
                mask="light.png",
                protect="ink.png",
                threshold=0.18,
                rgb=[0.7, 0.4, 0.18],
                sigma=6.0,
                strength=0.2,
            ),
        ]
        clips.append(
            dict(
                id=f"test{i}",
                start=start - overlap,
                end=start + 5 * fps,
                nodes=nodes,
                transition=transition,
            )
        )
        if transition == "dip":
            mid = start - overlap + (overlap - 1) // 2
            black.append(dict(start=mid, end=mid + 1))
        audio.append(
            dict(start=start, end=start + fps, path="cue.wav", stem=["fx", "music", "voice"][i % 3])
        )
        titles.append(
            dict(
                start=start + fps,
                end=start + 3 * fps,
                text="色検査",
                ruby="いろけんさ",
                vertical=bool(i % 2),
                x=0.83,
                y=0.5,
                size=18,
                burn=bool(font),
            )
        )
    edit = dict(
        fps=str(fps),
        size=[320, 180],
        clips=clips,
        black=black,
        titles=titles,
        font=str(font.resolve()) if font else None,
        audio=audio,
    )
    write(root / "edit.json", edit)
    job = render.run(root / "edit.json", root / "take")
    if job["unexpected"]:
        raise ValueError(job["unexpected"][:5])
    comparison = Image.new("RGB", (640, 540))
    for i in range(6):
        frame = read(root / f"take/master/frame-{(5 * i + 2) * fps:06}.exr")
        comparison.paste(
            Image.fromarray(np.rint(display(frame[..., :3]) * 255).astype("B")),
            (320 * (i % 2), 180 * (i // 2)),
        )
    comparison.save(root / "check.png")
    stats = delivery.run(root / "take", root / "encodes", profiles)
    print(root, job["frames"], job["seconds"], stats["seconds"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--fps", type=int, choices=(24, 30, 60, 120), default=24)
    parser.add_argument("--profile", action="append", choices=list(delivery.PROFILES))
    args = parser.parse_args()
    exercise(args.root, args.fps, args.font, args.profile or ["ffv1", "h264"])
