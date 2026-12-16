"""Dense inverse key coordinates and visibility from a trusted local Metal backend."""

import ctypes as ct
import os
from pathlib import Path

import numpy as np

from .sakuga_render import _arr


class FieldSession:
    def __init__(self, library: Path, model: Path, size=832):
        from .rife_mlx import _weights

        if size != 832 or model.stat().st_size > 12_000_000:
            raise ValueError("Expected the registered 832 camera and RIFE v4.25 weights")
        _weights(model.read_bytes())
        self.size = size
        lib = self.lib = ct.CDLL(str(library.resolve(strict=True)))
        lib.field_open.argtypes = [ct.c_char_p, ct.c_int32]
        lib.field_open.restype = ct.c_void_p
        lib.field_close.argtypes = [ct.c_void_p]
        lib.field_close.restype = None
        lib.field_batch.argtypes = [
            ct.c_void_p,
            _arr(np.uint8),
            _arr(np.uint8),
            _arr(np.float32),
            ct.c_int32,
            _arr(np.float16),
        ]
        lib.field_batch.restype = ct.c_int32
        self.handle = lib.field_open(os.fsencode(model.resolve(strict=True)), size)
        if not self.handle:
            raise RuntimeError("Metal motion estimator failed to start")

    def close(self):
        if self.handle:
            self.lib.field_close(self.handle)
            self.handle = None

    def infer(self, a, b, times):
        n = self.size
        t = np.ascontiguousarray(times, dtype=np.float32)
        if (
            not self.handle
            or a.shape != (n, n, 4)
            or b.shape != a.shape
            or t.ndim != 1
            or not 1 <= len(t) <= 32
            or not ((t > 0) & (t < 1)).all()
        ):
            raise ValueError("Invalid registered field batch")
        data = np.empty((len(t), n * n * 5), np.float16)
        if self.lib.field_batch(self.handle, a, b, t, len(t), data):
            raise RuntimeError("Metal field inference failed")
        return data


def prepare(key):
    import cv2

    rgba, labels = key.textures["all"]
    color = cv2.cvtColor(rgba, cv2.COLOR_RGBA2mRGBA)
    return (
        color,
        labels,
        cv2.cvtColor(color, cv2.COLOR_RGBA2BGRA),
        cv2.cvtColor(rgba[:, :, 3], cv2.COLOR_GRAY2BGRA),
    )


def fields(session, keys, ticks):
    """Reuse encoded endpoints within batches and cap transient storage."""
    for left, right in zip(keys[:-1], keys[1:], strict=True):
        inside = [t for t in ticks if left.tick < t < right.tick]
        if not inside:
            continue
        a, b = prepare(left), prepare(right)
        for i in range(0, len(inside), 8):
            part = inside[i : i + 8]
            times = [(t - left.tick) / (right.tick - left.tick) for t in part]
            rgb = session.infer(a[2], b[2], times)
            mask = session.infer(a[3], b[3], times)
            for t, c, m in zip(part, rgb, mask, strict=True):
                yield t, (a, b, c, m)


def colorize(data, hair, ink, restore=False):
    from .sakuga_render import _i, _library

    a, b, c, m = data
    n = a[0].shape[0]
    if (
        n != 832
        or any(
            k[0].shape != (n, n, 4) or k[1].shape != (n, n) or k[1].max() >= len(hair)
            for k in (a, b)
        )
        or c.shape != (n * n * 5,)
        or c.shape != m.shape
        or ink.shape != (3,)
        or hair.ndim != 1
    ):
        raise ValueError("Invalid shape or owner in motion field")
    color = np.empty_like(a[0])
    labels = np.empty_like(a[1])
    byte, owner, half = map(_arr, (np.uint8, np.uint32, np.float16))
    op = _library(False).field_color
    op.argtypes = [_i, byte, byte, owner, owner, half, half, byte, byte, _i, byte, owner]
    op.restype = _i
    if op(n, a[0], b[0], a[1], b[1], c, m, hair, ink, int(restore), color, labels):
        raise ValueError("Nonfinite inverse field")
    return color, labels


class Registration:
    def __init__(self, drawing, args):
        from astrally.movie.project import read_json, sha256

        self.drawing = drawing
        self.hair = np.zeros(len(drawing.ids) + 1, np.uint8)
        for name, index in drawing.ids.items():
            self.hair[index] = name.startswith(("hair", "tail", "curl", "fringe"))

        def pin(path):
            return drawing.pins.check(path, sha256(path))

        self.library = pin(args.trusted_flow_library)
        self.model = pin(args.flow_model)
        spec = read_json(pin(args.paint_profile))
        if spec["character"] != drawing.master.character or spec["recipe"] != sha256(args.recipe):
            raise ValueError("Paint profile does not match the registered character and rig")
        ink = np.asarray(spec["hair_shadow"], float)
        if ink.shape != (3,) or not ((ink >= 0) & (ink <= 255)).all():
            raise ValueError("Expected an RGB hair shadow")
        self.ink = ink.astype(np.uint8)
        self.restore = spec.get("restore_hair_light", False)
        if type(self.restore) is not bool:
            raise ValueError("Expected a boolean hair light setting")
        self.contour = spec.get("contour")
        if self.contour:
            from .contour import validate

            validate(self.contour, drawing)
        self.info = dict(
            backend="Metal",
            library_sha256=sha256(self.library),
            model_sha256=sha256(self.model),
            profile=spec,
        )

    def batches(self):
        draw = self.drawing
        ticks = [frame * draw.clock.stride for frame in draw.clock.frames]
        session = FieldSession(self.library, self.model)
        try:
            yield from fields(session, draw.keys, ticks)
        finally:
            session.close()

    def paint(self, data, a, b, t, controls, first, second, events, choice, hidden):
        draw = self.drawing
        color, ids = colorize(data, self.hair, self.ink, self.restore)
        # Disappearing or deliberately re-exposed drawings keep their original
        # projected chart and schedule. Carry the actual hand beyond the crop.
        for name, event in events.items():
            if event["event"] == "persist" and (a.tick, name) not in draw.protected:
                continue
            idx = draw.ids[name]
            source = second if choice[idx] else first
            replace = (source[1] == idx) | (ids == idx)
            color[replace] = source[0][replace]
            ids[replace] = source[1][replace]
        if hidden.any():
            gone = hidden[ids]
            color[gone] = 0
            ids[gone] = 0
        outline_data = None
        if self.contour:
            from .contour import outline

            j = draw.master.joints.index(self.contour["joint"])
            outline_data = outline(
                self.contour,
                a.tick,
                b.tick,
                t,
                [a.bind[j, :2], b.bind[j, :2]],
                controls[j, :2],
                draw.ids,
                color,
                ids,
            )
        return color, ids, outline_data
