"""Cross-check a painted cut against the pinned edit. No interpolation or rendering."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

from PIL import Image


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def drawing_key(path: Path) -> str:
    """Look through compression, metadata, transparent margins and hidden RGB."""
    with Image.open(path) as im:
        if im.mode != "RGBA" or getattr(im, "n_frames", 1) != 1:
            raise ValueError(f"expected a single RGBA cel: {path}")
        bounds = im.getchannel("A").getbbox()
        if bounds is None:
            raise ValueError(f"empty cel: {path}")
        visible = im.crop(bounds).convert("RGBa")
        digest = hashlib.sha256(str(visible.size).encode())
        digest.update(visible.tobytes())
        return digest.hexdigest()


def coverage(path: Path, delivery: tuple[int, int], zoom: float) -> str:
    if not math.isfinite(zoom) or zoom <= 0:
        raise ValueError("invalid zoom")
    with Image.open(path) as im:
        size = im.size
        im.verify()
    if any(a < b * max(2.0, zoom) for a, b in zip(size, delivery, strict=True)):
        return "undersized"
    return f"{size[0]}x{size[1]}"


def exposures(manifest: Path, project: Path, delivery: tuple[int, int]):
    plan = json.loads(manifest.read_text(encoding="utf-8"))
    camera = json.loads((project / plan["camera"]).read_text(encoding="utf-8"))
    pin = plan["original_video"]
    if pin != camera["original_video"] or fingerprint(project / pin["file"]) != pin["sha256"]:
        raise ValueError("original video or camera pin changed")
    start, stop, fps = plan["start"], plan["endExclusive"], plan["fps"]
    if type(fps) is not int or fps < 24 or not 0 <= start < stop <= len(camera["frames"]):
        raise ValueError("invalid frame range or cadence")
    if set(plan["frames"]) - {str(f) for f in range(start, stop)}:
        raise ValueError("drawings outside edit")
    seen: dict[str, int] = {}
    for number in range(start, stop):
        view = camera["frames"][number]
        if view["frame"] != number:
            raise ValueError(f"camera out of sync at {number}")
        cast = plan["castByShot"][str(view["shot"])]
        if not cast or len(set(cast)) != len(cast):
            raise ValueError(f"invalid performance layers at {number}")
        row = plan["frames"].get(str(number), {})
        files = dict(zip(row.get("layers", []), row.get("cels", []), strict=True))
        if len(files) != len(row.get("cels", [])) or files.keys() - set(cast):
            raise ValueError(f"unexpected or duplicate cast at {number}")
        errors = []
        if files and row.get("scale") != 1:
            errors.append("check-placement-scale")
        keys = []
        for name in cast:
            if name not in files or not (manifest.parent / files[name]).is_file():
                errors.append(f"missing:{name}")
                continue
            key = drawing_key(manifest.parent / files[name])
            if key in seen:
                errors.append(f"repeat:{name}@{seen[key]}")
            else:
                seen[key] = number
            keys.append(f"{name}={key}")
        size = ""
        if row.get("take"):
            frame = manifest.parent / row["take"] / f"frame-{number:06}.png"
            if frame.is_file():
                size = coverage(frame, delivery, view["scale"])
        if not size or size == "undersized":
            errors.append("undersized" if size else "missing-composite")
        yield {
            "source_frame": number,
            "cut_frame": number - start,
            "time_s": f"{number / fps:.6f}",
            "shot": view["shot"],
            "zoom": view["scale"],
            "roll_deg": view["roll"],
            "pan_x": view["x"],
            "pan_y": view["y"],
            "cast": " ".join(cast),
            "cels": " ".join(files.get(k, "-") for k in cast),
            "canvas": size,
            "stage": row.get("status", "unassigned"),
            "issues": " ".join(errors),
            "drawing_ids": " ".join(keys),
        }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("--project", type=Path, default=Path.cwd())
    p.add_argument("--delivery", choices=("1080p", "4k"), default="1080p")
    args = p.parse_args()
    dims = (1920, 1080) if args.delivery == "1080p" else (3840, 2160)
    try:
        rows = list(exposures(args.manifest, args.project, dims))
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        p.error(str(exc))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    flagged = sum(bool(row["issues"]) for row in rows)
    print(f"{flagged}/{len(rows)} frames flagged. Inventory only.", file=sys.stderr)
    return int(flagged > 0)


if __name__ == "__main__":
    raise SystemExit(main())
