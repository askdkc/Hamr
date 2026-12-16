"""Per-corner UV charts with one padded triangle per tile."""

import math

import numpy as np
from PIL import Image

from .volume import _visible, foreground


def _charts(count, size):
    columns = math.ceil(math.sqrt(count))
    pitch = size // columns
    if pitch < 5:
        raise ValueError("Increase atlas_size or reduce the number of surface triangles")
    row, col = np.divmod(np.arange(count), columns)
    origin = np.column_stack((col, row)) * pitch
    corners = np.array([[0, 0], [1, 0], [0, 1]]) * (pitch - 3) + 1.5
    uv = (origin[:, None, :] + corners) / size
    uv[:, :, 1] = 1 - uv[:, :, 1]
    return uv, columns, pitch


def _registered(asset, root, size, mode):
    with Image.open(asset.resolve(root), formats=["PNG"]) as im:
        if im.size != size or im.mode != mode or im.n_frames != 1:
            raise ValueError(f"Expected one registered {mode} PNG")
        return np.asarray(im)


def bake(path, mesh, subject, panels, root, recipe, triangles, normals):
    from .appearance import linear
    from .overlay import _still

    settings = subject.appearance
    size = settings.atlas_size
    uv, columns, pitch = _charts(len(triangles), size)
    mesh["faces"] = triangles.tolist()
    mesh["corner_uv"] = uv.round(8).reshape(-1, 2).tolist()
    points = np.asarray(mesh["vertices"])
    colors = linear(mesh["colors_srgb"])
    # Project texels into each registered view. Use the same 2x z buffer
    # as the vertex fit so a hidden surface never samples foreground paint.
    views = []
    for name, view in subject.views.items():
        art = _still(panels[name].image.resolve(root))
        owner = _visible(mesh, view, art.size, ownership=True)
        mask = foreground(view, art) > 0.5
        rgb = np.asarray(art)[:, :, :3]
        shade = (
            _registered(settings.shadows[name], recipe.parent, art.size, "L")
            if name in settings.shadows
            else None
        )
        glow = (
            _registered(settings.reflections[name], recipe.parent, art.size, "RGB")
            if name in settings.reflections
            else None
        )
        views.append(
            (
                view.project(points, art.size),
                owner,
                mask,
                rgb,
                shade,
                glow,
                settings.lights.get(name),
            )
        )
    pixels = np.zeros((size, size, 3), np.uint8)
    missing = 0
    for start in range(0, size * size, 65536):
        flat = np.arange(start, min(start + 65536, size * size))
        y, x = np.divmod(flat, size)
        face = (y // pitch) * columns + (x // pitch)
        valid = (face < len(triangles)) & (x < columns * pitch)
        face = face[valid]
        # Clamp gutters to the triangle to avoid colour bleed at chart seams.
        bc = np.column_stack((x[valid] % pitch - 1, y[valid] % pitch - 1)).clip(0, pitch - 3) / (
            pitch - 3
        )
        bc /= np.maximum(1, bc.sum(axis=1, keepdims=True))
        weights = np.column_stack((1 - bc.sum(axis=1), bc))
        ids = triangles[face]

        def interpolate(values, weights=weights, ids=ids):
            return np.einsum("ij,ijk->ik", weights, values[ids])

        n = interpolate(normals)
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        votes = np.full((len(views), len(ids), 3), np.nan, np.float32)
        for vote, (proj, owner, mask, rgb, shade, glow, light) in zip(votes, views, strict=True):
            u, v = np.floor(interpolate(proj) * 2).astype(int).T
            inside = (u >= 0) & (v >= 0) & (u < owner.shape[1]) & (v < owner.shape[0])
            u, v = u.clip(0, owner.shape[1] - 1), v.clip(0, owner.shape[0] - 1)
            observed = inside & (owner[v, u] == face) & mask[v // 2, u // 2]
            sample = (v[observed] // 2, u[observed] // 2)
            pigment = linear(rgb[sample])
            if glow is not None:
                pigment -= linear(glow[sample])
            gain = np.ones(len(pigment))
            if light:
                key = np.array(light.direction)
                gain *= light.fill + (1 - light.fill) * np.maximum(
                    n[observed] @ (key / np.linalg.norm(key)), 0
                )
            if shade is not None:
                gain *= shade[sample] / 255
            pigment /= np.maximum(gain[:, None], 0.05)
            pigment[gain < 0.05] = np.nan
            vote[observed] = pigment
        unseen = ~np.isfinite(votes[:, :, 0]).any(axis=0)
        missing += int(unseen.sum())
        votes[0, unseen] = interpolate(colors)[unseen]
        base = np.nanmedian(votes, axis=0).clip(0, 1)
        srgb = np.where(base <= 0.0031308, 12.92 * base, 1.055 * base ** (1 / 2.4) - 0.055)
        pixels[y[valid], x[valid]] = np.rint(255 * srgb).astype(np.uint8)
    Image.fromarray(pixels).save(path)
    return missing
