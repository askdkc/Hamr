"""Build a technical turn test and compare cold vs cached camera revisions."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from astrally.direct import cli, world
from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256
from astrally.surface import groom_ir, hair_cloth


def fixture(root: Path, refine: bool) -> None:
    root.mkdir(parents=True, exist_ok=False)
    profile = groom_ir.normalize_profile(dict(guide_points=8, length_mm=160, curl=0.25))
    packet = groom_ir.generate(profile, styles=4, simulations=12, strands=120)
    groom_ir.write_packet(root / "locks.astrgroom", packet)
    panel = hair_cloth.demo_panel(packet)
    for vertex in panel["vertices_m"]:
        vertex[1] += 0.12
    save(root / "panel.json", panel)

    def track(*points):
        return [dict(frame=f, value=v) for f, v in points]

    move = track((0, -0.16), (29, 0.16))
    shot = dict(
        intent="走る学生が呼び声に気づく。視線を先行させ、首が止まった後に毛先を収める。",
        fps=60,
        start=0,
        endExclusive=30,
        size=[960, 540],
        wind=[-1.0, 0, -0.4],
        nodes=dict(
            body=dict(position=[move, track((0, 1.45), (14, 1.48), (29, 1.45)), 0]),
            head=dict(parent="body", position=[0, 0.12, 0], yaw=track((4, 55), (22, -55))),
            gaze=dict(parent="head", position=[0, 0, 0.08]),
            foot=dict(position=[0, 0, 0]),
            mark=dict(position=[0, 0, 0]),
        ),
        contacts=[dict(joint="foot", target="mark", start=7, endExclusive=16, tolerance_m=0.001)],
        characters=dict(
            lead=dict(
                anchor="body",
                joints=["body", "head", "gaze", "foot"],
                surface=dict(head="head", body="body", groom="locks.astrgroom", cloth="panel.json"),
                cadence={"0": 3, "6": 2, "16": 1, "22": 2},
                accents=[
                    dict(
                        joint="gaze",
                        start=2,
                        endExclusive=5,
                        offset_px=[-8, 0],
                        reason="首より先に視線を送る",
                    )
                ],
            )
        ),
        events={"2": "呼び声", "7": "接地", "22": "振り向きの極"},
        camera=dict(name="Camera", position=[move, 1.51, 0.95], target=[move, 1.51, 0], lens_mm=45),
    )
    if refine:
        shot["characters"]["lead"]["surface"].update(substeps=8, iterations=12)
    save(root / "world.json", shot)
    shot["camera"]["position"] = [0.32, 1.56, 0.85]
    save(root / "reverse.json", shot)


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("out", type=Path)
    options.add_argument("--runs", type=int, default=3)
    options.add_argument("--device", choices=("cpu", "native", "metal"), default="cpu")
    options.add_argument("--refine", action="store_true", help="Use 8 substeps and 12 iterations")
    options.add_argument("--guides", action="store_true", help="Include writing the guide PNGs")
    args = options.parse_args()
    if args.runs < 1:
        options.error("Expected a positive run count")
    root = args.out
    fixture(root, args.refine)
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())

    def run(recipe, name, *extra):
        out = root / name
        if args.guides:
            extra = (*extra, "--guides")
        command = parser.parse_args(
            ["direct", "world", str(root / recipe), str(out), "--device", args.device, *extra]
        )
        start = perf_counter()
        result = world.command(command)
        elapsed = perf_counter() - start
        report = read_json(out / "report.json")
        hashes = [sha256(out / f"lead-{kind}.npy") for kind in ("state", "screen")]
        if args.guides:
            for row in report["frames"]:
                if sha256(out / "guides" / f"frame-{row['frame']:06d}.png") != row["guide_sha256"]:
                    raise RuntimeError("Guide image mismatch")
        return elapsed, result["reused"], [report["frames_sha256"], *hashes]

    _, _, seed = run("world.json", "seed")
    times = {"full": [], "reuse": []}
    for i in range(args.runs):
        outputs = {}
        for mode in ("full", "reuse") if i % 2 == 0 else ("reuse", "full"):
            extra = ["--reuse", str(root / "seed")] if mode == "reuse" else []
            seconds, reused, outputs[mode] = run("reverse.json", f"{mode}-{i}", *extra)
            if reused != (["lead"] if extra else []):
                raise RuntimeError("Unexpected cache decision")
            times[mode].append(seconds)
        if (
            outputs["full"] != outputs["reuse"]
            or seed[1] != outputs["full"][1]
            or seed[2] == outputs["full"][2]
        ):
            raise RuntimeError("Camera revision or cache parity failed")
    surface = read_json(root / "seed/report.json")["characters"]["lead"]["surface"]
    summary = dict(
        refined=args.refine,
        guides=args.guides,
        solver=surface["device"],
        max_arc_error=surface["max_arc_error"],
        max_edge_error=surface["max_edge_error"],
        verified_hashes=outputs["full"],
        device=args.device,
        fps=60,
        frames=30,
        seconds=times,
        median_speedup=median(times["full"]) / median(times["reuse"]),
        scope="world.command, including report, arrays and requested guides, excluding CLI startup",
    )
    save(root / "benchmark.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
