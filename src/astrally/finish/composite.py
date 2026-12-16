"""Linear-light, straight-alpha node evaluation with explicit effect domains."""

from typing import Literal

import numpy as np
from pydantic import Field, FiniteFloat

from astrally.movie.project import Name, Record, Text


class Node(Record):
    id: Name
    op: Literal[
        "source",
        "over",
        "diffusion",
        "transmission",
        "bloom",
        "halation",
        "rays",
        "fog",
        "focus",
        "motion",
        "contact",
        "grade",
        "lut",
        "ocio",
        "grain",
        "rim",
        "flare",
    ]
    source: Text | None = None
    proxy: Text | None = None
    base: Name | None = None
    layer: Name | None = None
    mask: Text | None = None
    protect: Text | None = None
    field: Text | None = None
    strength: float = Field(default=1, ge=0, le=16, allow_inf_nan=False)
    sigma: float = Field(default=2, gt=0, le=128, allow_inf_nan=False)
    threshold: FiniteFloat = 0.8
    rgb: list[FiniteFloat] = Field(default=[1.0, 1.0, 1.0], min_length=3, max_length=3)
    center: list[FiniteFloat] = Field(default=[0.5, 0.5], min_length=2, max_length=2)
    src_space: Text | None = None
    dst_space: Text | None = None


def linear(p):
    return np.where(p <= 0.04045, p / 12.92, ((p + 0.055) / 1.055) ** 2.4)


def display(p):
    p = np.clip(p, 0, 1)
    return np.where(p <= 0.0031308, p * 12.92, 1.055 * p ** (1 / 2.4) - 0.055)


def read(path):
    if path.suffix.lower() == ".exr":
        import OpenEXR

        with OpenEXR.File(str(path), separate_channels=True) as im:
            c = im.channels()
            return np.stack(
                [c[k].pixels for k in "RGB"]
                + [c["A"].pixels if "A" in c else np.ones_like(c["R"].pixels)],
                -1,
            ).astype("f")
    import cv2

    src = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if (
        src is None
        or src.ndim != 3
        or src.shape[2] not in (3, 4)
        or src.dtype not in (np.uint8, np.uint16)
    ):
        raise ValueError(f"Expected RGB(A) PNG or linear EXR: {path}")
    rgba = cv2.cvtColor(src, cv2.COLOR_BGRA2RGBA if src.shape[2] == 4 else cv2.COLOR_BGR2RGBA)
    p = rgba.astype("f") / np.iinfo(src.dtype).max
    p[..., :3] = linear(p[..., :3])
    return p


def save_exr(path, rgba):
    import OpenEXR

    if not np.isfinite(rgba).all() or np.abs(rgba).max() > 65504:
        raise ValueError("Unrepresentable half float")
    planes = {k: np.ascontiguousarray(rgba[..., i], dtype="e") for i, k in enumerate("RGBA")}
    OpenEXR.File({}, planes).write(str(path))
    if not np.array_equal(read(path), rgba.astype("e")):
        raise ValueError("EXR channel verification failed")


def blend(a, b, weight, *, over=False):
    wa, wb = a[..., 3:], b[..., 3:] * weight
    wa = wa * (1 - wb if over else 1 - weight)
    alpha = wa + wb
    out = np.concatenate(
        [(a[..., :3] * wa + b[..., :3] * wb) / np.maximum(alpha, 1e-12), alpha], -1
    )
    return out.astype("f")


def blur(p, sigma, backend):
    import cv2

    radius = int(np.ceil(sigma * 3))
    kernel = cv2.getGaussianKernel(radius * 2 + 1, sigma, cv2.CV_32F).ravel()
    if backend == "cpu":
        return cv2.sepFilter2D(p, -1, kernel, kernel, borderType=cv2.BORDER_REPLICATE)
    from astrally.core.mlx_backend import runtime

    mx = runtime()
    # Identical separable taps and clamp-to-edge on Metal.
    a = mx.array(np.ascontiguousarray(p))[None]
    for axis in (1, 2):
        a = mx.pad(a, [(0, 0) if i != axis else (radius, radius) for i in range(4)], mode="edge")
        taps = np.tile(kernel, (p.shape[2], 1)).reshape(
            p.shape[2], -1 if axis == 1 else 1, -1 if axis == 2 else 1, 1
        )
        a = mx.conv2d(a, mx.array(taps), groups=p.shape[2])
    return np.asarray(a[0])


def processor(node, path, assets):
    import PyOpenColorIO as ocio  # noqa: N813

    key = (node.op, path, node.src_space, node.dst_space)
    if key not in assets.processors:
        ocio.ClearAllCaches()
        if node.op == "ocio":
            if not node.src_space or not node.dst_space:
                raise ValueError("OCIO requires input and output spaces")
            proc = ocio.Config.CreateFromFile(str(path)).getProcessor(
                node.src_space, node.dst_space
            )
        else:
            transform = ocio.FileTransform(src=str(path), interpolation=ocio.INTERP_LINEAR)
            proc = ocio.Config.CreateRaw().getProcessor(transform)
        paths = [assets.path(p) for p in proc.getProcessorMetadata().getFiles()]
        deps = [assets.digest(p) for p in paths]
        assets.processors[key] = proc.getDefaultCPUProcessor(), deps, paths
    return assets.processors[key]


def field(path, shape, channels):
    arr = np.load(path, allow_pickle=False)
    if arr.shape != (*shape, *channels) or not np.isfinite(arr).all():
        raise ValueError(f"Unregistered or invalid auxiliary pass {path}")
    return arr.astype("f")


def effect(node, p, paths, assets, frame, backend):
    import cv2

    from .paint import matte

    op = node.op
    rgb, alpha = p[..., :3], p[..., 3:]
    h, w = shape = p.shape[:2]
    if "mask" not in paths and op not in ("grade", "lut", "ocio"):
        raise ValueError(f"Explicit mask required for {op}")
    mask = matte(paths["mask"], shape)[..., None].astype("f") / 255 if "mask" in paths else 1.0
    protect = (
        matte(paths["protect"], shape)[..., None].astype("f") / 255 if "protect" in paths else 0.0
    )
    tint = np.array(node.rgb, "f")
    s = node.sigma

    def soft(v, r=s):
        return blur(v, r, backend)

    def sweep(x, y):
        return cv2.remap(
            premul, x.astype("f"), y.astype("f"), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )

    factor = mask
    if op in ("lut", "ocio"):
        if op == "ocio" and not (node.src_space and node.dst_space):
            raise ValueError("OCIO requires input and output spaces")
        transformed = rgb.copy()
        f = paths["field"]
        processor(node, f, assets)[0].applyRGB(transformed)
        delta = transformed - rgb
    elif op == "grade":
        delta = rgb * (tint - 1)
    elif op == "grain":
        delta = np.random.default_rng(frame).standard_normal((h, w, 1), dtype=np.float32) * tint
    elif op in ("focus", "diffusion"):
        premul = soft(np.concatenate([rgb * alpha, alpha], -1))
        delta = premul[..., :3] / np.maximum(premul[..., 3:], 1e-8) - rgb
        if op == "focus":
            z = field(paths["field"], shape, ())
            factor = mask * np.clip(np.abs(z - node.threshold), 0, 1)[..., None]
    elif op == "fog":
        z = field(paths["field"], shape, ())
        delta = (tint - rgb) * (1 - np.exp(-np.maximum(z, 0)[..., None] / s))
    elif op == "motion":
        v = field(paths["field"], shape, (2,))
        y, x = np.indices(shape, dtype="f")
        premul = np.concatenate([rgb * alpha, alpha], -1)
        total = sum(sweep(x + t * v[..., 0], y + t * v[..., 1]) for t in np.linspace(-0.5, 0.5, 9))
        delta = total[..., :3] / np.maximum(total[..., 3:], 1e-8) - rgb
    elif op in ("rays", "flare", "rim"):
        y, x = np.indices(shape, dtype="f")
        dx, dy = x - w * node.center[0], y - h * node.center[1]
        if op == "rim":
            gx, gy = np.gradient(mask[..., 0])[::-1]
            delta = (
                np.maximum((gx * dx + gy * dy) / np.maximum(np.hypot(dx, dy), 1), 0)[..., None]
                * tint
            )
        elif op == "flare":
            delta = np.exp(-(dx * dx + dy * dy) / (2 * s * s))[..., None] * tint
        else:
            delta = (
                sum(
                    cv2.remap(mask[..., 0], x - t * dx, y - t * dy, cv2.INTER_LINEAR)
                    for t in np.linspace(0, 0.8, 24, dtype="f")
                )[..., None]
                * tint
                / 24
            )
            factor = 1.0
    else:
        factor = 1.0
        light = np.broadcast_to(mask * tint, rgb.shape)
        if op == "contact":
            delta = -rgb * soft(light)
        elif op == "transmission":
            delta = soft(light)
        elif op in ("bloom", "halation"):
            bright = np.maximum(rgb @ np.array([0.2126, 0.7152, 0.0722], "f") - node.threshold, 0)
            source = bright[..., None] * light * alpha
            delta = (
                (soft(source) + soft(source, s * 2) + soft(source, s * 4)) / 3
                if op == "bloom"
                else soft(source)
            )
        else:
            raise ValueError(f"Invalid effect {op}")
    return np.concatenate([rgb + delta * node.strength * factor * (1 - protect), alpha], -1).astype(
        "f"
    )


def graph(nodes, assets, frame, size, proxy, backend, initial=None):
    values = {} if initial is None else {"edit": initial}
    for n in nodes:
        paths = {
            k: assets.path(v, frame)
            for k, v in {
                "source": (n.proxy if proxy and n.proxy else n.source),
                "field": n.field,
                "mask": n.mask,
                "protect": n.protect,
            }.items()
            if v
        }
        if n.id in values:
            raise ValueError(f"Duplicate node {n.id}")
        if n.op == "source":
            v = read(paths["source"])
        elif n.op == "over":
            v = blend(values[n.base], values[n.layer], 1, over=True)
        else:
            v = effect(n, values[n.base], paths, assets, frame, backend)
        if (
            v.shape != (size[1], size[0], 4)
            or not np.isfinite(v).all()
            or v[..., 3].min() < 0
            or v[..., 3].max() > 1.000001
        ):
            raise ValueError(f"Invalid dimensions, alpha or nonfinite pass {n.id}")
        values[n.id] = v
    return values[nodes[-1].id] if nodes else initial
