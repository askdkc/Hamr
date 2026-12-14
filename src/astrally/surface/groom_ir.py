"""Deterministic SI groom packet, sharing positions/radii/lineage across renderers."""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

MAGIC = b"ASGROOM1"
HEADER = struct.Struct("<8s4I")
MAX_POINTS = 14_000_000
LOD_COUNTS = {"near": 1, "mid": 4, "far": 16}
GOLD = (math.sqrt(5) - 1) / 2


@dataclass(frozen=True)
class Groom:
    styles: np.ndarray
    sim_guides: np.ndarray
    strands: np.ndarray
    style_ids: np.ndarray
    sim_ids: np.ndarray
    sim_parent: np.ndarray
    strand_ids: np.ndarray
    render_parent: np.ndarray


def _check(value, message):
    if not value:
        raise ValueError(message)


def _vec(value, radius):
    return np.concatenate((value, np.broadcast_to(radius, (*value.shape[:-1], 1))), axis=-1)


def _check_sizes(p, n, s, r):
    _check(
        4 <= p <= 128 and 1 <= n <= s <= r and (n + s + r) * p <= MAX_POINTS,
        "invalid curve counts or groom point budget",
    )


def write_packet(path: Path, packet: Groom):
    p = packet.strands.shape[1]
    n, s, r = (len(a) for a in (packet.styles, packet.sim_guides, packet.strands))
    _check_sizes(p, n, s, r)
    with TemporaryDirectory(dir=path.parent) as tmp:
        test = Path(tmp) / "packet"
        with test.open("wb") as stream:
            stream.write(HEADER.pack(MAGIC, p, n, s, r))
            for array in (
                packet.style_ids,
                packet.sim_ids,
                packet.sim_parent,
                packet.strand_ids,
                packet.render_parent,
            ):
                stream.write(np.asarray(array, dtype="<u4").tobytes())
            for array in (packet.styles, packet.sim_guides, packet.strands):
                stream.write(np.asarray(array, dtype="<f4").tobytes())
        read_packet(test)
        os.link(test, path)


def read_packet(path: Path) -> Groom:
    with path.open("rb") as f:
        head = f.read(HEADER.size)
        _check(len(head) == HEADER.size, "truncated groom header")
        magic, p, n, s, r = HEADER.unpack(head)
        _check(magic == MAGIC, "unsupported groom packet")
        _check_sizes(p, n, s, r)
        size = 4 * (n + 2 * s + 2 * r) + 16 * (n + s + r) * p
        _check(os.fstat(f.fileno()).st_size == HEADER.size + size, "incorrect groom packet length")
        data = f.read(size + 1)
    offset = 0

    def read(dtype, shape):
        nonlocal offset
        count = math.prod(shape)
        result = np.frombuffer(data, dtype, count, offset).reshape(shape)
        offset += result.nbytes
        return result

    identities = [read("<u4", (k,)) for k in (n, s, s, r, r)]
    curves = [read("<f4", (k, p, 4)) for k in (n, s, r)]
    i0, i1, p1, i2, p2 = identities
    for ids in (i0, i1, i2):
        _check(len(np.unique(ids)) == len(ids), "duplicate groom IDs")
    _check(np.all(p1 < n) and np.all(p2 < s), "invalid groom parent index")
    for a in curves:
        _check(
            np.isfinite(a).all()
            and np.all(abs(a[..., :3]) <= 1000)
            and np.all((a[..., 3] > 0) & (a[..., 3] <= 1)),
            "invalid position or radius",
        )
        _check(np.all(np.any(np.diff(a[..., :3], axis=1) != 0, axis=-1)), "zero-length segment")
    return Groom(*curves, *identities)


def lod(packet: Groom, tier: str) -> np.ndarray:
    """Nested per-guide subsets of stable strand IDs; no camera-space re-seeding."""
    stride = LOD_COUNTS[tier]
    order = np.argsort(packet.strand_ids, kind="stable")
    parents = packet.render_parent[order]
    cluster_order = np.argsort(parents, kind="stable")
    ordered_parents = parents[cluster_order]
    starts = np.r_[0, np.flatnonzero(np.diff(ordered_parents)) + 1]
    rank = np.arange(len(order)) - np.repeat(starts, np.diff(np.r_[starts, len(order)]))
    selected = order[cluster_order[rank % stride == 0]]
    return np.sort(selected)


def tier_for_distance(projected_diameter_px: float) -> str:
    """Pixel coverage of the guide patch, not distance in arbitrary scene units."""
    _check(
        math.isfinite(projected_diameter_px) and projected_diameter_px > 0,
        "expected finite positive projected groom width",
    )
    return (
        "near" if projected_diameter_px >= 200 else "mid" if projected_diameter_px >= 80 else "far"
    )


def _num(p, name, default, minimum, maximum):
    value = p.get(name, default)
    _check(type(value) in (int, float) and minimum <= value <= maximum, f"invalid {name}")
    return float(value)


def normalize_profile(row: dict) -> dict:
    _check(row.get("category", "groom") == "groom", "expected a groom template")
    _check(
        row.get("representation", "curves") == "curves",
        "curve groom does not replace sculpted mesh clumps, ribbons or eyelid attachment",
    )
    p = row.get("parameters", row)
    return dict(
        id=row.get("id", "coily-study"),
        source="artist_seed_not_measured",
        attachment_basis=p.get("attachment", "authored style guides or standalone swatch"),
        length_mm=_num(p, "length_mm", 115.0, 0.1, 1500.0),
        diameter_mm=_num(p, "diameter_mm", 0.14, 0.002, 4.0),
        guide_points=int(_num(p, "guide_points", 24, 4, 128)),
        clump=_num(p, "clump", 0.68, 0, 1),
        curl=_num(p, "curl", 0.80, 0, 1),
        frizz=_num(p, "frizz", 0.07, 0, 1),
        tip_radius_ratio=_num(p, "tip_radius_ratio", 0.16, 0.01, 1.0),
        roughness=_num(p, "roughness", 0.30, 0.01, 1.0),
        radial_roughness=_num(p, "radial_roughness", 0.42, 0.01, 1.0),
        seed=int(_num(p, "seed", 73, 0, 2**32 - 1)),
    )


def _mix(seed, ids):
    """Counter-based, platform-stable integer mixing (never shared mutable RNG)."""
    h = (np.asarray(ids, dtype=np.uint64) + seed + 0x9E3779B9) & 0xFFFFFFFF
    h = ((h ^ (h >> 16)) * 0x85EBCA6B) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 0xC2B2AE35) & 0xFFFFFFFF
    return (h ^ (h >> 16)).astype(float) / 4294967296.0


def _demo_styles(count, t, profile):
    """An original lock swatch; no reference character anatomy or prior assets."""
    ids = np.arange(count)
    phi = 2 * math.pi * (ids * GOLD % 1)
    rad = 0.027 * np.sqrt((ids + 0.5) / count)
    x = rad * np.cos(phi)
    z = rad * np.sin(phi)
    y = 0.034 - 0.88 * rad
    length = 0.001 * profile["length_mm"] * (0.84 + 0.30 * _mix(profile["seed"], ids))
    curl = profile["curl"]
    amp = (0.0018 + curl * 0.010) * np.sin(t * math.pi * 0.75)
    twist = phi[:, None] + (1 + 4 * curl) * math.tau * t
    xyz = np.stack(
        (
            x[:, None] * (1 + 0.8 * t) + np.cos(twist) * amp,
            y[:, None] - length[:, None] * t + curl * 0.004 * np.sin(twist) * t,
            z[:, None] * np.ones_like(t) + np.sin(twist) * amp,
        ),
        axis=-1,
    )
    return xyz


def generate(
    profile,
    styles: int = 12,
    simulations: int = 48,
    strands: int = 768,
    authored_xyz=None,
    phase: float = 0.0,
) -> Groom:
    """Snapshot hierarchy; phase demonstrates guide-only bend, not a physics solver."""
    if authored_xyz is not None:
        xyz = np.asarray(authored_xyz, dtype=float)
        _check(xyz.ndim == 3 and xyz.shape[-1] == 3, "style guides must be N×P×3 metres")
        styles, p = xyz.shape[:2]
    else:
        p = profile["guide_points"]
    _check_sizes(p, styles, simulations, strands)
    _check(math.isfinite(phase) and abs(phase) <= 1.0, "phase must be in [-1,1]")
    t = np.linspace(0.0, 1.0, p)
    if authored_xyz is None:
        xyz = _demo_styles(styles, t, profile)
    radius = 0.0005 * profile["diameter_mm"]
    taper = radius * (
        profile["tip_radius_ratio"] + (1 - profile["tip_radius_ratio"]) * (1 - t) ** 0.65
    )
    sty_ids = np.arange(styles, dtype=np.uint32)
    sim_ids = np.arange(simulations, dtype=np.uint32)
    strand_ids = np.arange(strands, dtype=np.uint32)
    sim_parent = sim_ids % styles
    render_parent = strand_ids % simulations

    def spread(ids, parent_count, gain, clump):
        j = ids // parent_count
        angle = math.tau * (GOLD * j + _mix(profile["seed"], ids))
        # Root spread converges toward the lock tip. No density-dependent factor.
        distance = gain * np.sqrt((j + 0.50) / (j + 3.5))
        f = distance[:, None] * (1 - clump * t) ** 1.15
        frizz = profile["frizz"] * gain * t**2 * np.sin(angle[:, None] + 19 * t)
        return np.stack(
            (
                f * np.cos(angle[:, None]) + frizz,
                np.zeros_like(f),
                f * np.sin(angle[:, None]) - frizz,
            ),
            axis=-1,
        )

    guides = xyz[sim_parent] + spread(sim_ids, styles, 0.004, profile["clump"] * 0.7)
    wind = phase * np.where(_mix(profile["seed"], sim_ids) > 0.33, 1.0, 0.65)
    guides[..., 0] += 0.020 * wind[:, None] * t**2
    guides[..., 2] += 0.008 * wind[:, None] * t**2 * np.sin(t * 3)
    children = guides[render_parent] + spread(strand_ids, simulations, 0.0025, profile["clump"])
    out = Groom(
        _vec(xyz, taper[:, None]),
        _vec(guides, taper[:, None]),
        _vec(children, taper[:, None]),
        sty_ids,
        sim_ids,
        sim_parent,
        strand_ids,
        render_parent,
    )
    return out


def _stats(packet):
    return dict(
        points_per_curve=packet.strands.shape[1],
        styles=len(packet.styles),
        simulation_guides=len(packet.sim_guides),
        render_strands=len(packet.strands),
        lod={tier: len(lod(packet, tier)) for tier in LOD_COUNTS},
        control_point_bytes=4
        * sum(a.size for a in (packet.styles, packet.sim_guides, packet.strands)),
    )


def _read(path):
    from astrally.movie.project import read_json

    return read_json(path)


def _save(path, body):
    with path.open("x") as f:
        json.dump(body, f, allow_nan=False, indent=2, ensure_ascii=False)
        f.write("\n")


def build(args):
    from astrally.movie.project import fingerprint, sha256

    row = _read(args.profile) if args.profile else {}
    if getattr(args, "template", None):
        from astrally.surface.catalog import get

        row = get(args.template)
    profile = normalize_profile(row)
    pin = sha256(args.guides) if args.guides else None
    custom = _read(args.guides) if args.guides else {}
    if args.guides and sha256(args.guides) != pin:
        raise ValueError("authored guides changed during load")
    if "scalp" in custom:
        from . import scalp

        packet, maps, patch = scalp.generate(
            profile,
            custom["positions_m"],
            custom["scalp"],
            args.sim_guides,
            args.strands,
            args.phase,
        )
    else:
        positions = custom["positions_m"] if args.guides else None
        packet = generate(
            profile, args.styles, args.sim_guides, args.strands, positions, args.phase
        )
    args.out.mkdir(parents=True, exist_ok=False)
    packet_path = args.out / "groom.astrgroom"
    write_packet(packet_path, packet)
    manifest = dict(
        version="astrally.groom/1",
        profile=profile,
        source_sha256=(sha256(args.profile) if args.profile else None),
        catalog_row_sha256=(fingerprint(row) if getattr(args, "template", None) else None),
        authored_guides_sha256=pin,
        phase=args.phase,
        units="metres",
        axes="right-up-toward",
        packet=packet_path.name,
        sha256=sha256(packet_path),
        **_stats(packet),
    )
    if "scalp" in custom:
        manifest["scalp"] = scalp.store(args.out, maps, patch)
    _save(args.out / "groom.json", manifest)
    return manifest


def verified(directory):
    from astrally.movie.project import sha256

    manifest = _read(directory / "groom.json")
    path = directory / "groom.astrgroom"
    _check(
        manifest.get("version") == "astrally.groom/1"
        and manifest.get("packet") == path.name
        and manifest.get("sha256") == sha256(path),
        "groom digest mismatch",
    )
    packet = read_packet(path)
    _check(all(manifest.get(k) == v for k, v in _stats(packet).items()), "groom manifest mismatch")
    if "scalp" in manifest:
        from . import scalp

        scalp.control(directory, manifest)
    return manifest, packet, path


def guide_offsets(packet, digest, control):
    """Verify the compact cache in both the CLI and the Blender process."""
    import hashlib

    frames = control["frames"]
    fps = control["fps"]
    _check(
        control["version"] == "astrally.guide-motion/1"
        and control["source_sha256"] == digest
        and type(fps) is int
        and 12 <= fps <= 120
        and isinstance(frames, list)
        and 2 <= len(frames) <= 120,
        "expected --guides-only motion for this groom",
    )
    shape = (len(frames), *packet.sim_guides.shape[:2], 3)
    file = Path(control["path"])
    _check(
        list(shape) == control["shape"]
        and math.prod(shape) <= 12_000_000
        and file.stat().st_size == math.prod(shape) * 4,
        "invalid guide cache shape or length",
    )
    data = file.read_bytes()
    _check(
        hashlib.sha256(data).hexdigest() == control["offsets_sha256"], "guide cache digest mismatch"
    )
    offsets = np.frombuffer(data, dtype="<f4").reshape(shape)
    _check(
        np.isfinite(offsets).all()
        and abs(offsets).max() <= 1000
        and not offsets[0].any()
        and not offsets[:, :, :2].any(),
        "invalid initial pose or moving guide roots",
    )
    return offsets


def blender(args):
    from astrally.blender_bridge.runner import blender_worker, resolve_blender
    from astrally.movie.project import sha256

    from . import fibers, scalp

    manifest, packet, path = verified(args.groom)
    tier = tier_for_distance(args.projected_width) if args.projected_width is not None else args.lod
    trace = None
    if getattr(args, "projected_widths", None):
        trace = fibers.shot_lod(args.projected_widths, [80, 200, 800])
        tier = "near" if trace["locked"] == "macro" else trace["locked"]
    motion = None
    if getattr(args, "motion", None):
        motion = _read(args.motion / "motion.json")
        motion["path"] = str((args.motion / "guide-offsets.f32").resolve())
        guide_offsets(packet, manifest["sha256"], motion)
    args.out.mkdir(parents=True, exist_ok=False)
    points = packet.strands[lod(packet, tier)]
    low, high = points[..., :3].min(axis=(0, 1)), points[..., :3].max(axis=(0, 1))
    framing = dict(center=((low + high) / 2).tolist(), height=float(max(high - low)) * 1.2)
    control = dict(
        packet=str(path.resolve()),
        sha256=sha256(path),
        lodge=tier,
        model=args.model,
        framing=framing,
        profile=manifest["profile"],
        scalp=scalp.control(args.groom, manifest),
        projected_lod=trace,
    )
    if motion:
        control["motion"] = motion
    _save(args.out / "worker.json", control)
    worker = Path(__file__).with_name("groom_blender.py")
    python_root = worker.parents[2]
    env = {**os.environ, "PYTHONPATH": str(python_root)}
    command = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "31",
        "-t",
        "2",
        *blender_worker(
            worker,
            str(args.out.resolve()),
        ),
    ]
    with (args.out / "build.log").open("xb") as log:
        result = subprocess.run(
            command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=600 if motion else 120
        )
    _check(result.returncode == 0, f"Blender curve worker failed; see {args.out / 'build.log'}")
    scene = args.out / "groom.blend"
    scene_pin = sha256(scene)
    q = dict(
        version="astrally.render/1",
        backend="blender",
        reference=dict(file="worker.json", sha256=sha256(args.out / "worker.json")),
        direction="matched geometry groom; Cycles reference lighting",
        origin="astrally.groom/1 packet " + manifest["sha256"],
        source=dict(
            kind="blend", scene=dict(file=scene.name, sha256=scene_pin), samples=args.samples
        ),
        width=768,
        height=768,
        fps=motion["fps"] if motion else 12,
        pivot=framing["center"],
        yaw=[0.0],
    )
    _save(args.out / "blender.json", q)
    return dict(
        recipe=str(args.out / "blender.json"),
        scene_sha256=scene_pin,
        curve_count=len(points),
        model=args.model,
        lod=tier,
        **({"motion": _read(args.out / "motion-check.json")} if motion else {}),
    )


def export_styles(args):
    from astrally.blender_bridge.runner import blender_worker, resolve_blender
    from astrally.movie.project import sha256

    blend = args.blend.resolve(strict=True)
    notice = args.out.resolve()
    _check(blend.suffix.lower() == ".blend", "style export requires a local .blend")
    _check(not notice.exists() and notice.parent.is_dir(), "expected new style JSON path")
    original = sha256(blend)
    with TemporaryDirectory(dir=notice.parent) as tmp:
        target = Path(tmp) / "export.json"
        worker = Path(__file__).with_name("groom_export.py")
        cmd = [
            resolve_blender(),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "31",
            "-t",
            "2",
            str(blend),
            *blender_worker(
                worker,
                str(target),
                args.object_name,
                args.axes,
            ),
        ]
        result = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120
        )
        if result.returncode:
            raise ValueError("Blender style export failed: " + result.stdout[-2200:])
        data = _read(target)
        _check(data["source_sha256"] == original == sha256(blend), "Blender source changed")
        os.link(target, notice)
    return dict(
        styles=str(notice),
        styles_sha256=sha256(notice),
        curves=len(data["positions_m"]),
        points=len(data["positions_m"][0]),
    )


def command(args):
    try:
        if args.groom_op == "generate":
            result = build(args)
        elif args.groom_op == "verify":
            result, _, _ = verified(args.groom)
        elif args.groom_op == "extract-styles":
            result = export_styles(args)
        else:
            result = blender(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"astrally surface groom: {exc}", file=sys.stderr)
        return 2


def register(sub: argparse._SubParsersAction) -> None:
    cmd = sub.add_parser("groom", help="Stable authored groom IR and Cycles reference")
    cmd.set_defaults(func=command)
    ops = cmd.add_subparsers(dest="groom_op", required=True)
    emit = ops.add_parser("generate")
    emit.add_argument("out", type=Path)
    catalog = emit.add_mutually_exclusive_group()
    catalog.add_argument("--profile", type=Path, help="Groom template JSON from surface catalog")
    catalog.add_argument("--template", help="Curve-compatible built-in atlas ID (e.g. ringlet)")
    emit.add_argument("--guides", type=Path, help="Optional authored style paths in positions_m")
    emit.add_argument("--styles", type=int, default=12)
    emit.add_argument("--sim-guides", type=int, default=48)
    emit.add_argument("--strands", type=int, default=768)
    emit.add_argument(
        "--phase", type=float, default=0.0, help="Guide-bend demonstration, not dynamics"
    )
    check = ops.add_parser("verify")
    check.add_argument("groom", type=Path)
    extract = ops.add_parser(
        "extract-styles", help="Export evaluated Curves from an editable .blend"
    )
    extract.add_argument("blend", type=Path)
    extract.add_argument("object_name")
    extract.add_argument("out", type=Path)
    extract.add_argument(
        "--axes",
        choices=("blender-z-up", "xyz"),
        default="blender-z-up",
        help="Source basis; xyz preserves Astrally's Y-up swatch scene",
    )
    scene = ops.add_parser("blender")
    scene.add_argument("groom", type=Path)
    scene.add_argument("out", type=Path)
    scene.add_argument("--model", choices=("CHIANG", "HUANG"), default="CHIANG")
    scene.add_argument("--motion", type=Path, help="Embed a motion simulate --guides-only cache")
    scene.add_argument("--lod", choices=tuple(LOD_COUNTS), default="near")
    projection = scene.add_mutually_exclusive_group()
    projection.add_argument("--projected-width", type=float)
    projection.add_argument(
        "--projected-widths",
        type=float,
        nargs="+",
        help="Lock nested strands to the largest projected patch in the shot",
    )
    scene.add_argument("--samples", type=int, choices=range(1, 65), default=12)
