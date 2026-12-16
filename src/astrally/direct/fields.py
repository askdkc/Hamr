"""Orthographic surface passes. IDs refer to evaluated, invariant Blender topology."""

import ctypes as ct
from functools import lru_cache
from pathlib import Path

import numpy as np

from astrally.movie.project import read_json, sha256

from .host_cache import compiled_host

ptr = ct.c_void_p
integer = ct.c_int


@lru_cache(2)
def _lib(gpu):
    with compiled_host("fields_gpu" if gpu else "fields") as file:
        lib = ct.CDLL(str(file))
    if gpu:
        lib.create.argtypes = [ct.c_char_p, integer, integer, integer, integer, ptr]
        lib.create.restype = ptr
        lib.destroy.argtypes = [ptr]
        lib.destroy.restype = None
        lib.dispatch_fields.argtypes = [ptr] * 5
        lib.dispatch_fields.restype = integer
    else:
        lib.raster.argtypes = [integer] * 3 + [ptr] * 5
        lib.raster.restype = None
        lib.flow.argtypes = [integer] * 2 + [ptr] * 7
        lib.flow.restype = None
    return lib


def _data(arr):
    return arr.ctypes.data


class Mesh:
    def __init__(self, folder):
        meta = read_json(folder / "geometry.json")
        for name in (
            "poses.npy",
            "topology.npz",
            "animation.blend",
            "contacts.json",
            "sleeve.L.mdd",
            "sleeve.R.mdd",
        ):
            path = folder / name
            if path.is_symlink() or sha256(path) != meta["hashes"][name]:
                raise ValueError(f"Changed animation asset {path}")
        self.folder = folder
        self.meta = meta
        self.start = meta["start"]
        self.stop = meta["stop"]
        self.parts = meta["parts"]
        self.ids = {name: i + 1 for i, name in enumerate(self.parts)}
        self.samples = np.load(folder / "poses.npy", mmap_mode="r", allow_pickle=False)
        with np.load(folder / "topology.npz", allow_pickle=False) as data:
            self.faces = np.ascontiguousarray(data["faces"], dtype=np.int32)
            self.owner = np.ascontiguousarray(data["owner"], dtype=np.int32)
        if (
            self.samples.ndim != 3
            or self.samples.shape[2] != 3
            or self.samples.dtype != np.float32
            or not self.samples.flags.c_contiguous
            or len(self.samples) != self.stop - self.start
            or self.faces.ndim != 2
            or self.faces.shape != (len(self.owner), 3)
            or self.owner.ndim != 1
            or not len(self.faces)
            or self.faces.min() < 0
            or self.faces.max() >= self.samples.shape[1]
            or self.owner.min() < 1
            or self.owner.max() > len(self.parts)
            or len(self.ids) != len(self.parts)
            or not np.isfinite(self.samples).all()
            or self.samples[:, :, 2].min() <= 0
            or not 0 < meta["pixels_per_metre"] < 1e7
        ):
            raise ValueError("Invalid evaluated animation topology")
        self.indices = {
            name: np.unique(self.faces[self.owner == i]) for name, i in self.ids.items()
        }

    def verify(self):
        if read_json(self.folder / "geometry.json") != self.meta:
            raise ValueError("Geometry manifest changed")
        for name in (
            "poses.npy",
            "topology.npz",
            "animation.blend",
            "contacts.json",
            "sleeve.L.mdd",
            "sleeve.R.mdd",
            "editable.blend",
        ):
            if sha256(self.folder / name) != self.meta["hashes"][name]:
                raise ValueError("Geometry changed during render")

    def at(self, t):
        if not self.start <= t < self.stop:
            raise ValueError("Tick outside evaluated animation")
        return self.samples[t - self.start]


class Fields:
    def __init__(self, mesh, size=(832, 832), device="cpu"):
        self.mesh = mesh
        self.size = size
        self.shape = size[::-1]
        self.cache = {}
        self.cpu = _lib(False)
        self.session = None
        if device == "metal":
            self.metal = _lib(True)
            self.session = self.metal.create(
                Path(__file__).with_name("fields_gpu.metal").read_bytes(),
                *size,
                mesh.samples.shape[1],
                len(mesh.faces),
                _data(mesh.faces),
            )
            if not self.session:
                raise RuntimeError("Metal geometry context unavailable")

    def close(self):
        if self.session:
            self.metal.destroy(self.session)
            self.session = None

    def raster(self, t):
        if t not in self.cache:
            if len(self.cache) >= 4:
                del self.cache[next(iter(self.cache))]
            hits = np.zeros((*self.shape, 4), np.float32)
            ids = np.zeros(self.shape, np.int32)
            self.cpu.raster(
                *self.size,
                len(self.mesh.faces),
                *map(_data, (self.mesh.at(t), self.mesh.faces, self.mesh.owner, hits, ids)),
            )
            self.cache[t] = hits, ids
        return self.cache[t]

    def sample(self, t, first, last, stride):
        m = self.mesh
        hit, ids = self.raster(t)
        surface = hit[:, :, 3].view(np.int32)
        bary = hit[:, :, :2]
        tri = m.at(t)[m.faces]
        edges = (tri[:, 1:] - tri[:, :1]) * [1, 1, m.meta["pixels_per_metre"]]
        normals = np.cross(edges[:, 0], edges[:, 1])
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
        # Screen X right, Y down, depth away from the eye (right-handed).
        visible = ids != 0
        boundary = np.zeros_like(visible)
        boundary[:, 1:] |= ids[:, 1:] != ids[:, :-1]
        boundary[:, :-1] |= ids[:, 1:] != ids[:, :-1]
        boundary[1:] |= ids[1:] != ids[:-1]
        boundary[:-1] |= ids[1:] != ids[:-1]
        result = dict(
            tick_120=t,
            part_id=ids,
            surface_id=np.where(visible, surface + 1, 0),
            normal=np.where(visible[:, :, None], normals.astype(np.float32)[surface], 0),
            depth_m=hit[:, :, 2],
            bary_uv=bary,
            visible=visible,
            silhouette=boundary & visible,
        )
        arrays = []
        inputs = (ptr * 6)()
        outputs = (ptr * 2)()
        for i, next_tick in enumerate([t - stride, t + stride]):
            out = np.zeros((*self.shape, 3), np.float32)
            arrays.append(out)
            if not first <= next_tick <= last:
                continue
            neighbour = self.raster(next_tick)
            args = (m.at(next_tick), *neighbour)
            if self.session:
                inputs[3 * i : 3 * i + 3] = list(map(_data, args))
                outputs[i] = _data(out)
            else:
                self.cpu.flow(*self.size, *map(_data, (hit, ids, m.faces, *args, out)))
        if self.session and self.metal.dispatch_fields(
            self.session, _data(hit), _data(ids), inputs, outputs
        ):
            raise RuntimeError("Failed to dispatch Metal geometry fields")
        for name, target, out in zip(
            ("backward_px", "forward_px"), ("disocclusion", "occlusion"), arrays, strict=True
        ):
            result[name] = out[:, :, :2]
            result[target] = visible & (out[:, :, 2].view(np.int32) == 0)
        result.update(ribbons(result))
        return result


def ribbons(frame, width=6):
    """Generate oriented image-plane strips, preserving overlapping part IDs.

    Strip endpoints move with the silhouette sample on the owning surface.
    This is a sparse pass, independent of the rectangular coverage buffer.
    """
    labels = frame["part_id"]
    y, x = np.nonzero(frame["silhouette"])
    points = np.column_stack([x, y]).astype(np.float32) + 0.5
    direction = np.zeros_like(points)
    padded = np.pad(labels, 1, mode="edge")
    owner = labels[y, x]
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            if i or j:
                outside = padded[y + i + 1, x + j + 1] != owner
                direction[outside] += np.array([j, i]) * (1 if i and j else 2)
    norm = np.maximum(1.0e-6, np.linalg.norm(direction, axis=1))
    tips = points + direction * (width / norm[:, None])
    return dict(
        ribbon_xy=np.column_stack((points, tips)),
        ribbon_part=labels[y, x],
        ribbon_surface=frame["surface_id"][y, x],
        ribbon_backward=frame["backward_px"][y, x],
        ribbon_forward=frame["forward_px"][y, x],
    )
