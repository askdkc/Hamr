"""Local screening copies from a verified world cut and its original shot PNGs."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from astrally.movie import media
from astrally.movie.project import read_json, sha256

Data = dict[str, Any]
_NAMES = ("preview.mp4", "poster.png", "frames.png")
_RATE = 48_000


def _file(path: Path) -> Path:
    if path.is_symlink() or not path.is_file() or path.parent.is_symlink():
        raise ValueError(f"Missing or linked screening source or artifact: {path.name}")
    return path


def _source(result: Data) -> Path:
    cut = _file(Path(result["cut"]))
    d = result["decoded"]
    if sha256(cut) != result["cut_sha256"]:
        raise ValueError("World cut changed")
    if (
        any(type(d[key]) is not int for key in ("fps", "frames", "width", "height", "samples"))
        or d["channels"] != 2
        or d["sample_rate"] != _RATE
        or d["fps"] not in (12, 24, 25, 30, 48, 50, 60)
        or d["samples"] * d["fps"] != d["frames"] * _RATE
    ):
        raise ValueError("Expected synchronized 48 kHz stereo world cut")
    return cut


def _faststart(path: Path) -> None:
    # Read top-level MP4 box boundaries, never match text inside encoded pixels.
    end = path.stat().st_size
    with path.open("rb") as stream:
        while stream.tell() + 8 <= end:
            start = stream.tell()
            size = int.from_bytes(stream.read(4), "big")
            kind = stream.read(4)
            header = 16 if size == 1 else 8
            if size == 1:
                size = int.from_bytes(stream.read(8), "big")
            if size < header or start + size > end or kind == b"mdat":
                break
            if kind == b"moov":
                return
            stream.seek(start + size)
    raise ValueError("Expected a fast-start MP4 with moov before mdat")


def _preview(path: Path, d: Data) -> Data:
    _faststart(path)
    fields = (
        "stream=codec_name,width,height,time_base,start_pts,duration_ts,sample_rate,channels,"
        "sample_aspect_ratio:stream_side_data=rotation:stream_disposition=attached_pic:"
        "frame=media_type,pts,duration,pkt_duration,nb_samples,width,height,pix_fmt:frame_side_data="
    )
    cmd = ["ffprobe", "-v", "error", *media._input(path), "-show_entries", fields, "-of", "json"]
    probe = json.loads(media._run(cmd))
    tracks = probe.get("streams", [])
    if [t.get("codec_name") for t in tracks] != ["h264", "aac"]:
        raise ValueError("Expected one H.264 video and one AAC audio track")
    video, audio = tracks
    if audio.get("channels") != 2 or int(audio.get("sample_rate", 0)) != _RATE:
        raise ValueError("Expected stereo 48 kHz AAC")
    hashes = media._video(path, probe, d["frames"], d["fps"], d["width"], d["height"])
    blocks = [f for f in probe["frames"] if f["media_type"] == "audio"]
    media._check_clock(audio, blocks, d["samples"], _RATE, "AAC")
    return {
        **media._report(probe, hashes, d["fps"]),
        "video_codec": video["codec_name"],
        "video_start_pts": video["start_pts"],
        "audio_codec": audio["codec_name"],
        "audio_start_pts": audio["start_pts"],
        "audio_duration_ts": audio["duration_ts"],
        "audio_time_base": audio["time_base"],
        "channels": audio["channels"],
        "sample_rate": _RATE,
        "samples": sum(block["nb_samples"] for block in blocks),
        "faststart": True,
    }


def _stills(result: Data, directory: Path, *, write: bool) -> Data:
    d = result["decoded"]
    w, h, fps = d["width"], d["height"], d["fps"]
    poster = d["frames"] * 74 // 100
    shots = result["shots"]
    if not 1 <= len(shots) <= 24 or not 0 < w <= 1920 or not 0 < h <= 1080:
        raise ValueError("Invalid world shots or raster")
    # Each row shares one scale. Captions sit below the full, uncropped frame.
    scale = min(480 / w, 360 / h)
    tw, th = max(1, round(w * scale)), max(1, round(h * scale))
    resampling = getattr(Image, "Resampling", Image)  # Pillow 9.0 uses module constants.
    stride = max(360, tw) + 12
    board = Image.new("RGB", (3 * stride + 12, len(shots) * (th + 44) + 12), "#101419")
    draw = ImageDraw.Draw(board)
    try:
        font = ImageFont.load_default(size=16)
    except TypeError:  # Pillow before 10.1
        font = ImageFont.load_default()
    rows = []
    cursor = 0
    for row, shot in enumerate(shots):
        name, start, end = shot["id"], shot["start"], shot["end"]
        if start != cursor or not start + 2 <= end <= d["frames"]:
            raise ValueError("Shot boundaries do not match the world cut")
        cursor = end
        folder = _file(Path(result["shot_receipts"][name])).parent
        receipt = read_json(_file(folder / "receipt.json"))
        if receipt["key"] != shot["key"]:
            raise ValueError(f"Wrong shot receipt for {name}")
        samples = [start, (start + end) // 2, end - 1]
        rows.append({"shot": name, "frames": samples})
        for index in sorted({*samples, poster}):
            if not start <= index < end:
                continue
            path = _file(folder / f"{index - start:06d}.png")
            digest = sha256(path)
            if receipt["files"].get(path.name) != digest:
                raise ValueError(f"Shot PNG changed at frame {index}")
            if index == poster:
                target = directory / "poster.png"
                if write:
                    shutil.copyfile(path, target)
                if sha256(_file(target)) != digest:
                    raise ValueError("Poster differs from original frame")
            with Image.open(path, formats=["PNG"]) as source:
                if source.size != (w, h) or getattr(source, "n_frames", 1) != 1:
                    raise ValueError("Invalid world PNG dimensions or frame count")
                image = source.convert("RGB").resize((tw, th), resampling.LANCZOS)
            for col, sample in enumerate(samples):
                if sample != index:
                    continue
                x, y = 12 + stride * col, 12 + row * (th + 44)
                board.paste(image, (x + (stride - 12 - tw) // 2, y))
                seconds, frame = divmod(index, fps)
                stamp = f"00:{seconds // 60:02}:{seconds % 60:02}:{frame:02}"
                draw.text((x, y + th + 8), name[:16].upper(), font=font, fill="#e2e7eb")
                right = x + stride - 12 - draw.textlength(stamp, font=font)
                draw.text((right, y + th + 8), stamp, font=font, fill="#b5c4cc")
    if cursor != d["frames"]:
        raise ValueError("Incomplete shot coverage")
    sheet = directory / "frames.png"
    if write:
        with sheet.open("xb") as output:
            board.save(output, format="PNG")
    with Image.open(_file(sheet), formats=["PNG"]) as saved:
        if saved.size != board.size or saved.mode != "RGB" or saved.tobytes() != board.tobytes():
            raise ValueError("Contact sheet differs from original frames")
    return {"poster_frame": poster, "rows": rows}


def _evidence(result: Data, out: Path, *, write: bool) -> Data:
    _source(result)
    stills = _stills(result, out, write=write)
    preview = _preview(_file(out / "preview.mp4"), result["decoded"])
    return {
        "source_sha256": result["cut_sha256"],
        "preview": preview,
        **stills,
        "files": {name: sha256(_file(out / name)) for name in _NAMES},
    }


def publish(result: Data, out: Path) -> Data:
    """Stage and verify all three files, then publish without replacing an existing file."""
    if not out.is_dir() or out.is_symlink():
        raise ValueError("Expected an existing local screening directory")
    if any(os.path.lexists(out / name) for name in _NAMES):
        raise FileExistsError("Screening output already exists")
    cut = _source(result)
    with TemporaryDirectory(dir=out) as temp:
        work = Path(temp).resolve()
        args = [*media._FFMPEG, *media._input(cut), "-map", "0:v:0", "-map", "0:a:0"]
        args += ["-map_metadata", "-1", "-map_chapters", "-1"]
        args += ["-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-threads:v", "2"]
        args += ["-fps_mode", "passthrough", "-c:a", "aac", "-b:a", "192k"]
        args += ["-movie_timescale", str(_RATE), "-movflags", "+faststart"]
        media._run([*args, str(work / "preview.mp4")])
        report = _evidence(result, work, write=True)
        for name in _NAMES:
            os.link(work / name, out / name)
        return report


def verify(result: Data, out: Path) -> Data:
    """Recreate the receipt for comparison with the caller's saved publication record."""
    return _evidence(result, out, write=False)
