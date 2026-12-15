"""Diagnostic field comparison. All offsets map destination pixels into a key."""

import ctypes as ct
import subprocess
from pathlib import Path

import cv2
import numpy as np

from astrally.direct.fields import _data


def build(target):
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    subprocess.run(
        [
            "c++",
            "-std=c++20",
            "-O3",
            "-shared",
            "-fPIC",
            str(Path(__file__).with_name("study_paint.cpp")),
            "-o",
            str(target),
        ],
        check=True,
    )


class Stats(ct.Structure):
    _fields_ = [
        (name, ct.c_uint64)
        for name in ("hair", "reveal", "mixed", "rejected", "clipped", "disagreement", "absent")
    ] + [(name, ct.c_double) for name in ("gamma", "brightness", "dark")]


class Paint:
    def __init__(self, lib, hair):
        self.op = ct.CDLL(str(lib.resolve())).study
        self.op.argtypes = [ct.c_int] + [ct.c_void_p] * 12 + [ct.POINTER(Stats)]
        self.op.restype = ct.c_int
        self.hair = hair
        x = np.arange(256, dtype=np.float32) / 255
        self.lut = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4).astype(
            np.float32
        )

    def render(self, a, b, left, right, weight):
        p, x = a.textures["all"]
        q, y = b.textures["all"]
        n = len(p)
        if (
            n != 832
            or self.hair.ndim != 1
            or self.hair.dtype != np.uint8
            or any(s.shape != (n, n, 4) or s.dtype != np.uint8 for s in (p, q))
            or any(
                s.shape != (n, n) or s.dtype != np.uint32 or s.max() >= len(self.hair)
                for s in (x, y)
            )
            or left.shape != (n, n, 2)
            or right.shape != left.shape
            or weight.shape != (n, n)
        ):
            raise ValueError("Incompatible material buffers")
        uv = [np.ascontiguousarray(z, np.float32) for z in (left, right, weight)]
        out = np.empty_like(p)
        labels = np.empty_like(x)
        flags = np.empty(x.shape, np.uint8)
        stats = Stats()
        buffers = [p, q, x, y, *uv, self.hair, self.lut, out, labels, flags]
        if not all(z.flags.c_contiguous for z in buffers) or self.op(
            n, *map(_data, buffers), ct.byref(stats)
        ):
            raise ValueError("Invalid material maps")
        return (
            out,
            labels,
            flags,
            dict(
                hair_pixels=stats.hair,
                uncovered=stats.reveal,
                mixed_owners=stats.mixed,
                rejected_filter_taps=stats.rejected,
                linear_vs_srgb_mae=stats.gamma / max(1, stats.hair),
            ),
        )


def projection(raster, t, key):
    m = raster.mesh
    hit, ids = raster.raster(t)
    other, there = raster.raster(key)
    out = np.zeros((*ids.shape, 3), np.float32)
    raster.cpu.flow(*raster.size, *map(_data, (hit, ids, m.faces, m.at(key), other, there, out)))
    return out[:, :, :2], out[:, :, 2].view(np.int32) != 0


def geometry(raster, a, b, t):
    if not a < t < b:
        raise ValueError("Unbracketed field sample")
    u = (t - a) / (b - a)
    result = []
    for k in (a, b):
        flow, valid = projection(raster, t, k)
        # Normalised smoothing extends valid surface vectors across small holes.
        # Use projected part displacement outside matched triangles.
        m = raster.mesh

        def blur(x):
            return cv2.GaussianBlur(x, (0, 0), 3)

        weights = blur(valid.astype(np.float32))
        dense = blur(flow * valid[:, :, None]) / np.maximum(weights[:, :, None], 1e-5)
        parts = raster.raster(t)[1]
        displacement = np.zeros((len(m.parts) + 1, 2), np.float32)
        for name, indices in m.indices.items():
            displacement[m.ids[name]] = (m.at(k)[indices, :2] - m.at(t)[indices, :2]).mean(axis=0)
        blend = np.minimum(1, weights * 5)[:, :, None]
        dense = dense * blend + displacement[parts] * (1 - blend)
        result.append((dense, valid))
    (left, v), (right, w) = result
    weight = np.where(v == w, 1 - u, v.astype(float)).astype(np.float32)
    return left, right, weight, v, w


def unpack(samples):
    data = samples[: 4 * 832 * 832].reshape(832, 832, 4).astype(np.float32)
    mask = samples[4 * 832 * 832 :].reshape(832, 832).astype(np.float32)
    if not np.isfinite(data).all() or not np.isfinite(mask).all():
        raise ValueError("Nonfinite field")
    return data[:, :, :2], data[:, :, 2:], 1 / (1 + np.exp(-np.clip(mask, -30, 30)))


def combined(geo, neural):
    x, y, prior, v, w = geo
    left, right, s = unpack(neural)
    # A geometric vote must pass both depth visibility and local registration.
    # Promote reliable correspondences when the neural estimator is uncertain.
    weights = []
    for g, k, ok in ((x, left, v), (y, right, w)):
        d = np.sum((g - k) ** 2, axis=2)
        weights.append(ok * (0.12 + 0.34 * 4 * s * (1 - s)) / (1 + d / 36))
    al, ar = weights
    return (
        left + (x - left) * al[:, :, None],
        right + (y - right) * ar[:, :, None],
        s + (prior - s) * np.maximum(al, ar),
    )


def hair_layers(image, labels, hair, flags):
    """Reconstructible working layers, with no second application of shadow."""
    ids = np.where(hair[labels] > 0, labels, 0).astype(np.uint16)
    rgb = image[:, :, :3].astype(np.int16)
    active = ids > 0
    base = np.zeros_like(rgb)
    for k in np.unique(ids[active]):
        mask = ids == k
        base[mask] = np.median(rgb[mask], axis=0).astype(np.int16)
    luma = cv2.cvtColor(image, cv2.COLOR_RGBA2GRAY)
    line = (cv2.morphologyEx(luma, cv2.MORPH_BLACKHAT, np.ones((5, 5), np.uint8)) > 15) & active
    delta = (rgb - base) * active[:, :, None]
    ink = delta * line[:, :, None]
    shadow = np.minimum(0, delta - ink)
    light = np.maximum(0, delta - ink)
    if not np.array_equal((base + ink + shadow + light)[active], rgb[active]):
        raise ValueError("Hair reconstruction failed")
    return dict(
        clump=ids,
        base=base.astype(np.uint8),
        shadow=shadow,
        highlight=light.astype(np.uint8),
        ink=ink,
        coverage=np.where(active, image[:, :, 3], 0),
        visibility_flags=flags,
    )
