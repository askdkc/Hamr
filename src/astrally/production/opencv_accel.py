"""Build the optional OpenCV 5 Metal bridge with python -m astrally.production.opencv_accel."""

from __future__ import annotations

import argparse
import ctypes as ct
import hashlib
import os
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np

_BASE = Path(__file__).resolve().parent


def _path() -> Path:
    cache = Path(os.environ.get("ASTRALLY_METAL_HOME", Path.home() / ".cache/astrally/metal"))
    digest = hashlib.sha256()
    for source in ("CMakeLists.txt", "opencv_accel.cpp"):
        digest.update((_BASE / source).read_bytes())
    return cache / f"opencv-{digest.hexdigest()[:20]}.dylib"


def _load(path):
    lib = ct.CDLL(str(path.resolve()))
    lib.opencv_device.argtypes = []
    lib.opencv_device.restype = ct.c_char_p
    lib.orient.argtypes = [ct.c_void_p, ct.c_void_p, *([ct.c_int] * 4)]
    lib.edge_distances.argtypes = [
        ct.c_void_p,
        ct.c_int,
        ct.c_int,
        ct.c_void_p,
        ct.c_int,
        ct.c_void_p,
    ]
    return lib if lib.opencv_device() else None


@lru_cache(maxsize=1)
def _installed():
    if sys.platform == "darwin":
        try:
            return _load(_path())
        except (OSError, AttributeError):
            pass
    return None


def available() -> bool:
    """Check the locally built adapter without loading the Python cv2 module."""
    return _installed() is not None


def orient(pixels: np.ndarray, tag: int) -> np.ndarray | None:
    """Apply EXIF orientation to a grey or RGB image when the bridge is available."""
    if pixels.ndim not in (2, 3) or pixels.dtype != np.uint8 or not 2 <= tag <= 8:
        raise ValueError("Invalid EXIF transform")
    h, w = pixels.shape[:2]
    channels = 1 if pixels.ndim == 2 else pixels.shape[2]
    if channels not in (1, 3) or not 0 < h * w <= 4096**2:
        raise ValueError("Invalid orientation image")
    lib = _installed()
    if lib is None:
        return None
    pixels = np.ascontiguousarray(pixels)
    shape = (w, h, *pixels.shape[2:]) if tag >= 5 else pixels.shape
    out = np.empty(shape, np.uint8)
    if lib.orient(pixels.ctypes.data, out.ctypes.data, w, h, channels, tag):
        return None
    return out


def distances(mask: np.ndarray, indices: np.ndarray) -> np.ndarray | None:
    """Transpose the horizontal distance map on Metal before the exact column search."""
    h, w = mask.shape
    if max(h, w) > 32767 or mask.size <= 8192 or not 0 < indices.size <= mask.size:
        return None
    lib = _installed()
    if lib is None:
        return None
    mask = np.ascontiguousarray(mask, np.uint8)
    indices = np.ascontiguousarray(indices, np.int32)
    out = np.empty(indices.size, np.int32)
    if lib.edge_distances(
        mask.ctypes.data, w, h, indices.ctypes.data, indices.size, out.ctypes.data
    ):
        return None
    return out


def _verify(lib):
    if lib is None:
        return None
    sample = np.arange(259 * 263, dtype=np.uint8).reshape(259, 263)
    out = np.empty(sample.T.shape, np.uint8)
    status = lib.orient(sample.ctypes.data, out.ctypes.data, 263, 259, 1, 6)
    if status == 0 and np.array_equal(out, sample.T[:, ::-1]):
        return lib.opencv_device().decode()
    return None


def probe() -> str | None:
    """Verify transpose, flip and readback above OpenCV's inline CPU threshold."""
    return _verify(_installed())


def main() -> None:
    """Compile and test the bridge before publishing it in the Metal cache."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local/opencv-metal")
    args = parser.parse_args()
    target = _path()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        subprocess.run(
            [
                "cmake",
                "-S",
                str(_BASE),
                "-B",
                work,
                f"-DCMAKE_PREFIX_PATH={args.prefix.resolve()}",
                "-DCMAKE_BUILD_TYPE=Release",
            ],
            check=True,
        )
        subprocess.run(["cmake", "--build", work, "--config", "Release"], check=True)
        binary = Path(work) / "libastrally_opencv.dylib"
        device = _verify(_load(binary))
        if not device:
            parser.error("OpenCV Metal verification failed")
        binary.replace(target)
        print(device, target)


if __name__ == "__main__":
    main()
