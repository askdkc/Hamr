"""Local lossless MOV assembly and decoded A/V checks for a locked shot list."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .audio import wav_layout

_FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-n"]


# Fixed bounds keep frame-parallel codecs from creating a pool per host core.
DECODE_THREADS = "6"
LOSSLESS_VIDEO = [
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-qp",
    "0",
    "-g",
    "1",
    "-threads:v",
    "8",
    "-pix_fmt",
    "yuv444p",
]


def preview_video(crf: int) -> list[str]:
    """Only the lossy playback copy may use Apple hardware rate control."""
    encoder = os.environ.get("ASTRALLY_PREVIEW_ENCODER", "libx264")
    if encoder == "h264_videotoolbox":
        return ["-c:v", encoder, "-allow_sw", "0", "-q:v", "80", "-pix_fmt", "yuv420p"]
    if encoder != "libx264":
        raise ValueError("ASTRALLY_PREVIEW_ENCODER must be libx264 or h264_videotoolbox")
    return ["-c:v", encoder, "-crf", str(crf), "-threads:v", "8", "-pix_fmt", "yuv420p"]


def _run(args: list[str]) -> str:
    try:
        process = subprocess.run(
            args, capture_output=True, timeout=600, text=True, errors="replace", check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f"{args[0]} unavailable or timed out: {exc}") from exc
    if process.returncode or process.stderr.strip():
        raise ValueError(f"{args[0]} failed: {process.stderr.strip()[-1000:]}")
    return process.stdout


def _input(path: Path, fmt: str = "mov", *, threads: str = DECODE_THREADS) -> list[str]:
    if not path.is_file():
        raise ValueError(f"Missing local {fmt} file: {path}")
    # Constrain both protocol and demuxer. A playlist is never an input.
    return [
        "-protocol_whitelist",
        "file",
        "-f",
        fmt,
        "-threads:v",
        threads,
        "-i",
        str(path.resolve()),
    ]


def _uhd_frames(path: Path) -> list[dict[str, Any]] | None:
    """Collect timestamps and digests in one decode when the native toolchain is present."""
    source = Path(__file__).resolve().parents[1] / "direct" / "uhd_decode.cpp"
    prefix = Path("/opt/homebrew")
    if (
        sys.platform != "darwin"
        or not source.is_file()
        or not (prefix / "include/libavformat/avformat.h").is_file()
    ):
        return None
    with TemporaryDirectory() as folder:
        binary = Path(folder) / "verify"
        try:
            built = subprocess.run(
                [
                    "/usr/bin/clang++",
                    "-std=c++17",
                    "-O2",
                    f"-I{prefix}/include",
                    f"-L{prefix}/lib",
                    str(source),
                    "-lavformat",
                    "-lavcodec",
                    "-lavutil",
                    "-o",
                    str(binary),
                ],
                capture_output=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if built.returncode:
            return None
        # A decode error must fail validation. Only a missing build can fall back.
        rows = _run([str(binary), str(path.resolve())])
    frames = []
    for row in rows.splitlines():
        pts, duration, fmt, digest = row.split()
        if len(bytes.fromhex(digest)) != 32:
            raise ValueError("Incomplete UHD frame hash")
        frames.append(
            dict(
                media_type="video",
                pts=int(pts),
                duration=int(duration),
                width=3840,
                height=2160,
                pix_fmt=fmt,
                sha256=digest,
            )
        )
    return frames


def _probe(path: Path, *, audio: bool, uhd: bool = False) -> dict[str, Any]:
    entries = (
        "stream=codec_name,width,height,time_base,start_pts,duration_ts,sample_rate,channels,"
        "sample_aspect_ratio:stream_side_data=rotation:stream_disposition=attached_pic:"
        "frame=media_type,pts,duration,pkt_duration,nb_samples,width,height,pix_fmt:frame_side_data="
    )
    args = ["ffprobe", "-v", "error", *_input(path), "-of", "json"]
    frames = _uhd_frames(path) if uhd else None
    data: dict[str, Any] = json.loads(
        _run([*args, "-show_entries", entries if frames is None else entries.split(":frame=")[0]])
    )
    if frames is not None:
        if audio:
            samples = json.loads(
                _run(
                    [
                        *args,
                        "-select_streams",
                        "a:0",
                        "-show_entries",
                        "frame=media_type,pts,duration,pkt_duration,nb_samples",
                    ]
                )
            )
            frames.extend(samples.get("frames", []))
        data["frames"] = frames
    codecs = [s.get("codec_name") for s in data.get("streams", [])]
    expected = ["h264", "pcm_s16le"] if audio else ["h264"]
    if codecs != expected:
        raise ValueError(f"{path}: expected only {expected} streams, got {codecs}")
    return data


def _check_clock(
    stream: dict[str, Any], frames: list[dict[str, Any]], count: int, rate: int, kind: str
) -> None:
    """Check each decoded timestamp in the original time base, including the last duration."""
    tick = Fraction(stream.get("time_base", "0"))
    if tick <= 0 or stream.get("start_pts") != 0:
        raise ValueError(f"Expected {kind} to start at zero on a valid time base")
    offset = 0
    for frame in frames:
        size = frame.get("nb_samples", 1)
        duration = frame.get("duration", frame.get("pkt_duration", -1))
        if (
            size <= 0
            or frame.get("pts", -1) * tick * rate != offset
            or duration * tick * rate != size
        ):
            raise ValueError(f"Discontinuous {kind} timing at {offset} (rate {rate})")
        offset += size
    if offset != count or stream.get("duration_ts", -1) * tick * rate != count:
        raise ValueError(f"Expected {count} {kind} units at {rate}/s, decoded {offset}")


def _video(
    path: Path, data: dict[str, Any], frames: int, fps: int, width: int, height: int
) -> list[bytes]:
    stream = data["streams"][0]
    decoded = [f for f in data.get("frames", []) if f["media_type"] == "video"]
    if (
        min(frames, fps, width, height) < 1
        or stream.get("sample_aspect_ratio", "1:1") != "1:1"
        or stream.get("disposition", {}).get("attached_pic")
        or any(s.get("rotation") for s in stream.get("side_data_list", []))
        or len({f.get("pix_fmt") for f in decoded}) > 1
        or any(
            (f.get("width"), f.get("height")) != (width, height)
            or f.get("pix_fmt") not in ("yuv444p", "yuv420p")
            for f in decoded
        )
    ):
        raise ValueError(
            f"{path}: expected {width}x{height} unrotated square-pixel yuv444p or legacy yuv420p"
        )
    _check_clock(stream, decoded, frames, fps, "video")
    if decoded and "sha256" in decoded[0]:
        return [bytes.fromhex(f["sha256"]) for f in decoded]
    raw = ["-map", "0:v:0", "-fps_mode", "passthrough", "-threads:v", "1"]
    rows = _run([*_FFMPEG, *_input(path), *raw, "-f", "framehash", "-hash", "sha256", "-"])
    hashes = [
        bytes.fromhex(row.split(",")[5].strip())
        for row in rows.splitlines()
        if row and not row.startswith("#")
    ]
    if len(hashes) != frames or any(len(item) != 32 for item in hashes):
        raise ValueError(f"{path}: incomplete decoded video hashes")
    return hashes


def _report(data: dict[str, Any], hashes: list[bytes], fps: int) -> dict[str, Any]:
    stream = data["streams"][0]
    return {
        "frames": len(hashes),
        "fps": fps,
        "width": stream["width"],
        "height": stream["height"],
        "unique_frames": len(set(hashes)),
        "frames_sha256": hashlib.sha256(b"".join(hashes)).hexdigest(),
        "video_time_base": stream["time_base"],
        "video_duration_ts": stream["duration_ts"],
    }


def inspect_clip(path: Path, *, frames: int, fps: int, width: int, height: int) -> dict[str, Any]:
    """Require a single silent H.264 track with the exact planned decoded timeline."""
    data = _probe(path, audio=False, uhd=frames >= 48 and (width, height) == (3840, 2160))
    hashes = _video(path, data, frames, fps, width, height)
    return _report(data, hashes, fps)


def _master(master: Path, frames: int, fps: int) -> dict[str, Any]:
    digest = hashlib.sha256()
    try:
        channels, rate, count, offset = wav_layout(master)
        if count * fps != frames * rate:
            raise ValueError("Expected an exact-duration master WAV")
        with master.open("rb") as wav:
            wav.seek(offset)
            remaining = count * channels * 2
            while remaining:
                chunk = wav.read(min(65536, remaining))
                if not chunk:
                    raise ValueError("Truncated master WAV")
                digest.update(chunk)
                remaining -= len(chunk)
    except OSError as exc:
        raise ValueError(f"Invalid WAV {master}: {exc}") from exc
    return {
        "channels": channels,
        "sample_rate": rate,
        "samples": count,
        "pcm_sha256": digest.hexdigest(),
    }


def _encode(clips: list[Path], master: Path, destination: Path, fps: int, fmt: str) -> None:
    if len(clips) == 1:
        # The input is already frame-accurate H.264. Remux, then verify every decoded
        # frame, timestamp and PCM sample through the same checks as a multi-shot edit.
        _run(
            [
                *_FFMPEG,
                *_input(clips[0]),
                *_input(master, "wav"),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-c",
                "copy",
                "-f",
                "mov",
                str(destination.absolute()),
            ]
        )
        return
    # Concat opens every decoder up front. Bound the total extra workers.
    threads = str(max(1, int(DECODE_THREADS) // len(clips)))
    inputs = [arg for path in clips for arg in _input(path, threads=threads)]
    pins = "".join(f"[{i}:v:0]" for i in range(len(clips)))
    # Rebuild PTS from validated frame indices after concat's microsecond time base.
    graph = f"{pins}concat=n={len(clips)}:v=1:a=0,settb=1/{fps},setpts=N[v]"
    cmd = [*_FFMPEG, *inputs, *_input(master, "wav"), "-filter_complex", graph]
    cmd += ["-map", "[v]", "-map", f"{len(clips)}:a:0"]
    cmd += ["-map_metadata", "-1", "-map_chapters", "-1"]
    cmd += [*LOSSLESS_VIDEO[:-1], fmt]
    cmd += ["-enc_time_base:v", f"1:{fps}", "-fps_mode", "passthrough"]
    _run([*cmd, "-c:a", "copy", "-f", "mov", str(destination.absolute())])


def _movie(
    clips: list[Path],
    master: Path,
    destination: Path,
    counts: list[int],
    fps: int,
    width: int,
    height: int,
    *,
    encode: bool,
) -> dict[str, Any]:
    if not clips or len(clips) != len(counts) or min(*counts, fps, width, height) <= 0:
        raise ValueError("Expected one positive frame count per clip and a valid time base")
    audio = _master(master, sum(counts), fps)
    expected = []
    formats = set()
    for path, count in zip(clips, counts, strict=True):
        probe = _probe(path, audio=False, uhd=count >= 48 and (width, height) == (3840, 2160))
        expected.extend(
            _video(
                path,
                probe,
                count,
                fps,
                width,
                height,
            )
        )
        formats.add(probe["frames"][0]["pix_fmt"])
    if len(formats) != 1:
        raise ValueError("Mixed chroma formats require re-rendering the original shots")
    if encode:
        _encode(clips, master, destination, fps, formats.pop())

    data = _probe(
        destination, audio=True, uhd=sum(counts) >= 48 and (width, height) == (3840, 2160)
    )
    hashes = _video(destination, data, sum(counts), fps, width, height)
    if hashes != expected:
        raise ValueError("Decoded frames differ from the accepted shot sequence")
    stream = data["streams"][1]
    if (
        int(stream.get("sample_rate", 0)) != audio["sample_rate"]
        or stream.get("channels") != audio["channels"]
    ):
        raise ValueError("Movie audio format differs from the master WAV")
    decoded = [f for f in data["frames"] if f["media_type"] == "audio"]
    _check_clock(stream, decoded, audio["samples"], audio["sample_rate"], "audio")
    pcm = ["-map", "0:a:0", "-c:a", "pcm_s16le"]
    checksum = _run([*_FFMPEG, *_input(destination), *pcm, "-f", "hash", "-hash", "sha256", "-"])
    if checksum.strip() != "SHA256=" + audio["pcm_sha256"]:
        raise ValueError("Decoded PCM differs from the master WAV")
    return {**_report(data, hashes, fps), **audio}


def assemble(
    clips: list[Path],
    master: Path,
    destination: Path,
    *,
    counts: list[int],
    fps: int,
    width: int,
    height: int,
) -> dict[str, Any]:
    """Encode into an unused staging path. The caller publishes only after verification."""
    return _movie(clips, master, destination, counts, fps, width, height, encode=True)


def verify(
    clips: list[Path],
    master: Path,
    destination: Path,
    *,
    counts: list[int],
    fps: int,
    width: int,
    height: int,
) -> dict[str, Any]:
    """Recheck decoded frame order, samples and timestamps without rewriting anything."""
    return _movie(clips, master, destination, counts, fps, width, height, encode=False)
