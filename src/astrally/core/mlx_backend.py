"""Load the optional Apple GPU runtime only when requested."""

from functools import lru_cache
from typing import Any


@lru_cache(maxsize=1)
def runtime() -> Any:
    try:
        import mlx.core as mx
    except (ImportError, OSError, RuntimeError) as exc:
        raise RuntimeError(f"MLX requires astrally[mlx] and access to Metal: {exc}") from exc
    if not mx.metal.is_available() or mx.default_device() != mx.gpu:
        raise RuntimeError("MLX requires an active Metal GPU")
    return mx


@lru_cache(maxsize=2)
def _geometry_kernel(name: str) -> Any:
    from pathlib import Path

    calls = {
        "trace_nearest": (
            "nearestPoint((device const float2*)a, (device const float2*)b, "
            "(device uint2*)out, *((constant uint2*)job), thread_position_in_grid.x);"
        ),
        "silhouette": (
            "classifyCell(a, (device const Camera*)b, out, *((constant uint4*)job), "
            "thread_position_in_grid.x);"
        ),
    }
    if name not in calls:
        raise ValueError(f"Unsupported MLX geometry operation {name}")
    return runtime().fast.metal_kernel(
        name="astrally_" + name,
        input_names=["a", "b", "job"],
        output_names=["out"],
        header=(Path(__file__).parents[1] / "scripts/compute.metal").read_text(),
        source=calls[name],
    )


def geometry(name, a, b, params, shape, dtype, threads):
    """Feed the shared Metal search kernels and synchronize before host refinement."""
    import numpy as np

    mx = runtime()

    def buffer(array):
        # Keep small inputs in the device address space used by the native shaders.
        flat = np.ascontiguousarray(array).reshape(-1)
        return mx.array(np.pad(flat, (0, 16 - flat.size)) if flat.size < 16 else flat)

    (out,) = _geometry_kernel(name)(
        inputs=[buffer(a), buffer(b), mx.array(np.frombuffer(params, np.uint32))],
        grid=(threads, 1, 1),
        threadgroup=(128, 1, 1),
        output_shapes=[shape],
        output_dtypes=[{np.uint32: mx.uint32, np.uint8: mx.uint8}[dtype]],
    )
    return np.asarray(out)


@lru_cache(maxsize=1)
def _hsv_kernel() -> Any:
    from pathlib import Path

    return runtime().fast.metal_kernel(
        name="astrally_hsv",
        input_names=["pixels", "settings"],
        output_names=["out"],
        source=(Path(__file__).parents[1] / "scripts/hsv.metal").read_text(),
    )


def adjust(image, target, blend, *, tint):
    import numpy as np
    from PIL import Image

    mx = runtime()
    settings = np.array([*target, blend], np.float32)
    if not np.isfinite(settings).all() or not 0 <= blend <= 1:
        raise ValueError("MLX expects finite HSV settings and a blend in [0, 1]")
    pixels = np.asarray(image.convert("RGB"))
    (out,) = _hsv_kernel()(
        inputs=[mx.array(pixels), mx.array(settings)],
        template=[("tint", tint)],
        grid=(image.width * image.height, 1, 1),
        threadgroup=(256, 1, 1),
        output_shapes=[pixels.shape],
        output_dtypes=[mx.uint8],
    )
    return Image.fromarray(np.asarray(out))


@lru_cache(maxsize=1)
def _projection_kernel() -> Any:
    return runtime().fast.metal_kernel(
        name="astrally_project",
        input_names=["xyz", "camera"],
        output_names=["xy"],
        source="""
        uint i = thread_position_in_grid.x;
        float4 p = float4(xyz[3*i], xyz[3*i+1], xyz[3*i+2], 1.f);
        xy[2*i] = dot(float4(camera[0],camera[1],camera[2],camera[3]),p);
        xy[2*i+1] = dot(float4(camera[4],camera[5],camera[6],camera[7]),p);
        """,
    )


def project(points, target, axes, size, width):
    import numpy as np

    mx = runtime()
    points = np.asarray(points, dtype=np.float32)
    if points.shape[-1:] != (3,) or not points.size:
        raise ValueError("Expected nonempty XYZ vertices")
    rows = axes * (size[0] / width)
    camera = np.column_stack((rows, np.array(size) / 2 - rows @ target)).astype(np.float32)
    if camera.shape != (2, 4) or not np.isfinite(camera).all():
        raise ValueError("Invalid projection")
    (out,) = _projection_kernel()(
        inputs=[mx.array(points), mx.array(camera)],
        grid=(points.size // 3, 1, 1),
        threadgroup=(256, 1, 1),
        output_shapes=[(*points.shape[:-1], 2)],
        output_dtypes=[mx.float32],
    )
    return np.asarray(out)
