"""Matched projected motion, hybrid motion, and independent key-withholding trials."""

import argparse
import json
import os
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import cv2
import numpy as np
from study_keys import SHOTS
from study_material import Paint, combined, geometry, hair_layers

from astrally.direct.backends import save
from astrally.direct.field_motion import FieldSession, colorize, fields
from astrally.direct.fields import Fields, Mesh
from astrally.direct.sakuga import Pins, _textures, _world
from astrally.direct.sakuga_rig import Master
from astrally.movie.project import read_json, sha256


def keys_for(args, shot, hold):
    recipe = args.rigs / (shot + ".json")
    pins = Pins()
    master = Master.model_validate(read_json(pins.check(recipe, sha256(recipe))))
    _, _, rows = _world(args.stage / ("bound120-" + shot), master, pins, 120)
    ids = {}
    keys = []
    drawings = master.drawings[:3:2] if hold else master.drawings
    for drawing in drawings:
        atlas, source, _, _ = _textures(recipe.parent, master, drawing, pins, [832, 832], ids)
        im, labels = atlas["all"]
        original = np.asarray(source)
        if not np.array_equal(im[:, :, 3], original[:, :, 3]) or not np.array_equal(
            im[im[:, :, 3] > 0], original[im[:, :, 3] > 0]
        ):
            raise ValueError("Key coverage changed")
        keys.append(SimpleNamespace(tick=drawing.frame * 5, textures=atlas))
    hair = np.zeros(len(ids) + 1, np.uint8)
    for name, idx in ids.items():
        hair[idx] = name.startswith(("hair", "tail", "fringe", "curl"))
    return keys, pins, ids, hair, rows, master


def save_image(folder, t, im):
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"frame-{t:06d}.png"
    if file.exists() or not cv2.imwrite(str(file), cv2.cvtColor(im, cv2.COLOR_RGBA2BGRA), [16, 1]):
        raise ValueError("Expected fresh PNG output")
    return file


def pose_space(maps, joints, channels, amplitude):
    # Move the inverse UVs in bone coordinates, before sampling either key.
    # This also affects coverage and all attached pigment on both charts.
    a, b, w = maps
    field = np.zeros(a.shape, np.float32)
    for chain in (
        ("r_sleeve", "elbow", "wrist", "fist"),
        ("l_sleeve", "l_elbow", "l_wrist", "l_fist"),
    ):
        if not all(name in joints for name in chain):
            continue
        s, e, h, f = [np.array(joints[k][:2]) for k in chain]
        length = np.linalg.norm(h - e)
        if length < 1:
            raise ValueError("Collapsed forearm")
        x0, y0 = np.maximum(np.floor(np.minimum.reduce([s, e, h, f]) - length).astype(int), 0)
        x1, y1 = np.minimum(np.ceil(np.maximum.reduce([s, e, h, f]) + length).astype(int), 832)
        if min(x1 - x0, y1 - y0) <= 0:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        points = np.stack([xx + 0.5, yy + 0.5], axis=2)
        local = field[y0:y1, x0:x1]
        for start, stop, gain, width in (
            (s, e, channels["inner"] * 0.8, 0.38),
            (e, h, -channels["forearm"], 0.35),
            (h, f, -channels["wrist"], 0.42),
        ):
            tangent = stop - start
            scale = np.linalg.norm(tangent)
            if scale < 1:
                continue
            tangent /= scale
            normal = tangent[::-1] * [-1, 1]
            p = points - start
            u = (p @ tangent) / scale
            v = p @ normal
            radius = length * width
            influence = np.exp(-((v / radius) ** 4))
            if start is h:
                influence *= np.exp(-((u / 0.58) ** 2))
            elif start is e:
                influence *= np.exp(-(((u - 0.65) / 0.53) ** 2))
            else:
                influence *= np.exp(-(((u - 0.82) / 0.4) ** 2))
            move = v * gain * influence * amplitude
            local += move[:, :, None] * normal
    return (a + field, b + field, w), float(np.linalg.norm(field, axis=2).max())


def render(args, shot, session, hold):
    start = perf_counter()
    keys, pins, ids, hair, rows, master = keys_for(args, shot, hold)
    mesh = Mesh(args.root / "rigs" / shot)
    if mesh.meta["world_sha256"] != master.world_sha256:
        raise ValueError("Unmatched pose cache")
    driver = json.loads((mesh.folder / "drivers.json").read_text())
    if sha256(mesh.folder / "drivers.json") != mesh.meta["hashes"]["drivers.json"]:
        raise ValueError("Unverified drivers")
    raster = Fields(mesh)
    assembler = Paint(args.root / "study.dylib", hair)
    ink = np.asarray(read_json(args.profiles / (shot + "-paint.json"))["hair_shadow"], np.uint8)
    begin = master.start * 5
    ticks = [SHOTS[shot][1] * 5] if hold else list(range(begin, begin + 60))
    mode = args.mode
    fields_it = fields(session, keys, ticks) if session else None
    folder = args.root / mode / ("hold-" + shot if hold else "v4120-" + shot)
    folder.mkdir(parents=True)
    records = []
    for t in ticks:
        tick_start = perf_counter()
        key = next((key for key in keys if key.tick == t), None)
        row = dict(tick=t, key=bool(key))
        if key:
            img, labels = key.textures["all"]
            flags = np.zeros(labels.shape, np.uint8)
        else:
            a = max((k for k in keys if k.tick < t), key=lambda k: k.tick)
            b = min((k for k in keys if k.tick > t), key=lambda k: k.tick)
            u = (t - a.tick) / (b.tick - a.tick)
            if session:
                when, batch = next(fields_it)
                if when != t:
                    raise ValueError("Timestamp mismatch")
                row["neural_s"] = perf_counter() - tick_start
            now = perf_counter()
            g = geometry(raster, a.tick, b.tick, t)
            row["projection_s"] = perf_counter() - now
            row["valid_both"] = float((g[3] & g[4]).mean())
            if mode == "geometry":
                maps = g[:3]
            else:
                # Estimate confidence in separately advected alpha before replacing
                # it with owner-coherent coverage from the registered keys.
                maps = combined(g, batch[2])
                if hold:
                    jp, _ = colorize(batch, hair, ink)
                    save_image(args.root / "registered" / ("hold-" + shot) / "frames", t, jp)
            pose = driver[t - mesh.start][".L"]
            maps, row["max_joint_offset_px"] = pose_space(
                maps,
                rows[t]["characters"][master.character]["drawing_px"],
                pose["channels"],
                4 * u * (1 - u),
            )
            row["pose"] = pose["pose"]
            img, labels, flags, row["hair"] = assembler.render(a, b, *maps)
            if mode == "mixed":
                base, owners = colorize(batch, hair, ink)
                light, _ = colorize(batch, hair, ink, True)
                mask = (hair[owners] > 0) & (base[:, :, 3] > 16)
                row["hair"]["restored_brightness"] = float(
                    (light[:, :, :3].astype(float) - base[:, :, :3])[mask].mean()
                )
                row["hair"]["shadow_fill_pixels"] = int(
                    np.count_nonzero(mask & np.any(light != base, axis=2))
                )
                row["hair"]["dark_visible_before"] = int(
                    (mask & (base[:, :, :3].max(axis=2) < 50)).sum()
                )
                row["hair"]["dark_visible_after"] = int(
                    (
                        (hair[labels] > 0) & (img[:, :, 3] > 16) & (img[:, :, :3].max(axis=2) < 50)
                    ).sum()
                )
        row["render_s"] = perf_counter() - tick_start
        before = perf_counter()
        file = save_image(folder / "frames", t, img)
        row["sha256"] = sha256(file)
        row["missing"] = [k for k, v in ids.items() if not np.any(labels == v)]
        if not hold and t % 2 == 0:
            other = args.root / mode / ("v460-" + shot) / "frames"
            other.mkdir(parents=True, exist_ok=True)
            os.link(file, other / f"frame-{t // 2:06d}.png")
        if hold or t in (1218, 2412, 2895):
            np.savez_compressed(
                folder / f"layers-{t}.npz", owner=labels, **hair_layers(img, labels, hair, flags)
            )
        row["save_s"] = perf_counter() - before
        records.append(row)
    pins.verify()
    mesh.verify()
    raster.close()
    save(
        folder / "study.json",
        dict(
            shot=shot,
            mode=mode,
            parts=ids,
            elapsed_s=perf_counter() - start,
            key_ticks=[k.tick for k in keys],
            geometry=sha256(mesh.folder / "geometry.json"),
            frames=records,
        ),
    )
    print(shot, hold, round(perf_counter() - start, 3), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["geometry", "mixed"])
    for k in ("rigs", "stage", "root", "profiles"):
        p.add_argument(k, type=Path)
    p.add_argument("--trusted-library", type=Path)
    p.add_argument("--model", type=Path)
    args = p.parse_args()
    cv2.setNumThreads(2)
    session = None
    if args.mode == "mixed":
        session = FieldSession(args.trusted_library, args.model)
    try:
        for shot in SHOTS:
            for hold in (True, False):
                render(args, shot, session, hold)
    finally:
        if session:
            session.close()
