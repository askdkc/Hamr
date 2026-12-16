"""One immutable take, one cut. Keep unavailable checks explicit."""

import hashlib

from PIL import ImageChops, ImageStat

from astrally.movie.project import read_json, sha256

from .rife import _png


def _mean(rows, key):
    values = [row[key] for row in rows if row.get(key) is not None]
    return sum(values) / len(values) if values else None


def _pixels(folder, row):
    path = folder / "frames" / f"frame-{row['frame']:06d}.png"
    if sha256(path) != row["sha256"]:
        raise ValueError(f"Changed frame: {path}")
    return _png(path).convert("RGBA").convert("RGBa")


def command(args):
    path = args.take / "report.json"
    digest = sha256(path)
    take = read_json(path)
    rows = take["frames"]
    fps = take["fps"]
    clock = list(range(take["start"], take["endExclusive"]))
    if not rows or take.get("cuts") or [r["frame"] for r in rows] != clock:
        raise ValueError("Expected one complete cut")
    ref = None
    if args.reference:
        ref = read_json(args.reference / "report.json")
        if (
            any(
                take.get(k) != ref.get(k)
                for k in ("character", "fps", "start", "endExclusive", "cuts", "edit")
            )
            or [r["frame"] for r in ref["frames"]] != clock
        ):
            raise ValueError("Reference and take must share the same character and cut")
    seen = {}
    repeats = []
    duplicates = []
    drawings = set()
    colors = []
    previous = None
    for i, row in enumerate(rows):
        frame = row["frame"]
        image = _pixels(args.take, row)
        bounds = image.getbbox()
        if not bounds:
            raise ValueError(f"Empty frame at {frame}")
        tile = image.crop(bounds)
        key = (tile.size, hashlib.sha256(tile.tobytes()).digest())
        if key in seen:
            duplicates.append(frame)
        seen[key] = frame
        if (key, bounds) == previous:
            repeats.append(frame)
        previous = key, bounds
        if row.get("kind") == "key" or row.get("approved_tick"):
            drawings.add(("key", frame))
        elif "drawing" in row:
            drawings.add(("sakuga", row["drawing"]))
        drawings.update(
            (layer["bone"], layer["cel"]) for layer in row.get("layers", []) if "cel" in layer
        )
        if ref:
            other = _pixels(args.reference, ref["frames"][i])
            if image.size != other.size:
                raise ValueError("Reference frame dimensions differ")
            box = ImageChops.lighter(image.getchannel(3), other.getchannel(3)).getbbox()
            delta = ImageChops.difference(image.crop(box), other.crop(box))
            colors.append(dict(frame=frame, rgb_mae=sum(ImageStat.Stat(delta).mean[:3]) / 3))
    pairs = []
    if take.get("part_ids") and "temporal" in rows[0]:
        from .temporal_quality import measure

        pairs = measure(args.take)["pairs"]
    result = dict(
        report_sha256=digest,
        frames=len(rows),
        fps=fps,
        ink_mae=_mean(pairs, "ink_mae"),
        ink_detail=_mean(pairs, "ink_detail"),
        max_contact_error_px=take.get("quality", {}).get("max_contact_error_px"),
        source_drawings=len(drawings) or None,
        unique_visible_drawings=len(seen),
        repeated_frames=repeats,
        duplicate_drawings=duplicates,
        rgb_mae=_mean(colors, "rgb_mae"),
        worst_color=max(colors, key=lambda r: r["rgb_mae"], default=None),
        warp_reduction=None,
        review="pending",
    )
    if args.clip or args.roi or args.baseline:
        if not args.clip or not args.roi:
            raise ValueError("Hair checks require --clip and --roi")
        from .hair_quality import command as hair

        args.frames = len(rows)
        args.fps = fps
        checks = hair(args)
        result.update(warp_reduction=checks.get("warp_reduction"), hair_actions=checks["repairs"])
    if sha256(path) != digest:
        raise ValueError("Changed take report")
    return result
