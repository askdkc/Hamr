"""Compile source-space facial deltas and unplaced emitters for the fixed R10 clock."""

import argparse
import ctypes as ct
import json
import tempfile
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

import metal

VERSION = "skychime-motion/1"


def dependencies(root):
    """Invalidate sampled motion on a change to the authoring inputs or their ABI."""
    files = [root / "src" / s for s in ("stage.py", "finish.py", "fx.cpp", "render.py")]
    files.extend((root / "face/face_plus.dylib", root.parent / "R09/shots.json"))
    files.extend(root.parent / f"R09/art/C{i:02}.png" for i in (3, 4, 5, 7, 13, 15, 16, 18))
    files.extend(
        metal.HERE / s for s in ("backend.mm", "motion.hpp", "effects.hpp", "metal.py", "run.py")
    )
    return [sha256(f.read_bytes()).hexdigest() for f in files]


def serialize(key, job):
    _, i, j, *_ = job
    size = key.lib.exportKey(key.handle, i, j, None)
    raw = ct.create_string_buffer(size)
    if key.lib.exportKey(key.handle, i, j, raw) != size:
        raise ValueError("Short animation record")
    return raw.raw


def compile_clip(f, lib, path):
    import run

    root = Path.cwd()
    sources = dependencies(root)
    keys = {}
    with ZipFile(path, "x") as z:
        for job in f.jobs("final"):
            frame = job[0]
            cue = run.cue(f, lib, job)
            blob = serialize(cue, job)
            titles = [(v.amount, v.mode) for v in cue.labels]
            z.writestr(str(frame), blob)
            keys[frame] = dict(job=job, titles=titles, sha256=sha256(blob).hexdigest())
        if sources != dependencies(root):
            raise RuntimeError("Animation inputs changed during import")
        z.writestr("manifest.json", json.dumps(dict(version=VERSION, sources=sources, keys=keys)))


class Clip:
    def __init__(self, path, root):
        self.path = str(path)
        with ZipFile(path) as z:
            header = json.loads(z.read("manifest.json"))
            if header["version"] != VERSION or header["sources"] != dependencies(root):
                raise ValueError("Motion inputs changed. Rebuild the motion clip.")
            self.data = {}
            for frame, key in header["keys"].items():
                blob = z.read(frame)
                if sha256(blob).hexdigest() != key["sha256"]:
                    raise ValueError(f"Damaged motion key {frame}")
                self.data[int(frame)] = (key, blob)

    def load(self, f, lib, job):
        frame, shot, offset, *_ = job
        meta, blob = self.data[frame]
        if tuple(meta["job"]) != job:
            raise ValueError(f"Unexpected timing at {frame}")
        names = {5: ["warning"], 12: ["oath"], 20: ["title", "theatre", "english", "promise"]}
        labels = [
            (f.letters(name, 1920, 1080), weight, mode)
            for name, (weight, mode) in zip(names.get(shot, []), meta["titles"], strict=True)
        ]
        return metal.Cue(lib, f, job, labels, blob)


def main():
    import run

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    target = args.output.resolve()
    root = args.root.resolve()
    f = run.load(root)
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "motion.dylib"
        metal.build(root / "src", binary)
        lib, device = metal.setup(binary)
        start = perf_counter()
        compile_clip(f, lib, target)
        print(device, target.stat().st_size, perf_counter() - start)


if __name__ == "__main__":
    main()
