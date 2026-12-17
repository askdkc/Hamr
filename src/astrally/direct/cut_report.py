"""One immutable take, one cut. Keep unavailable checks explicit."""

import argparse
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageStat
from pydantic import Field

from astrally.movie.project import Record, Text, read_json, sha256

from . import blocking_checks, cut_alignment, cut_art, pan_quality
from .backends import Data, save
from .rife import _png


class Checks(Record):
    cut: Text
    fps: int = Field(gt=0)
    start: int = Field(ge=0)
    end: int = Field(le=1_000_000, alias="endExclusive")
    pan: dict[Text, pan_quality.Pan] = Field(default_factory=dict)
    artwork: list[cut_art.Artwork] = Field(default_factory=list)
    phases: list[cut_art.Phase] = Field(default_factory=list)
    alignment: cut_alignment.Alignment | None = None
    assets: Text | None = None
    playback: bool = False
    blocking: blocking_checks.Blocking | None = None
    occlusion: dict[Text, cut_art.Occlusion] = Field(default_factory=dict)


def _mean(rows: list[Data], key: str) -> float | None:
    values = [row[key] for row in rows if row.get(key) is not None]
    return sum(values) / len(values) if values else None


def _pixels(folder: Path, row: Data) -> Image.Image:
    path = folder / "frames" / f"frame-{row['frame']:06d}.png"
    if sha256(path) != row["sha256"]:
        raise ValueError(f"Changed frame: {path}")
    return _png(path).convert("RGBA").convert("RGBa")


def _take(args: argparse.Namespace) -> tuple[Data, Data, Data | None, str | None]:
    path = args.take / "report.json"
    digest = sha256(path)
    take = read_json(path)
    rows = take["frames"]
    fps = take["fps"]
    clock = list(range(take["start"], take["endExclusive"]))
    if not rows or take.get("cuts") or [r["frame"] for r in rows] != clock:
        raise ValueError("Expected one complete cut")
    ref = None
    ref_digest = None
    if args.reference:
        ref_digest = sha256(args.reference / "report.json")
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
    colors: list[Data] = []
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
    if ref_digest and sha256(args.reference / "report.json") != ref_digest:
        raise ValueError("Changed reference report")
    return result, take, ref, ref_digest


def command(args: argparse.Namespace) -> Data:
    if not getattr(args, "checks", None):
        if (
            not args.take
            or getattr(args, "out", None)
            or getattr(args, "require_alignment_pass", False)
        ):
            raise ValueError("Provide a take or use --checks with --out")
        return _take(args)[0]
    if not args.out:
        raise ValueError("Use --out with a new evidence directory")
    return assess(args)


def assess(args: argparse.Namespace, *, validate=None) -> Data:
    if args.out and (args.out.exists() or args.out.is_symlink()):
        raise ValueError("Use --out with a new evidence directory")
    digest = sha256(args.checks)
    plan = Checks.model_validate(read_json(args.checks))
    if validate:
        validate(plan)
    if getattr(args, "require_alignment_pass", False) and not plan.alignment:
        raise ValueError("--require-alignment-pass needs an alignment check")
    if not args.out and (plan.artwork or plan.phases or plan.alignment or args.take):
        raise ValueError("Use --out with a new evidence directory")
    start, end, fps = plan.start, plan.end, plan.fps
    if start >= end or not (
        plan.pan or plan.artwork or plan.assets or plan.blocking or plan.occlusion or plan.alignment
    ):
        raise ValueError("Expected a nonempty cut and at least one check")
    frames = [key.frame for key in plan.artwork]
    if len(set(frames)) != len(frames) or any(not start <= f < end for f in frames):
        raise ValueError("Expected unique artwork frames inside the cut")
    if plan.alignment and not start <= plan.alignment.frame < end:
        raise ValueError("Alignment artwork frame must be inside the cut")
    if plan.alignment and plan.alignment.time == "phase" and not plan.phases:
        raise ValueError("Phase alignment needs cut phases")
    if plan.playback and (len(frames) != end - start or len(frames) < 2):
        raise ValueError("Playback requires artwork for every frame of a multi-frame cut")
    current = previous = None
    result: Data = dict(frames=end - start, fps=fps, review="pending")
    if args.take:
        for folder in (args.take, args.reference):
            if folder and args.out.resolve().is_relative_to(folder.resolve()):
                raise ValueError("Keep evidence outside the input takes")
        result, take, ref, ref_digest = _take(args)
        if (take["start"], take["endExclusive"], take["fps"]) != (start, end, fps):
            raise ValueError("Check clock differs from take")
        current = args.take, take
        if plan.alignment and plan.alignment.character != take.get("character"):
            raise ValueError("Alignment character differs from the take")
        if ref:
            previous = args.reference, ref
            result["reference_sha256"] = ref_digest
    elif args.reference or args.clip or args.baseline or args.roi:
        raise ValueError("Reference and hair checks require a take")
    root = args.checks.parent
    result.update(
        cut=plan.cut,
        start=start,
        endExclusive=end,
        checks_sha256=digest,
        checks_file=str(args.checks.resolve()),
        director_approval="pending",
        pan={
            name: pan_quality.measure(root, track, start, end, fps)
            for name, track in plan.pan.items()
        },
    )
    if plan.occlusion:
        result["occlusion"] = cut_art.overlaps(root, plan.occlusion, start, end)
    if plan.blocking:
        result["blocking"] = blocking_checks.measure(root, plan.blocking, start, end, fps)
    if plan.assets:
        from astrally.movie.asset_usage import audit

        result["assets"] = audit(root / plan.assets, plan.cut)
    if not args.out:
        if sha256(args.checks) != digest:
            raise ValueError("Changed cut checks")
        return result
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as temp:
        work = Path(temp)
        result["artwork"] = [
            cut_art.compare(root, work, spec, fps, current, previous)
            for spec in sorted(plan.artwork, key=lambda key: key.frame)
        ]
        matches = {}
        if plan.phases:
            phase_frames = frames
            if plan.alignment and plan.alignment.time == "phase":
                phase_frames = sorted({*frames, plan.alignment.frame})
            matches = cut_art.match_phases(plan.phases, phase_frames, current, previous)
            result["phase_artwork"] = [
                cut_art.compare(root, work, spec, fps, current, previous, matches[spec.frame])
                for spec in sorted(plan.artwork, key=lambda key: key.frame)
            ]
            for fixed, aligned in zip(result["artwork"], result["phase_artwork"], strict=True):
                if fixed["inputs"]["artwork"] != aligned["inputs"]["artwork"] or any(
                    part["mask_sources"]["artwork"]
                    != aligned["parts"][name]["mask_sources"]["artwork"]
                    for name, part in fixed["parts"].items()
                    if name != "_focus"
                ):
                    raise ValueError("Artwork or mask changed between phase and fixed checks")
        if plan.alignment:
            key = plan.alignment.frame
            phase = matches[key] if plan.alignment.time == "phase" else None
            result["alignment"] = cut_alignment.measure(
                root,
                work / "alignment",
                plan.alignment,
                fps=fps,
                frame=phase["frames"]["current"] if phase else key,
                phase=phase,
            )
        if plan.playback:
            result["playback"] = cut_art.playback(work, result["artwork"], fps)
        if sha256(args.checks) != digest:
            raise ValueError("Changed cut checks")
        for source, key in ((current, "report_sha256"), (previous, "reference_sha256")):
            if source and sha256(source[0] / "report.json") != result[key]:
                raise ValueError("Changed input take report")
        save(work / "report.json", result)
        work.rename(args.out)
    return result
