"""Direct GPU compositing and VideoToolbox timing, separate from the PNG reference check."""

import argparse
import json
import subprocess
from pathlib import Path
from time import perf_counter

import cv2
from motion_study import keys_for, pose_space
from study_material import Paint, combined, geometry

from astrally.direct.backends import save
from astrally.direct.field_motion import FieldSession, fields
from astrally.direct.fields import Fields, Mesh
from astrally.movie.project import sha256


def verify(path, count, rate):
    rows = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v",
                "-show_entries",
                "frame=pts_time,width,height",
                "-of",
                "json",
                path,
            ]
        )
    )["frames"]
    if len(rows) != count or any(
        (r["width"], r["height"]) != (1280, 720) or abs(float(r["pts_time"]) - i / rate) > 1e-6
        for i, r in enumerate(rows)
    ):
        raise ValueError("Incorrect video timestamps")
    return sha256(path)


def run(args):
    start = perf_counter()
    root = args.root.resolve()
    keys, pins, ids, hair, rows, master = keys_for(args, "run", False)
    folder = root / "rigs/run"
    mesh = Mesh(folder)
    if sha256(folder / "drivers.json") != mesh.meta["hashes"]["drivers.json"]:
        raise ValueError("Drivers changed")
    drivers = json.loads((folder / "drivers.json").read_text())
    painter = Paint(root / "study.dylib", hair)
    raster = Fields(mesh)
    ticks = range(2880, 2940, 2)
    session = FieldSession(args.library, args.model)
    sequence = fields(session, keys, ticks)
    measurement = dict(
        prepare_s=perf_counter() - start, field_s=0, projection_s=0, paint_s=0, submit_s=0
    )
    shot = root / "stream-run"
    if shot.exists():
        raise FileExistsError(shot)
    try:
        with subprocess.Popen(
            [root / "stream", shot, "60", "1440", "30", "raw"],
            cwd=root,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as encoder:
            try:
                for t in ticks:
                    key = next((k for k in keys if k.tick == t), None)
                    if key:
                        im = key.textures["all"][0]
                    else:
                        a = max((k for k in keys if k.tick < t), key=lambda k: k.tick)
                        b = min((k for k in keys if k.tick > t), key=lambda k: k.tick)
                        before = perf_counter()
                        when, batch = next(sequence)
                        if when != t:
                            raise ValueError("Field mismatch")
                        measurement["field_s"] += perf_counter() - before
                        before = perf_counter()
                        projected = geometry(raster, a.tick, b.tick, t)
                        measurement["projection_s"] += perf_counter() - before
                        before = perf_counter()
                        mix = combined(projected, batch[2])
                        u = (t - a.tick) / (b.tick - a.tick)
                        maps, _ = pose_space(
                            mix,
                            rows[t]["characters"][master.character]["drawing_px"],
                            drivers[t - mesh.start][".L"]["channels"],
                            4 * u * (1 - u),
                        )
                        im, _, _, _ = painter.render(a, b, *maps)
                        measurement["paint_s"] += perf_counter() - before
                    before = perf_counter()
                    encoder.stdin.write(memoryview(im).cast("B"))
                    measurement["submit_s"] += perf_counter() - before
            finally:
                encoder.stdin.close()
                before = perf_counter()
                messages = encoder.stderr.read().decode()
                if encoder.wait():
                    raise RuntimeError(messages)
                measurement.update(drain_s=perf_counter() - before, metal=messages)
    finally:
        session.close()
        raster.close()
    pins.verify()
    mesh.verify()
    measurement["wall_s"] = perf_counter() - start
    measurement["sha256"] = verify(shot / "video.mp4", 30, 60)
    measurement["scope"] = "30 run frames, existing geometry, no sound or diagnostic files"
    save(shot / "time.json", measurement)
    print(measurement)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "stage", "rigs", "model", "library"):
        parser.add_argument(arg, type=Path)
    cv2.setNumThreads(2)
    run(parser.parse_args())
