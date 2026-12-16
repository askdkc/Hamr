"""Bulk RGBA tint for imported Blender images. Only publish complete results."""

from __future__ import annotations

import ctypes as ct
import logging
import mmap
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from astrally.core.textures import _hsv, _rgb

logger = logging.getLogger("hamr_build")
METAL_MIN_PIXELS = 1024**2


@lru_cache(maxsize=1)
def _metal():
    if sys.platform != "darwin":
        return None
    try:
        with TemporaryDirectory(prefix="hamr-tint-") as work:
            lib = Path(work) / "tint.dylib"
            subprocess.run(
                [
                    "/usr/bin/clang",
                    "-dynamiclib",
                    "-fobjc-arc",
                    "-framework",
                    "Foundation",
                    "-framework",
                    "Metal",
                    str(Path(__file__).with_suffix(".m")),
                    "-o",
                    str(lib),
                ],
                capture_output=True,
                check=True,
                timeout=30,
            )
            host = ct.CDLL(str(lib))
        host.prepare_tint.argtypes = [ct.c_char_p]
        host.prepare_tint.restype = ct.c_char_p
        host.tint_rgba.argtypes = [ct.c_void_p, ct.c_size_t, ct.c_size_t, *([ct.c_float] * 3)]
        device = host.prepare_tint(Path(__file__).with_suffix(".metal").read_bytes())
        if device:
            logger.info("Metal texture tint on %s", device.decode())
            return host
    except (OSError, subprocess.SubprocessError, AttributeError) as exc:
        logger.warning("Metal texture tint unavailable: %s", exc)
    return None


def _cpu(pixels, target, blend):
    """Bound working memory even for 8K maps. Match colorsys in float64."""
    for start in range(0, len(pixels), 65536):
        block = pixels[start : start + 65536]
        rgba = block.astype(np.float64)
        active = (rgba[:, 3] >= 0.01) & (rgba[:, :3].sum(axis=1) >= 0.03)
        h, s, v = _hsv(rgba[active, :3], colorsys_order=True)
        if blend > 0:
            h = (h + target[0] * blend) / (1 + blend)
        s = np.minimum(s * (1 - blend) + target[1] * blend, 1.0)
        block[active, :3] = _rgb(h % 1, s, v)


def shift(image, target, blend):
    if image is None or not len(image.pixels):
        return False
    source = image.pixels
    count = image.size[0] * image.size[1]
    if len(source) != count * 4:
        raise ValueError("Expected one RGBA value per image pixel")
    bulk = hasattr(source, "foreach_get") and hasattr(source, "foreach_set")
    size = count * 16
    aligned = (size + mmap.PAGESIZE - 1) // mmap.PAGESIZE * mmap.PAGESIZE
    with mmap.mmap(-1, aligned) as storage:
        pixels = np.ndarray(count * 4, np.float32, buffer=storage)

        def read_pixels():
            if bulk:
                source.foreach_get(pixels)
            else:
                pixels[:] = source

        read_pixels()
        gpu = None
        if count >= METAL_MIN_PIXELS and all(0 <= x <= 1 for x in (*target[:2], blend)):
            gpu = _metal()
        if not gpu or not gpu.tint_rgba(pixels.ctypes.data, aligned, count, *target[:2], blend):
            if gpu:
                # A partial dispatch may already have modified the scratch copy.
                read_pixels()
            _cpu(pixels.reshape(-1, 4), target, blend)
        if bulk:
            source.foreach_set(pixels)
        else:
            image.pixels = pixels.tolist()
    image.update()
    return True
