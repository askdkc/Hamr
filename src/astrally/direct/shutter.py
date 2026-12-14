"""Motion-compensated exposure of finished sRGB artwork, at the original edit rate."""

from __future__ import annotations

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

from astrally.movie.project import sha256

from .backends import Data

if TYPE_CHECKING:
    from . import shutter_metal, shutter_mlx

_VALUES = np.arange(256, dtype=np.float32) / 255
_LINEAR = np.where(_VALUES <= 0.04045, _VALUES / 12.92, ((_VALUES + 0.055) / 1.055) ** 2.4)


def _read(path: Path, size: tuple[int, int], *, mask: bool = False) -> np.ndarray:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked frame: {path}")
    with Image.open(path, formats=["PNG", "PPM"]) as image:
        if image.size != size or getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"Expected a single {size} image: {path}")
        if mask:
            if image.mode != "L":
                raise ValueError(f"Expected a grayscale protection mask: {path}")
            return np.asarray(image)
        if image.mode not in ("RGB", "RGBA") or "transparency" in image.info:
            raise ValueError(f"Expected a finished RGB composite: {path}")
        if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
            raise ValueError(f"Composite transparent layers before exposure: {path}")
        return np.asarray(image.convert("RGB"))


def _grid(width, height):
    x, y = np.meshgrid(np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32))
    return np.stack((x, y), axis=-1)


def _reliable(cv, grid, source, target, flow, reverse):
    """Reject occlusions using round-trip displacement and matched luminance."""
    hit = grid + flow
    back = cv.remap(reverse, hit, None, cv.INTER_LINEAR)
    match = cv.remap(target, hit, None, cv.INTER_LINEAR)
    height, width = source.shape
    valid = (hit[..., 0] >= 0) & (hit[..., 0] <= width - 1)
    valid &= (hit[..., 1] >= 0) & (hit[..., 1] <= height - 1)
    error = np.linalg.norm(flow + back, axis=2)
    tolerance = 1.25 + 0.08 * np.linalg.norm(flow, axis=2)
    confidence = np.clip(1.5 - error / tolerance, 0, 1)
    confidence *= np.clip(1.5 - cv.absdiff(source, match).astype(np.float32) / 48, 0, 1)
    # Fill single-pixel correspondence gaps from reliable neighbours. The support
    # must extend past both sides of a moving line, even on a uniform fill.
    confidence *= valid
    strength = cv.GaussianBlur(confidence, (5, 5), 0)
    motion = cv.GaussianBlur(flow * confidence[..., None], (5, 5), 0)
    motion /= np.maximum(strength, 0.55)[..., None]
    change = cv.absdiff(source, target)
    support = cv.GaussianBlur(cv.dilate(change, np.ones((11, 11), np.uint8)), (7, 7), 0)
    return motion * np.minimum(1, support.astype(np.float32) / 24)[..., None]


def _pair(cv, estimator, grid, a, b, tracker):
    if np.array_equal(a, b):
        still = np.zeros((*a.shape, 2), np.float32)
        return still, still, "hold"
    # Explicit edit boundaries take priority. This guard also catches flashes.
    if cv.mean(cv.absdiff(a, b))[0] > 55:
        return None, None, "discontinuity"
    if tracker is not None:
        return (*tracker.estimate(a, b), "tracked")
    forward = estimator.calc(a, b, None)
    backward = estimator.calc(b, a, None)
    return (
        _reliable(cv, grid, a, b, forward, backward),
        _reliable(cv, grid, b, a, backward, forward),
        "tracked",
    )


def _expose(cv, rgb, velocity, shutter, protection):
    """Integrate a centred shutter in linear light. Never blend neighbouring drawings."""
    height, width = rgb.shape[:2]
    h, w = velocity.shape[:2]
    velocity = velocity * np.array([width / w, height / h], np.float32)
    speed = np.linalg.norm(velocity, axis=2)
    # Ease in above subpixel motion. Limit the total trail to avoid erasing linework.
    span = np.minimum(speed * (shutter / 360), 24.0)
    span *= np.clip((speed - 0.6) / 1.4, 0, 1)
    if span.max() < 0.1:
        return rgb
    vector = velocity * (span / np.maximum(speed, 1e-6))[..., None]
    if (w, h) != (width, height):
        vector = cv.resize(vector, (width, height), interpolation=cv.INTER_LINEAR)
    if protection is not None:
        vector *= (1 - protection.astype(np.float32) / 255)[..., None]

    output = rgb.copy()
    # Tiles bound working memory and let still regions skip all exposure samples.
    for y in range(0, height, 256):
        for x in range(0, width, 256):
            tile = np.s_[y : y + 256, x : x + 256]
            v = vector[tile]
            length = float(np.linalg.norm(v, axis=2).max())
            if length < 0.1:
                continue
            # Match Metal at even-pixel boundaries despite float32 resize noise.
            radius = int(np.ceil((length - 1e-5) / 2)) + 1
            left, top = max(0, x - radius), max(0, y - radius)
            area = np.s_[top : y + 256 + radius, left : x + 256 + radius]
            pixels = _LINEAR[rgb[area]]
            if protection is not None:
                weight = 1 - protection[area].astype(np.float32) / 255
                pixels = np.dstack((pixels * weight[..., None], weight))
            grid = _grid(v.shape[1], v.shape[0])
            grid += (x - left, y - top)
            total = np.zeros((*v.shape[:2], pixels.shape[2]), np.float32)
            samples = 2 * radius + 1
            for i in range(-radius, radius + 1):
                total += cv.remap(
                    pixels,
                    grid + v * (i / samples),
                    None,
                    cv.INTER_LINEAR,
                    borderMode=cv.BORDER_REPLICATE,
                )
            if protection is None:
                color = total / samples
            else:
                color = total[..., :3] / np.maximum(total[..., 3:], 1e-6)
                # Limit the contribution of uncovered neighbours at soft mask edges.
                keep = protection[tile].astype(np.float32)[..., None] / 255
                color += (_LINEAR[rgb[tile]] - color) * keep
            encoded = np.where(
                color <= 0.0031308, color * 12.92, 1.055 * color ** (1 / 2.4) - 0.055
            )
            output[tile] = np.rint(np.clip(encoded, 0, 1) * 255).astype(np.uint8)
    if protection is not None:
        output[protection == 255] = rgb[protection == 255]
    return output


def expose(
    paths: list[Path],
    destination: Path,
    size: tuple[int, int],
    shutter: float,
    *,
    start: int = 0,
    cuts: tuple[int, ...] = (),
    protect: Path | None = None,
    backend: str = "auto",
    cpu_flow: bool = False,
) -> Data:
    """Write an isolated PNG sequence. Frame and cut numbers are absolute."""
    if not paths or not 0 <= shutter <= 360 or min(size) < 16 or max(size) > 8192:
        raise ValueError("Expected frames, 16–8192 px dimensions and a shutter of 0–360 degrees")
    if any(not start < cut < start + len(paths) for cut in cuts):
        raise ValueError("Cut must be the first frame of a new shot inside the sequence")
    try:
        import cv2 as cv
    except ImportError as exc:
        raise ValueError("Motion blur requires the astrally[motion] OpenCV extra") from exc
    scale = min(1.0, 1024 / max(size))
    flow_size = tuple(max(16, round(n * scale)) for n in size)
    if backend not in ("auto", "cpu", "metal", "mlx"):
        raise ValueError("Unknown shutter backend")
    gpu: shutter_metal.MetalExposure | shutter_mlx.MLXExposure | None = None
    tracker: shutter_metal.MetalExposure | shutter_mlx.MLXExposure | None = None
    info = dict(
        requested=backend,
        backend="cpu" if shutter else "off",
        tracking="opencv-dis" if shutter else "off",
    )
    if shutter and backend == "mlx":
        from .shutter_mlx import MLXExposure

        gpu = MLXExposure(size, flow_size, shutter, _LINEAR, not cpu_flow)
        info.update(backend="mlx", device=gpu.device, mlx_version=gpu.version)
        if not cpu_flow:
            tracker = gpu
            info["tracking"] = "mlx-pyramid"
    elif shutter and (backend == "metal" or (backend == "auto" and sys.platform == "darwin")):
        from .shutter_metal import MetalExposure

        try:
            gpu = MetalExposure(size, flow_size, shutter, _LINEAR, not cpu_flow)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            if backend == "metal":
                raise
            info["fallback"] = str(exc)
        else:
            info.update(backend="metal", device=gpu.device)
            if not cpu_flow:
                tracker = gpu
                info["tracking"] = "metal-pyramid"
    try:
        destination.mkdir()
        rows = _sequence(
            cv, paths, destination, size, flow_size, shutter, start, cuts, protect, gpu, tracker
        )
        info["flow_pairs"] = sum(row["next_pair"] == "tracked" for row in rows)
        if gpu is not None:
            info.update(flow_gpu_pairs=gpu.pairs, gpu_frames=gpu.frames)
            if hasattr(gpu, "wall_ms"):
                info.update(flow_wall_ms=gpu.flow_ms, exposure_wall_ms=gpu.wall_ms)
            else:
                info.update(flow_gpu_ms=gpu.flow_ms, gpu_ms=gpu.gpu_ms)
        return dict(shutter_degrees=shutter, opencv=cv.__version__, execution=info, frames=rows)
    finally:
        if gpu is not None:
            gpu.close()


def _clean_sequence(
    paths: list[Path],
    destination: Path,
    size: tuple[int, int],
    start: int,
    cuts: tuple[int, ...],
    protect: Path | None,
) -> list[Data]:
    """Keep plain opaque 8-bit PNGs lossless without a second compression pass."""

    def stage(index: int) -> Data:
        number = start + index
        path = paths[index]
        name = f"frame-{number:06d}.png"
        output = destination / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or linked frame: {path}")
        # Validate the isolated snapshot. Never hard-link a review take to mutable inputs.
        shutil.copyfile(path, output)
        digest = sha256(output)
        with output.open("rb") as stream:
            eight_bit = stream.read(25)[24:] == b"\x08"
        with Image.open(output, formats=["PNG", "PPM"]) as im:
            plain = (
                eight_bit
                and im.format == "PNG"
                and im.mode in ("RGB", "RGBA")
                and not im.info.keys() - {"srgb"}
            )
            if plain:
                if im.size != size or im.n_frames != 1:
                    raise ValueError(f"Expected a single {size} image: {path}")
                im.load()
                if im.mode == "RGBA" and im.getchannel("A").getextrema() != (255, 255):
                    raise ValueError("Composite transparent layers before exposure: " + str(path))
        if not plain:
            Image.fromarray(_read(output, size)).save(output, compress_level=1)
        if protect:
            _read(protect / name, size, mask=True)
        if sha256(path) != digest:
            raise ValueError(f"Source changed during exposure: {path}")
        state = "end" if index + 1 == len(paths) else "cut" if number + 1 in cuts else "disabled"
        return dict(
            frame=number,
            next_pair=state,
            flow_ms=0.0,
            exposure_ms=0.0,
            source_sha256=digest,
            mask_sha256=sha256(protect / name) if protect else None,
            output_sha256=digest if plain else sha256(output),
            changed=False,
        )

    workers = min(6, len(paths), max(1, 50_000_000 // (size[0] * size[1])))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(stage, range(len(paths))))


def _sequence(cv, paths, destination, size, flow_size, shutter, start, cuts, protect, gpu, tracker):
    if not shutter:
        return _clean_sequence(paths, destination, size, start, cuts, protect)
    grid = estimator = None
    if shutter and tracker is None:
        grid = _grid(*flow_size)
        estimator = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM)

    def load(path):
        rgb = _read(path, size)
        gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
        return rgb, cv.resize(gray, flow_size, interpolation=cv.INTER_AREA)

    rows = []
    current, gray = load(paths[0])
    previous = None
    for index, path in enumerate(paths):
        number = start + index
        name = f"frame-{number:06d}.png"
        forward, state = None, "end"
        flow_ms = 0.0
        if index + 1 < len(paths):
            following, next_gray = load(paths[index + 1])
            backward, state = None, "cut" if number + 1 in cuts else "disabled"
            if shutter and state != "cut":
                began = perf_counter()
                forward, backward, state = _pair(cv, estimator, grid, gray, next_gray, tracker)
                if state == "tracked":
                    flow_ms = (perf_counter() - began) * 1000
        mask = _read(protect / name, size, mask=True) if protect else None
        result = current
        exposure_ms = 0.0
        if previous is not None or forward is not None:
            if previous is None:
                velocity = forward
            elif forward is None:
                velocity = -previous
            else:
                velocity = (forward - previous) / 2
            began = perf_counter()
            if gpu is None:
                result = _expose(cv, current, velocity, shutter, mask)
            else:
                result = gpu.apply(current, velocity, mask)
            exposure_ms = (perf_counter() - began) * 1000
        output = destination / name
        Image.fromarray(result).save(output, compress_level=1)
        rows.append(
            dict(
                frame=number,
                next_pair=state,
                flow_ms=flow_ms,
                exposure_ms=exposure_ms,
                source_sha256=sha256(path),
                mask_sha256=sha256(protect / name) if protect else None,
                output_sha256=sha256(output),
                changed=not np.array_equal(result, current),
            )
        )
        if index + 1 < len(paths):
            current, gray, previous = following, next_gray, backward
    return rows
