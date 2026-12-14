"""Offline, learned 4x super-resolution for Astrally stills."""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from astrally.scripts.compute import dispatch as metal_dispatch

from . import opencv_accel
from .upscale_png import write_rgb

MODEL = "Model_S_x4_4bit_int8.npy"
URL = f"https://raw.githubusercontent.com/yhjo09/SR-LUT/master/3_Test_using_LUT/{MODEL}"
DIGEST = "ad3fe9046bb664afade06c703cd3398273723c19af30400de4c241680085cba9"
SOURCE = Path(__file__).with_suffix(".cpp")
MAX_INPUT = 4096**2
MAX_OUTPUT = 16384 * 9216


def _home():
    return Path(os.environ.get("ASTRALLY_SR_HOME", Path.home() / ".cache/astrally/upscale"))


def _library(home):
    digest = hashlib.sha256(SOURCE.read_bytes()).hexdigest()[:16]
    return home / f"sr-{sys.platform}-{platform.machine()}-{digest}.so"


def _weights(data):
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError(f"SHA-256 mismatch for {MODEL}")
    return np.load(io.BytesIO(data), allow_pickle=False).reshape(17**4, 16)


def setup(model: Path | None):
    """Only this explicit command can fetch data. Never download executable code."""
    home = _home()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if model is None and (home / MODEL).is_file():
        model = home / MODEL
    if model is None:
        from urllib.request import urlopen

        with urlopen(URL, timeout=45) as response:
            data = response.read(2_000_000)
    else:
        data = model.read_bytes()
    _weights(data)
    lib = _library(home)
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        binary = Path(tmp) / "engine.so"
        subprocess.run(
            [
                "c++",
                "-std=c++20",
                "-O3",
                "-pthread",
                "-shared",
                "-fPIC",
                str(SOURCE),
                "-o",
                str(binary),
            ],
            check=True,
        )
        (Path(tmp) / MODEL).write_bytes(data)
        (Path(tmp) / MODEL).replace(home / MODEL)
        binary.replace(lib)
    return {"model": str(home / MODEL), "sha256": DIGEST, "engine": str(lib)}


class Upscaler:
    def __init__(self, device: str = "auto"):
        if device not in ("cpu", "metal", "auto"):
            raise ValueError("Expected auto, cpu or metal")
        self.device = device
        self.last_device = None
        home = _home()
        lib = _library(home)
        if not (home / MODEL).is_file() or not lib.is_file():
            raise ValueError("Run astrally upscale setup first (requires a C++20 compiler)")
        self.table = _weights((home / MODEL).read_bytes())
        self.kernel = ctypes.CDLL(str(lib.resolve())).upscale4
        array = np.ctypeslib.ndpointer
        pixels = array(np.uint8, ndim=3, flags="C_CONTIGUOUS")
        self.kernel.argtypes = [
            pixels,
            array(np.int8, ndim=2, flags="C_CONTIGUOUS"),
            pixels,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        self.kernel.restype = ctypes.c_int

    def infer(self, image):
        h, w, c = image.shape
        if c not in (1, 3) or not 0 < w * h <= MAX_INPUT or image.dtype != np.uint8:
            raise ValueError("Expected 8-bit grey or RGB pixels up to 16 megapixels")
        shape = (4 * h, 4 * w, c)
        if self.device == "metal" or (self.device == "auto" and image.size >= 512 * 512):
            result = metal_dispatch(
                "upscale4",
                image,
                self.table,
                struct.pack("4I", w, h, c, 0),
                shape,
                np.uint8,
                image.size,
                device=self.device,
            )
            if result is not None:
                self.last_device = "metal"
                return result
        self.last_device = "cpu"
        out = np.empty(shape, dtype=np.uint8)
        if self.kernel(np.ascontiguousarray(image), self.table, out, w, h, c):
            raise ValueError("Native super-resolution failed")
        return out

    def run(self, source: Path, output: Path, size=None):
        start = perf_counter()
        if output.suffix.lower() != ".png":
            raise ValueError("Choose a new .png output")
        if output.exists():
            raise FileExistsError(output)
        with Image.open(source) as opened:
            if getattr(opened, "is_animated", False) or opened.mode not in (
                "RGB",
                "RGBA",
                "P",
                "L",
                "LA",
            ):
                raise ValueError("Supply a single 8-bit RGB, palette or greyscale still")
            if opened.width * opened.height > MAX_INPUT:
                raise ValueError("Source exceeds 4096² pixels")
            tag = opened.getexif().get(274, 1)
            oriented = None
            orientation = "pillow" if tag != 1 else "none"
            if (
                self.device != "cpu"
                and opened.mode in ("RGB", "L")
                and "transparency" not in opened.info
                and tag in range(2, 9)
                and opened.width * opened.height > 32768
                and (
                    self.device == "metal"
                    or (tag >= 5 and opened.width * opened.height >= 4096 * 1024)
                )
                and opencv_accel.available()
            ):
                oriented = opencv_accel.orient(np.asarray(opened), tag)
            image = ImageOps.exif_transpose(opened) if oriented is None and tag != 1 else opened
            original = image.size if oriented is None else oriented.shape[1::-1]
            target = _target(original, size)
            profile = image.info.get("icc_profile")
            alpha = "A" in image.mode or "transparency" in image.info
            grey = image.mode in ("L", "LA")
            if oriented is not None:
                orientation = "opencv-metal"
                values = oriented[:, :, None] if grey else oriented
            elif alpha:
                image = image.convert("LA" if grey else "RGBA").convert("La" if grey else "RGBa")
                mask = image.getchannel(image.getbands()[-1])
                values = np.asarray(image)[:, :, :-1].copy()
            elif grey:
                values = np.asarray(image)[:, :, None]
            else:
                values = np.asarray(image if image.mode == "RGB" else image.convert("RGB"))

        inference = 0.0
        passes = 0
        devices = []
        while True:
            begin = perf_counter()
            result = self.infer(values)
            inference += perf_counter() - begin
            passes += 1
            devices.append(self.last_device)
            if result.shape[1] >= target[0] and result.shape[0] >= target[1]:
                break
            # A second pass only needs one source sample per 4x4 output block.
            middle = tuple((n + 3) // 4 for n in target)
            values = np.asarray(_resize(result, middle, grey))
            if grey:
                values = values[:, :, None]

        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent) as file:
            if not (profile or alpha or grey) and result.shape[:2] == target[::-1]:
                write_rgb(file, result)
            else:
                final = _resize(result, target, grey)
                if alpha:
                    opacity = mask.resize(target, Image.Resampling.BICUBIC)
                    final = Image.merge("La" if grey else "RGBa", (*final.split(), opacity))
                    final = final.convert("LA" if grey else "RGBA")
                final.save(file, format="PNG", compress_level=1, icc_profile=profile)
            file.flush()
            with Image.open(file.name) as check:
                if check.size != target:
                    raise ValueError("Saved dimensions differ from target")
            os.link(file.name, output)  # Atomic publication without replacing an existing asset.
        return {
            "input": str(source),
            "original": original,
            "output": str(output),
            "size": target,
            "model": MODEL,
            "passes": passes,
            "pass_devices": devices,
            "orientation": orientation,
            "native_detail": False,
            "inference_ms": round(inference * 1000, 3),
            "total_ms": round((perf_counter() - start) * 1000, 3),
        }


def _resize(values, size, grey):
    image = Image.fromarray(values[:, :, 0] if grey else values)
    return image if image.size == size else image.resize(size, Image.Resampling.LANCZOS)


def _target(original, size):
    w, h = original
    if size is None:
        size = f"{4 * w}x{4 * h}"
    try:
        x, y = map(int, size.lower().split("x"))
    except ValueError as exc:
        raise ValueError("Use --size WIDTHxHEIGHT") from exc
    if x * h != y * w or not w < x <= 16 * w or x * y > MAX_OUTPUT:
        raise ValueError(
            "Keep aspect ratio, enlarge by >1 to 16x and stay within 16384×9216 pixels"
        )
    return x, y


def dispatch(args):
    try:
        if args.action == "setup":
            report = setup(args.model)
        elif args.action == "batch":
            engine = Upscaler(args.device)
            outputs = [args.directory / f"{p.stem}-sr.png" for p in args.sources]
            if len({p.name.casefold() for p in outputs}) != len(outputs):
                raise ValueError("Use distinct source names in a batch")
            for path in outputs:
                if path.exists():
                    raise FileExistsError(path)
            for source, path in zip(args.sources, outputs, strict=True):
                print(
                    json.dumps(engine.run(source, path, args.size), ensure_ascii=False), flush=True
                )
            return 0
        else:
            report = Upscaler(args.device).run(args.source, args.output, args.size)
        print(json.dumps(report, ensure_ascii=False))
        return 0
    except (
        OSError,
        ValueError,
        Image.DecompressionBombError,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"astrally upscale: {exc}", file=sys.stderr)
        return 2


def register(commands):
    command = commands.add_parser("upscale", help="Local AI super-resolution with SR-LUT")
    actions = command.add_subparsers(dest="action", required=True)
    install = actions.add_parser("setup", help="Build C++ kernel and prepare verified weights")
    install.add_argument("--model", type=Path, help=f"Use a local {MODEL} instead of downloading")
    run = actions.add_parser("run", help="Enlarge one still offline into a new PNG")
    run.add_argument("source", type=Path)
    run.add_argument("output", type=Path)
    batch = actions.add_parser("batch", help="Reuse the model for multiple stills")
    batch.add_argument("directory", type=Path)
    batch.add_argument("sources", nargs="+", type=Path)
    for action in (run, batch):
        action.add_argument("--device", choices=("auto", "cpu", "metal"), default="auto")
        action.add_argument(
            "--size", help="Exact WIDTHxHEIGHT at original aspect ratio (default 4x)"
        )
    command.set_defaults(func=dispatch)
