"""Motion-compensated fibre detail recovery and decoded, per-frame 2K diagnostics."""

from __future__ import annotations

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image

from astrally.movie.project import read_json, sha256

from .fiber_panel import save

# Fixed before decoding. Crop coordinates (left, top, right, bottom) in the 2048x1080 camera.
REGIONS = {
    "lock": (1040, 105, 1450, 314),
    "tips": (259, 724, 692, 977),
    "weave": (44, 62, 354, 298),
    "embroidery": (1462, 576, 1958, 727),
}
DIM = (2048, 1080)
COUNT = 48
FPS = 24
DETAIL_CROPS = ((1080, 96, 1480, 288), (268, 784, 668, 976))


def gray(rgb):
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def read_pair(root, info):
    import cv2 as cv

    def image(kind, pin):
        path = root / f"{kind}_{info['frame']:04d}.png"
        if path.is_symlink() or sha256(path) != pin:
            raise ValueError(f"frame digest mismatch for {path.name}")
        data = cv.imread(str(path), cv.IMREAD_UNCHANGED)
        if (
            data is None
            or data.shape != (DIM[1], DIM[0], 3)
            or data.dtype != (np.uint16 if kind == "raw" else np.uint8)
        ):
            raise ValueError("2K RGB plates required")
        return cv.cvtColor(data, cv.COLOR_BGR2RGB).astype(np.float32) * (
            255 / np.iinfo(data.dtype).max
        )

    clean = image("clean", info["sha256"])
    return clean, gray(clean), gray(image("raw", info["raw_sha256"]))


def displacement(current, other):
    import cv2 as cv

    flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_FAST)
    return flow.calc(np.rint(current).astype(np.uint8), np.rint(other).astype(np.uint8), None)


def warp(img, field):
    import cv2 as cv

    h, w = img.shape[:2]
    x = field[:, :, 0] + np.arange(w, dtype=np.float32)
    y = field[:, :, 1] + np.arange(h, dtype=np.float32)[:, None]
    return cv.remap(img, x, y, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)


def blur(x, sigma):
    import cv2 as cv

    return cv.GaussianBlur(x, (0, 0), sigma)


def orientation(y):
    import cv2 as cv

    dx = cv.Sobel(y, cv.CV_32F, 1, 0, scale=0.125)
    dy = cv.Sobel(y, cv.CV_32F, 0, 1, scale=0.125)
    a, b, c = blur(dx * dx, 1.65), blur(dy * dy, 1.65), blur(dx * dy, 1.65)
    return np.sqrt((a - b) ** 2 + 4 * c * c) / (a + b + 6.0)


def recover(current, adjacent):
    """Use only motion-consistent neighbours. Do not average chroma across moving edges."""
    rgb, y, raw = current
    coherence = orientation(y)
    missing = blur(raw - y, 0.56) - blur(raw - y, 1.65)
    support = np.zeros_like(y)
    correlated = np.zeros_like(y)
    delta = np.zeros_like(y)
    for _, ny, nraw in adjacent:
        field = displacement(y, ny)
        reverse = displacement(ny, y)
        mismatch = field + warp(reverse, field)
        stable = np.exp(-np.sum(mismatch * mismatch, axis=-1) / 1.8)
        diff = warp(ny, field) - y
        weight = stable * np.exp(-(diff**2) / 104)
        residual = warp(blur(nraw - ny, 0.56) - blur(nraw - ny, 1.65), field)
        # Reinstate a removed line only where a neighbouring exposure supports the sign.
        correlated += (
            weight
            * np.sign(missing)
            * np.where(missing * residual > 0, np.minimum(abs(missing), abs(residual)), 0)
        )
        support += weight
        delta += weight * diff
    level = np.clip(correlated / (support + 0.5), -10, 10)
    # Restrict temporal smoothing to low frequencies. Subpixel flow errors
    # on near-periodic weaves otherwise erase the finer surviving lines.
    stable_base = blur(delta / (2.5 + support), 1.8)
    correction = coherence * 0.75 * level + (1 - coherence) * stable_base
    return np.rint(np.clip(rgb + np.clip(correction, -8, 8)[..., None], 0, 255)).astype(np.uint8)


def block_ssim(a, b):
    """Mean 8x8 block SSIM on BT.709 luma in display code values."""

    def blocks(y):
        h, w = y.shape
        return y[: h // 8 * 8, : w // 8 * 8].reshape(h // 8, 8, w // 8, 8).astype(np.float64)

    x, y = blocks(a), blocks(b)
    u, v = x.mean((1, 3)), y.mean((1, 3))
    cov = (x * y).mean((1, 3)) - u * v
    var = (x * x + y * y).mean((1, 3)) - u * u - v * v
    return float(
        np.mean(
            (2 * u * v + 6.5025) / (u * u + v * v + 6.5025) * (2 * cov + 58.5225) / (var + 58.5225)
        )
    )


def detail(y):
    return float(np.mean(abs(y - blur(y, 1.25))))


def crop(a, box):
    x, y, r, b = box
    return a[y:b, x:r]


def restore(root, out, rows):
    from collections import deque

    queue = deque(maxlen=3)
    queue.extend([None, read_pair(root, rows[0])])
    details = []
    for index in range(len(rows)):
        queue.append(read_pair(root, rows[index + 1]) if index + 1 < len(rows) else None)
        _, y, raw = queue[1]
        corrected = recover(queue[1], [p for p in (queue[0], queue[2]) if p is not None])
        after = gray(corrected.astype(np.float32))
        path = out / f"frame_{index + 1:04d}.png"
        Image.fromarray(corrected).save(path, compress_level=2)
        measures = {}
        for key, box in REGIONS.items():
            measures[key] = dict(
                zip(
                    ("raw", "oidn", "restored"),
                    [detail(crop(k, box)) for k in (raw, y, after)],
                    strict=True,
                )
            )
        details.append(
            dict(
                frame=index + 1,
                sha256=sha256(path),
                rgb_sha256=hashlib.sha256(corrected).hexdigest(),
                bandpass_mean_abs=measures,
            )
        )
        if index in (0, 20, 47):
            # 1:1 crops, not rescaled thumbnails. All three columns use the same exposure.
            tile = np.vstack(
                [
                    np.hstack(
                        [
                            crop(a, rect)
                            for a in [
                                np.rint(raw).astype(np.uint8),
                                np.rint(y).astype(np.uint8),
                                np.rint(after).astype(np.uint8),
                            ]
                        ]
                    )
                    for rect in DETAIL_CROPS
                ]
            )
            Image.fromarray(tile).save(out / f"luma_{index + 1:04d}.png")
    return details


def encode(out):
    opts = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-framerate",
        str(FPS),
        "-start_number",
        "1",
        "-i",
        str(out / "frame_%04d.png"),
        "-frames:v",
        str(COUNT),
        "-an",
    ]
    # Preserve the original sRGB code values in the RGB master. The MP4 is 4:2:0.
    subprocess.run(
        [
            *opts,
            "-c:v",
            "libx264rgb",
            "-crf",
            "0",
            "-preset",
            "fast",
            "-threads",
            "4",
            "-pix_fmt",
            "rgb24",
            str(out / "master.mkv"),
        ],
        check=True,
    )
    subprocess.run(
        [
            *opts,
            "-vf",
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=range=limited:color_primaries=bt709:color_trc=iec61966-2-1:colorspace=bt709",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "iec61966-2-1",
            "-c:v",
            "libx264",
            "-crf",
            "10",
            "-preset",
            "slow",
            "-threads",
            "4",
            "-movflags",
            "+faststart+write_colr",
            str(out / "silk-2k.mp4"),
        ],
        check=True,
    )


def timing(path):
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,avg_frame_rate,pix_fmt,codec_name,color_range,color_space,"
                "color_transfer,color_primaries:frame=best_effort_timestamp_time",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    stream = info["streams"][0]
    pts = np.asarray([float(x["best_effort_timestamp_time"]) for x in info["frames"]])
    if (
        (stream["width"], stream["height"]) != DIM
        or Fraction(stream["avg_frame_rate"]) != FPS
        or len(pts) != COUNT
        or not np.allclose(pts, np.arange(COUNT) / FPS, atol=0.00051, rtol=0)
    ):
        raise ValueError("unexpected 2K dimensions, frame count or cadence")
    return dict(**stream, frame_count=len(pts), pts=pts.tolist(), sha256=sha256(path))


def decode(path):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        "-nostdin",
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    size = DIM[0] * DIM[1] * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for _ in range(COUNT):
                frame = proc.stdout.read(size)
                if len(frame) != size:
                    raise ValueError("truncated decoded frame")
                yield np.frombuffer(frame, dtype=np.uint8).reshape(DIM[1], DIM[0], 3)
            if proc.stdout.read(1) or proc.wait() != 0:
                raise ValueError("corrupt stream or unexpected additional frames")
        finally:
            if proc.poll() is None:
                proc.terminate()


def audit(out, details, *, require_plates=True):
    lossless = out / "master.mkv"
    delivery = out / "silk-2k.mp4"
    master_stream = timing(lossless)
    mp4_stream = timing(delivery)
    expected = dict(
        codec_name="h264",
        pix_fmt="yuv420p",
        color_range="tv",
        color_space="bt709",
        color_transfer="iec61966-2-1",
        color_primaries="bt709",
    )
    if any(mp4_stream.get(k) != v for k, v in expected.items()):
        raise ValueError("MP4 colour metadata or pixel format mismatch")
    if [r["frame"] for r in details] != list(range(1, COUNT + 1)):
        raise ValueError("missing restored frame")
    prev = None
    records = []
    for i, (frame, rgb) in enumerate(zip(decode(lossless), decode(delivery), strict=True)):
        path = out / f"frame_{i + 1:04d}.png"
        if hashlib.sha256(frame).hexdigest() != details[i]["rgb_sha256"]:
            raise ValueError("RGB master did not preserve restored pixels")
        if require_plates or path.exists():
            with Image.open(path) as im:
                if sha256(path) != details[i]["sha256"] or not np.array_equal(
                    frame, np.asarray(im)
                ):
                    raise ValueError("restored plate mismatch")
        luma = gray(rgb.astype(np.float32))
        target = gray(frame.astype(np.float32))
        item = dict(
            frame=i + 1,
            luma_ssim=block_ssim(target, luma),
            rgb_mae_8bit=float(abs(frame.astype(np.int16) - rgb).mean()),
            regions={},
        )
        if prev is not None:
            if np.array_equal(prev, luma):
                raise ValueError(f"duplicate decoded frame {i + 1}")
            flow = displacement(luma, prev)
            residual = abs(warp(prev, flow) - luma)
            item["warp_mae"] = float(residual.mean())
        for name, box in REGIONS.items():
            src, given = crop(target, box), crop(luma, box)
            region = dict(ssim=block_ssim(src, given), decoded_detail=detail(given))
            if prev is not None:
                region["warp_mae"] = float(crop(residual, box).mean())
                region["mean_shift"] = float((given - crop(prev, box)).mean())
            item["regions"][name] = region
        prev = luma
        records.append(item)
    minimum = min(row["luma_ssim"] for row in records)
    return dict(
        master=master_stream,
        mp4=mp4_stream,
        frames=records,
        min_luma_ssim=minimum,
        mean_luma_ssim=float(np.mean([row["luma_ssim"] for row in records])),
        worst_warp_frame=max(records[1:], key=lambda x: x["warp_mae"])["frame"],
        max_weave_mean_shift=max(abs(x["regions"]["weave"]["mean_shift"]) for x in records[1:]),
        lossless_equal=True,
        approved=False,
    )


def source_frames(source):
    receipt = read_json(source / "render.json")
    rows = receipt["frames"]
    if (
        not receipt["devices"]
        or (receipt["width"], receipt["height"]) != DIM
        or receipt["fps"] != FPS
        or [r["frame"] for r in rows] != list(range(1, COUNT + 1))
        or receipt["scene_sha256"] != sha256(source.parent / "study.blend")
    ):
        raise ValueError("incomplete or mismatched Cycles 2K study")
    return rows


def finish(source: Path, out: Path):
    import cv2 as cv

    cv.setNumThreads(4)
    pin = sha256(source / "render.json")
    rows = source_frames(source)
    out.mkdir(parents=True, exist_ok=False)
    details = restore(source, out, rows)
    if pin != sha256(source / "render.json"):
        raise ValueError("render receipt changed during restoration")
    save(
        out / "restoration.json",
        dict(regions=REGIONS, frames=details, render_sha256=pin),
    )
    encode(out)
    check = audit(out, details)
    check.update(
        render_seconds=sum(f["seconds"] for f in rows),
        peak_rss_bytes=max(f["peak_rss"] for f in rows),
        restoration_sha256=sha256(out / "restoration.json"),
    )
    save(out / "verification.json", check)
    check["verification_sha256"] = sha256(out / "verification.json")
    return {k: v for k, v in check.items() if k not in ("frames", "master", "mp4")}


def verify_video(out: Path, pin=None, source=None):
    """Recheck the portable movie package, with optional access to the original plates."""
    report = out / "verification.json"
    digest = sha256(report)
    if pin and digest != pin:
        raise ValueError("video receipt digest mismatch")
    check = read_json(report)
    if check["approved"] is not False or check["restoration_sha256"] != sha256(
        out / "restoration.json"
    ):
        raise ValueError("changed video evidence")
    details = read_json(out / "restoration.json")
    if source is not None:
        if details["render_sha256"] != sha256(source / "render.json"):
            raise ValueError("changed source receipt")
        for row in source_frames(source):
            read_pair(source, row)
    for name, key in (("silk-2k.mp4", "mp4"), ("master.mkv", "master")):
        if sha256(out / name) != check[key]["sha256"]:
            raise ValueError(f"changed movie {name}")
    result = audit(out, details["frames"], require_plates=False)
    if any(result[k] != check[k] for k in ("master", "mp4", "lossless_equal")):
        raise ValueError("decoded streams differ from receipt")
    return dict(
        verification_sha256=digest,
        source_checked=source is not None,
        frames=len(result["frames"]),
        lossless_equal=True,
        min_luma_ssim=result["min_luma_ssim"],
        approved=False,
    )
