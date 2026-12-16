"""Validate and compile the supplied character-surface atlas for Blender Cycles."""

from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
from pathlib import Path

from astrally.blender_bridge.runner import blender_worker, resolve_blender, verify_metal_traces
from astrally.movie.project import fingerprint, sha256

from . import master

WEAVES = frozenset(
    {"plain", "twill", "satin", "crepe", "brocade", "pile", "knit", "grain", "brush", "smooth"}
)
ATTRS = (
    "roughness",
    "metallic",
    "anisotropy",
    "sheen_weight",
    "sheen_roughness",
    "coat_weight",
    "coat_roughness",
    "stretch_u_artist",
    "stretch_v_artist",
    "bend_artist",
    "thin_translucency_artist",
)


def _number(value, lower, upper, field):
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
        or not lower <= value <= upper
    ):
        raise ValueError(f"Invalid {field}: expected a finite number in [{lower}, {upper}]")
    return float(value)


def finish_for(ident):
    """Return the coarse surface role used by Astrally costume mesh assertions."""
    if ident in {"steel", "brushed_steel"}:
        return "metal"
    if ident in {"leather", "patent"}:
        return "leather"
    if ident.startswith("latex_") or ident in {
        "neoprene",
        "rubber_joint",
        "carbon",
        "painted_armor",
    }:
        return "other"
    return "fabric"


def recipe(record, *, uv_span=(100.0, 100.0), strain=(0.0, 0.0), uv_map=""):
    """Compile a category-material record into a versioned renderer input."""
    ident = record.get("id", "")
    if record.get("category") != "material" or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", ident):
        raise ValueError("Expected a surface atlas material ID")
    raw = record["parameters"]
    weave = raw.get("weave", "")
    if weave not in WEAVES:
        raise ValueError(f"Unknown surface construction: {weave!r}")
    out = {attr: _number(raw[attr], 0.0, 1.0, attr) for attr in ATTRS}
    color = raw["base_color_linear"]
    if len(color) != 3:
        raise ValueError("base_color_linear requires three channels")
    out["base_color_linear"] = [_number(v, 0.0, 1.0, "base_color_linear") for v in color]
    out["ior"] = None if raw["ior"] is None else _number(raw["ior"], 1.0, 5.0, "ior")
    out["weave"] = weave
    out["weave_pitch_mm"] = _number(raw["weave_pitch_mm"], 0.0, 50.0, "weave_pitch_mm")
    out["bump_height_mm"] = _number(raw["bump_height_mm"], 0.0, 10.0, "bump_height_mm")
    out["thickness_mm"] = _number(raw["thickness_mm"], 0.01, 50.0, "thickness_mm")
    if weave == "brocade" and out["metallic"] != 0:
        raise ValueError("Brocade substrate must remain dielectric")
    if weave == "smooth":
        if out["weave_pitch_mm"] or out["bump_height_mm"]:
            raise ValueError("Smooth surfaces must not define weave relief")
    elif not out["weave_pitch_mm"] or not out["bump_height_mm"]:
        raise ValueError("Textured surfaces require pitch and relief height")
    if (
        len(uv_span) != 2
        or len(strain) != 2
        or not isinstance(uv_map, str)
        or len(uv_map.encode()) > 63
        or "\0" in uv_map
    ):
        raise ValueError("Expected two UV spans, two strains and a Blender UV map name")
    sky = [_number(x, 1.0, 5000.0, "uv_span_mm") for x in uv_span]
    stretch = [_number(x, 0.0, 3.0, "strain") for x in strain]
    return dict(
        version="astrally.material/1",
        **({"master": record["master"]} if "master" in record else {}),
        id=ident,
        parameters=out,
        uv_span_mm=sky,
        strain=stretch,
        uv_map=uv_map,
        source_sha256=fingerprint(record),
        finish=finish_for(ident),
    )


def material_recipes(catalog, ids=None, **options):
    rows = catalog["templates"] if isinstance(catalog, dict) else catalog
    found = {}
    for row in rows:
        if row["category"] == "material":
            ident = row["id"]
            if ident in found:
                raise ValueError(f"Duplicate material ID {ident}")
            found[ident] = row
    if ids is not None and len(set(ids)) != len(ids):
        raise ValueError("Each material ID may be requested only once")
    selected = list(found) if ids is None else ids
    if not 1 <= len(selected) <= 40:
        raise ValueError("Request one to forty material IDs")
    for ident in selected:
        if ident not in found:
            raise ValueError(f"Unknown material ID {ident!r}")
    return [recipe(found[i], **options) for i in selected]


def _json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _worker(request, work, blender_path):
    with (work / "request.json").open("x", encoding="utf-8") as file:
        json.dump(request, file, ensure_ascii=False, allow_nan=False)
    command = [
        resolve_blender(blender_path),
        "--background",
        "--factory-startup",
        "--disable-autoexec",
        *(["--debug-cycles"] if request["backend"] == "metal" else []),
        "--threads",
        "4",
        "--python-exit-code",
        "1",
        *blender_worker(
            Path(__file__).with_name("materials_blender.py"),
            str(work / "request.json"),
            render=request["render"],
            device=request["backend"],
        ),
    ]
    with (work / "blender.log").open("xb") as log:
        p = subprocess.run(command, timeout=240, stdout=log, stderr=subprocess.STDOUT)
    if p.returncode != 0:
        raise RuntimeError((work / "blender.log").read_text(errors="replace")[-3500:])
    if request["render"] and request["backend"] == "metal":
        verify_metal_traces(work / "blender.log", 1)


def build_materials(
    catalog,
    *,
    ids,
    out,
    scene=None,
    object_name=None,
    slot=0,
    blender_path=None,
    render=False,
    samples=24,
    resolution=140,
    backend="metal",
    uv_span=(100.0, 100.0),
    strain=(0.0, 0.0),
    uv_map="",
):
    """Build saved grouped BSDF materials; optionally apply or render a new swatch scene."""
    if not 4 <= samples <= 128 or not 96 <= resolution <= 512:
        raise ValueError("Swatch samples must be 4–128 and pixels per tile must be 96–512")
    if backend not in {"cpu", "metal"}:
        raise ValueError("Choose cpu or metal")
    if (scene is None) != (object_name is None) or not 0 <= slot <= 255:
        raise ValueError("Pair --scene with --object and select a material slot in [0, 255]")
    if scene is not None and (ids is None or len(ids) != 1 or render):
        raise ValueError("Apply exactly one material; swatches use a dedicated scene")
    records = material_recipes(catalog, ids, uv_span=uv_span, strain=strain, uv_map=uv_map)
    source = Path(scene).resolve(strict=True) if scene else None
    if source and (not source.is_file() or source.suffix != ".blend"):
        raise ValueError("Source must be a .blend file")
    source_pin = sha256(source) if source else None
    output = Path(out).resolve()
    if output.exists():
        raise FileExistsError(f"Choose an unused output directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".surface-material-") as tmp:
        work = Path(tmp) / "output"
        work.mkdir()
        request = dict(
            records=records,
            samples=samples,
            resolution=resolution,
            render=render,
            backend=backend,
            source=str(source) if source else None,
            object_name=object_name,
            slot=slot,
        )
        cols = min(6, len(records))
        rows = (len(records) + cols - 1) // cols
        if cols * rows * resolution**2 > 5_000_000:
            raise ValueError(
                "Swatches exceed 5 megapixels; reduce tile size or number of materials"
            )
        _worker(request, work, blender_path)
        if source and sha256(source) != source_pin:
            raise ValueError("Source .blend changed during material compilation")
        manifest_path = work / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        if len(records) == 1 and "master" in records[0]:
            manifest["master"] = records[0]["master"]
        manifest["recipe_sha256"] = fingerprint(records)
        manifest["result_sha256"] = sha256(work / "materials.blend")
        manifest["source_blend_sha256"] = source_pin
        if render:
            manifest["preview_sha256"] = sha256(work / "swatches.png")
        _json(manifest_path, manifest)
        work.rename(output)
    return dict(path=str(output), **manifest)


def _options(parser):
    parser.add_argument("--blender", help="Blender executable or .app path")
    parser.add_argument(
        "--uv-span", nargs=2, type=float, default=(100.0, 100.0), metavar=("U_MM", "V_MM")
    )
    parser.add_argument(
        "--strain",
        nargs=2,
        type=float,
        default=(0.0, 0.0),
        metavar=("U", "V"),
        help="Artist-authored extension, not a cloth solver",
    )
    parser.add_argument("--uv-map", default="", help="Mesh UV map; otherwise the render-active UV")


def register_materials(ops, catalog_loader):
    material = ops.add_parser("material", help="Build or apply a reusable Blender surface graph")
    material.add_argument("id")
    material.add_argument("out", type=Path)
    material.add_argument("--master", type=Path, help="Use a checked physical material master")
    material.add_argument("--scene", type=Path)
    material.add_argument("--object", dest="object_name")
    material.add_argument("--slot", type=int, default=0)
    _options(material)

    swatches = ops.add_parser("swatches", help="Render atlas materials on matched swatches")
    swatches.add_argument("out", type=Path)
    swatches.add_argument("--ids", nargs="+")
    swatches.add_argument("--samples", type=int, default=24)
    swatches.add_argument("--resolution", type=int, default=140, help="Pixels per swatch tile")
    swatches.add_argument("--backend", choices=("cpu", "metal"), default="metal")
    _options(swatches)

    def run(args):
        try:
            mode = args.material_action
            options = dict(
                out=args.out,
                blender_path=args.blender,
                uv_span=args.uv_span,
                strain=args.strain,
                uv_map=args.uv_map,
            )
            if mode == "material":
                rows = (
                    [master.load(args.master).blender_record(args.id)]
                    if args.master
                    else catalog_loader()
                )
                result = build_materials(
                    rows,
                    ids=[args.id],
                    scene=args.scene,
                    object_name=args.object_name,
                    slot=args.slot,
                    **options,
                )
            else:
                result = build_materials(
                    catalog_loader(),
                    ids=args.ids,
                    render=True,
                    samples=args.samples,
                    resolution=args.resolution,
                    backend=args.backend,
                    **options,
                )
        except (
            RuntimeError,
            ValueError,
            OSError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    material.set_defaults(func=run, material_action="material")
    swatches.set_defaults(func=run, material_action="swatches")
