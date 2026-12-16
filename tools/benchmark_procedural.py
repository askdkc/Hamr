"""Rebuild the four technical worlds, verify saved frames and collect a local review index."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from astrally.movie import media
from astrally.movie.project import read_json, sha256
from astrally.procedural.compiler import load

ROOT = Path(__file__).resolve().parents[1]
SCENES = {
    "cathedral": "Forest cathedral",
    "station": "Rainy station",
    "school": "School of 100,000 fish",
    "japanimation": "Animation background",
}


def run(folder, name):
    root = folder / name

    def command(out, *args):
        with out.open("x") as f:
            subprocess.run(
                [sys.executable, "-m", "astrally.cli", "world", *args],
                stdout=f,
                check=True,
                cwd=ROOT,
            )

    command(
        folder / f"{name}-build.json",
        "generate",
        ROOT / f"examples/procedural/{name}.json",
        "--out",
        root,
    )
    command(root / "web.json", "explore", root)
    command(
        root / "stills.json",
        "inspect",
        root,
        "--all-views",
        "--times",
        "0",
        "1.725",
        "--width",
        "576",
        "--height",
        "324",
        "--samples",
        "6",
    )
    command(
        root / "take.json",
        "render",
        root,
        "--width",
        "384",
        "--height",
        "216",
        "--samples",
        "4",
        *(["--hybrid"] if name == "japanimation" else []),
    )


def verify(folder, name):
    root = folder / name
    world = load(root)
    build = read_json(folder / f"{name}-build.json")
    stills = read_json(root / "stills.json")
    take = read_json(root / "take.json")
    web = read_json(root / "web.json")
    if any(r["revision"] != world["revision"] for r in [build, stills, take, web]):
        raise ValueError(f"mixed revisions for {name}")
    if sha256(root / "explorer.html") != web["sha256"]:
        raise ValueError("explorer changed")
    for report, kind in ((stills, "inspect"), (take, "render")):
        for row in report["frames"]:
            if sha256(root / kind / (row["name"] + ".png")) != row["sha256"]:
                raise ValueError(f"changed {name} frame")
    r = root / "render"
    decoded = media.verify(
        [r / "picture.mov"],
        r / "master.wav",
        r / "film.mov",
        counts=[48],
        fps=24,
        width=384,
        height=216,
    )
    if decoded != take["decoded"]:
        raise ValueError(f"changed movie for {name}")
    if name == "japanimation":
        from astrally.direct.hybrid import Layout

        layout = Layout.model_validate(read_json(r / "layout.json"))
        if len(layout.frames) != 48 or layout.scene_sha256 != sha256(r / "world.blend"):
            raise ValueError("incomplete hybrid capture")
        for row in layout.frames:
            for ext, pin in [("exr", row.exr), ("npy", row.depth), ("png", row.beauty)]:
                if sha256(r / f"frame-{row.frame:06d}.{ext}") != pin:
                    raise ValueError("changed hybrid plates")
    return dict(
        revision=world["revision"],
        instances=build["instances"],
        prototypes=build["prototypes"],
        build_s=build["command_seconds"],
        inspect_s=stills["command_seconds"],
        movie_s=take["command_seconds"],
        decoded=decoded,
        release=False,
        blender_peak_bytes=max(r["blender_peak_footprint_bytes"] for r in [stills, take]),
    )


def review(folder, results):
    # The verified MOV uses PCM and lossless H.264. Also supply a browser playback copy.
    for name in results:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                folder / name / "render/film.mov",
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                folder / name / "preview.mp4",
            ],
            check=True,
        )

    with (folder / "index.html").open("x") as html:
        html.write("""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Astrally · World studies</title>
<style>
body{background:#101516;color:#e7ece6;font:16px/1.55 system-ui;
margin:4vw auto;padding:0 4vw;max-width:1060px}
h1{font-size:clamp(30px,5vw,60px);line-height:1;margin:.35em 0;letter-spacing:-.04em}
h2{font-weight:540;letter-spacing:-.02em}a{color:#a7e9ce;text-underline-offset:.25em}
section{border-top:1px solid #354240;margin:36px 0}p{color:#a7b5b0}
article{display:grid;grid-template-columns:1fr 1fr;gap:12px}
aside{display:grid;grid-template-columns:repeat(2,1fr);gap:6px}
img,video{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
small{color:#a7e9ce;letter-spacing:.14em}nav{display:flex;gap:20px;flex-wrap:wrap}
@media(max-width:680px){article{grid-template-columns:1fr}}
</style>
<small>ASTRALLY / WORLD V2</small><h1>World studies</h1>
<p>Technical previews · Cycles Metal · 24 fps · Artistic review pending</p>
<p>Play a shot or open its 3D world. Drag to look, walk with WASD and click an object to get its ID.
The station has spatial audio. The animation background awaits approved cels.</p>""")
        for name, r in results.items():
            html.write(f"""<section><h2>{SCENES[name]}</h2>
<article><video controls playsinline preload=none poster="{name}/inspect/main-000.png"
src="{name}/preview.mp4"></video><aside>""")
            for stem in ["reverse-000", "close-000", "main-001", "reverse-001"]:
                link = f"{name}/inspect/{stem}.png"
                html.write(f'<a href="{link}"><img src="{link}" alt="{stem}"></a>')
            html.write(f"""</aside></article>
<p>{r["instances"]:,} instances · {r["prototypes"]} meshes ·
{r["movie_s"]:.1f} s to render and verify ·
{r["blender_peak_bytes"] / 2**30:.2f} GiB peak Blender footprint</p>
<nav><a href="{name}/explorer.html">Explore in 3D</a>
<a href="{name}/render/film.mov">Movie</a>
<a href="{name}/render/world.blend">Blender scene</a>
<a href="{name}/take.json">Measurements</a></nav></section>""")
        html.write("</html>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--report-only", action="store_true", help="Verify an existing run")
    args = parser.parse_args()
    folder = args.out.resolve()
    if not args.report_only:
        folder.mkdir(parents=True)
        for name in SCENES:
            run(folder, name)
    results = {name: verify(folder, name) for name in SCENES}
    review(folder, results)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
