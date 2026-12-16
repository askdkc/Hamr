"""Local material masters. Keep measurements, artist choices and observations distinct."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal
from xml.etree import ElementTree as ET

from pydantic import ConfigDict, Field

from astrally.movie.project import Record, Sha, Text, fingerprint, read_json, sha256

from . import catalog

# The atlas stores linear sRGB and millimetres. Do not convert its normalized
# stretch and bend controls into physical properties.
OPTICS = {
    "base_color_linear": "base_color",
    "roughness": "specular_roughness",
    "metallic": "base_metalness",
    "ior": "specular_ior",
    "anisotropy": "specular_roughness_anisotropy",
    "sheen_weight": "fuzz_weight",
    "sheen_roughness": "fuzz_roughness",
    "coat_weight": "coat_weight",
    "coat_roughness": "coat_roughness",
    "transmission_weight": "transmission_weight",
    "subsurface_weight": "subsurface_weight",
    "thin_film_weight": "thin_film_weight",
    "thin_film_thickness": "thin_film_thickness",
    "dispersion_scale": "transmission_dispersion_scale",
}
UNITS = {
    "optical": {
        **dict.fromkeys(OPTICS, "1"),
        "base_color_linear": "lin_rec709",
        "thin_film_thickness": "um",
        "absorption": "1/m",
    },
    "microstructure": {
        "weave_pitch_mm": "mm",
        "bump_height_mm": "mm",
        "fiber_diameter": "um",
        "warp_diameter": "mm",
        "weft_diameter": "mm",
        "warp_spacing": "mm",
        "weft_spacing": "mm",
        "warp_twist": "turns/m",
        "weft_twist": "turns/m",
        "fuzz_density": "1/cm2",
        "fuzz_length": "mm",
    },
    "mechanical": {
        "thickness_mm": "mm",
        "density": "kg/m3",
        "areal_density": "kg/m2",
        "bending_rigidity_u": "N*m",
        "bending_rigidity_v": "N*m",
        "tensile_stiffness_u": "N/m",
        "tensile_stiffness_v": "N/m",
        "compression_stiffness_u": "N/m",
        "compression_stiffness_v": "N/m",
        "shear_stiffness": "N/m",
        "damping_ratio": "1",
        "elastic_recovery": "1",
        "friction": "1",
    },
}
Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class Evidence(Record):
    file: Text
    sha256: Sha
    conditions: Text


class Observation(Evidence):
    master_sha256: Sha
    outcome: Literal["consistent", "defect", "inconclusive"]
    observation: Text


class Property(Record):
    model_config = ConfigDict(allow_inf_nan=False)
    value: float | list[float] | None
    unit: str
    basis: Literal["unknown", "artist_seed", "artistic", "measured", "reference", "calibrated"]
    source: Id | None = None
    note: Text | None = None

    def check(self, name, unit, seed, sources):
        if self.unit != unit:
            raise ValueError(f"{name} requires {unit}")
        if self.basis in {"measured", "reference", "calibrated"}:
            if self.source not in sources:
                raise ValueError(f"{name} requires a pinned source with conditions")
        elif self.source is not None:
            raise ValueError(f"unexpected source for {name}")
        if self.basis == "artistic" and not self.note:
            raise ValueError(f"explain the artistic choice for {name} in note")
        v = self.value
        if (v is None) != (self.basis == "unknown"):
            raise ValueError(f"{name} must use null exactly when unknown")
        if v is None:
            return
        if self.basis == "artist_seed" and v != seed.get(name):
            raise ValueError(f"{name} differs from the pinned artist_seed")
        if (
            self.basis == "measured"
            and unit in {"1", "lin_rec709"}
            and name not in {"ior", "friction", "damping_ratio", "elastic_recovery"}
        ):
            raise ValueError(f"{name} is a shader control, use calibrated with fit evidence")
        if name == "base_color_linear":
            if not isinstance(v, list) or len(v) != 3 or not all(0 <= c <= 1 for c in v):
                raise ValueError("expected three linear RGB components in [0, 1]")
        elif isinstance(v, list) or v < 0:
            raise ValueError(f"expected nonnegative scalar for {name}")
        elif (
            name in {*OPTICS, "damping_ratio", "elastic_recovery"}
            and unit == "1"
            and name != "ior"
            and v > 1
        ):
            raise ValueError(f"{name} must be in [0, 1]")
        elif v == 0 and (
            name == "ior"
            or unit in {"kg/m3", "kg/m2", "N*m", "N/m"}
            or name
            in {
                "thickness_mm",
                "fiber_diameter",
                "warp_diameter",
                "weft_diameter",
                "warp_spacing",
                "weft_spacing",
            }
        ):
            raise ValueError(f"{name} must be positive")


class Representation(Record):
    macro: Text
    meso: Text
    micro: Text


class Master(Record):
    version: Literal["astrally.physical-material/1"]
    id: Id
    atlas_sha256: Sha | None
    construction: Text
    representation: Representation
    optical: dict[str, Property]
    microstructure: dict[str, Property]
    mechanical: dict[str, Property]
    sources: dict[Id, Evidence]
    checks: list[Id] = Field(min_length=1)
    results: dict[Id, Observation]

    @property
    def digest(self):
        return fingerprint(self.model_dump(exclude={"results"}))

    def properties(self):
        for group in UNITS:
            yield from getattr(self, group).items()

    def check(self, root: Path):
        seed = {}
        if self.atlas_sha256 is not None:
            if self.atlas_sha256 != catalog.PIN["atlas.v1.json"]:
                raise ValueError("atlas digest mismatch")
            seed = _material(self.id)["parameters"]
        if len(set(self.checks)) != len(self.checks) or self.results.keys() - set(self.checks):
            raise ValueError("use unique checks and record only requested cases")
        for item in [*self.sources.values(), *self.results.values()]:
            catalog.resolve_path(root, item.file, item.sha256)
        digest = self.digest
        for case, result in self.results.items():
            if result.master_sha256 != digest:
                raise ValueError(f"stale evidence for {case}, archive it with its original master")
        for group, units in UNITS.items():
            fields = getattr(self, group)
            if fields.keys() - units.keys() or (seed.keys() & units.keys()) - fields.keys():
                raise ValueError(f"unexpected or missing atlas fields in {group}")
            for name, prop in fields.items():
                prop.check(name, units[name], seed, self.sources)
        if not self.optical:
            raise ValueError("declare optical properties, using unknown where needed")

    def report(self):
        return {
            "id": self.id,
            "master_sha256": self.digest,
            "basis": {name: prop.basis for name, prop in self.properties()},
            "unknown": [name for name, prop in self.properties() if prop.value is None],
            "checks": {
                key: self.results[key].outcome if key in self.results else "unobserved"
                for key in self.checks
            },
            "approved": False,
        }

    def blender_record(self, ident):
        if self.atlas_sha256 is None or self.id != ident:
            raise ValueError("--master requires the matching atlas material ID")
        row = _material(ident)
        parameters = row["parameters"]
        for name, prop in self.properties():
            if name not in parameters:
                continue
            if prop.value is None and parameters[name] is not None:
                raise ValueError(f"Blender atlas graph needs an explicit {name}")
            parameters[name] = prop.value
        # The editable graph reads linear values. Don't retain a stale sRGB triplet.
        parameters.pop("base_color_srgb")
        row["master"] = {
            "master_sha256": self.digest,
            "basis": self.report()["basis"],
            "unmapped": [
                name
                for name, prop in self.properties()
                if prop.value is not None and (name not in parameters or name == "thickness_mm")
            ],
        }
        row.pop("evidence")
        return row


def _material(ident):
    row = catalog.get(ident)
    if row["category"] != "material":
        raise ValueError("select a material template")
    return row


def _construction_plan(row):
    """Material family matters even when two substrates share the same weave."""
    ident = row.get("id")
    if not row:
        return ("実寸の輪郭と断面", "未定", "未定"), []
    if ident == "carbon":
        return ("積層した板と端面", "綾織の炭素束", "樹脂層と下地の方向性反射"), ["warp_turn"]
    if ident in {"steel", "brushed_steel"}:
        return ("板厚と接合", "面取りと研磨方向", "異方性の金属反射"), ["polish_turn"]
    if ident == "painted_armor":
        return ("独立した板と接合", "塗膜と露出した下地", "塗膜の誘電体反射"), ["edge_wear"]
    if ident in {"leather", "patent"}:
        return ("裁断面と縫製", "銀面のしぼと屈曲皺", "表面の被膜と粗さ"), ["flex", "contact"]
    if row["parameters"]["weave"] == "smooth":
        return ("ゴムの厚みと継ぎ目", "屈曲部の断面", "滑らかな誘電体反射"), ["stretch", "contact"]
    return ("縫製パネルと端部の厚み", "織り・編みの方向と起伏", "UV接線に沿う繊維散乱の近似"), [
        "warp_turn",
        "stretch",
        "drape",
        "contact",
    ]


def template(ident: str, *, custom=False) -> Master:
    row = {} if custom else _material(ident)
    params = row.get("parameters", {})
    (macro, meso, micro), checks = _construction_plan(row)
    fields = {}
    for group, units in UNITS.items():
        fields[group] = {}
        for name, unit in units.items():
            value = params.get(name)
            if not custom and group == "optical" and name not in params:
                continue
            fields[group][name] = Property(
                value=value, unit=unit, basis="unknown" if value is None else "artist_seed"
            )
    return Master(
        version="astrally.physical-material/1",
        id=ident,
        atlas_sha256=None if custom else catalog.PIN["atlas.v1.json"],
        construction=row.get("construction", "未定"),
        representation=Representation(macro=macro, meso=meso, micro=micro),
        sources={},
        checks=["diffuse", "grazing", "backlight", "distance", "motion", *checks],
        results={},
        **fields,
    )


def load(path: Path) -> Master:
    master = Master.model_validate(read_json(path))
    master.check(path.parent)
    return master


def export_mtlx(master: Master, out: Path):
    """Export only constant OpenPBR inputs. No implicit graph or simulation conversion."""
    root = ET.Element("materialx", version="1.39", colorspace="lin_rec709")
    name = f"SR_{master.id}"
    shader = ET.SubElement(
        root,
        "open_pbr_surface",
        name=name,
        type="surfaceshader",
        doc=f"Approximation from Astrally master {master.digest}. Check provenance before use.",
    )
    mapped = {}
    for key, prop in master.optical.items():
        if key not in OPTICS or prop.value is None:
            continue
        v = prop.value
        mapped[key] = OPTICS[key]
        ET.SubElement(
            shader,
            "input",
            name=OPTICS[key],
            type="color3" if isinstance(v, list) else "float",
            value=", ".join(map(str, v)) if isinstance(v, list) else str(v),
        )
    if not mapped:
        raise ValueError("no known OpenPBR inputs to export")
    material = ET.SubElement(root, "surfacematerial", name=f"M_{master.id}", type="material")
    ET.SubElement(material, "input", name="surfaceshader", type="surfaceshader", nodename=name)
    ET.indent(root)
    with out.open("xb") as stream:
        ET.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
    return {
        **master.report(),
        "approximation": "OpenPBR constants only, other inputs use renderer defaults",
        "mapped": mapped,
        "unmapped": [k for k, p in master.properties() if k not in mapped and p.value is not None],
        "file": str(out),
        "sha256": sha256(out),
    }
