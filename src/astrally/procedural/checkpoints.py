"""Frame receipts shared with Blender's bundled Python. No host package imports."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def publish(path, data):
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        json.dump(data, stream, allow_nan=False, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def _signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


class Checkpoints:
    """Publish a receipt last, after the PNG and optional depth and EXR are closed."""

    def __init__(self, request: Path, spec):
        self.root = request.parent
        self.folder = self.root / "completed"
        if self.folder.is_symlink():
            raise ValueError("linked checkpoint directory")
        self.folder.mkdir(exist_ok=True)
        self.pin = digest(request)
        self.jobs = spec["jobs"]
        self.hybrid = spec["hybrid"]

    def _read(self, name):
        path = self.folder / name
        if path.is_symlink():
            raise ValueError("linked frame receipt")
        if not path.exists():
            return None
        data = json.loads(path.read_bytes())
        if data.pop("digest") != _signature(data) or data["request"] != self.pin:
            raise ValueError(f"stale or damaged receipt {name}")
        return data

    def _save(self, name, **values):
        data = dict(request=self.pin, **values)
        publish(self.folder / name, dict(data, digest=_signature(data)))

    def scene(self):
        data = self._read("scene.json")
        if data:
            scene = self.root / "world.blend"
            if scene.is_symlink() or digest(scene) != data["sha256"]:
                raise ValueError("saved scene changed during interruption")
        return data

    def bind(self, blender, devices):
        info = dict(blender=blender, devices=devices)
        saved = self.scene()
        if saved:
            if saved["engine"] != info:
                raise ValueError("Blender version or device changed")
        else:
            self._save("scene.json", sha256=digest(self.root / "world.blend"), engine=info)

    def commit(self, i, row, plate=None):
        path = self.root / (self.jobs[i]["name"] + ".png")
        self._save(f"{i:06d}.json", frame=row, plate=plate, png=digest(path))

    def prefix(self):
        frames, plates = [], []
        for i, job in enumerate(self.jobs):
            data = self._read(f"{i:06d}.json")
            if data is None:
                break
            row = data["frame"]
            name = job["name"]
            image = self.root / (name + ".png")
            if (
                any(row[k] != v for k, v in job.items())
                or image.is_symlink()
                or digest(image) != data["png"]
            ):
                raise ValueError(f"changed completed frame {name}")
            if self.hybrid:
                plate = data["plate"]
                if plate["frame"] != i or plate["beauty"] != data["png"]:
                    raise ValueError(f"changed plate registration {name}")
                for suffix, key in ((".npy", "depth"), (".exr", "exr")):
                    file = self.root / (name + suffix)
                    if file.is_symlink() or digest(file) != plate[key]:
                        raise ValueError(f"changed hybrid plate {name}")
                plates.append(plate)
            frames.append(row)
        if len(list(self.folder.glob("[0-9]*.json"))) != len(frames):
            raise ValueError("missing or out-of-order frame receipt")
        if frames and not self.scene():
            raise ValueError("missing scene receipt")
        return frames, plates
