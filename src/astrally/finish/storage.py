"""Immutable takes, named dependencies and checked frame reuse."""

import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.movie.project import fingerprint, read_json, sha256


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


@contextmanager
def new_take(destination):
    def check():
        if destination.exists() or destination.is_symlink():
            raise FileExistsError("Choose a new take directory")

    check()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        yield Path(tmp)
        check()
        os.rename(tmp, destination)


class Assets:
    def __init__(self, recipe, work, reuse=None):
        self.recipe, self.work, self.reuse = recipe, work, reuse
        self.inputs = {str(recipe.resolve()): sha256(recipe)}
        self.sources = read_json(recipe)
        self.outputs = {}
        self.processors = {}
        self.hits = 0
        self.old = read_json(reuse / "report.json")["outputs"] if reuse else {}

    def path(self, pattern, frame=0):
        # No attribute lookups or arbitrary Python formatting in project files.
        name = re.sub(
            r"\{frame(?::0([1-9])d)?\}", lambda m: str(frame).zfill(int(m[1] or 1)), pattern
        )
        if "{" in name or "}" in name:
            raise ValueError(f"Invalid frame pattern {pattern}")
        path = (self.recipe.parent / name).resolve(strict=True)
        if not path.is_file():
            raise ValueError(f"Expected a local file {path}")
        if str(path) not in self.inputs:
            self.inputs[str(path)] = sha256(path)
        return path

    def digest(self, path):
        return self.inputs[str(path)]

    def build(self, name, dependencies, produce):
        dest = self.work / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        key = fingerprint(dependencies)
        old = self.old.get(name, {})
        if self.reuse and old.get("key") == key:
            src = self.reuse / name
            if src.is_file() and not src.is_symlink() and sha256(src) == old["sha256"]:
                shutil.copyfile(src, dest)
                if sha256(dest) == old["sha256"]:
                    self.hits += 1
                    self.outputs[name] = old
                    return dest
        produce(dest)
        self.outputs[name] = dict(key=key, sha256=sha256(dest))
        return dest

    def report(self, **summary):
        if any(sha256(Path(path)) != digest for path, digest in self.inputs.items()):
            raise ValueError("An input changed during processing")
        write(self.work / "source.json", self.sources)
        for path in self.work.rglob("*"):
            if path.is_file():
                name = path.relative_to(self.work).as_posix()
                if name not in self.outputs:
                    self.outputs[name] = dict(sha256=sha256(path))
        summary.update(reused=self.hits, review="pending")
        write(self.work / "report.json", dict(**summary, inputs=self.inputs, outputs=self.outputs))
        return summary
