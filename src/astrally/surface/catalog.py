"""Versioned, read-only attachment catalog and validated production handoffs."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from importlib.resources import files
from pathlib import Path

from astrally.docs.production import agent_context
from astrally.movie.project import fingerprint, read_json, sha256

CATEGORIES = ("groom", "material", "garment")
PIN = {
    "atlas.v1.json": "e360a4eac1c9e551d76e00c83384ec7de38e04c8afe84eaafc99994450ae65bd",
    "pixar.v1.json": "d00d8f2749eb77e1a50cddc313c455ad78c82d86f4aef9a09e4884e0a62ad29a",
}
ID = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")


def _load(name):
    data = files("astrally.surface").joinpath("data", name).read_bytes()
    if hashlib.sha256(data).hexdigest() != PIN[name]:
        raise ValueError(f"catalog digest differs from the reviewed v1 attachment: {name}")
    return json.loads(data)


def atlas():
    return _load("atlas.v1.json")


def pixar():
    return _load("pixar.v1.json")


def templates(category=None):
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"unknown surface category: {category}")
    return [t for t in atlas()["templates"] if category in (None, t["category"])]


def get(key):
    for t in templates():
        if t["id"] == key:
            return t
    raise ValueError(f"unknown surface template: {key}")


def profile(key):
    for p in pixar()["profiles"]:
        if p["id"] == key:
            return p
    raise ValueError(f"unknown Pixar research profile: {key}")


def srgb_linear(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError("expected #RRGGBB sRGB color")
    x = [v / 255 for v in bytes.fromhex(value[1:])]
    return [y / 12.92 if y <= 0.04045 else ((y + 0.055) / 1.055) ** 2.4 for y in x]


def _index(entries, name):
    names = [e["id"] for e in entries]
    if len(names) != len(set(names)) or not all(
        isinstance(n, str) and ID.fullmatch(n.lower()) for n in names
    ):
        raise ValueError(f"invalid or duplicate {name} IDs")
    return {e["id"]: e for e in entries}


def validate(source=None, research=None):
    d = atlas() if source is None else source
    p = pixar() if research is None else research
    if d["schema_version"] != "1.0.0" or p["schema_version"] != "1.0":
        raise ValueError("expected the v1 atlas and Pixar addition")
    byid = _index(d["templates"], "template")
    refs = _index(d["sources"], "reference")
    px = _index(p["sources"], "Pixar reference")
    prof = _index(p["profiles"], "Pixar profile")
    for id_, t in byid.items():
        if t["category"] not in CATEGORIES or not set(t["sources"]) <= refs.keys():
            raise ValueError(f"unknown category or source on {id_}")
        if t["category"] == "material":
            seed = t["parameters"]
            linear = srgb_linear(seed["base_color_srgb"])
            supplied = seed["base_color_linear"]
            if len(supplied) != 3 or any(
                not math.isclose(x, y, abs_tol=1e-6) for x, y in zip(linear, supplied, strict=True)
            ):
                raise ValueError(f"color space mismatch: {id_}")
        elif t["category"] == "garment" and (
            not t["parts"]
            or not t["material_ids"]
            or any(byid.get(m, {}).get("category") != "material" for m in t["material_ids"])
        ):
            raise ValueError(f"invalid garment parts or material refs: {id_}")
    if any(not set(q["source_ids"]) <= px.keys() for q in prof.values()):
        raise ValueError("unknown Pixar research citation")
    counts = {c: sum(t["category"] == c for t in byid.values()) for c in CATEGORIES}
    return {"templates": counts, "research_profiles": len(prof), "citations": len(refs) + len(px)}


def runtime_parameters(params):
    """SI view at boundary; source numbers remain exact and traceable."""
    result = copy.deepcopy(params)
    for k, v in params.items():
        if k.endswith("_mm") and isinstance(v, (int, float)) and not isinstance(v, bool):
            result[k[:-3] + "_m"] = v * 0.001
        elif k == "density_curves_cm2" and isinstance(v, (int, float)):
            result["density_curves_m2"] = v * 10000
        elif k == "layers" and isinstance(v, list):
            result[k] = [runtime_parameters(row) for row in v]
    if isinstance(params.get("diameter_mm"), (int, float)):
        result["root_radius_m"] = params["diameter_mm"] * 0.0005
    return result


def _overrides(seed, patch):
    if (
        not isinstance(patch, dict)
        or not patch.keys() <= seed.keys()
        or "base_color_linear" in patch
    ):
        raise ValueError("override existing parameters only; derive linear RGB from sRGB")
    adjusted = copy.deepcopy(seed)
    for key, value in patch.items():
        old = seed[key]
        # Structured arrays/strings are a separate design revision, not unchecked overrides.
        if not isinstance(value, (int, float, bool, str)) or (
            isinstance(old, (list, dict))
            or (type(old) is bool and type(value) is not bool)
            or (type(old) is str and type(value) is not str)
            or (type(old) in (int, float) and type(value) not in (int, float))
            or (type(old) is int and type(value) is not int)
            or (old is None and type(value) not in (int, float))
        ):
            raise ValueError(f"invalid override type: {key}")
        if type(value) in (int, float):
            if not math.isfinite(value) or (key.endswith(("_mm", "_cm2")) and value < 0):
                raise ValueError(f"invalid physical value: {key}")
            if (
                key.endswith("_artist")
                or key
                in {
                    "metallic",
                    "sheen_weight",
                    "roughness",
                    "coat_weight",
                    "radial_roughness",
                    "coat_roughness",
                    "sheen_roughness",
                    "clump",
                    "curl",
                    "frizz",
                    "tip_radius_ratio",
                }
            ) and not 0 <= value <= 1:
                raise ValueError(f"normalized parameter out of range: {key}")
        adjusted[key] = value
    if "base_color_srgb" in patch:
        adjusted["base_color_linear"] = srgb_linear(patch["base_color_srgb"])
    return adjusted


def resolve_path(root, local, digest):
    path = Path(local)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("reference must be inside the brief directory")
    target = root / path
    if not target.resolve().is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError(f"missing or escaping reference: {local}")
    if not re.fullmatch("[0-9a-f]{64}", digest) or sha256(target) != digest:
        raise ValueError(f"reference digest mismatch: {local}")
    return target


def plan(brief: Path) -> dict:
    data = read_json(brief)
    if set(data) != {"version", "request", "references", "layers", "research_profiles"}:
        raise ValueError("unexpected brief keys; use surface brief-example")
    if (
        data["version"] != "astrally.surface-brief/1"
        or not isinstance(data["request"], str)
        or not data["request"].strip()
    ):
        raise ValueError("expected a versioned brief and an original request")
    if (
        not isinstance(data["references"], list)
        or not isinstance(data["layers"], list)
        or not data["layers"]
    ):
        raise ValueError("expected reference list and at least one requested layer")
    if not isinstance(data["research_profiles"], list):
        raise ValueError("research_profiles must be a list of profile IDs")
    if len(data["layers"]) > 128 or len(data["references"]) > 64:
        raise ValueError("brief exceeds 128 layers or 64 references")
    for ref in data["references"]:
        if (
            not isinstance(ref, dict)
            or set(ref) != {"file", "sha256", "view"}
            or ref["view"] not in ("front", "back", "left", "right", "three_quarter", "detail")
        ):
            raise ValueError("reference needs file, sha256 and known view")
        resolve_path(brief.parent, ref["file"], ref["sha256"])
    seen = set()
    resolved = []
    for item in data["layers"]:
        if not isinstance(item, dict) or set(item) != {"id", "template", "role", "overrides"}:
            raise ValueError("layer needs id, template, role and overrides")
        if not isinstance(item["id"], str) or not ID.fullmatch(item["id"]) or item["id"] in seen:
            raise ValueError("invalid or duplicate layer ID")
        if not isinstance(item["role"], str) or not item["role"].strip():
            raise ValueError("empty layer role")
        seen.add(item["id"])
        t = get(item["template"])
        values = _overrides(t["parameters"], item["overrides"])
        resolved.append(
            {
                **item,
                "category": t["category"],
                "parameters_original_units": values,
                "parameters_si": runtime_parameters(values),
                "construction": t["construction"],
                "known_failure": t["failure"],
                "source_ids": t["sources"],
                "material_candidates": t.get("material_ids", []),
                "source_evidence": t["evidence"],
            }
        )
    profiles = [profile(q) for q in data["research_profiles"]]
    return {
        "version": "astrally.surface-handoff/1",
        "agent_context": agent_context(),
        "brief_sha256": fingerprint(data),
        "catalog_pins": PIN.copy(),
        "request": data["request"],
        "references": data["references"],
        "layers": resolved,
        "research_profiles": profiles,
        "approved": False,
        "checks": {
            "reference_views": sorted({r["view"] for r in data["references"]}),
            "needs_reference": not data["references"],
            "required": [
                "matched camera/light",
                "independent silhouette and optical review",
                "visible collisions and seam continuity",
            ],
            "limitations": [
                "catalog values are artist seeds; no measured material or hidden anatomy",
                "this handoff is not a built character or an artistic approval",
            ],
        },
    }


def example():
    return {
        "version": "astrally.surface-brief/1",
        "request": "Build an original soft silk study.",
        "references": [],
        "layers": [
            {"id": "clothing", "role": "Outer wrap", "template": "kimono", "overrides": {}},
            {
                "id": "fabric",
                "role": "Outer silk",
                "template": "silk_satin",
                "overrides": {"base_color_srgb": "#8476af"},
            },
            {
                "id": "groom",
                "role": "Crown waves",
                "template": "wavy",
                "overrides": {"length_mm": 180.0},
            },
        ],
        "research_profiles": ["hierarchical_groom", "fiber_bsdf"],
    }
