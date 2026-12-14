"""Compare complete synchronous operations. No asset or model downloads."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
from PIL import Image

from astrally.core.mlx_backend import runtime
from astrally.core.portrait_qa import _distance
from astrally.core.textures import shift_hsv, tint_texture
from astrally.direct import cli, rife
from astrally.direct.shutter import _LINEAR, _expose
from astrally.direct.shutter_metal import MetalExposure
from astrally.direct.shutter_mlx import MLXExposure
from astrally.production.volume import View, fuse
from astrally.surface import groom_ir, hair_cloth
from astrally.surface.hair_cloth_gpu import Projector


def measure(case, functions, tolerance=0):
    names = list(functions)
    first = {}
    warm = {name: [] for name in names}
    worst = 0.0
    for i in range(8):
        results = {}
        for name in names if i % 2 == 0 else reversed(names):
            start = perf_counter()
            results[name] = functions[name]()
            elapsed = (perf_counter() - start) * 1000
            if i:
                warm[name].append(elapsed)
            else:
                first[name] = elapsed
        for name in names[1:]:
            if not tolerance:
                if isinstance(results[name], np.ndarray):
                    np.testing.assert_array_equal(results[names[0]], results[name])
                elif results[names[0]] != results[name]:
                    raise ValueError(f"{case}: {name} diverged")
            else:
                actual = np.asarray(results[name], dtype=float)
                error = np.max(abs(actual - np.asarray(results[names[0]], dtype=float)))
                if not error <= tolerance:
                    raise ValueError(f"{case}: {name} diverged by {error}")
                worst = max(worst, float(error))
    medians = {k: median(v) for k, v in warm.items()}
    print(
        json.dumps(
            dict(
                case=case,
                first_ms=first,
                warm_ms=warm,
                median_ms=medians,
                speedup={k: medians[names[0]] / v for k, v in medians.items()},
                max_error=worst,
            )
        ),
        flush=True,
    )


def contact():
    # Same point and segment anchor order as the batched Metal projector.
    profile = groom_ir.normalize_profile(dict(guide_points=16, length_mm=130, curl=0.25))
    packet = groom_ir.generate(profile, styles=8, simulations=32, strands=64)
    panel = hair_cloth.cloth_data(hair_cloth.demo_panel(packet))
    h0 = packet.sim_guides[..., :3].astype(float).reshape(-1, 3)
    h = h0.copy()
    h[:, 2] -= 0.010
    r = packet.sim_guides[..., 3].ravel()
    mid = np.flatnonzero(np.arange(len(h)) % 16 != 15)
    anchors = [
        (np.array([i]), np.array([1.0]), panel.thickness + float(r[i])) for i in range(len(h))
    ]
    anchors += [
        (np.array([i, i + 1]), np.array([0.5, 0.5]), panel.thickness + float((r[i] + r[i + 1]) / 2))
        for i in mid
    ]
    radius = np.array([a[2] for a in anchors])
    args = h, h0, panel.vertices, panel.vertices, panel.triangles

    def run(gpu):
        losses = defaultdict(int)
        hits = []
        if gpu is None:
            for idx, _, _, found, best in hair_cloth.candidates(*args, anchors, 0.035):
                losses["candidates"] += len(found)
                if best is not None:
                    hits.append((idx, best))
        else:
            for idx, _, best in hair_cloth._batch_contacts(
                gpu, anchors, *args, 0.035, mid, radius, losses
            ):
                hits.append((idx, best))
        if not hits:
            raise ValueError("Expected actual crossings")
        return (
            losses["candidates"],
            [
                (i.tolist(), face.tolist(), b.tolist(), n.tolist(), depth)
                for i, (face, b, n, depth) in hits
            ],
        )

    with Projector() as gpu:
        measure(
            "contact search, 992 anchors x 70 faces",
            {"python": lambda: run(None), "cpp": lambda: run(gpu)},
        )


def interpolation():
    """Time a complete take including weight loading and PNG I/O for both engines."""
    with TemporaryDirectory() as temp:
        root = Path(temp)
        keys = root / "keys"
        keys.mkdir()
        image = np.full((180, 320, 3), 20, np.uint8)
        image[50:125, 50:126] = [245, 140, 86]
        image[63:113, 74:76] = 243
        for i in range(0, 17, 4):
            Image.fromarray(np.roll(image, 4 * i, axis=1)).save(keys / f"frame-{i:06d}.png")
        parser = argparse.ArgumentParser()
        cli.register(parser.add_subparsers())
        samples = {"metal": [], "mlx": []}
        max_mae = dict.fromkeys(samples, 0.0)
        max_difference = 0.0
        for i in range(8):
            outputs = {}
            for backend in list(samples) if i % 2 == 0 else reversed(samples):
                out = root / f"{backend}-{i}"
                args = parser.parse_args(
                    [
                        "direct",
                        "inbetween",
                        str(keys),
                        str(out),
                        "--fps",
                        "24",
                        "--backend",
                        backend,
                    ]
                )
                start = perf_counter()
                info = rife.command(args)
                samples[backend].append(1000 * (perf_counter() - start))
                if info["generated"] != 12 or info["frames"] != 17:
                    raise ValueError("Incomplete interpolation")
                frames = []
                for j in range(17):
                    with Image.open(out / "frames" / f"frame-{j:06d}.png") as im:
                        frame = np.asarray(im.convert("RGB"), float)
                    target = np.roll(image, 4 * j, axis=1)
                    error = float(abs(frame - target).mean())
                    if (j % 4 == 0 and error) or error > 2:
                        raise ValueError(f"{backend} frame {j} misplaced, MAE {error}")
                    max_mae[backend] = max(max_mae[backend], error)
                    frames.append(frame)
                outputs[backend] = np.stack(frames)
            max_difference = max(
                max_difference, float(abs(outputs["metal"] - outputs["mlx"]).max())
            )
        first = {k: v.pop(0) for k, v in samples.items()}
        medians = {k: median(v) for k, v in samples.items()}
        print(
            json.dumps(
                dict(
                    case="RIFE 320x180, 4 pairs, 12 predictions",
                    first_ms=first,
                    warm_ms=samples,
                    median_ms=medians,
                    speedup=medians["metal"] / medians["mlx"],
                    worst_frame_mae=max_mae,
                    max_channel_difference=max_difference,
                )
            ),
            flush=True,
        )


def benchmark(case):
    rng = np.random.default_rng(103)
    if case == "trace":
        t = np.linspace(0, 2 * np.pi, 32768, endpoint=False)
        a = 4096 + np.column_stack((np.cos(t), np.sin(t))) * (3200 + 300 * np.sin(21 * t))[:, None]
        b = a + [2.5, -1.25]
        measure(
            "32768 x 32768 one-way distances",
            {d: lambda d=d: _distance(a, b, device=d) for d in ("cpu", "metal", "mlx")},
        )
    elif case == "fusion":
        y, x = np.mgrid[-256:256, -256:256]
        alpha = np.clip(180.1 - np.hypot(x, y), 0, 1)
        views = {i: View(azimuth=i * 45) for i in range(8)}
        args = views, dict.fromkeys(views, alpha), [0, 0, 0], 1.0, 80, {}
        measure(
            "80 cubed, eight views and mesh",
            {d: lambda d=d: fuse(*args, device=d) for d in ("cpu", "metal", "mlx")},
        )
    elif case == "rife":
        interpolation()
    elif case == "vertices":
        points = rng.uniform(-1, 1, (1_000_000, 3)).astype(np.float32)
        view = View(azimuth=47, elevation=-23, target=[0.25, -0.1, 0])
        measure(
            "1M vertex projection, 1920x1080",
            {d: lambda d=d: view.project(points, (1920, 1080), device=d) for d in ("cpu", "mlx")},
            0.001,
        )
    elif case == "color":
        image = Image.fromarray(rng.integers(256, size=(1080, 1920, 3), dtype=np.uint8))
        for fn, args in [(shift_hsv, (72, 1.15, 0.91, 0.75)), (tint_texture, ("#6417f0", 0.8))]:
            measure(
                fn.__name__ + " 1080p",
                {
                    d: lambda d=d, fn=fn, args=args: fn(image, *args, device=d)
                    for d in ("cpu", "mlx")
                },
                1,
            )
    elif case == "contact":
        contact()
    elif case == "shutter":
        import cv2 as cv

        size, flow = (1920, 1080), (1024, 576)
        a = cv.GaussianBlur(rng.integers(256, size=flow[::-1], dtype=np.uint8), (5, 5), 0)
        b = np.roll(a, 10, axis=1)
        rgb = rng.integers(256, size=(*size[::-1], 3), dtype=np.uint8)
        vel = np.full((*flow[::-1], 2), [8, -6], np.float32)
        mask = rng.integers(256, size=size[::-1], dtype=np.uint8)
        native = MetalExposure(size, flow, 180, _LINEAR, True)
        mlx = MLXExposure(size, flow, 180, _LINEAR, True)
        try:
            measure(
                "1024x576 bidirectional tracking",
                {"metal": lambda: native.estimate(a, b), "mlx": lambda: mlx.estimate(a, b)},
                0.001,
            )
            measure(
                "1080p masked exposure",
                {
                    "cpu": lambda: _expose(cv, rgb, vel, 180, mask),
                    "metal": lambda: native.apply(rgb, vel, mask),
                    "mlx": lambda: mlx.apply(rgb, vel, mask),
                },
                1,
            )
        finally:
            native.close()
            mlx.close()
    else:
        raise ValueError(f"Unknown case {case}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "cases", nargs="*", default=["trace", "color", "fusion", "vertices", "shutter", "contact"]
    )
    print(
        json.dumps(
            dict(
                mlx=runtime().__version__,
                device=runtime().device_info()["device_name"],
                numpy=np.__version__,
            )
        ),
        flush=True,
    )
    for case in parser.parse_args().cases:
        benchmark(case)
