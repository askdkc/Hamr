"""Reopen a World v2 take without trusting the producing process or its original paths."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from astrally.blender_bridge.runner import verify_metal_traces
from astrally.harness.contracts import Camera
from astrally.movie import media
from astrally.movie.project import read_json, sha256

from .checkpoints import Checkpoints
from .compiler import load
from .observe import node_at, pose, simulate


def _verify_file(path, pin):
    if path.is_symlink() or sha256(path) != pin:
        raise ValueError(f"changed capture {path.name}")


def _hybrid(take, request, world, frames):
    from astrally.direct.hybrid import Layout

    layout = Layout.model_validate(read_json(take / "layout.json"))
    if (
        layout.start != 0
        or layout.end != len(request["jobs"])
        or layout.fps != request["fps"]
        or layout.size != [request["width"], request["height"]]
        or len(layout.frames) != layout.end
    ):
        raise ValueError("plate clock differs from the shot")
    _verify_file(take / "world.blend", layout.scene_sha256)
    proxies = {name: n for name, n in world["nodes"].items() if n["hidden"]}
    if proxies.keys() != layout.objects.keys():
        raise ValueError("different proxy set from compiled world")
    max_error = 0.0
    w, h = layout.size
    for i, frame in enumerate(layout.frames):
        if frame.frame != i or frame.proxies.keys() != layout.objects.keys():
            raise ValueError(f"plate registration changed at frame {i}")
        camera = frames[i]
        matrix = np.array(camera["world_to_clip"])
        if frame.calibration:
            expected_projection = np.stack(
                [(matrix[0] + matrix[3]) * w / 2, (matrix[3] - matrix[1]) * h / 2, matrix[3]]
            )
            if not frame.calibration.perspective or not np.allclose(
                frame.calibration.projection, expected_projection, rtol=1e-5, atol=0.002
            ):
                raise ValueError(f"changed plate calibration at frame {i}")
        for name, body in proxies.items():
            xyz = node_at(body, camera["time"])
            x, y, _, z = matrix @ np.array([*xyz, 1])
            if z <= 0:
                raise ValueError(f"{name} behind camera at frame {i}")
            expected = [
                (1 + x / z) * w / 2,
                (1 - y / z) * h / 2,
                z,
                w * camera["lens_mm"] / (36 * z),
            ]
            measured = frame.proxies[name]
            actual = [measured.x, measured.y, measured.z, measured.pixels_per_unit]
            if not np.allclose(expected, actual, rtol=1e-5, atol=0.002):
                raise ValueError(f"changed projection for {name} at frame {i}")
            max_error = max(max_error, float(np.linalg.norm(np.subtract(expected[:2], actual[:2]))))
        for ext, pin in (("png", frame.beauty), ("npy", frame.depth), ("exr", frame.exr)):
            _verify_file(take / f"frame-{i:06d}.{ext}", pin)
    return len(layout.frames), max_error if proxies else None


def _check_pose(world, frame, request):
    t = frame["time"]
    expected = pose(world, frame["camera"], t)
    if any(expected[k] != frame[k] for k in expected):
        raise ValueError(f"camera data mismatch for {frame['name']}")
    # The focus target must project through the principal point, regardless of the lens.
    matrix = np.asarray(frame["world_to_clip"])
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("invalid projection")
    target = matrix @ np.array([*frame["target"], 1.0])
    if target[3] <= 0 or np.linalg.norm(target[:2]) / target[3] > 1e-4:
        raise ValueError(f"camera aim mismatch for {frame['name']}")
    count = request["subsamples"]
    times = [
        min(
            world["duration"],
            max(0, t + ((i + 0.5) / count - 0.5) * request["shutter"] / request["fps"]),
        )
        for i in range(count)
    ]
    if frame["exposures"] != times:
        raise ValueError(f"shutter clock mismatch for {frame['name']}")


def verify(root: Path, take: Path, landmarks=None):
    world = load(root)
    request = read_json(take / "request.json")
    report = read_json(take / "report.json")
    capture = read_json(take / "captures.json")
    _verify_file(root / "manifest.json", request["manifest_sha256"])
    if not world["revision"] == report["revision"] == capture["revision"]:
        raise ValueError("mixed world revisions")
    if request.get("override"):
        world["cameras"]["__view"] = Camera.model_validate(request["override"]).model_dump()
    if report["backend"] != "cycles-" + request["device"]:
        raise ValueError("backend mismatch")
    frames = report["frames"]
    if "worker" in request:
        if not (take / "completed").is_dir():
            raise ValueError("missing render checkpoints")
        completed, plates = Checkpoints(take / "request.json", request).prefix()
        if completed != capture["frames"]:
            raise ValueError("frame receipts differ from render")
        if request.get("hybrid") and plates != read_json(take / "layout.json")["frames"]:
            raise ValueError("plate receipts differ from layout")
    movie = "decoded" in report
    if not frames or not 1 <= request["subsamples"] <= 64 or not 1 <= request["fps"] <= 240:
        raise ValueError("invalid inspection domain")
    if request["device"] == "metal":
        verify_metal_traces(take / "blender.log", len(frames) * request["subsamples"])
    if "scene_sha256" in report:
        _verify_file(take / "world.blend", report["scene_sha256"])
    hold = []
    flat = []
    previous = None
    for i, (job, row, original) in enumerate(
        zip(request["jobs"], frames, capture["frames"], strict=True)
    ):
        if any(row.get(k) != v for k, v in {**original, **job}.items()):
            raise ValueError("capture report mismatch")
        _check_pose(world, row, request)
        name = row["name"]
        if not name or not all(c.isalnum() or c in "_-." for c in name):
            raise ValueError("invalid frame name")
        if movie and (name != f"frame-{i:06d}" or row["time"] != i / request["fps"]):
            raise ValueError("frame order mismatch")
        file = take / f"{name}.png"
        _verify_file(file, row["sha256"])
        with Image.open(file) as im:
            if im.size != (request["width"], request["height"]):
                raise ValueError("capture size changed")
            gray = im.convert("L")
            lo, hi = gray.getextrema()
            if hi - lo < 5:
                flat.append(name)
            if movie:
                pixels = gray.tobytes()
                if previous == pixels:
                    hold.append(i)
                previous = pixels
    plates, pixel_error = (
        _hybrid(take, request, world, frames) if request.get("hybrid") else (0, None)
    )
    result = dict(
        revision=world["revision"],
        frames=len(frames),
        flat=flat,
        holds=hold,
        plates=plates,
        max_projection_error_px=pixel_error,
        audit=simulate(world),
        scene_pin_checked=bool(plates or "scene_sha256" in report),
        release=False,
        visual_review="pending",
    )
    if landmarks:
        from .tracking import track

        result["landmarks"] = track(
            root, world, frames, request["width"], request["height"], landmarks
        )
    if movie:
        film = take / "film.mov"
        decoded = media.verify(
            [take / "picture.mov"],
            take / "master.wav",
            film,
            counts=[len(frames)],
            fps=request["fps"],
            width=request["width"],
            height=request["height"],
        )
        if decoded != report["decoded"]:
            raise ValueError("decoded picture or sound differs from report")
        result.update(decoded=decoded, movie_sha256=sha256(film))
    _verify_file(root / "manifest.json", request["manifest_sha256"])
    return result
