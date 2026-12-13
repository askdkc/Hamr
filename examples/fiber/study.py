"""Rebuild the editable, synthetic Astrally fibre diagnostics in a fresh directory."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def study(out, render=False):
    out.mkdir(parents=True, exist_ok=False)
    guide = Path(__file__).with_name("parting.json")
    outputs = {}

    def surface(label, *argv):
        cmd = [sys.executable, "-m", "hamr.cli", "surface", *map(str, argv)]
        outputs[label] = json.loads(subprocess.check_output(cmd, text=True))

    pattern = out / "pattern"
    cloth = out / "cloth"
    groom = out / "groom"
    hair = out / "hair"
    surface("pattern", "fiber", "init", pattern)
    surface("openpbr", "master", "mtlx", pattern / "master.json", out / "satin.mtlx")
    surface("panel", "fiber", "build", pattern, cloth, "--lod", "macro")
    surface(
        "verification",
        "fiber",
        "verify",
        cloth,
        "--source",
        pattern,
        "--pin",
        outputs["panel"]["receipt_sha256"],
    )
    surface(
        "groom",
        "groom",
        "generate",
        groom,
        "--template",
        "wavy",
        "--guides",
        guide,
        "--sim-guides",
        120,
        "--strands",
        4800,
    )
    surface(
        "hair", "groom", "blender", groom, hair, "--model", "HUANG", "--projected-widths", 120, 530
    )
    surface(
        "dynamics",
        "motion",
        "simulate",
        groom,
        out / "motion",
        "--frames",
        12,
        "--substeps",
        10,
        "--iterations",
        16,
        "--rest-strength",
        0.85,
        "--damping",
        0.15,
        "--guides-only",
    )
    surface(
        "motion_blend",
        "groom",
        "blender",
        groom,
        out / "motion-blend",
        "--model",
        "HUANG",
        "--motion",
        out / "motion",
    )
    if render:
        for name, scene in (("cloth", cloth / "panel.blend"), ("hair", hair / "groom.blend")):
            folder = out / (name + "-lights")
            surface(name + "_lights", "fiber", "inspect", scene, folder, "--samples", 192)
            surface(name + "_verify", "fiber", "verify", folder, "--source", scene)
    (out / "study.json").write_text(json.dumps(outputs, indent=2, ensure_ascii=False) + "\n")
    print(out / "study.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--render", action="store_true", help="Add 12 Cycles Metal test exposures")
    args = parser.parse_args()
    study(args.out, args.render)
