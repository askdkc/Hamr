"""Adapt surface-atlas garment *recipes* to the reference-locked costume consumer."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal

from pydantic import Field

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.costume.schema import Anchor, Brief, Construction, Frame, Label, Part, View, load
from astrally.movie.project import Name, Record, read_json, sha256

from .catalog import get
from .materials import finish_for, recipe

# source part order is intentional and checked instead of inferred from Japanese labels.
# id: subtype: side: layer: material, optionally category. Skin/armature anchor
# vertices, fitted geometry, UV scales, seam pairs and visibility must be supplied later.
SLOTS = {
    "kimono": (
        "body-panels:panel:B:2:silk_crepe overlap:panel:L:3:silk_crepe "
        "collar:collar:C:4:silk_crepe sleeves:sleeve:B:2:silk_crepe "
        "obi:sash:C:5:silk_crepe lining:lining:B:1:cotton"
    ),
    "furisode": (
        "body-panels:panel:B:2:silk_satin overlap:panel:L:3:silk_satin "
        "collar:collar:C:4:silk_satin long-sleeves:sleeve:B:2:silk_satin "
        "obi:sash:C:5:brocade obiage:sash:C:6:silk_satin obijime:cord:C:7:brocade:strap"
    ),
    "yukata": (
        "body-panels:panel:B:1:cotton overlap:panel:L:2:cotton collar:collar:C:3:cotton "
        "sleeves:sleeve:B:1:cotton obi:sash:C:4:cotton"
    ),
    "hakama": (
        "front-back:panel:B:1:wool pleats:panel:B:1:wool "
        "ties:band:C:3:cotton:strap back-support:waistband:C:2:cotton"
    ),
    "qipao": (
        "body-panels:panel:B:1:silk_satin standing-collar:collar:C:2:silk_satin "
        "asymmetric-opening:panel:C:2:silk_satin frog-closures:button:C:3:brocade:ornament "
        "slit-facings:panel:B:2:brocade sleeves:sleeve:B:1:silk_satin"
    ),
    "qipao_long": (
        "long-body-panels:panel:B:1:silk_crepe standing-collar:collar:C:2:silk_crepe "
        "long-sleeves:sleeve:B:1:silk_crepe slit-facings:panel:B:2:brocade "
        "frog-closures:button:C:3:brocade:ornament"
    ),
    "onepiece_swim": (
        "front-panel:panel:C:2:lycra_matte back-panel:panel:C:2:lycra_matte "
        "lining:lining:C:1:lycra_matte shoulder-panels:panel:B:2:lycra_matte "
        "leg-bindings:band:B:3:lycra_matte:strap neckline:collar:C:3:lycra_matte"
    ),
    "bikini": (
        "top-panels:bodice:B:2:lycra_shiny straps:band:B:3:lycra_shiny:strap "
        "underband:band:C:3:lycra_shiny:strap bottom-panels:panel:C:2:lycra_shiny "
        "lining:lining:C:1:lycra_shiny"
    ),
    "rashguard": (
        "body-panels:panel:B:1:lycra_matte sleeves:sleeve:B:1:lycra_matte "
        "collar:collar:C:2:lycra_matte trousers:trousers:B:1:lycra_matte "
        "zipper:cord:C:2:lycra_matte:strap"
    ),
    "leotard": (
        "body-panels:bodice:B:2:lycra_matte arms-or-straps:panel:B:2:lycra_matte "
        "leg-bindings:band:B:3:lycra_matte:strap collar:collar:C:3:lycra_matte "
        "lining:lining:C:1:jersey"
    ),
    "gym_leotard": (
        "body-panels:bodice:B:1:lycra_shiny sleeves:sleeve:B:1:lycra_shiny "
        "contrast-panels:panel:B:1:lycra_shiny leg-bindings:band:B:2:lycra_shiny:strap"
    ),
    "bodysuit": (
        "torso:bodice:C:1:lycra_matte arms:sleeve:B:1:lycra_matte "
        "legs:trousers:B:1:lycra_matte gusset:panel:C:1:lycra_matte "
        "back-facing:panel:C:2:lycra_shiny"
    ),
    "latex_suit": (
        "torso:bodice:C:1:latex_polished sleeves:sleeve:B:1:latex_polished "
        "legs:trousers:B:1:latex_polished bonded-seams:stitch:C:2:latex_polished:ornament "
        "zipper:cord:C:2:latex_polished:strap"
    ),
    "wetsuit": (
        "torso:bodice:C:1:neoprene sleeves:sleeve:B:1:neoprene legs:trousers:B:1:neoprene "
        "knee-panels:panel:B:2:neoprene zipper:cord:C:2:neoprene:strap"
    ),
    "shirt": (
        "body-panels:panel:B:1:cotton sleeves:sleeve:B:1:cotton collar:collar:C:2:linen "
        "cuffs:band:B:2:linen:strap placket:panel:C:2:linen"
    ),
    "satin_gown": (
        "bodice:bodice:C:2:silk_satin skirt:skirt:C:2:silk_satin "
        "lining:lining:C:1:silk_satin darts:stitch:C:2:silk_satin:ornament hem:panel:C:2:silk_satin"
    ),
    "fur_coat": (
        "body-panels:coat:B:2:wool collar:collar:C:3:wool sleeves:sleeve:B:2:wool "
        "lining:lining:C:1:wool fur-trim:panel:B:4:leather"
    ),
    "plate_full": (
        "helmet:shell:C:3:steel:plate gorget:shell:C:3:steel:plate "
        "breastplate:shell:C:3:steel:plate backplate:shell:C:3:steel:plate "
        "pauldrons:pauldron:B:4:steel:plate upper-arms:shell:B:3:steel:plate "
        "elbows:joint:B:4:steel:plate forearms:shell:B:3:steel:plate "
        "gauntlets:shell:B:3:steel:plate waist:shell:C:4:steel:plate "
        "thighs:shell:B:3:steel:plate knees:joint:B:4:steel:plate shins:shell:B:3:steel:plate "
        "sabatons:shell:B:3:steel:plate underlayer:underlay:C:1:wool mail:underlay:C:2:steel"
    ),
    "samurai": (
        "helmet:shell:C:3:painted_armor:plate cuirass:shell:C:3:painted_armor:plate "
        "waist-lames:shell:B:4:painted_armor:plate shoulder-lames:pauldron:B:4:painted_armor:plate "
        "gauntlets:shell:B:3:steel:plate thigh-lames:shell:B:3:painted_armor:plate "
        "shins:shell:B:3:steel:plate lacing:cord:B:5:brocade:strap underlayer:underlay:C:1:brocade"
    ),
    "fantasy_knight": (
        "cuirass:shell:C:3:steel:plate shoulders:pauldron:B:4:steel:plate "
        "arms:shell:B:3:steel:plate gauntlets:shell:B:3:steel:plate "
        "waist:shell:C:4:steel:plate legs:shell:B:3:steel:plate trim:trim:C:5:brushed_steel:plate "
        "cape:cape:C:2:wool"
    ),
    "sci_fi_full": (
        "helmet:shell:C:3:painted_armor:plate cuirass:shell:C:3:painted_armor:plate "
        "abdomen:joint:C:3:carbon:plate shoulders:pauldron:B:4:painted_armor:plate "
        "upper-arms:shell:B:3:painted_armor:plate forearms:shell:B:3:carbon:plate "
        "hand-plates:shell:B:3:carbon:plate pelvis:shell:C:3:painted_armor:plate "
        "thighs:shell:B:3:painted_armor:plate knees:joint:B:4:carbon:plate "
        "shins:shell:B:3:painted_armor:plate boots:shell:B:3:painted_armor:plate "
        "joint-undergarment:underlay:C:1:rubber_joint"
    ),
    "powered_exo": (
        "torso-frame:shell:C:2:brushed_steel:plate shoulders:pauldron:B:3:brushed_steel:plate "
        "hip-links:joint:B:2:brushed_steel:plate thigh-links:joint:B:2:brushed_steel:plate "
        "knees:joint:B:3:brushed_steel:plate shins:shell:B:2:brushed_steel:plate "
        "foot-plates:shell:B:2:brushed_steel:plate fairings:shell:B:4:painted_armor:plate "
        "innersuit:underlay:C:1:rubber_joint"
    ),
    "light_armor": (
        "breastguard:shell:C:2:painted_armor:plate shoulders:pauldron:B:3:painted_armor:plate "
        "forearms:shell:B:2:painted_armor:plate knees:joint:B:3:painted_armor:plate "
        "belt:belt:C:3:leather:strap underlayer:underlay:C:1:jersey"
    ),
}

SIDES = {"B": "bilateral", "C": "center", "L": "left", "R": "right"}
POSES = {"arms_up", "elbow_90", "knee_90", "walk", "sit"}
VIEWS = {"front", "back", "left", "right", "three_quarter"}


def _requirements(source: dict) -> dict:
    inputs = source["parameters"]
    checks = []
    if inputs.get("overlap"):
        checks.extend(
            (
                "pin wearer-left panel over wearer-right at front crossing",
                "show front collar and underlayer ownership separately",
            )
        )
    if inputs.get("obi_anchor"):
        checks.append("test obi waist anchor independently of the hanging panels")
    if inputs.get("sleeve_independent"):
        checks.append("test sleeve separation from body at arms-up and walking poses")
    if inputs.get("side_slits"):
        checks.append(f"register {inputs['side_slits']} negative-space side slits in holdout views")
    if inputs.get("standing_collar"):
        checks.append("register collar rim and neck clearance")
    if inputs.get("asymmetric_closure"):
        checks.append("register closure on the observed side; never mirror an unseen fastener")
    if inputs.get("rigid_parts"):
        checks.extend(
            (
                "partition rigid plates, opaque underlayer and articulated joints",
                "test joint gaps and panel overlaps before shading",
            )
        )
    if source["id"] == "fur_coat":
        checks.append("attach fur_trim groom to leather trim substrate; do not paint over cloth")
    if source["id"] == "fantasy_knight":
        checks.append(
            "register the soft cape; determine a hidden liner or body proxy independently"
        )
    if inputs["fit_mode"] == "negative_ease_fit":
        checks.append(
            "measure two directions of stretch; negative ease is not observed deformation"
        )
    return {
        "fit_mode": inputs["fit_mode"],
        "ease_fraction_u": inputs["ease_fraction_u"],
        "collision_seed_mm": inputs["collision_margin_mm"],
        "required_views": inputs["required_views"],
        "joint_tests": inputs["joint_test"],
        "checks": checks,
    }


def construction_plan(template_id: str, *, parameters: dict | None = None) -> dict:
    source = get(template_id)
    if source["category"] != "garment":
        raise ValueError(f"not a garment template: {template_id}")
    if template_id not in SLOTS:
        raise ValueError(f"garment master lacks construction slots: {template_id}")
    inputs = source["parameters"]
    if parameters is not None:
        if parameters.keys() != inputs.keys():
            raise ValueError("garment overrides must preserve the complete parameter schema")
        policy = {
            "ease_fraction_u": (-0.4, 0.4),
            "collision_margin_mm": (0, 100),
            "panel_bevel_mm": (0, 30),
            "panel_clearance_mm": (0, 100),
            "overlap_mm": (0, 150),
        }
        for key, initial in inputs.items():
            tuned = parameters[key]
            if tuned == initial:
                continue
            if key not in policy or initial is None:
                raise ValueError(f"{key}: structural change requires an independent master")
            lo, hi = policy[key]
            if type(tuned) not in (float, int) or not math.isfinite(tuned) or not lo <= tuned <= hi:
                raise ValueError(f"{key}: expected finite value in [{lo}, {hi}]")
            if key == "ease_fraction_u" and (initial < 0) != (tuned < 0):
                raise ValueError("cannot change the sign of the master ease")
        inputs = parameters
    slots = []
    names = source["parts"]
    for index, (token, name) in enumerate(
        zip(SLOTS[template_id].split(), names, strict=True), start=1
    ):
        part_id, subtype, side, layer, material, *cat = token.split(":")
        family = get(material)
        if family["category"] != "material":
            raise ValueError(f"{part_id}: invalid catalog material {material}")
        category = cat[0] if cat else "garment"
        finish = finish_for(material)
        slots.append(
            {
                "id": part_id,
                "mask_label": index,
                "source_label": name,
                "category": category,
                "subtype": subtype,
                "side": SIDES[side],
                "layer": int(layer),
                "material_id": material,
                "blender_material": f"Astrally::{material}",
                "finish": finish,
                "binding": "rigid" if category == "plate" else "soft",
                "material_assignment": (
                    "seed_assignment" if material in source["material_ids"] else "additional_seed"
                ),
            }
        )
    return {
        "version": "astrally.surface-garment-construction/1",
        "id": template_id,
        "name": source["name"],
        "based_on": source,
        "slots": slots,
        "suggested_body_mask_label": 254,
        "requirements": _requirements({**source, "parameters": inputs}),
        "effective_parameters": inputs,
        "verified_fit": False,
        "geometry_generated": False,
        "manual": [
            "reference image and mask for each observed view, with true source registration",
            "independent scene objects, anchor vertices and fitted geometry",
            "pattern edges, seam vertex chains and closures reconstructed from actual references",
            "collision, motion, silhouette and art review",
        ],
    }


class Binding(Record):
    objects: list[Label] = Field(min_length=1, max_length=256)
    anchors: dict[Label, Anchor] = Field(default_factory=dict)
    binding: Literal["rigid", "soft", "fixed"] | None = None
    side: Literal["left", "right", "center", "bilateral"] | None = None
    material_id: Name | None = None
    construction: Construction | None = None
    min_gap_mm: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


class Fit(Record):
    """The observations required by the existing consumer; all data is supplied by the author."""

    version: Literal["astrally.surface-garment-fit/1"]
    producer: Label
    provenance: str = Field(min_length=4, max_length=900)
    midline_x_m: float = Field(default=0.0, ge=-1e5, le=1e5, allow_inf_nan=False)
    overall_iou: float = Field(default=0.97, ge=0, le=1, allow_inf_nan=False)
    body: Part
    bindings: dict[Name, Binding]
    poses: list[Frame] = Field(min_length=2, max_length=128)
    views: list[View] = Field(min_length=1, max_length=32)
    view_roles: dict[Literal["front", "back", "left", "right", "three_quarter"], Name] = Field(
        default_factory=dict
    )
    motion_frames: dict[Literal["arms_up", "elbow_90", "knee_90", "walk", "sit"], Frame] = Field(
        default_factory=dict
    )
    panels: list[dict] = Field(default_factory=list, max_length=256)
    seams: list[dict] = Field(default_factory=list, max_length=512)


def assemble(template_id: str, raw: dict, *, strict_coverage: bool = False) -> tuple[Brief, dict]:
    spec = construction_plan(template_id)
    fit = Fit.model_validate(raw)
    if fit.body.category != "body":
        raise ValueError("body must be a registered body/proxy Part")
    ids = {s["id"] for s in spec["slots"]}
    if set(fit.bindings) != ids:
        raise ValueError(
            f"slot bindings differ: missing={sorted(ids - fit.bindings.keys())}, "
            f"extra={sorted(fit.bindings.keys() - ids)}"
        )
    if not set(fit.view_roles.values()) <= {v.id for v in fit.views}:
        raise ValueError("view role points to an unregistered view")
    if not set(fit.motion_frames.values()) <= set(fit.poses):
        raise ValueError("motion role points to an unregistered frame")
    # Declaring one camera or pose under multiple names does not fulfill the coverage.
    if len(set(fit.view_roles.values())) != len(fit.view_roles):
        raise ValueError("view roles reuse a view")
    if len(set(fit.motion_frames.values())) != len(fit.motion_frames):
        raise ValueError("motion roles reuse a frame")
    checked = {
        "missing_view_roles": sorted(VIEWS - fit.view_roles.keys()),
        "missing_motion_roles": sorted(POSES - fit.motion_frames.keys()),
    }
    if strict_coverage and any(checked.values()):
        raise ValueError(f"incomplete declared coverage: {checked}")
    if fit.body.label in {s["mask_label"] for s in spec["slots"]}:
        raise ValueError("body mask label conflicts with a garment slot; use 254")
    parts = [fit.body]
    for s in spec["slots"]:
        chosen = fit.bindings[s["id"]]
        material = chosen.material_id or s["material_id"]
        if get(material)["category"] != "material":
            raise ValueError(f"{s['id']}: not a material template: {material}")
        if s["category"] == "plate" and chosen.binding not in (None, "rigid"):
            raise ValueError(f"{s['id']}: plate requires rigid binding")
        pieces = chosen.objects
        parts.append(
            Part(
                id=s["id"],
                label=s["mask_label"],
                category=s["category"],
                subtype=s["subtype"],
                side=chosen.side or s["side"],
                layer=s["layer"],
                count=len(pieces),
                material=f"Astrally::{material}",
                finish=finish_for(material),
                objects=pieces,
                binding=chosen.binding or s["binding"],
                anchors=chosen.anchors,
                min_gap_mm=(
                    spec["requirements"]["collision_seed_mm"]
                    if chosen.min_gap_mm is None
                    else chosen.min_gap_mm
                ),
                construction=chosen.construction,
                intent=f"{s['source_label']}。{spec['based_on']['construction']}",
            )
        )
        if material != s["material_id"]:
            s["bound_material_id"] = material
    if strict_coverage and spec["based_on"]["parameters"].get("overlap"):
        front = next(v for v in fit.views if v.id == fit.view_roles["front"])
        if not any(x.front == "overlap" and x.back == "body-panels" for x in front.crossings):
            raise ValueError(
                "register a front crossing for left overlap over underlying body panels"
            )
    brief = Brief.model_validate(
        {
            "version": "astrally.costume/1",
            "producer": fit.producer,
            "provenance": fit.provenance,
            "overall_iou": fit.overall_iou,
            "midline_x_m": fit.midline_x_m,
            "poses": fit.poses,
            "parts": [p.model_dump() for p in parts],
            "views": [v.model_dump() for v in fit.views],
            "panels": fit.panels,
            "seams": fit.seams,
        }
    )
    return brief, checked


def write_brief(brief: Brief, output: Path) -> str:
    """Verify image pins and indexed masks before installing a fresh native brief."""
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"choose a fresh brief path: {output}")
    # Use the same directory as output so the real consumer resolves all relative images
    # identically. A cross-directory move would make a formerly validated brief stale.
    staged = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", dir=output.parent, encoding="utf-8", delete=False
        ) as temp:
            staged = Path(temp.name)
            json.dump(brief.model_dump(), temp, ensure_ascii=False, indent=2, allow_nan=False)
            temp.write("\n")
        _, pin, _ = load(staged)
        os.link(staged, output)
        return pin
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def style(brief: Path, scene: Path, out: Path, blender: str | None = None) -> dict:
    spec, pin, _ = load(brief)
    scene = scene.resolve(strict=True)
    if scene.suffix.lower() != ".blend" or not scene.is_file():
        raise ValueError("expected one saved Blender scene")
    source = sha256(scene)
    rows, materials = [], {}
    for p in spec.parts:
        if p.category == "body":
            continue
        if not p.material.startswith("Astrally::"):
            raise ValueError(f"{p.id}: expected an atlas-bound material in this brief")
        ident = p.material.removeprefix("Astrally::")
        if ident not in materials:
            materials[ident] = recipe(get(ident))
        if p.finish != finish_for(ident):
            raise ValueError(f"{p.id}: brief finish conflicts with {ident}")
        rows.extend(
            {
                "owner": p.id,
                "object": o,
                "material": p.material,
                "finish": p.finish,
                "uv_required": p.uv_required,
                "repeat_mm": p.repeat_mm,
            }
            for o in p.objects
        )
    out = out.absolute()
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"choose a fresh output directory: {out}")
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".garment-style-") as tmp:
        work = Path(tmp)
        request = work / "request.json"
        request.write_text(
            json.dumps(
                {
                    "source": str(scene),
                    "objects": rows,
                    "records": list(materials.values()),
                },
                ensure_ascii=False,
                allow_nan=False,
            ),
            encoding="utf-8",
        )
        cmd = [
            resolve_blender(blender),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "-t",
            "2",
            "--python-exit-code",
            "1",
            *blender_worker(
                Path(__file__).with_name("garments_blender.py"),
                str(request),
            ),
        ]
        with (work / "blender.log").open("x") as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=240)
        if proc.returncode:
            tail = (work / "blender.log").read_text(errors="replace")[-3000:]
            raise ValueError(f"Blender garment handoff failed: {tail}")
        if sha256(scene) != source or load(brief)[1] != pin:
            raise ValueError("source scene or reference lock changed")
        report = read_json(work / "style-evidence.json")
        if not report["reopened"] or len(report["applied"]) != len(rows):
            raise ValueError("garment reopen evidence is incomplete")
        result = {
            **report,
            "path": str(out / "costume-styled.blend"),
            "source_sha256": source,
            "brief_sha256": pin,
            "styled_sha256": sha256(work / "costume-styled.blend"),
            "geometry_generated": False,
            "visual_fidelity_verified": False,
        }
        (work / "style-evidence.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
        )
        request.unlink()
        installed = []
        out.mkdir()
        try:
            for item in sorted(work.iterdir()):
                target = out / item.name
                os.link(item, target)
                installed.append(target)
        except OSError:
            for target in installed:
                target.unlink(missing_ok=True)
            with suppress(OSError):
                out.rmdir()  # Refuse to remove unrelated files written by another process.
            raise
    return result


def style_main(args) -> int:
    try:
        result = style(args.brief, args.scene, args.output, args.blender)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


def register(ops):
    cli = ops.add_parser("garment", help="Compile a catalog construction template to costume work")
    cli.add_argument("template", help="Atlas garment template ID, e.g. kimono or plate_full")
    cli.add_argument("--fit", type=Path, help="Author bindings, pose and observation manifest")
    cli.add_argument(
        "-o", "--output", type=Path, help="Fresh native brief beside its pinned images"
    )
    cli.add_argument("--strict-coverage", action="store_true", help="Require all named views/poses")
    cli.set_defaults(func=main)
    apply = ops.add_parser("garment-style", help="Bind every atlas material to an authored costume")
    apply.add_argument("brief", type=Path, help="Verified native brief from garment --fit")
    apply.add_argument("--scene", type=Path, required=True)
    apply.add_argument("-o", "--output", type=Path, required=True)
    apply.add_argument("--blender", help="Blender executable or .app path")
    apply.set_defaults(func=style_main)


def main(args) -> int:
    try:
        if args.fit is None:
            if args.output is not None or args.strict_coverage:
                raise ValueError("--output and --strict-coverage require --fit")
            result = construction_plan(args.template)
            result["fit_schema"] = Fit.model_json_schema()
        else:
            if args.output is None:
                raise ValueError("--fit requires --output beside the pinned images")
            if args.fit.stat().st_size > 8_000_000:
                raise ValueError("fitting manifest too large")
            raw = read_json(args.fit)
            spec, coverage = assemble(args.template, raw, strict_coverage=args.strict_coverage)
            pin = write_brief(spec, args.output)
            result = {
                "brief": str(args.output.absolute()),
                "pin": pin,
                "parts": len(spec.parts),
                "coverage": coverage,
                "geometry_generated": False,
                "reference_integrity_verified": True,
                "visual_fidelity_verified": False,
            }
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0
