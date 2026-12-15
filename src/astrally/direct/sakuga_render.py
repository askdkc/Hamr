"""Checked interface to the triangle renderer and geometric history passes."""

import ctypes as ct
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .host_cache import compiled_host
from .sakuga_rig import check_pose

_i = ct.c_int


def _arr(dtype):
    return np.ctypeslib.ndpointer(dtype, flags=("C_CONTIGUOUS", "ALIGNED"))


@lru_cache(maxsize=2)
def _library(metal):
    with compiled_host("sakuga_flow" if metal else "sakuga") as path:
        lib = ct.CDLL(str(path))
    byte, integer, f32, f64 = map(_arr, (np.uint8, np.uint32, np.float32, np.float64))
    fields = [f32, f32, integer, integer, f32, f32, byte]
    if metal:
        lib.reproject.argtypes = [ct.c_char_p, _i, _i, _i, *fields]
        lib.reproject.restype = _i
    else:
        lib.draw.argtypes = [
            _i,
            _i,
            _i,
            _i,
            _arr(np.int32),
            f64,
            f64,
            byte,
            integer,
            byte,
            integer,
            f32,
            f32,
        ]
        lib.draw.restype = None
        lib.history.argtypes = [_i, _i, *fields]
        lib.history.restype = None
    return lib


class Renderer:
    def __init__(self, size, master, faces, passes, device):
        self.w, self.h = size
        self.shape = self.h, self.w
        groups = master.charts or {"all": []}
        names = np.asarray(master.face_charts or ["all"] * len(faces))
        self.groups = {key: faces[names == key].copy() for key in groups}
        self.faces = np.vstack(list(self.groups.values()))
        self.passes = passes
        self.device = device
        self.last = None
        self.lib = _library(False)
        if device == "metal":
            self.shader = Path(__file__).with_name("sakuga_flow.metal").read_bytes()
            self.gpu = _library(True)

    def draw(self, pose, bind, textures):
        check_pose(pose, self.faces)
        check_pose(bind, self.faces)
        if pose.shape != bind.shape or pose.shape != (int(self.faces.max()) + 1, 3):
            raise ValueError("Cage and UV dimensions disagree")
        rgba = np.zeros((*self.shape, 4), np.uint8)
        self.ids = np.zeros(self.shape, np.uint32)
        self.hits = np.zeros((*self.shape, 4), np.float32)
        self.depth = np.zeros(self.shape, np.float32)
        offset = 0
        for name, faces in self.groups.items():
            texture, labels = textures[name]
            if texture.shape != rgba.shape or labels.shape != self.shape:
                raise ValueError("Chart dimensions disagree")
            self.lib.draw(
                self.w,
                self.h,
                len(faces),
                offset,
                faces,
                pose,
                bind,
                texture,
                labels,
                rgba,
                self.ids,
                self.hits,
                self.depth,
            )
            offset += len(faces)
        return Image.fromarray(rgba)

    def ink(self, canvas, curves, strokes, ids):
        for name, points in curves.items():
            stroke = strokes[name]
            if not stroke.width:
                continue
            mask = Image.new("L", canvas.size)
            ImageDraw.Draw(mask).line([tuple(p) for p in points], fill=255, width=stroke.width)
            visible = np.where(self.ids == ids[stroke.part], np.asarray(mask), 0).astype(np.uint8)
            canvas.paste(tuple(stroke.rgb) + (255,), mask=Image.fromarray(visible))

    def reproject(self, pose, key):
        passes = self.passes
        passes.begin()
        passes.depth = self.depth
        passes.parts = self.ids
        if self.last is not None and self.last[0] == key:
            _, vertices, old_ids, depth = self.last
            args = (
                self.hits,
                vertices,
                self.ids,
                old_ids,
                depth,
                passes.motion,
                passes.invalid.view(np.uint8),
            )
            if self.device == "metal":
                code = self.gpu.reproject(self.shader, self.w, self.h, len(self.faces), *args)
                if code:
                    raise RuntimeError(f"Metal geometry reprojection failed ({code})")
            else:
                self.lib.history(self.w, self.h, *args)
        vertices = np.ones((*self.faces.shape, 4), np.float32)
        vertices[:, :, :3] = pose[self.faces]
        vertices[:, :, :2] *= vertices[:, :, 2:3]
        self.last = (key, vertices, self.ids, self.depth)
