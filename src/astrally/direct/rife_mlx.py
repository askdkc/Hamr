"""In-process MLX inference for the local NHWC RIFE v4.25 checkpoint."""

from __future__ import annotations

import hashlib
import json
import math
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from astrally.core.mlx_backend import runtime

_SCALES = [16, 8, 4, 2, 1]
_CHANNELS = [192, 128, 96, 64, 32]


def _shapes():
    expected = {}

    def conv(name, inputs, outputs, up=False):
        expected[name + ".weight"] = [4, 4, outputs, inputs] if up else [3, 3, inputs, outputs]
        expected[name + ".bias"] = [outputs]

    conv("encode.cnn0", 3, 16)
    conv("encode.cnn1", 16, 16)
    conv("encode.cnn2", 16, 16)
    conv("encode.cnn3", 16, 4, True)
    for i, c in enumerate(_CHANNELS):
        block = f"block{i}."
        conv(block + "conv0.0.0", 28 if i else 15, c // 2)
        conv(block + "conv0.1.0", c // 2, c)
        for j in range(8):
            layer = block + f"convblock.{j}"
            conv(layer + ".conv", c, c)
            expected[layer + ".beta"] = [1, 1, 1, c]
        conv(block + "lastconv.0", c, 52, True)
    return expected


def _weights(data: bytes):
    if len(data) < 12 or data[:8] != b"RMW1\1\0\0\0":
        raise ValueError("Expected an RMW1 model")
    end = 12 + struct.unpack_from("<I", data, 8)[0]
    start = (end + 63) // 64 * 64
    meta = json.loads(data[12:end])
    if (
        not isinstance(meta, dict)
        or meta.get("model") != "rife-v4.25"
        or meta.get("input_layout") != "NHWC"
        or meta.get("scale_list") != _SCALES
        or meta.get("ifblock_channels") != _CHANNELS
        or not isinstance(meta.get("tensors"), list)
    ):
        raise ValueError("MLX requires NHWC rife-v4.25.rmw")
    expected = _shapes()
    weights = {}
    offset = 0
    for row in meta["tensors"]:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise ValueError("Invalid RMW tensor entry")
        name = row["name"]
        shape = expected.pop(name, None)
        if (
            not shape
            or row.get("shape") != shape
            or row.get("dtype") != "f16"
            or row.get("size") != 2 * math.prod(shape)
            or row.get("offset") != offset
        ):
            raise ValueError(f"Unexpected RMW tensor {name}")
        x = np.frombuffer(data, "<f2", math.prod(shape), start + offset).reshape(shape)
        if not np.isfinite(x).all():
            raise ValueError(f"Nonfinite RMW weights in {name}")
        if name.endswith(".weight"):
            # HWIO (convolution) or HWOI (transposed convolution) to OHWI.
            x = x.transpose(2, 0, 1, 3) if shape[0] == 4 else x.transpose(3, 0, 1, 2)
        weights[name] = np.ascontiguousarray(x)
        offset += row["size"]
    if expected or start + offset != len(data):
        raise ValueError("Incomplete or oversized RMW model")
    return weights


@lru_cache(maxsize=1)
def _sampler():
    return runtime().fast.metal_kernel(
        name="rife_sample",
        input_names=["image", "field"],
        output_names=["out"],
        source="""
        uint3 p = thread_position_in_grid;
        uint w = image_shape[2], h = image_shape[1], channels = image_shape[3];
        uint i = (p.z * threads_per_grid.y + p.y) * threads_per_grid.x + p.x;
        float2 xy = (float2(p.xy) + .5f) * float2(w,h) / float2(threads_per_grid.xy) - .5f;
        if (warp) xy += float2(field[i*2], field[i*2+1]);
        if (!all(isfinite(xy))) {
            for (uint k=0; k<channels; ++k) out[i*channels+k] = NAN;
            return;
        }
        xy = clamp(xy, 0.f, float2(w-1,h-1));
        uint2 a = uint2(xy), b = min(a+1u, uint2(w-1,h-1));
        float2 f = fract(xy);
        for (uint k=0; k<channels; ++k) {
            uint top = (p.z*h+a.y)*w*channels+k, bottom = (p.z*h+b.y)*w*channels+k;
            float u = mix(float(image[top+a.x*channels]), float(image[top+b.x*channels]), f.x);
            float v = mix(float(image[bottom+a.x*channels]),
                          float(image[bottom+b.x*channels]), f.x);
            out[i*channels+k] = mix(u,v,f.y);
        }
        """,
    )


def _sample(image, scale=1, flow=None):
    if scale == 1 and flow is None:
        return image
    n, h, w, c = image.shape
    h, w = int(h * scale), int(w * scale)
    (out,) = _sampler()(
        inputs=[image, image if flow is None else flow],
        template=[("warp", flow is not None)],
        grid=(w, h, n),
        threadgroup=(16, 16, 1),
        output_shapes=[(n, h, w, c)],
        output_dtypes=[image.dtype],
    )
    return out


class Interpolator:
    def __init__(self, model: Path):
        if model.stat().st_size > 12_000_000:
            raise ValueError("Oversized RIFE v4.25 checkpoint")
        data = model.read_bytes()
        weights = _weights(data)
        mx = runtime()
        self.weights = {k: mx.array(v) for k, v in weights.items()}
        self.info = dict(
            backend="mlx",
            mlx_version=mx.__version__,
            device=mx.device_info()["device_name"],
            model=str(model),
            model_sha256=hashlib.sha256(data).hexdigest(),
            tier="hq",
        )

    def _conv(self, x, key, stride=1, up=False):
        mx = runtime()
        op = mx.conv_transpose2d if up else mx.conv2d
        return (
            op(x, self.weights[key + ".weight"], stride=stride, padding=1)
            + self.weights[key + ".bias"]
        )

    def _encode(self, x):
        from mlx.nn import leaky_relu

        for k in range(3):
            x = leaky_relu(self._conv(x, f"encode.cnn{k}", 2 if k == 0 else 1), 0.2)
        return self._conv(x, "encode.cnn3", 2, True)

    def _block(self, x, index, scale):
        from mlx.nn import leaky_relu

        key = f"block{index}."
        for j in range(2):
            x = leaky_relu(self._conv(x, key + f"conv0.{j}.0", 2), 0.2)
        for j in range(8):
            layer = key + f"convblock.{j}"
            x = leaky_relu(x + self._conv(x, layer + ".conv") * self.weights[layer + ".beta"], 0.2)
        x = self._conv(x, key + "lastconv.0", 2, True)
        n, h, w, _ = x.shape
        x = x.reshape(n, h, w, 13, 2, 2).transpose(0, 1, 4, 2, 5, 3).reshape(n, h * 2, w * 2, 13)
        return _sample(x, scale)

    def frames(self, a, b, times):
        """Reuse encoded keys across timesteps. Keep only one prediction in flight."""
        mx = runtime()
        w, h = a.size
        # The widest sampled tensor carries 28 channels per padded pixel.
        padded = (w + (-w % 64)) * (h + (-h % 64))
        if b.size != a.size or padded * 28 >= 2**32:
            raise ValueError("MLX RIFE requires matching dimensions within 32-bit sample indexing")
        pair = np.stack([np.asarray(im.convert("RGB")) for im in (a, b)])
        pair = np.pad(pair, ((0, 0), (0, -h % 64), (0, -w % 64), (0, 0)))
        rgb = mx.array(pair, mx.float16) / 255
        features = self._encode(rgb)
        original = mx.concatenate([rgb, features], axis=-1)
        mx.eval(original)
        for t in times:
            if not 0 < t < 1:
                raise ValueError("Expected an interior RIFE timestep")
            mask = feat = flow = None
            warped = original
            time = mx.full((1, *rgb.shape[1:3], 1), t, mx.float16)
            for i, scale in enumerate(_SCALES):
                parts = [
                    warped[:1, ..., :3],
                    warped[1:, ..., :3],
                    warped[:1, ..., 3:],
                    warped[1:, ..., 3:],
                    time,
                ]
                if i:
                    parts.extend([mask, feat, flow / scale])
                x = _sample(mx.concatenate(parts, axis=-1), 1 / scale)
                result = self._block(x, i, scale)
                delta = result[..., :4] * scale
                flow = flow + delta if i else delta
                mask, feat = result[..., 4:5], result[..., 5:]
                fields = mx.concatenate([flow[..., :2], flow[..., 2:]], axis=0)
                warped = _sample(original, flow=fields)
            weight = mx.sigmoid(mask)
            color = warped[:1, ..., :3] * weight + warped[1:, ..., :3] * (1 - weight)
            values = np.asarray(color[0, :h, :w])
            if not np.isfinite(values).all():
                raise RuntimeError("Nonfinite MLX interpolation result")
            yield Image.fromarray(
                np.rint(values.astype(np.float32).clip(0, 1) * 255).astype(np.uint8)
            )
