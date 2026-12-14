"""Opt-in local Metal curve-primitive preview of an Astrally Groom IR packet."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
import subprocess
import sys
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .groom_ir import Groom

import numpy as np
from PIL import Image

BASE = Path(__file__).resolve().parent
HOST = BASE / "metal_curves.mm"
SHADER = BASE / "metal_curves.metal"
PACKET = struct.Struct("<8sII12f2I2I")
POINT_LIMIT = 1_000_000
NO_HIT = 0xFFFFFFFF


HAIR_CONFIG = struct.Struct("<16f4I")
HAIR_MODELS = ("chiang", "huang-inspired")
TRANSPORT = ("direct", "shadow", "one-bounce", "path")
LOBE_MASKS = {"all": 15, "r": 1, "tt": 2, "trt": 4, "tail": 8}
BSDF_GRID = (9, 192, 256, 4)


@dataclass(frozen=True)
class HairStyle:
    model: str = "chiang"
    absorption: tuple[float, float, float] = (0.065, 0.31, 0.76)
    ior: float = 1.55
    longitudinal: float = 0.3
    azimuthal: float = 0.42
    cuticle_tilt_deg: float = 2.0
    aspect: float = 1.0
    ellipse_roll_deg: float = 0.0
    light_direction: tuple[float, float, float] = (-0.49, 0.42, 0.67)
    light_power: float = 1.0
    exposure: float = 0.0
    lobes: str = "all"
    transport: str = "direct"
    transport_rays: int = 16

    def encoded(self) -> bytes:
        if self.model not in HAIR_MODELS or self.lobes not in LOBE_MASKS:
            raise ValueError("unknown hair model or lobe selection")
        if self.transport not in TRANSPORT or self.transport_rays not in (16, 32, 64):
            raise ValueError("unknown transport or invalid ray count")
        norm = math.hypot(*self.light_direction)
        if not (
            len(self.absorption) == 3
            and all(0 <= v <= 30 for v in self.absorption)
            and 1.01 <= self.ior <= 2.6
            and 0.08 <= self.longitudinal <= 1
            and 0.10 <= self.azimuthal <= 1
            and -20 <= self.cuticle_tilt_deg <= 20
            and 0.35 <= self.aspect <= 1
            and -180 <= self.ellipse_roll_deg <= 180
            and len(self.light_direction) == 3
            and math.isfinite(norm)
            and norm > 1e-5
            and 0 <= self.light_power <= 30
            and -12 <= self.exposure <= 12
        ):
            raise ValueError("hair scattering parameters outside bounded preview range")
        if self.model == "chiang" and (self.aspect != 1.0 or self.ellipse_roll_deg != 0.0):
            raise ValueError(
                "Chiang preview uses circular fibres; ellipse controls need Huang-inspired"
            )
        return HAIR_CONFIG.pack(
            *self.absorption,
            self.ior,
            self.longitudinal,
            self.azimuthal,
            math.radians(self.cuticle_tilt_deg),
            self.aspect,
            *(v / norm for v in self.light_direction),
            self.light_power,
            self.exposure,
            math.radians(self.ellipse_roll_deg),
            0.0,
            0.0,
            HAIR_MODELS.index(self.model) + 1,
            LOBE_MASKS[self.lobes],
            TRANSPORT.index(self.transport),
            self.transport_rays if self.transport in {"one-bounce", "path"} else 0,
        )


def measured_energy(data: bytes) -> dict[str, Any]:
    if len(data) != math.prod(BSDF_GRID) * 4:
        raise RuntimeError("directional hair audit size mismatch")
    raw = np.frombuffer(data, dtype="<f4").reshape(BSDF_GRID)
    if np.any(raw < 0) or not np.isfinite(raw).all():
        raise RuntimeError("directional hair audit found negative/non-finite density")
    table = raw[..., :3].mean(axis=(1, 2), dtype=np.float64) * (4 * math.pi)
    return {
        "samples_per_view": BSDF_GRID[1] * BSDF_GRID[2],
        "outgoing_tilt_radians": [-0.45, 0.0, 0.45],
        "cross_section_h": [-0.72, 0.0, 0.72],
        "estimated_integral_rgb": table.tolist(),
        "max_estimated_integral": float(table.max()),
        "scope": "finite quadrature of directional density; not a global conservation proof",
    }


def _hash(file: Path) -> str:
    h = sha256()
    with file.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def pack_curves(
    strands: np.ndarray,
    ids: np.ndarray,
    width: int,
    height: int,
    yaw: float,
    *,
    framing: tuple[list[float], float] | None = None,
    samples: int = 1,
    smooth: bool = False,
) -> bytes:
    """Flatten polar-independent XYZ+radius strands. No cross-strand segment joins."""
    if not (64 <= width <= 2048 and 64 <= height <= 2048 and -75 <= yaw <= 75):
        raise ValueError("Metal curves expect 64–2048 px per axis and yaw in [-75, 75]")
    if samples not in (1, 4, 16) or width * height * samples > 16_777_216:
        raise ValueError("coverage requires 1/4/16 samples and at most 16777216 rays")
    coverage_samples = samples
    if strands.ndim != 3 or strands.shape[2] != 4 or not strands.shape[0]:
        raise ValueError("expected nonempty strand array (N,P,4) with XYZ+radius")
    count, samples, _channels = strands.shape
    if samples < 2 or count * samples > POINT_LIMIT:
        raise ValueError("Metal curve preview requires 2+ samples and ≤1000000 total points")
    if (
        ids.shape != (count,)
        or ids.dtype.kind not in "iu"
        or np.any(ids < 0)
        or np.any(ids >= NO_HIT)
        or len(np.unique(ids)) != count
    ):
        raise ValueError("one unique stable 32-bit ID per strand; FFFFFFFF is reserved")
    if not np.all(np.isfinite(strands)) or np.any(np.abs(strands) > 1000):
        raise ValueError("non-finite curve data or coordinates beyond the preview limit")
    strand32 = np.asarray(strands, dtype="<f4")
    radius = strand32[..., 3]
    if np.any(radius < 0) or np.any(np.max(radius, axis=1) == 0):
        raise ValueError("a native round strand needs nonnegative radii and a nonzero section")
    if np.any(np.sum(np.diff(strand32[..., :3], axis=1) ** 2, axis=2) <= 1e-18):
        raise ValueError("adjacent control points must differ after conversion to float32")
    source_xyz = np.ascontiguousarray(strand32[..., :3].reshape(-1, 3))
    source_radius = radius.reshape(-1)
    encoded_points = samples + 2 if smooth else samples
    if count * encoded_points > POINT_LIMIT:
        raise ValueError("smooth Metal curve preview exceeds padded control budget")
    if smooth:
        strand32 = np.pad(strand32, ((0, 0), (1, 1), (0, 0)), mode="edge")
        r0, r1, r2, r3 = (strand32[:, k : k + samples - 1, 3] for k in range(4))
        # Convert Catmull–Rom radii to Bézier control bounds. A nonnegative
        # convex hull suffices to keep radii positive through sharp tapers.
        if np.any(r1 + (r2 - r0) / 6 < 0) or np.any(r2 - (r3 - r1) / 6 < 0):
            raise ValueError("curve radius taper is too sharp for safe Catmull–Rom interpolation")
    xyz = np.ascontiguousarray(strand32[..., :3].reshape(-1, 3))
    radius = np.ascontiguousarray(strand32[..., 3].reshape(-1))
    starts = (
        np.arange(count, dtype="<u4")[:, None] * encoded_points
        + np.arange(samples - 1, dtype="<u4")
    ).astype("<u4", copy=False)
    segment_ids = np.repeat(ids.astype("<u4", copy=False), samples - 1)

    theta = math.radians(yaw)
    right = np.array([math.cos(theta), 0.0, -math.sin(theta)])
    up = np.array([0.0, 1.0, 0.0])
    front = np.cross(right, up)
    basis = np.stack((right, up, front))
    framed = source_xyz @ basis.T
    low, high = (
        (framed - source_radius[:, None]).min(axis=0),
        (framed + source_radius[:, None]).max(axis=0),
    )
    center = ((low + high) * 0.5) @ basis
    aspect = width / height
    half_y = 0.58 * max(high[1] - low[1], (high[0] - low[0]) / aspect, 0.001)
    distance = 1 + high[2] - low[2]
    if framing is not None:
        matched_center, ortho_width = framing
        if (
            yaw != 0.0
            or width != height
            or len(matched_center) != 3
            or not np.all(np.isfinite(matched_center))
            or not math.isfinite(ortho_width)
            or ortho_width <= 0
        ):
            raise ValueError(
                "matched Blender framing requires square pixels, square output, and zero yaw"
            )
        center = np.asarray(matched_center)
        half_y = ortho_width * 0.5
        # Using another origin along +Z does not change orthographic projection.
        distance = max(distance, float(high[2] - center[2]) + 1.0)
    header = PACKET.pack(
        b"ASTCV001",
        len(xyz),
        starts.size,
        *center,
        half_y,
        *right,
        half_y * aspect,
        *front,
        distance,
        width,
        height,
        coverage_samples if coverage_samples > 1 else 0,
        int(smooth),
    )
    return b"".join(
        (header, xyz.tobytes(), radius.tobytes(), starts.tobytes(), segment_ids.tobytes())
    )


def guide_follow(rest: Groom, pose: Groom, selected: np.ndarray) -> tuple[np.ndarray, bytes]:
    """Compute a CPU reference separately; ship only guide/offset inputs to the vertex kernel."""
    if any(
        not np.array_equal(getattr(rest, key), getattr(pose, key))
        for key in ("style_ids", "sim_ids", "sim_parent", "strand_ids", "render_parent", "styles")
    ) or any(
        not np.array_equal(a[..., 3], b[..., 3])
        for a, b in ((rest.sim_guides, pose.sim_guides), (rest.strands, pose.strands))
    ):
        raise ValueError("deformed Groom IR must preserve guides, IDs, radii, and lineage")
    samples = rest.strands.shape[1]
    parent = rest.render_parent[selected]
    rest_xyz = rest.strands[selected, :, :3].astype(np.float64)
    old_guides = rest.sim_guides[..., :3].astype(np.float64)
    new_guides = pose.sim_guides[..., :3].astype(np.float64)
    guide_delta = new_guides - old_guides
    reference = rest.strands[selected].copy()
    reference[..., :3] = rest_xyz + guide_delta[parent]
    if not np.allclose(reference, pose.strands[selected], rtol=2e-7, atol=2e-7):
        raise ValueError("deformed strands disagree with the owning guide movement")
    offsets = np.ascontiguousarray(rest_xyz - old_guides[parent], dtype="<f4")
    guides = np.ascontiguousarray(new_guides, dtype="<f4")
    parent_control = np.ascontiguousarray(
        parent[:, None] * samples + np.arange(samples, dtype="<u4"), dtype="<u4"
    )
    packet = (
        struct.pack("<8sII", b"ASTMV001", guides.size // 3, parent_control.size)
        + guides.tobytes()
        + offsets.tobytes()
        + parent_control.tobytes()
    )
    return reference, packet


def _run(command: list[str], timeout: int) -> str:
    proc = subprocess.run(command, capture_output=True, text=True, check=False, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-2500:].strip() or "native Metal curve subprocess failed")
    return proc.stdout


def render_strands(
    strands: np.ndarray,
    ids: np.ndarray,
    out: Path,
    *,
    width: int = 720,
    height: int = 720,
    yaw: float = 0.0,
    provenance: dict[str, Any] | None = None,
    framing: tuple[list[float], float] | None = None,
    motion: bytes | None = None,
    samples: int = 1,
    hair: HairStyle | None = None,
) -> dict[str, Any]:
    """Compile the trusted local shader and publish only a verified device result."""
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"choose a new output directory: {out}")
    if sys.platform != "darwin":
        raise RuntimeError("native Metal curve rendering is available only on macOS")
    clang = shutil.which("clang++")
    if not clang:
        raise RuntimeError("clang++ is required to build the local Metal curve host")
    smooth = hair is not None
    payload = pack_curves(
        strands, ids, width, height, yaw, framing=framing, samples=samples, smooth=smooth
    )
    n, p, _ = strands.shape
    if smooth and motion is not None:
        magic, guide_count, point_count = (
            struct.unpack_from("<8sII", motion) if len(motion) >= 16 else (None, 0, 0)
        )
        split = 16 + guide_count * 12
        if magic != b"ASTMV001" or point_count != n * p or len(motion) != split + point_count * 16:
            raise ValueError("malformed guide-follow packet before Catmull–Rom endpoint padding")
        offsets = np.frombuffer(motion, dtype="<f4", count=point_count * 3, offset=split).reshape(
            n, p, 3
        )
        parents = np.frombuffer(
            motion, dtype="<u4", count=point_count, offset=split + point_count * 12
        ).reshape(n, p)
        motion = (
            struct.pack("<8sII", magic, guide_count, n * (p + 2))
            + motion[16:split]
            + np.pad(offsets, ((0, 0), (1, 1), (0, 0)), mode="edge").tobytes()
            + np.pad(parents, ((0, 0), (1, 1)), mode="edge").tobytes()
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="astrally-curve-") as folder:
        temp = Path(folder)
        exe, src, rgba, id_pixels = (temp / n for n in ("render", "curve.bin", "rgba", "ids"))
        src.write_bytes(payload)
        _run(
            [
                clang,
                "-std=c++20",
                "-O2",
                "-fobjc-arc",
                "-framework",
                "Foundation",
                "-framework",
                "Metal",
                str(HOST),
                "-o",
                str(exe),
            ],
            120,
        )
        args = [str(exe), str(SHADER), str(src), str(rgba), str(id_pixels)]
        if motion is not None:
            delta = temp / "guide-follow.bin"
            delta.write_bytes(motion)
            args.append(str(delta))
        linear, audit = temp / "linear.rgba", temp / "audit.f32"
        if hair is not None:
            if motion is None:
                args.append("-")
            optical = temp / "hair.bin"
            optical.write_bytes(hair.encoded())
            args.extend(str(p) for p in (optical, linear, audit))
        proof = json.loads(_run(args, 120))
        if (
            motion is not None
            and proof.get("gpu_guide_follow", {}).get("feeds_curve_acceleration_structure")
            is not True
        ):
            raise RuntimeError("missing GPU guide-follow execution evidence")
        if (
            proof.get("primitive")
            != ("round-catmull-rom-curve" if smooth else "round-linear-curve")
            or proof.get("command_status") != "completed"
            or proof.get("triangles") != 0
            or proof.get("coverage_samples") != samples
            or proof.get("control_points") != n * (p + 2 * smooth)
            or proof.get("curve_segments") != n * (p - 1)
            or not proof.get("device")
        ):
            raise RuntimeError("native curve device evidence mismatch")
        image_bytes = rgba.read_bytes()
        id_bytes = id_pixels.read_bytes()
        if len(image_bytes) != width * height * 4 or len(id_bytes) != len(image_bytes):
            raise RuntimeError("native curve pixel readback length mismatch")
        mask = np.frombuffer(id_bytes, dtype="<u4")
        visible = mask[mask != NO_HIT]
        if not len(visible) or len(visible) == len(mask):
            raise RuntimeError("native curve preview did not produce a hit and a background")
        unique = np.unique(visible)
        if not np.all(np.isin(unique, ids)):
            raise RuntimeError("native curve hit does not map to the source strand IDs")
        image = Image.frombytes("RGBA", (width, height), image_bytes)
        if hair is not None:
            optical_bytes = linear.read_bytes()
            if len(optical_bytes) != width * height * 16 or not proof.get("hair_model"):
                raise RuntimeError("native hair linear readback or evidence mismatch")
            if proof.get("transport_mode") != TRANSPORT.index(hair.transport) or proof.get(
                "sphere_rays_per_primary_hit"
            ) != (hair.transport_rays if hair.transport in {"one-bounce", "path"} else 0):
                raise RuntimeError("native hair transport proof mismatched its input")
            if hair.transport == "path" and proof.get("max_inter_fibre_bounces") != 4:
                raise RuntimeError("missing curve path depth evidence")
            raw = np.frombuffer(optical_bytes, dtype="<f4").reshape(-1, 4)
            if (
                not np.isfinite(raw).all()
                or np.any(raw < 0)
                or np.any(raw[:, 3] > 1)
                or not np.array_equal(raw[:, 3] > 0, mask != NO_HIT)
            ):
                raise RuntimeError("invalid linear hair radiance/coverage")
            if hair.light_power == 0 and np.any(raw[:, :3] != 0):
                raise RuntimeError("black-light control leaked radiance")
            proof["hair"] = {
                "configuration": asdict(hair),
                "linear_radiance_sha256": sha256(optical_bytes).hexdigest(),
                "peak_scene_linear": float(raw[:, :3].max()),
                "mean_covered_linear": raw[raw[:, 3] > 0, :3]
                .mean(axis=0, dtype=np.float64)
                .tolist(),
                "clipped_display_components": int(
                    np.count_nonzero(raw[:, :3] * 2**hair.exposure > 1)
                ),
                "angular_energy": measured_energy(audit.read_bytes()),
            }
        out.mkdir(exist_ok=False)
        image.save(out / "groom.png")
        (out / "strand-ids.u32le").write_bytes(id_bytes)
        if hair is not None:
            (out / "radiance.rgba32le").write_bytes(optical_bytes)
        proof.update(
            mode=(
                "opaque first-hit curve geometry preview; no calibrated hair BSDF"
                if hair is None
                else {
                    "direct": "one-light first-fibre scattering, no visibility or bounces",
                    "shadow": "direct with opaque directional curve visibility",
                    "one-bounce": "one additional inter-strand bounce with opaque visibility",
                    "path": "up to four importance-sampled inter-strand bounces, opaque visibility",
                }[hair.transport]
            ),
            strand_count=n,
            authored_control_points=n * p,
            visible_strand_count=len(unique),
            hit_pixels=len(visible),
            width=width,
            height=height,
            yaw_degrees=yaw,
            no_hit_id=NO_HIT,
            source_packet_sha256=sha256(payload).hexdigest(),
            host_sha256=_hash(HOST),
            shader_sha256=_hash(SHADER),
            image_sha256=_hash(out / "groom.png"),
            strand_id_raster_sha256=_hash(out / "strand-ids.u32le"),
            guide_packet_sha256=sha256(motion).hexdigest() if motion is not None else None,
            ir=provenance or {},
        )
        (out / "proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
        return proof


def run(args: argparse.Namespace) -> int:
    """Adapt the *same* groom packet read by Blender rather than refitting an asset."""
    try:
        from .groom_ir import lod, read_packet

        source = args.packet.resolve(strict=True)
        fingerprint = _hash(source)
        packet = read_packet(source)
        selected = lod(packet, args.lod)
        if _hash(source) != fingerprint:
            raise ValueError("groom IR changed during read")
        deformed_sha = None
        pose = packet
        if args.deformed_groom is not None:
            deformation = args.deformed_groom.resolve(strict=True)
            deformed_sha = _hash(deformation)
            pose = read_packet(deformation)
            if _hash(deformation) != deformed_sha:
                raise ValueError("deformed Groom IR changed during read")
        reference, motion = guide_follow(packet, pose, selected)
        framing = None
        matching = args.match_blender
        match_sha = None
        if matching is not None:
            match_bytes = matching.read_bytes()
            options = json.loads(match_bytes)
            if not isinstance(options, dict) or (
                options.get("sha256") not in {fingerprint, deformed_sha or fingerprint}
                or options.get("lodge") != args.lod
            ):
                raise ValueError("Blender worker uses a different Groom IR or LOD")
            frame = options.get("framing", {})
            if not isinstance(frame, dict):
                raise ValueError("malformed Blender framing")
            center, ortho = frame.get("center"), frame.get("height")
            if not isinstance(center, list) or type(ortho) not in (int, float):
                raise ValueError("malformed Blender camera values")
            if not all(type(value) in (int, float) for value in center):
                raise ValueError("malformed Blender camera center")
            framing = (center, ortho)
            match_sha = sha256(match_bytes).hexdigest()
        hair = None
        if args.hair_model == "preview" and args.hair_transport != "direct":
            raise ValueError("hair transport requires Chiang or Huang-inspired shading")
        if args.hair_model != "preview":
            hair = HairStyle(
                model=args.hair_model,
                absorption=tuple(args.absorption),
                ior=args.ior,
                longitudinal=args.longitudinal_roughness,
                azimuthal=args.azimuthal_roughness,
                cuticle_tilt_deg=args.cuticle_tilt,
                aspect=args.cross_section_aspect,
                ellipse_roll_deg=args.cross_section_roll,
                light_direction=tuple(args.light_direction),
                light_power=args.light_power,
                exposure=args.hair_exposure,
                lobes=args.hair_lobes,
                transport=args.hair_transport,
                transport_rays=args.hair_transport_rays,
            )
        result = render_strands(
            reference,
            packet.strand_ids[selected],
            args.out.resolve(),
            width=args.width,
            height=args.height,
            yaw=args.yaw,
            framing=framing,
            motion=motion,
            samples=args.samples,
            hair=hair,
            provenance={
                "groom_ir_sha256": fingerprint,
                "lod": args.lod,
                "blender_worker_sha256": match_sha,
                "deformed_groom_sha256": deformed_sha,
            },
        )
        print(json.dumps(result, indent=2))
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"astrally surface metal-curves: {exc}", file=sys.stderr)
        return 2
    return 0


def register(ops: argparse._SubParsersAction[Any]) -> None:
    from .metal_hair_reference import register as register_reference

    register_reference(ops)
    p = ops.add_parser("metal-curves", help="Render actual native ray-traced Metal groom strands")
    p.set_defaults(func=run)
    p.add_argument("packet", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--lod", choices=("near", "mid", "far"), default="mid")
    p.add_argument("--width", type=int, default=768)
    p.add_argument("--height", type=int, default=768)
    p.add_argument("--yaw", type=float, default=0.0)
    p.add_argument(
        "--samples", type=int, choices=(1, 4, 16), default=1, help="Coverage rays per pixel"
    )
    p.add_argument(
        "--deformed-groom",
        type=Path,
        help="Render moved guide controls from a related Groom IR snapshot",
    )
    p.add_argument("--match-blender", type=Path, help="Reuse a Blender groom worker.json camera")
    p.add_argument("--hair-model", choices=("preview", *HAIR_MODELS), default="preview")
    p.add_argument(
        "--absorption",
        type=float,
        nargs=3,
        default=(0.065, 0.31, 0.76),
        help="RGB per radius of travel",
    )
    p.add_argument("--ior", type=float, default=1.55)
    p.add_argument("--longitudinal-roughness", type=float, default=0.3)
    p.add_argument("--azimuthal-roughness", type=float, default=0.42)
    p.add_argument("--cuticle-tilt", type=float, default=2.0)
    p.add_argument(
        "--cross-section-aspect",
        type=float,
        default=1.0,
        help="Huang-inspired shading section only",
    )
    p.add_argument("--cross-section-roll", type=float, default=0.0)
    p.add_argument("--light-direction", type=float, nargs=3, default=(-0.49, 0.42, 0.67))
    p.add_argument("--light-power", type=float, default=1.0)
    p.add_argument("--hair-exposure", type=float, default=0.0)
    p.add_argument("--hair-lobes", choices=tuple(LOBE_MASKS), default="all")

    p.add_argument("--hair-transport", choices=TRANSPORT, default="direct")
    p.add_argument("--hair-transport-rays", type=int, choices=(16, 32, 64), default=16)
