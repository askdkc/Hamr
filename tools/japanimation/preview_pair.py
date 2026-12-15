"""Export the exact 60 Hz subset of a verified 120 Hz character preview."""

import argparse
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.direct.backends import save
from astrally.direct.timeline import Timeline
from astrally.movie.project import read_json, sha256


def export(source, out):
    if out.exists() or out.is_symlink():
        raise FileExistsError("Choose a fresh destination")
    path = source / "report.json"
    digest = sha256(path)
    report = read_json(path)
    clock = report["clock"]
    if (
        report["version"] != "astrally.continuous/4-fields"
        or report["diagnostics"]
        or clock["output_fps"] != 120
    ):
        raise ValueError("Expected a 120 Hz frames-only registered take")

    def cadence(rate):
        return Timeline(clock["source_fps"], rate, clock["source_start"], clock["source_end"])

    src = cadence(120)
    dst = cadence(60)
    if src.info() != clock or [row["tick_120"] for row in report["frames"]] != list(src.frames):
        raise ValueError("Invalid source timeline")
    if len(src.frames) != 2 * len(dst.frames):
        raise ValueError("Unequal shot durations")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)
        (folder / "frames").mkdir()
        shutil.copyfile(source / "strokes.json", folder / "strokes.json")
        if sha256(folder / "strokes.json") != report["graph_sha256"]:
            raise ValueError("Changed stroke graph")
        rows = []
        for frame, row in zip(dst.frames, report["frames"][::2], strict=True):
            if row["frame"] != 2 * frame or row["missing"] or row["minimum_area2"] <= 0:
                raise ValueError("Invalid frame")
            original = source / "frames" / f"frame-{2 * frame:06d}.png"
            target = folder / "frames" / f"frame-{frame:06d}.png"
            if original.is_symlink():
                raise ValueError("Linked frame")
            shutil.copyfile(original, target)
            if sha256(target) != row["sha256"]:
                raise ValueError("Changed frame")
            rows.append(dict(row, frame=frame))
        report.update(
            clock=dst.info(),
            frames=rows,
            source_report_sha256=digest,
            timings="Source 120 Hz render. No additional drawing pass.",
            review="pending",
        )
        report["source_elapsed_s"] = report.pop("elapsed_s")
        save(folder / "report.json", report)
        if sha256(path) != digest or out.exists() or out.is_symlink():
            raise ValueError("Source changed or destination appeared")
        os.rename(folder, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    export(args.source, args.out)
