"""Projected independent roots and per-part history buffers for rigged cels."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from astrally.movie.project import fingerprint, read_json, sha256

from .backends import Data
from .pose import Rig, Segment, unit
from .timeline import Timeline
from .world import World, _validate, _view, compile_scene, project, transforms


class Binding:
    def __init__(self, folder: Path, rig: Rig, clock: Timeline, edit: Data):
        self.path = folder / "report.json"
        self.pin = sha256(self.path)
        report = read_json(self.path)
        if (
            self.path.is_symlink()
            or report.get("version") != "astrally.world/1"
            or report.get("clock") != clock.info()
            or report["edit"] != edit
            or report["size"] != rig.size
            or rig.character not in report["characters"]
            or fingerprint(report["frames"]) != report["frames_sha256"]
            or fingerprint(report["recipe"]) != report.get("recipe_fingerprint")
            or fingerprint(report["characters"]) != report["characters_sha256"]
        ):
            raise ValueError("World rig clock, edit, character or data mismatch")
        self.scene = World.model_validate(report["recipe"])
        _validate(self.scene)
        if (self.scene.fps, self.scene.start, self.scene.end) != (
            clock.source,
            clock.start,
            clock.end,
        ):
            raise ValueError("World source clock mismatch")
        compile_scene(self.scene, clock)
        self.actor = self.scene.characters[rig.character]
        self.surface = None
        self.indices = report["characters"][rig.character].get("attachment_indices", {})
        if self.indices:
            state = folder / f"{rig.character}-state.npy"
            surface = report["characters"][rig.character]["surface"]
            if state.is_symlink() or sha256(state) != surface["state_sha256"]:
                raise ValueError("Changed world particle state")
            self.surface = np.load(state, allow_pickle=False)
        self.depths = {}
        self.roots = {}
        for bone in rig.bones:
            joint = self.roots[bone.parent] if bone.parent else bone.world_joint
            if joint not in self.actor.joints and joint not in self.indices:
                raise ValueError(f"Bind every root to a world joint: {bone.name}")
            self.roots[bone.name] = joint
        self.frames = {r["tick_120"]: r["characters"][rig.character] for r in report["frames"]}

    def __call__(self, t):
        # Use the saved projection at delivery times, and the exact same rig
        # and camera functions between samples for the 240 Hz spring solver.
        if t in self.frames:
            ref = self.frames[t]
            self.depths = {k: ref["joints"][j][2] for k, j in self.roots.items()}
            return {k: complex(*p) for k, p in ref["drawing_px"].items()}
        poses = transforms(self.scene, t)
        _, matrix = _view(self.scene, t)
        xy = project(np.array([poses[j][:3, 3] for j in self.actor.joints]), matrix, t)
        result = {k: complex(*p[:2]) for k, p in zip(self.actor.joints, xy, strict=True)}
        if self.surface is not None:
            i = int(t - self.scene.start)
            u = t - self.scene.start - i
            state = self.surface[i] * (1 - u) + self.surface[min(i + 1, len(self.surface) - 1)] * u
            uv = project(state, matrix, t)
            result.update({k: complex(*uv[index, :2]) for k, index in self.indices.items()})
        for a in self.actor.accents:
            if a.start <= t < a.end:
                result[a.joint] += complex(*a.offset_px)
        return result


def _ink(gray, parts):
    # Same 3x3 range as the two PIL rank filters, including the replicated border.
    padded = np.pad(np.asarray(gray), 1, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, (3, 3))
    low = np.full(parts.shape, 255, np.uint8)
    high = np.zeros(parts.shape, np.uint8)
    for i in range(3):
        for j in range(3):
            np.minimum(low, windows[:, :, i, j], out=low)
            np.maximum(high, windows[:, :, i, j], out=high)
    return (high - low > 32) & (parts != 0)


def _archive(path, **arrays):
    # NPZ with lossless, low-latency deflate. Fixed entry dates for deterministic digests.
    with ZipFile(path, "x", compression=ZIP_DEFLATED, compresslevel=1) as bundle:
        for key, value in arrays.items():
            with bundle.open(key + ".npy", "w", force_zip64=True) as stream:
                np.lib.format.write_array(stream, np.asarray(value), allow_pickle=False)


class Passes:
    """Backward motion in pixels. Never infer correspondence across a redraw."""

    def __init__(self, folder: Path, rig: Rig):
        self.folder = folder
        folder.mkdir()
        names = [b.name for b in rig.bones] + [c.id for c in rig.hair]
        self.ids = {name: i + 1 for i, name in enumerate(names)}
        self.shape = (rig.size[1], rig.size[0])
        self.previous = {}
        self.last = None

    def begin(self):
        self.parts = np.zeros(self.shape, np.uint32)
        self.depth = np.zeros(self.shape, np.float32)
        self.motion = np.zeros((*self.shape, 2), np.float32)
        self.invalid = np.ones(self.shape, bool)
        self.current = {}

    def add(self, name, layer, segment: Segment, depth, art, rigid):
        obj = self.ids[name]
        mask = np.asarray(layer.getchannel("A")) >= 128
        self.parts[mask] = obj
        self.depth[mask] = depth
        self.invalid[mask] = True
        self.motion[mask] = 0
        self.current[name] = (segment, art)
        if not rigid or name not in self.previous or self.last is None:
            return
        old, prior = self.previous[name]
        if prior != art:
            return
        y, x = np.nonzero(mask)
        here = x + 0.5 + 1j * (y + 0.5)
        prev = old.base + (here - segment.base) * unit(old.angle - segment.angle)
        self.motion[y, x, 0] = (prev - here).real
        self.motion[y, x, 1] = (prev - here).imag
        u, v = np.floor(prev.real).astype(int), np.floor(prev.imag).astype(int)
        ok = (u >= 0) & (u < self.shape[1]) & (v >= 0) & (v < self.shape[0])
        self.invalid[y[ok], x[ok]] = self.last[v[ok], u[ok]] != obj

    def save(self, canvas: Image.Image, frame: int, tick: int) -> Data:
        path = self.folder / f"frame-{frame:06d}.npz"
        # Conservative ink candidates include interior luminance edges.
        gray = canvas.convert("L")
        ink = _ink(gray, self.parts)
        _archive(
            path,
            tick_120=tick,
            depth_m=self.depth,
            object_id=self.parts,
            backward_px=self.motion,
            occlusion=self.invalid,
            line_art=ink,
        )
        self.previous, self.last = self.current, self.parts
        return dict(
            sha256=sha256(path),
            history_pixels=int((~self.invalid).sum()),
            visible_pixels=int((self.parts != 0).sum()),
        )
