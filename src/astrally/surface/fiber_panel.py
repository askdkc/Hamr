"""Strict authoring inputs for the three-mesh cloth and fibre worker."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from astrally.movie.project import Record, Text, read_json, sha256

from . import fibers, master, materials

Unit = Annotated[float, Field(ge=0, le=1)]
Pair = Annotated[list[Unit], Field(min_length=2, max_length=2)]
Size = Annotated[float, Field(ge=1, le=5000)]
Coordinate = Annotated[float, Field(ge=-100, le=100)]
Point = Annotated[list[Coordinate], Field(min_length=3, max_length=3)]
Row = Annotated[list[Point], Field(min_length=2, max_length=129)]
Stiffness = Annotated[float, Field(ge=0, le=10000)]


class Stitch(Record):
    style: Literal["running", "backstitch", "zigzag"]
    path_uv: list[Pair] = Field(min_length=2, max_length=512)
    diameter_mm: float = Field(ge=0.01, le=10)
    pitch_mm: float = Field(ge=0.05, le=100)
    width_mm: float = Field(ge=0, le=50)
    metallic: Unit
    color_linear: list[Unit] = Field(min_length=3, max_length=3)


class Solver(Record):
    """Blender controls, deliberately distinct from SI fabric measurements."""

    note: Text
    tension_stiffness: Stiffness
    compression_stiffness: Stiffness
    shear_stiffness: Stiffness
    bending_stiffness: Stiffness
    air_damping: float = Field(ge=0, le=10)
    self_collision: bool
    friction: float = Field(ge=0, le=80)


class Panel(Record):
    version: Literal["astrally.fiber-panel/1"]
    origin: Text
    span_mm: list[Size] = Field(min_length=2, max_length=2)
    control_grid_m: list[Row] = Field(min_length=2, max_length=129)
    region_uv: list[Unit] = Field(min_length=4, max_length=4)
    simulation_refine: int = Field(ge=1, le=12)
    render_refine: int = Field(ge=2, le=6)
    plies: int = Field(ge=1, le=8)
    handedness: list[Literal[-1, 1]] = Field(min_length=2, max_length=2)
    stitches: list[Stitch] = Field(max_length=64)
    seed: int = Field(ge=0, le=2**32 - 1)
    solver: Solver
    pinned_edge: Literal["u0", "u1", "v0", "v1"]


def _patch(path, piece, island):
    """Import one open regular quad island from the existing garment IR."""
    ir = read_json(path)
    if ir["version"] != "astrally.garment-construction/1":
        raise ValueError("expected a garment-mesh packet")
    part = next((x for x in ir["pieces"] if x["id"] == piece), None)
    if not part or part["role"] != "editable_tailored_panel":
        raise ValueError("select a flexible garment panel")
    faces = np.asarray(part["faces"])
    vertices = np.asarray(part["vertices"], float)
    if (
        faces.ndim != 2
        or faces.shape[1] != 4
        or faces.dtype.kind not in "iu"
        or faces.min() < 0
        or faces.max() >= len(vertices)
    ):
        raise ValueError("invalid garment quads")
    neighbors = {}
    for face in faces:
        for v in face:
            neighbors.setdefault(v, set()).update(face)
    for _ in range(island + 1):
        if not neighbors:
            raise ValueError("missing panel island")
        pending = {min(neighbors)}
        ids = set()
        while pending:
            index = pending.pop()
            ids.add(index)
            pending.update(neighbors.pop(index) - ids)
    selected = faces[np.isin(faces[:, 0], list(ids))]
    # Mesher emits each open chart in row-major vertex order. Reject holes,
    # reversed faces and welded periodic seams instead of silently bridging them.
    width = int(selected[0, 3] - selected[0, 0])
    if width < 2 or len(ids) % width or width > 129 or len(ids) // width > 129:
        raise ValueError("need an open regular quad island")
    grid = np.array(sorted(ids)).reshape(-1, width)
    a = grid[:-1, :-1].ravel()
    expected = np.stack((a, a + 1, a + width + 1, a + width), axis=1)
    if not np.array_equal(selected, expected):
        raise ValueError("need an open regular quad island without cutouts")
    return vertices[grid]


def init(directory, ident, garment=None, piece=None, island=0):
    if bool(garment) != bool(piece) or not 0 <= island <= 2048:
        raise ValueError("pair --garment with --piece and a nonnegative island")
    mat = master.template(ident)
    pitch = mat.microstructure["weave_pitch_mm"].value
    weave = mat.blender_record(ident)["parameters"]["weave"]
    if weave not in {"plain", "twill", "satin", "knit"}:
        raise ValueError("choose a plain, twill, satin or knit material")
    # This is an explicitly synthetic validation fixture. Never derive a
    # measurement or solver stiffness from a material name.
    note = "Synthetic swatch for construction tests. Replace with measured or calibrated data."
    for key, value in {
        "warp_spacing": pitch,
        "weft_spacing": pitch,
        "warp_diameter": pitch * 0.76,
        "weft_diameter": pitch * 0.76,
        "warp_twist": 700,
        "weft_twist": 550,
        "fiber_diameter": 12,
        "fuzz_density": 65,
        "fuzz_length": pitch * 1.75,
        "areal_density": 0.16,
    }.items():
        fields = mat.mechanical if key in mat.mechanical else mat.microstructure
        fields[key] = master.Property(
            value=value, basis="artistic", unit=fields[key].unit, note=note
        )
    mat.check(directory)
    if garment:
        pin = sha256(garment)
        grid = _patch(garment, piece, island)
        if sha256(garment) != pin:
            raise ValueError("garment source changed")
        origin = f"garment {pin} / {piece} / island {island}, reparameterized by grid index"
        span = [1000 * np.linalg.norm(np.diff(grid, axis=i), axis=-1).sum(i).mean() for i in (1, 0)]
    else:
        span = [max(18, 48 * pitch), max(14, 36 * pitch)]
        u, v = np.meshgrid(np.linspace(-0.5, 0.5, 7), np.linspace(-0.5, 0.5, 5))
        grid = (
            np.stack((span[0] * u, span[1] * v, span[0] * 0.048 * np.sin(7 * u + 1.8 * v)), axis=-1)
            / 1000
        )
        origin = note
    panel = Panel(
        version="astrally.fiber-panel/1",
        origin=origin,
        span_mm=span,
        control_grid_m=grid.tolist(),
        region_uv=[0, 0, 1, 1],
        simulation_refine=1 if garment else 3,
        render_refine=2,
        plies=3,
        handedness=[1, -1],
        seed=73,
        pinned_edge="v1",
        stitches=[]
        if garment
        else [
            Stitch(
                style="running",
                path_uv=[[0.06, 0.12], [0.94, 0.12]],
                diameter_mm=0.22,
                pitch_mm=1.3,
                width_mm=0,
                metallic=0.1,
                color_linear=[0.84, 0.49, 0.30],
            ),
            Stitch(
                style="zigzag",
                path_uv=[[0.06, 0.24], [0.94, 0.24]],
                diameter_mm=0.16,
                pitch_mm=0.45,
                width_mm=1.15,
                metallic=0.88,
                color_linear=[0.98, 0.57, 0.14],
            ),
        ],
        solver=Solver(
            note=note,
            tension_stiffness=15,
            compression_stiffness=15,
            shear_stiffness=5,
            bending_stiffness=0.5,
            air_damping=1,
            self_collision=False,
            friction=5,
        ),
    )
    directory.mkdir(parents=True, exist_ok=False)
    for filename, obj in (("panel.json", panel), ("master.json", mat)):
        (directory / filename).write_text(obj.model_dump_json(indent=2) + "\n")
    return {"source": str(directory), "origin": origin, "master": mat.report()}


def compile_panel(directory: Path, lod=None, projected_widths=None, strict=False):
    paths = [directory / name for name in ("panel.json", "master.json")]
    pins = [sha256(x) for x in paths]
    panel = Panel.model_validate(read_json(paths[0]))
    mat = master.load(paths[1])
    if pins != [sha256(x) for x in paths]:
        raise ValueError("changed panel or material")
    record = materials.recipe(mat.blender_record(mat.id), uv_span=panel.span_mm, uv_map="Pattern")
    if record["parameters"]["weave"] not in {"plain", "twill", "satin", "knit"}:
        raise ValueError("unsupported textile")
    grid = np.asarray(panel.control_grid_m)
    if grid.ndim != 3:
        raise ValueError("rectangular control grid required")
    rows, cols = grid.shape[:2]
    n = (rows - 1) * panel.simulation_refine
    m = (cols - 1) * panel.simulation_refine
    if max(n, m) > 256 or n * m * panel.render_refine**2 > 300_000:
        raise ValueError("panel exceeds simulation or render budget")
    u0, v0, u1, v1 = panel.region_uv
    if u0 >= u1 or v0 >= v1:
        raise ValueError("expected positive UV region")
    props = {k: prop.value for k, prop in mat.properties()}

    def require(key, lo, hi):
        if props.get(key) is None or not lo <= props[key] <= hi:
            raise ValueError(f"missing or out-of-range {key}, expected [{lo}, {hi}]")

    require("areal_density", 0.001, 100)
    for axis in ("warp", "weft"):
        require(axis + "_spacing", 0.01, 50)
        require(axis + "_diameter", 0.001, props[axis + "_spacing"])
        require(axis + "_twist", 0, 100000)
    require("fiber_diameter", 0.01, 1000)
    require("fuzz_length", 0.001, 100)
    require("fuzz_density", 0, 1_000_000)
    if strict:
        for key, prop in mat.properties():
            if prop.value is not None and prop.basis not in {"reference", "measured", "calibrated"}:
                raise ValueError(f"unsourced property: {key}")
    # Estimate projected repeat size for a frontal view. The caller can
    # override a shot with a fixed tier for foreshortened or cropped panels.
    trace = None
    if projected_widths is not None:
        trace = fibers.shot_lod(
            [
                w * min(props["warp_spacing"], props["weft_spacing"]) / panel.span_mm[0]
                for w in projected_widths
            ],
            [0.35, 1.0, 3.0],
        )
        lod = trace["locked"]
    if lod is None:
        lod = "mid"
    if lod not in fibers.TIERS:
        raise ValueError("unsupported LOD")
    return dict(
        panel=panel.model_dump(),
        properties=props,
        material=record,
        lod=lod,
        trace=trace,
        master=mat.report(),
        source_sha256=pins,
        samples=fibers.SAMPLES[fibers.TIERS.index(lod)],
    )


def save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, allow_nan=False, ensure_ascii=False)
        stream.write("\n")
