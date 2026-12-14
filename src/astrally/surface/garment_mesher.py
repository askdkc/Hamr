"""Measured, editable costume construction seeds. No artwork or body fit is inferred."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pydantic import Field, model_validator

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import Record, fingerprint, read_json, sha256

from .catalog import get
from .garments import construction_plan
from .materials import recipe

PI, TAU = math.pi, math.tau


class Fit(Record):
    version: str = "astrally.garment-fit/1"
    height_m: float = Field(default=1.69, ge=1.25, le=2.3, allow_inf_nan=False)
    shoulder_width_m: float = Field(default=0.38, ge=0.25, le=0.65, allow_inf_nan=False)
    chest_width_m: float = Field(default=0.32, ge=0.22, le=0.62, allow_inf_nan=False)
    chest_depth_m: float = Field(default=0.23, ge=0.14, le=0.45, allow_inf_nan=False)
    waist_width_m: float = Field(default=0.265, ge=0.16, le=0.57, allow_inf_nan=False)
    waist_depth_m: float = Field(default=0.18, ge=0.10, le=0.40, allow_inf_nan=False)
    hip_width_m: float = Field(default=0.35, ge=0.22, le=0.66, allow_inf_nan=False)
    hip_depth_m: float = Field(default=0.24, ge=0.14, le=0.48, allow_inf_nan=False)
    neck_width_m: float = Field(default=0.115, ge=0.07, le=0.25, allow_inf_nan=False)
    upper_arm_radius_m: float = Field(default=0.052, ge=0.03, le=0.12, allow_inf_nan=False)
    thigh_radius_m: float = Field(default=0.083, ge=0.043, le=0.15, allow_inf_nan=False)
    arm_length_m: float = Field(default=0.52, ge=0.32, le=0.8, allow_inf_nan=False)
    fit_clearance_mm: float = Field(default=5.0, ge=1.0, le=30.0, allow_inf_nan=False)
    hem_scale: float = Field(default=1.0, ge=0.75, le=1.35, allow_inf_nan=False)
    sleeve_scale: float = Field(default=1.0, ge=0.72, le=1.2, allow_inf_nan=False)
    opening_side: str = "right"

    @model_validator(mode="after")
    def physically_bounded(self):
        if self.version != "astrally.garment-fit/1":
            raise ValueError("unknown garment fit version")
        if self.opening_side not in {"left", "right"}:
            raise ValueError("opening_side must be left or right")
        if self.neck_width_m >= 0.8 * self.shoulder_width_m:
            raise ValueError("neck too wide for shoulder frame")
        if 4 * self.thigh_radius_m > self.hip_width_m * 1.22:
            raise ValueError("thigh radii cannot fit the supplied hip width")
        if self.arm_length_m >= 0.47 * self.height_m:
            raise ValueError("arm length exceeds torso height scale")
        return self


@dataclass
class Mesh:
    vertices: list = field(default_factory=list)
    faces: list = field(default_factory=list)
    uvs: list = field(default_factory=list)
    rigid_bone: str | None = None
    rigid_spans: list[tuple[str, int, int]] = field(default_factory=list)

    def record_rigid_patch(self, start):
        if self.rigid_bone is not None:
            self.rigid_spans.append((self.rigid_bone, start, len(self.vertices)))

    def patch(self, point, nu=36, nv=10, *, periodic=False, omit=None, material=0, reverse=False):
        """Sample one panel; deliberately omit faces, not alpha, for physical openings."""
        nx = nu if periodic else nu + 1
        k = len(self.vertices)
        coords = np.asarray([point(i / nu, j / nv) for j in range(nv + 1) for i in range(nx)])
        self.vertices.extend(coords.tolist())
        self.record_rigid_patch(k)
        station = coords.reshape(nv + 1, nx, 3)
        run = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(station, axis=0), axis=2).mean(axis=1))]
        loop = np.concatenate([station, station[:, :1]], axis=1) if periodic else station
        span = np.c_[
            np.zeros(nv + 1), np.cumsum(np.linalg.norm(np.diff(loop, axis=1), axis=2), axis=1)
        ]
        for j in range(nv):
            for i in range(nu):
                if omit and omit((i + 0.5) / nu, (j + 0.5) / nv):
                    continue
                nxt = (i + 1) % nx
                a, b = k + j * nx + i, k + j * nx + nxt
                c, d = b + nx, a + nx
                f = (a, b, c, d)
                uv = (
                    (span[j, i], run[j]),
                    (span[j, i + 1], run[j]),
                    (span[j + 1, i + 1], run[j + 1]),
                    (span[j + 1, i], run[j + 1]),
                )
                self.faces.append(list(reversed(f)) if reverse else f)
                self.uvs.append(list(reversed(uv)) if reverse else uv)

    def checked(self):
        if not self.faces or len(self.uvs) != len(self.faces):
            raise ValueError("empty garment patch")
        used = sorted({i for f in self.faces for i in f})
        remap = {i: j for j, i in enumerate(used)}
        verts = np.asarray(self.vertices)[used]
        if not np.isfinite(verts).all():
            raise ValueError("non-finite garment vertices")
        faces = np.asarray([[remap[i] for i in f] for f in self.faces], dtype=int)
        quads = verts[faces]
        area = np.linalg.norm(
            np.cross(quads[:, 1] - quads[:, 0], quads[:, 3] - quads[:, 0]), axis=1
        )
        if np.any(area < 1e-10):
            raise ValueError("degenerate garment quad")
        result = dict(vertices=verts.tolist(), faces=faces.tolist(), uvs=self.uvs)
        if self.rigid_spans:
            # Resolve each authored topology patch to one bone before vertex
            # culling. A wide thigh plate may cross X=0 without changing its
            # ownership, and independently moving plates never share vertices.
            owners = {}
            for bone, start, stop in self.rigid_spans:
                for i in range(start, stop):
                    if i in remap:
                        owners[remap[i]] = bone
            if len(owners) != len(verts) or any(len({owners[i] for i in f}) != 1 for f in faces):
                raise ValueError("rigid garment patch must have exactly one bone")
            result["bone_spans"] = []
            for bone, start, stop in self.rigid_spans:
                live = [remap[i] for i in range(start, stop) if i in remap]
                if live:
                    result["bone_spans"].append(
                        {"bone": bone, "start_vertex": live[0], "stop_vertex": live[-1] + 1}
                    )
        return result


def lerp(a, b, t):
    return a + (b - a) * t


def knot(z, rows, code):
    return float(np.interp(z, [v[0] for v in rows], [v[code] for v in rows]))


def torso(fit, theta, z, clearance=0.0, flare=0.0, front_bias=0.0):
    """Shared neck, shoulder, torso and hip envelope in body-relative coordinates."""
    profile = (
        (0.0, fit.hip_width_m * 0.50, fit.hip_depth_m * 0.54),
        (0.46, fit.hip_width_m * 0.50, fit.hip_depth_m * 0.50),
        (0.51, fit.hip_width_m * 0.49, fit.hip_depth_m * 0.50),
        (0.61, fit.waist_width_m * 0.50, fit.waist_depth_m * 0.50),
        (0.69, fit.chest_width_m * 0.50, fit.chest_depth_m * 0.50),
        (0.752, fit.chest_width_m * 0.53, fit.chest_depth_m * 0.43),
        (0.775, fit.shoulder_width_m * 0.49, fit.chest_depth_m * 0.36),
        (0.812, fit.neck_width_m * 0.51, fit.neck_width_m * 0.48),
        (0.86, fit.neck_width_m * 0.49, fit.neck_width_m * 0.47),
    )
    rx, ry = (knot(z, profile, i) for i in (1, 2))
    extra = flare * max(0.0, 0.55 - z) ** 1.35
    return (
        (rx + clearance + extra) * math.sin(theta),
        -(ry + clearance + extra * 0.72) * math.cos(theta) - front_bias,
        z * fit.height_m,
    )


def arm(fit, side, s):
    t = s * fit.arm_length_m
    return np.array(
        (side * (fit.shoulder_width_m * 0.5 + 0.32 * t), 0.0, 0.755 * fit.height_m - 0.947 * t)
    )


def leg(fit, side, s):
    return np.array(
        (side * (fit.hip_width_m * 0.25 + 0.044 * s), 0.018 * s, fit.height_m * (0.475 - 0.435 * s))
    )


def tube(mesh, path, radii, *, arc=TAU, phase=0.0, nu=28, nv=14):
    """Oriented varying cross-section, optionally with a real open sector."""
    forward = np.asarray(path(1.0)) - path(0.0)
    forward /= np.linalg.norm(forward)
    side = np.cross((0.0, 1.0, 0.0), forward)
    side /= np.linalg.norm(side)
    y = np.cross(forward, side)

    def p(u, v):
        w, h = radii(v)
        a = phase + u * arc
        return (np.asarray(path(v)) + side * w * math.cos(a) + y * h * math.sin(a)).tolist()

    mesh.patch(p, nu, nv, periodic=math.isclose(arc, TAU), reverse=True)


def ellipsoid(mesh, center, radius, *, low=0.12, high=PI - 0.12, arc=TAU, phase=0.0, scale=1.0):
    """A curved decorative panel, kept open at mounted ends."""
    x, y, z = center
    rx, ry, rz = (scale * r for r in radius)

    def p(u, v):
        longitude = phase + u * arc
        t = lerp(high, low, v)
        return (
            x + rx * math.sin(t) * math.sin(longitude),
            y - ry * math.sin(t) * math.cos(longitude),
            z + rz * math.cos(t),
        )

    mesh.patch(p, 28, 12, periodic=math.isclose(arc, TAU))


def path_tube(mesh, points, radius=0.006):
    """Small seam or closure on authorable fitted stations."""
    pts = np.asarray(points, float)
    distances = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    if np.min(np.diff(distances)) <= 1e-7:
        raise ValueError("duplicate seam station")
    k = len(mesh.vertices)
    nr = 8
    up = np.array((0.0, 1.0, 0.0))
    for i, p in enumerate(pts):
        tangent = pts[min(i + 1, len(pts) - 1)] - pts[max(0, i - 1)]
        tangent /= np.linalg.norm(tangent)
        ref = up if abs(float(tangent @ up)) < 0.9 else np.array((1.0, 0.0, 0.0))
        n = np.cross(ref, tangent)
        n /= np.linalg.norm(n)
        b = np.cross(tangent, n)
        mesh.vertices.extend(
            (p + radius * (n * math.sin(a * TAU / nr) + b * math.cos(a * TAU / nr))).tolist()
            for a in range(nr)
        )
    mesh.record_rigid_patch(k)
    for j in range(len(pts) - 1):
        for i in range(nr):
            a, b = k + j * nr + i, k + j * nr + (i + 1) % nr
            mesh.faces.append((a, b, b + nr, a + nr))
            mesh.uvs.append(
                (
                    (i / nr, distances[j] / distances[-1]),
                    ((i + 1) / nr, distances[j] / distances[-1]),
                    ((i + 1) / nr, distances[j + 1] / distances[-1]),
                    (i / nr, distances[j + 1] / distances[-1]),
                )
            )


def panel(
    mesh,
    fit,
    z0,
    z1,
    gap,
    *,
    start=-PI,
    arc=TAU,
    flare=0.0,
    vneck=0.0,
    shoulder=False,
    slit=0.0,
    pleat=0.0,
    bias=0.0,
    diagonal=0.0,
    curved_hem=0.0,
    split_closure=0.0,
):
    """Millimetre-clearance fitted surface, with explicit wrap, arm openings and slits."""
    bottom = z0 * fit.hem_scale if z0 < 0.34 else z0

    def point(u, v):
        theta = start + arc * u + diagonal * (v - 0.5)
        opening = vneck * (max(0.0, math.cos(theta)) ** 5)
        top = z1 - opening
        low = bottom + curved_hem * abs(math.sin(theta)) ** 1.6
        z = lerp(low, top, v)
        r = gap + pleat * (0.5 + 0.5 * math.cos(10 * theta)) * (1.0 - v * 0.67)
        return torso(fit, theta, z, r, flare, bias)

    def omit(u, v):
        a = start + arc * u + diagonal * (v - 0.5)
        at_side = abs(abs((a + PI) % TAU - PI) - PI / 2)
        # Smooth anatomical arm opening on both sides, open upward before the collar.
        z = point(u, v)[2] / fit.height_m
        arm_cut = shoulder and (at_side / 0.52) ** 2 + ((z - 0.738) / 0.060) ** 2 < 1
        side_slit = slit and v < slit and at_side < 0.105 * (1.0 - v / slit) + 0.028
        side = 1 if fit.opening_side == "left" else -1
        diag = 0.18 + 0.53 * (z - 0.696) / (0.807 - 0.696)
        closure_cut = split_closure and 0.697 < z < 0.809 and abs(a - side * diag) < split_closure
        return arm_cut or side_slit or closure_cut

    mesh.patch(point, 64, 24, periodic=math.isclose(arc, TAU), omit=omit)


def sleeves(g, f, tid, gap, *, short=False):
    end = 0.31 if short else 0.79
    if tid == "furisode":
        end = 0.76
    end = min(0.95, end * f.sleeve_scale)
    for side in (-1, 1):

        def path(s, side=side):
            return arm(f, side, lerp(-0.08, end, s))

        def widths(s):
            r = f.upper_arm_radius_m * (1 - 0.32 * s) + gap
            if tid in {"kimono", "furisode", "yukata"}:
                drop = {"kimono": 0.057, "furisode": 0.155, "yukata": 0.051}[tid]
                return (r + drop * math.sin(s * PI * 0.5), r + 0.021 * s)
            return r, r * 0.90

        tube(g, path, widths)


def _side_bone(bone, side):
    return f"{bone}.{'L' if side > 0 else 'R'}"


def legs(g, f, gap, *, short=False, joint=False, range_=None, bone=None):
    a, b = range_ or ((-0.07, 0.12) if short else (-0.025, 0.98))
    for side in (-1, 1):

        def path(s, side=side):
            return leg(f, side, lerp(a, b, s))

        def radius(v):
            s = lerp(a, b, v)
            r = f.thigh_radius_m * (1.0 - 0.55 * max(0.0, s)) + gap
            return (r * (0.96 if joint else 1.0), r * 0.88)

        if bone:
            g.rigid_bone = _side_bone(bone, side)
        tube(g, path, radius)


def ring(g, fit, z0, z1, gap, *, arc=TAU, start=-PI):
    panel(g, fit, z0, z1, gap, arc=arc, start=start)


def closure(g, f, z0, z1, gap, *, diagonal=0.0, buttons=0):
    side = 1 if f.opening_side == "left" else -1

    def angle(t):
        return side * (0.18 + diagonal * t)

    pts = [torso(f, angle(s), lerp(z0, z1, s), gap, 0.0, 0.005) for s in np.linspace(0, 1, 16)]
    path_tube(g, pts, 0.004)
    for s in np.linspace(0.13, 0.9, buttons) if buttons else ():
        p = torso(f, angle(s), lerp(z0, z1, s), gap + 0.006, 0.0, 0.003)
        ellipsoid(g, p, (0.013, 0.006, 0.006), low=0.22, high=PI - 0.22)


def _tailored_trim(mesh, points, width, *, fold=0.002):
    cut = np.asarray(points, dtype=float)

    def sample(t):
        s = min(len(cut) - 2, int(t * (len(cut) - 1)))
        k = t * (len(cut) - 1) - s
        p = lerp(cut[s], cut[s + 1], k)
        up = cut[min(len(cut) - 1, s + 1)] - cut[max(0, s - 1)]
        up[1] = 0.0
        up /= np.linalg.norm(up)
        return p, np.array([-up[2], 0.0, up[0]])

    def surface(u, v):
        base, cross = sample(v)
        result = base + cross * (u - 0.5) * width
        result[1] -= fold * math.sin(PI * u)
        return result.tolist()

    mesh.patch(surface, 7, 26)


def _crotch(mesh, fit, anchor=0.429, *, gap=0.005, curved=0.074):
    # Bridge the front/back banks at their actual geometry. The left/right
    # gusset edges stay open, rather than capping each leg aperture.
    def piece(u, v):
        angle = (u - 0.5) * 0.57
        z = anchor + curved * abs(math.sin(angle)) ** 1.6
        front = np.asarray(torso(fit, angle, z, gap))
        back = np.asarray(torso(fit, PI - angle, z, gap))
        out = lerp(front, back, v)
        out[2] -= fit.height_m * 0.027 * math.sin(PI * v)
        return out.tolist()

    mesh.patch(piece, 14, 20)


def wrap(g, f, tid, slot, gap):
    if slot == "lining":
        panel(g, f, 0.26, 0.782, gap, flare=0.035, vneck=0.055, shoulder=True)
    elif slot == "body-panels":
        # Back and wearer-right are the continuous base. Front remains open at its two hems.
        panel(
            g,
            f,
            0.20,
            0.802,
            gap,
            flare=0.07,
            vneck=0.053,
            start=0.10,
            arc=TAU - 0.19,
            shoulder=True,
            diagonal=-0.22,
        )
    elif slot == "overlap":
        # Positive X = wearer's left. This physically rides over the foundation at the front.
        panel(
            g,
            f,
            0.20,
            0.800,
            gap + 0.011,
            flare=0.07,
            vneck=0.063,
            start=-0.41,
            arc=1.24,
            diagonal=0.68,
            bias=0.006,
        )
    elif slot == "collar":
        for side in (-1.0, 1.0):
            pts = [
                torso(f, side * lerp(0.52, 0.05, t), lerp(0.782, 0.595, t), gap + 0.017, 0.0, 0.006)
                for t in np.linspace(0, 1, 18)
            ]
            _tailored_trim(g, pts, 0.041, fold=0.004)
    elif "sleeve" in slot:
        sleeves(g, f, tid, gap)
    elif slot == "obi":
        ring(g, f, 0.57, 0.645, gap + 0.025)
        width = f.waist_width_m * 0.90

        def fold(u, v):
            x = (u - 0.5) * width
            y = (
                f.waist_depth_m * 0.50
                + gap
                + 0.039
                + 0.035 * math.sin(PI * v) * (1.0 - 0.55 * (2 * u - 1) ** 2)
            )
            z = (
                f.height_m * 0.611
                + 0.094 * (v - 0.5)
                + 0.013 * math.sin(TAU * u) * math.sin(PI * v)
            )
            return (x, y, z)

        g.patch(fold, 28, 12)

        def knot_band(u, v):
            return (
                (u - 0.5) * 0.046,
                f.waist_depth_m * 0.50 + gap + 0.078 - 0.016 * (2 * v - 1) ** 2,
                f.height_m * 0.611 + (v - 0.5) * 0.115,
            )

        g.patch(knot_band, 9, 14)
    elif slot == "obiage":
        ring(g, f, 0.646, 0.665, gap + 0.025)
    else:
        ring(g, f, 0.600, 0.612, gap + 0.033)


def qipao(g, f, tid, slot, gap):
    short = tid == "qipao"
    hem = 0.285 if short else 0.13
    if slot in {"body-panels", "long-body-panels"}:
        panel(
            g,
            f,
            hem,
            0.815,
            gap,
            vneck=0.009,
            shoulder=True,
            slit=0.45 if short else 0.39,
            split_closure=0.069,
            flare=0.124 if short else 0.107,
        )
    elif "collar" in slot:
        ring(g, f, 0.802, 0.840, gap + 0.007)
    elif "sleeve" in slot:
        sleeves(g, f, tid, gap, short=short)
    elif "slit" in slot:
        for side in (-1, 1):
            for bank in (-1.0, 1.0):

                def facing(u, v, side=side, bank=bank):
                    theta = side * PI / 2 + bank * (lerp(0.129, 0.051, v) + 0.023 * u)
                    z = lerp(hem * f.hem_scale, lerp(hem, 0.815, 0.39), v)
                    return torso(f, theta, z, gap + 0.006, 0.124 if short else 0.107)

                g.patch(facing, 4, 18, reverse=(bank < 0))
    else:
        side = 1 if f.opening_side == "left" else -1
        pts = [
            torso(f, side * (0.18 + 0.53 * t), lerp(0.696, 0.807, t), gap + 0.007, 0.0, 0.005)
            for t in np.linspace(0, 1, 22)
        ]
        if "opening" in slot or not short:
            _tailored_trim(g, pts, 0.028, fold=0.002)
        if "opening" not in slot:
            # Frog toggles lie across the join, not a decorative stripe on the torso.
            for t in (0.16, 0.36, 0.59, 0.79):
                center = np.asarray(
                    torso(
                        f, side * (0.18 + 0.53 * t), lerp(0.696, 0.807, t), gap + 0.017, 0.0, 0.006
                    )
                )
                ellipsoid(g, center, (0.013, 0.005, 0.005), low=0.22, high=PI - 0.22)


def stretch(g, f, tid, slot, gap):
    if tid == "bikini":
        if slot == "top-panels":
            for side in (-1, 1):
                # Preserve bust curvature but don't merge the two cups.
                panel(
                    g, f, 0.651, 0.738, gap + 0.007, start=side * 0.37 - 0.31, arc=0.61, vneck=0.006
                )
        elif slot == "straps":
            for side in (-1, 1):
                pts = [
                    torso(
                        f, side * lerp(0.55, 2.89, t), 0.69 + 0.108 * math.sin(PI * t), gap + 0.009
                    )
                    for t in np.linspace(0, 1, 24)
                ]
                path_tube(g, pts, 0.010)
        elif slot == "underband":
            ring(g, f, 0.658, 0.680, gap + 0.007)
        else:
            panel(g, f, 0.43, 0.555, gap if slot == "lining" else gap + 0.008, curved_hem=0.089)
            if slot == "bottom-panels":
                _crotch(g, f, 0.43, gap=gap + 0.008, curved=0.089)
        return
    one = tid in {"onepiece_swim", "leotard", "gym_leotard"}
    if slot in {"front-panel", "back-panel"}:
        panel(
            g,
            f,
            0.429,
            0.793,
            gap,
            start=(-PI / 2 if slot == "front-panel" else PI / 2),
            arc=PI,
            vneck=0.043,
            shoulder=True,
            curved_hem=0.074,
        )
        if slot == "front-panel":
            _crotch(g, f, gap=gap)
    elif slot in {"body-panels", "torso"}:
        panel(
            g,
            f,
            0.418 if one else 0.456,
            0.796,
            gap,
            vneck=0.031 if one else 0.011,
            shoulder=True,
            curved_hem=0.075 if one else 0.0,
        )
        if one:
            _crotch(g, f, 0.418, gap=gap, curved=0.075)
    elif slot == "lining":
        panel(g, f, 0.44, 0.775, gap * 0.65, vneck=0.049, shoulder=True, curved_hem=0.062)
    elif slot in {"shoulder-panels", "arms-or-straps"}:
        for side in (-1, 1):
            pts = [
                torso(f, side * lerp(0.59, 2.58, t), 0.699 + 0.094 * math.sin(PI * t), gap + 0.010)
                for t in np.linspace(0, 1, 24)
            ]
            path_tube(g, pts, 0.012)
    elif slot in {"legs", "trousers"}:
        legs(g, f, gap, short=tid == "rashguard")
    elif slot in {"arms", "sleeves"}:
        sleeves(g, f, tid, gap, short=False)
    elif slot in {"neckline", "collar"}:
        ring(g, f, 0.791, 0.813, gap + 0.006)
    elif slot == "leg-bindings":
        for side in (-1, 1):

            def pp(t, side=side):
                theta = side * lerp(0.05, PI - 0.05, t)
                z = 0.435 + 0.075 * abs(math.sin(theta)) ** 1.6
                return torso(f, theta, z, gap + 0.009)

            path_tube(g, [pp(t) for t in np.linspace(0, 1, 28)], 0.005)
    elif slot == "contrast-panels":
        for side in (-1.0, 1.0):
            panel(
                g,
                f,
                0.49,
                0.745,
                gap + 0.006,
                start=side * 1.42 - 0.16,
                arc=0.32,
                diagonal=side * 0.48,
            )
    elif slot in {"zipper", "back-facing", "bonded-seams"}:
        if slot == "back-facing":
            panel(g, f, 0.53, 0.797, gap + 0.006, start=PI - 0.026, arc=0.052)
        elif slot == "bonded-seams":
            for side in (-1.0, 1.0):
                pts = [
                    torso(f, side * (1.55 + 0.06 * t), lerp(0.48, 0.742, t), gap + 0.004)
                    for t in np.linspace(0, 1, 24)
                ]
                path_tube(g, pts, 0.0025)
        else:
            closure(g, f, 0.553, 0.813, gap + 0.010, buttons=1)
    elif slot == "gusset":
        # Bridge front and back between the legs, leaving both leg apertures open.
        g.patch(
            lambda u, v: (
                f.hip_width_m * 0.45 * (u - 0.5),
                fit_depth(f, v),
                f.height_m * (0.43 - 0.028 * math.sin(PI * v)),
            ),
            14,
            12,
        )
    elif slot == "knee-panels":
        for side in (-1, 1):
            target = leg(f, side, 0.52)
            tube(
                g,
                lambda v, t=target: t + (0.0, 0.0, lerp(0.056, -0.056, v)),
                lambda v: (f.thigh_radius_m * 0.73 + gap, f.thigh_radius_m * 0.64 + gap),
                phase=PI / 2,
                arc=PI,
                nu=20,
            )
    else:
        raise ValueError(f"Unmapped stretch slot: {tid}/{slot}")


def fit_depth(f, v):
    return f.hip_depth_m * 0.40 * (2 * v - 1.0)


def tailored(g, f, tid, slot, gap):
    if tid == "hakama":
        if slot == "front-back":
            panel(g, f, 0.225, 0.58, gap, flare=0.21, pleat=0.008)
        elif slot == "pleats":
            for k in range(10):
                panel(
                    g,
                    f,
                    0.225,
                    0.567,
                    gap + 0.006,
                    start=k * TAU / 10 - 0.033,
                    arc=0.066,
                    flare=0.21,
                    pleat=0.008,
                )
        elif slot == "ties":
            ring(g, f, 0.565, 0.596, gap + 0.017)
        else:
            panel(g, f, 0.58, 0.618, gap + 0.019, start=PI - 0.45, arc=0.9)
        return
    if tid == "satin_gown":
        if slot == "bodice":
            panel(g, f, 0.58, 0.73, gap, vneck=0.015)
        elif slot == "skirt":
            panel(g, f, 0.15, 0.602, gap, flare=0.42)
        elif slot == "lining":
            panel(g, f, 0.17, 0.712, gap * 0.68, flare=0.38, vneck=0.023)
        elif slot == "darts":
            for side in (-1.0, 1.0):
                pts = [
                    torso(f, side * (0.19 + 0.27 * t), lerp(0.60, 0.708, t), gap + 0.004)
                    for t in np.linspace(0, 1, 16)
                ]
                path_tube(g, pts, 0.002)
        else:
            panel(g, f, 0.145, 0.159, gap + 0.007, flare=0.42)
        return
    if slot == "body-panels":
        panel(
            g,
            f,
            0.39 if tid == "fur_coat" else 0.495,
            0.812,
            gap,
            shoulder=True,
            start=0.032,
            arc=TAU - 0.064,
            vneck=0.022,
            flare=0.08 if tid == "fur_coat" else 0.0,
        )
    elif slot == "lining":
        panel(
            g,
            f,
            0.41,
            0.798,
            gap * 0.67,
            start=0.033,
            arc=TAU - 0.066,
            shoulder=True,
            vneck=0.022,
            flare=0.067,
        )
    elif slot == "sleeves":
        sleeves(g, f, tid, gap)
    elif slot == "collar":
        ring(g, f, 0.796, 0.830, gap + 0.009)
    elif slot == "cuffs":
        for side in (-1, 1):
            tube(
                g,
                lambda s, side=side: arm(f, side, lerp(0.744, 0.815, s) * f.sleeve_scale),
                lambda s: (f.upper_arm_radius_m * 0.78 + gap, f.upper_arm_radius_m * 0.728 + gap),
            )
    elif slot == "placket":
        panel(g, f, 0.495, 0.778, gap + 0.008, start=-0.08, arc=0.16)
    elif slot == "fur-trim":
        for side in (-1, 1):
            pts = [
                torso(f, side * lerp(0.19, 0.045, t), lerp(0.425, 0.779, t), gap + 0.02, 0.075)
                for t in np.linspace(0, 1, 28)
            ]
            path_tube(g, pts, 0.021)
        panel(g, f, 0.380, 0.410, gap + 0.018, flare=0.08, start=0.015, arc=TAU - 0.03)
    else:
        raise ValueError(f"Unmapped woven slot: {tid}/{slot}")


def armor(g, f, tid, slot, gap):
    h = f.height_m
    bulky = 1.23 if tid == "fantasy_knight" else 0.93 if tid == "light_armor" else 1.0
    if slot == "helmet":
        # The front is physically open horizontally around the visor. The brow and chin remain.
        ellipsoid(
            g, (0.0, 0.0, 0.907 * h), (0.081 + gap, 0.097 + gap, 0.109 * h), low=0.18, high=0.96
        )
        ellipsoid(
            g,
            (0.0, 0.0, 0.907 * h),
            (0.081 + gap, 0.097 + gap, 0.109 * h),
            low=0.96,
            high=2.29,
            phase=0.46,
            arc=TAU - 0.92,
        )
        ellipsoid(
            g, (0.0, 0.0, 0.907 * h), (0.081 + gap, 0.097 + gap, 0.109 * h), low=2.26, high=2.85
        )
    elif slot == "gorget":
        ring(g, f, 0.785, 0.840, gap + 0.011)
    elif slot in {"breastplate", "breastguard", "backplate", "cuirass", "torso-frame", "fairings"}:
        rear = slot == "backplate"
        start = PI / 2 - 0.07 if rear else -PI / 2 - 0.03
        if slot in {"cuirass", "torso-frame", "fairings"}:
            if slot == "torso-frame":
                start, arc = -PI / 2, PI
                panel(g, f, 0.614, 0.771, gap + 0.024, start=PI * 0.36, arc=0.18)
                panel(g, f, 0.614, 0.771, gap + 0.024, start=-PI * 0.41, arc=0.18)
            else:
                start, arc = -PI, TAU
        else:
            arc = PI + 0.09
        panel(
            g,
            f,
            0.623 if slot == "breastguard" else 0.581,
            0.801,
            gap + 0.023 * bulky,
            start=start,
            arc=arc,
            vneck=0.016,
            shoulder=True,
        )
    elif slot in {"pauldrons", "shoulders", "shoulder-lames"}:
        for side in (-1, 1):
            g.rigid_bone = _side_bone("upper_arm", side)
            for idx in range(3 if slot == "shoulder-lames" else 2):
                ellipsoid(
                    g,
                    (
                        side * (f.shoulder_width_m * 0.51 + 0.013 * idx),
                        0.0,
                        (0.757 - 0.023 * idx) * h,
                    ),
                    ((0.09 + gap) * bulky, (0.089 + gap) * bulky, 0.063 * bulky),
                    low=0.18,
                    high=1.84,
                    phase=side * 0.16,
                    arc=TAU - 0.50,
                    scale=1.0 - 0.11 * idx,
                )
    elif slot in {"elbows", "forearms", "upper-arms", "gauntlets", "hand-plates", "arms"}:
        sections = {
            "elbows": (("forearm", 0.445, 0.550),),
            "forearms": (("forearm", 0.562, 0.863),),
            "upper-arms": (("upper_arm", 0.131, 0.445),),
            "gauntlets": (("forearm", 0.866, 1.03),),
            "hand-plates": (("forearm", 0.866, 1.0),),
            "arms": (("upper_arm", 0.14, 0.444), ("forearm", 0.560, 0.873)),
        }
        for bone, a, b in sections[slot]:
            for side in (-1, 1):
                g.rigid_bone = _side_bone(bone, side)
                tube(
                    g,
                    lambda v, side=side, a=a, b=b: arm(f, side, lerp(a, b, v)),
                    lambda v: (
                        f.upper_arm_radius_m * lerp(1.10, 0.77, v) + gap,
                        f.upper_arm_radius_m * lerp(0.97, 0.70, v) + gap,
                    ),
                    arc=TAU - 0.85,
                    phase=0.62,
                )
    elif slot in {"waist", "waist-lames", "pelvis", "hip-links", "abdomen"}:
        freq = 3 if slot in {"abdomen", "waist-lames"} else 1
        for j in range(freq):
            panel(
                g,
                f,
                0.514 + 0.025 * j,
                0.563 + 0.025 * j,
                gap + 0.020 - 0.002 * j,
                start=-1.60 if slot == "waist-lames" else -PI,
                arc=3.20 if slot == "waist-lames" else TAU,
            )
    elif slot in {"thighs", "thigh-lames", "thigh-links", "knees", "shins", "legs"}:
        bands = {
            "thighs": (("thigh", 0.05, 0.44),),
            "thigh-lames": (("thigh", 0.05, 0.19), ("thigh", 0.18, 0.32), ("thigh", 0.31, 0.46)),
            "thigh-links": (("thigh", 0.072, 0.44),),
            "knees": (("shin", 0.44, 0.55),),
            "shins": (("shin", 0.55, 0.95),),
            "legs": (("thigh", 0.06, 0.44), ("shin", 0.55, 0.94)),
        }
        for bone, a, b in bands[slot]:
            legs(g, f, gap + 0.015, joint=slot == "knees", range_=(a, b), bone=bone)
    elif slot in {"sabatons", "foot-plates", "boots"}:
        for side in (-1, 1):
            g.rigid_bone = _side_bone("shin", side)
            x, y, z = leg(f, side, 0.984)
            ellipsoid(
                g,
                (x, y - 0.031, z - 0.013),
                (0.05 + gap, 0.104 + gap, 0.046),
                low=0.24,
                high=1.98,
                phase=0.15,
                arc=TAU - 0.36,
            )
    elif slot in {"underlayer", "innersuit", "joint-undergarment", "mail"}:
        panel(g, f, 0.445, 0.809, gap * 0.44, vneck=0.013)
        sleeves(g, f, "bodysuit", gap * 0.35)
        legs(g, f, gap * 0.44)
    elif slot == "belt":
        ring(g, f, 0.575, 0.617, gap + 0.037)
    elif slot == "cape":
        # Above the cuirass's rear envelope, with narrow neck anchors and
        # a wider falling hem. Don't place the entire cape beneath steel.
        def drape(u, v):
            theta = PI + (u - 0.5) * lerp(1.86, 1.06, v)
            bottom = 0.235 + 0.014 * math.cos(TAU * u)
            top = 0.793 - 0.018 * abs(2.0 * u - 1.0) ** 1.5
            z = lerp(bottom, top, v)
            ribs = 0.010 * (1 - v) * (0.5 + 0.5 * math.cos(8 * TAU * u))
            return torso(f, theta, z, gap + 0.055 + ribs, 0.23)

        g.patch(drape, 54, 23)
        # Disjoint cloth tabs join the drape to the neck-band contact shelf
        # rather than drawing a mounting stripe on the steel.
        for u in (0.22, 0.78):
            point = np.asarray(drape(u, 1.0))

            def tab(x, t, point=point):
                out = point + ((x - 0.5) * 0.023, -0.047 * t, 0.012 * math.sin(PI * t))
                return out.tolist()

            g.patch(tab, 5, 11)
    elif slot == "trim":
        for side in (-1.0, 1.0):
            pts = [
                torso(f, side * (0.16 + 0.56 * t), lerp(0.74, 0.62, t), gap + 0.05)
                for t in np.linspace(0, 1, 24)
            ]
            path_tube(g, pts, 0.006)
    elif slot == "lacing":
        for side in (-1, 1):
            for j in range(3):
                pts = [
                    torso(
                        f,
                        side * lerp(0.71, 0.18, t),
                        lerp(0.61 + 0.032 * j, 0.65 + 0.032 * j, t),
                        gap + 0.038,
                    )
                    for t in np.linspace(0, 1, 16)
                ]
                path_tube(g, pts, 0.004)
    else:
        raise ValueError(f"Unmapped decorative armor slot: {tid}/{slot}")


WRAP = {"kimono", "furisode", "yukata"}
QIPAO = {"qipao", "qipao_long"}
STRETCH = {
    "onepiece_swim",
    "bikini",
    "rashguard",
    "leotard",
    "gym_leotard",
    "bodysuit",
    "latex_suit",
    "wetsuit",
}
ARMOR = {"plate_full", "samurai", "fantasy_knight", "sci_fi_full", "powered_exo", "light_armor"}


def _soft_anchor(slot):
    if any(x in slot for x in ("shoulder", "pauldron", "upper-arm", "sleeve", "arm")):
        return "upper_arm"
    if any(x in slot for x in ("knee", "shin", "foot", "sabat", "boot")):
        return "shin"
    if any(x in slot for x in ("thigh", "leg")):
        return "thigh"
    return "torso"


def build_ir(template: str, fit: Fit):
    construction = construction_plan(template)
    raw = construction["based_on"]
    if template in WRAP:
        maker = wrap
    elif template in QIPAO:
        maker = qipao
    elif template in STRETCH:
        maker = stretch
    elif template in ARMOR:
        maker = armor
    else:
        maker = tailored
    pieces = []
    for slot in construction["slots"]:
        section = slot["id"]
        rigid = slot["category"] == "plate"
        g = Mesh(rigid_bone=("head" if section == "helmet" else "torso") if rigid else None)
        nominal = fit.fit_clearance_mm / 1000
        gap = nominal + (slot["layer"] - 1) * 0.003
        if template in STRETCH:
            gap = nominal * 0.72 + (slot["layer"] - 1) * 0.002
        maker(g, fit, template, section, gap)
        mesh = g.checked()
        if rigid and "bone_spans" not in mesh:
            raise ValueError(f"Missing authored bone span for {template}/{section}")
        material = get(slot["material_id"])["parameters"]
        nominal_wall = material["thickness_mm"] / 1000
        thick = 0.0035 if rigid else min(0.0025, max(0.00045, nominal_wall))
        pieces.append(
            {
                **mesh,
                "id": section,
                "name": "Costume." + section,
                "material": slot["material_id"],
                "layer": slot["layer"],
                "binding": slot["binding"],
                "side": slot["side"],
                # Legacy summary only; bone_spans are the actual rig contract.
                "bone": mesh["bone_spans"][0]["bone"].split(".")[0]
                if rigid
                else _soft_anchor(section),
                "thickness_m": thick,
                "bevel_m": min(thick * 0.44, 0.0012) if rigid else 0.0,
                "role": "rigid_decorative_shell" if rigid else "editable_tailored_panel",
            }
        )
    proxy = Mesh()
    panel(proxy, fit, 0.442, 0.866, 0.0)
    sleeves(proxy, fit, "bodysuit", -0.004)
    legs(proxy, fit, -0.004)
    ellipsoid(proxy, (0.0, 0.0, fit.height_m * 0.925), (0.074, 0.087, fit.height_m * 0.073))
    for side in (-1, 1):
        hand = arm(fit, side, 0.840)
        ellipsoid(proxy, hand, (0.030, 0.026, 0.045), low=0.17, high=2.97)
        x, _, _ = leg(fit, side, 1.0)
        ellipsoid(proxy, (x, -0.034, 0.046), (0.047, 0.080, 0.037), low=0.16, high=2.981)
    bones = {
        "torso": ((0.0, 0.0, fit.height_m * 0.50), (0.0, 0.0, fit.height_m * 0.80)),
        "head": ((0.0, 0.0, fit.height_m * 0.84), (0.0, 0.0, fit.height_m * 0.984)),
    }
    for side, tag in ((1, "L"), (-1, "R")):
        for label, fn, a, b in (
            ("upper_arm", arm, 0.0, 0.47),
            ("forearm", arm, 0.47, 0.98),
            ("thigh", leg, 0.0, 0.50),
            ("shin", leg, 0.50, 1.0),
        ):
            bones[label + "." + tag] = (fn(fit, side, a).tolist(), fn(fit, side, b).tolist())
    return {
        "version": "astrally.garment-construction/1",
        "template": template,
        "fit": fit.model_dump(),
        "source_seed_sha256": fingerprint(raw),
        "construction": construction["requirements"],
        "pieces": pieces,
        "proxy": proxy.checked(),
        "bones": bones,
        "limitations": [
            "Analytic sizing proxy, not arbitrary-body fitting, a scan or image reconstruction.",
            "Editable panel surfaces and atlas materials, not production sewing patterns.",
            "Rigid anchors only; no automatic cloth drape, skin weights or motion clearance.",
            "Retail textile artist parameters are not measured physical constants.",
        ],
    }


def _write(path: Path, data):
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        out.write("\n")


def _invoke(work: Path, request: dict, blender: str | None):
    path = work / "request.json"
    _write(path, request)
    cmd = [
        resolve_blender(blender),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        *blender_worker(
            Path(__file__).with_name("garment_mesher_blender.py"),
            str(path),
            render=request["render"],
            device="metal",
        ),
    ]
    with (work / "blender.log").open("x") as log:
        proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=420)
    if proc.returncode:
        raise ValueError((work / "blender.log").read_text(errors="replace")[-4000:])
    path.unlink()


def create(
    template: str, fit: Fit, out: Path, *, blender=None, render=False, angles=(0.0,), pixels=640
):
    if not 1 <= len(angles) <= 8 or not all(math.isfinite(x) and -180 <= x <= 180 for x in angles):
        raise ValueError("expected 1–8 camera yaws in ±180 degrees")
    if len(set(angles)) != len(angles):
        raise ValueError("camera yaws must be distinct")
    if not 256 <= pixels <= 1280:
        raise ValueError("portrait width must be 256–1280")
    out = out.absolute()
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"choose a fresh directory: {out}")
    ir = build_ir(template, fit)
    mats = [
        recipe(get(i), uv_span=(1000.0, 1000.0))
        for i in sorted({p["material"] for p in ir["pieces"]})
    ]
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".garment-mesh-") as temp:
        stage = Path(temp)
        _write(stage / "garment.json", ir)
        _invoke(
            stage,
            {"render": render, "angles": list(angles), "pixels": pixels, "materials": mats},
            blender,
        )
        result = read_json(stage / "evidence.json")
        if result["reopened"] is not True or len(result["verified_pieces"]) != len(ir["pieces"]):
            raise ValueError("Blender save/reopen verification incomplete")
        if render and (not result["metal_devices"] or len(result["frames"]) != len(angles)):
            raise ValueError("requested Metal evidence is missing")
        hashes = {p.name: sha256(p) for p in stage.iterdir() if p.is_file()}
        result.update(
            {
                "template": template,
                "directory": str(out),
                "assets_sha256": hashes,
                "reference_fidelity_verified": False,
                "motion_collision_verified": False,
            }
        )
        (stage / "evidence.json").unlink()
        _write(stage / "evidence.json", result)
        out.mkdir()
        installed = []
        try:
            for p in stage.iterdir():
                target = out / p.name
                os.link(p, target)
                installed.append(target)
        except OSError:
            for target in installed:
                target.unlink(missing_ok=True)
            if not any(out.iterdir()):
                out.rmdir()
            raise
    return result


def contact_patch(ir: dict, part: str, side: str, *, limit=310, mapping=False):
    """Pick connected surface cells directly from the authored panel, not a substitute sphere."""
    if ir.get("version") != "astrally.garment-construction/1":
        raise ValueError("expected mesh IR v1")
    value = next((row for row in ir["pieces"] if row["id"] == part), None)
    if value is None or value["binding"] == "rigid" or value["role"] != "editable_tailored_panel":
        raise ValueError("hair-cloth needs a generated deformable garment part")
    if not 40 <= limit <= 380:
        raise ValueError("cloth extraction limit must be 40–380 quads")
    p = np.asarray(value["vertices"], float)
    faces = np.asarray(value["faces"], int)
    centers = p[faces].mean(axis=1)
    direction = {"front": -1.0, "back": 1.0, "either": 0.0}[side]
    if not np.isfinite(p).all() or p.shape[1] != 3 or faces.shape[1] != 4:
        raise ValueError("invalid surface IR")
    # Shoulder-side seed; the broader high part of garment is preferable to the hem.
    ztop = max(centers[:, 2])
    score = (
        3.0 * abs(centers[:, 2] - (ztop - 0.075))
        + 0.65 * abs(centers[:, 0])
        - 0.75 * centers[:, 1] * direction
    )
    ids = np.argsort(score).tolist()
    links = {}
    for i, face in enumerate(faces):
        for a, b in zip(face, np.roll(face, -1), strict=True):
            links.setdefault(tuple(sorted((a, b))), []).append(i)
    neighbours = [set() for _ in faces]
    for matches in links.values():
        if len(matches) == 2:
            a, b = matches
            neighbours[a].add(b)
            neighbours[b].add(a)
    # Filter disconnected fittings (e.g. cape mount tabs) before selecting
    # the solver patch, using true mesh-edge connectivity.
    todo = set(range(len(faces)))
    largest = set()
    while todo:
        seed = min(todo)
        group = {seed}
        stack = [seed]
        todo.remove(seed)
        while stack:
            n = stack.pop()
            follow = neighbours[n] & todo
            group.update(follow)
            todo -= follow
            stack.extend(follow)
        if len(group) > len(largest):
            largest = group
    seed = next(i for i in ids if i in largest)
    selected = set()
    opened = {seed}
    while opened and len(selected) < limit:
        i = min(opened, key=lambda f: (score[f], f))
        opened.remove(i)
        selected.add(i)
        opened.update(neighbours[i] - selected)
    surface = faces[sorted(selected)]
    used = sorted({int(i) for row in surface for i in row})
    if not 40 <= len(used) <= 512:
        raise ValueError("cannot find a connected patch inside the cloth solver budget")
    vertex = np.asarray([[p[i, 0], p[i, 2], -p[i, 1]] for i in used])
    inverse = {key: k for k, key in enumerate(used)}
    triangles = [[inverse[i] for i in (a, b, c)] for a, b, c, d in surface]
    triangles += [[inverse[i] for i in (a, c, d)] for a, b, c, d in surface]
    height = vertex[:, 1]
    top = float(np.max(height))
    pins = np.flatnonzero(height >= top - 0.011).tolist()
    if len(pins) < 3:
        pins = np.argsort(height)[-3:].tolist()
    patch = {
        "version": "astrally.contact-cloth/1",
        "vertices_m": vertex.tolist(),
        "triangles": triangles,
        "pins": pins,
        "thickness_m": float(value["thickness_m"]),
        "inverse_mass": 0.55,
    }
    if mapping:
        return patch, {
            "version": "astrally.contact-cloth-mapping/1",
            "part": part,
            "layer": value["layer"],
            "blender_object": value["name"],
            "vertex_ordinals_to_mesh": used,
            "blender_to_sim_axes": ["x", "z", "-y"],
            "sim_to_blender_axes": ["x", "-z", "y"],
            "geometry_sha256": fingerprint(value),
        }
    return patch


def _contact(args) -> int:
    try:
        ir = read_json(args.ir)
        patch, mapping = contact_patch(ir, args.part, args.side, limit=args.limit, mapping=True)
        mapping_path = args.output.with_suffix(".mapping.json")
        if mapping_path.exists() or mapping_path.is_symlink():
            raise FileExistsError(str(mapping_path))
        _write(args.output, patch)
        mapping.update({"ir_sha256": sha256(args.ir), "patch_sha256": sha256(args.output)})
        try:
            _write(mapping_path, mapping)
        except OSError:
            args.output.unlink(missing_ok=True)
            raise
        vertices = np.asarray(patch["vertices_m"])
        owner = next(row for row in ir["pieces"] if row["id"] == args.part)
        data = {
            "path": str(args.output.absolute()),
            "mapping": str(mapping_path.absolute()),
            "part": args.part,
            "layer": owner["layer"],
            "vertex_count": len(vertices),
            "triangles": len(patch["triangles"]),
            "pins": len(patch["pins"]),
            "aabb_m": [vertices.min(axis=0).tolist(), vertices.max(axis=0).tolist()],
            "input_sha256": sha256(args.ir),
            "patch_sha256": sha256(args.output),
        }
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"astrally surface garment-contact: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


def _main(args) -> int:
    try:
        fit = Fit.model_validate(read_json(args.fit)) if args.fit else Fit()
        if args.ir_only:
            if args.render:
                raise ValueError("--ir-only does not render")
            result = build_ir(args.template, fit)
            args.output.mkdir(exist_ok=False)
            path = args.output / "garment.json"
            _write(path, result)
            result = {"template": args.template, "pieces": len(result["pieces"]), "ir": str(path)}
        else:
            result = create(
                args.template,
                fit,
                args.output,
                blender=args.blender,
                render=args.render,
                angles=args.angles,
                pixels=args.pixels,
            )
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(f"astrally surface garment-mesh: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


def register(ops: argparse._SubParsersAction):
    cmd = ops.add_parser(
        "garment-mesh", help="Generate editable fitted costume panels from a catalog seed"
    )
    cmd.add_argument("template")
    cmd.add_argument("-o", "--output", type=Path, required=True)
    cmd.add_argument("--fit", type=Path, help="Versioned analytic fit measurements in metres")
    cmd.add_argument("--blender")
    cmd.add_argument("--render", action="store_true", help="Require Cycles Metal, no CPU fallback")
    cmd.add_argument(
        "--ir-only", action="store_true", help="Generate indexed SI mesh packet, no Blender"
    )
    cmd.add_argument("--angles", type=float, nargs="+", default=[0.0])
    cmd.add_argument("--pixels", type=int, default=640)
    cmd.set_defaults(func=_main)
    contact = ops.add_parser(
        "garment-contact", help="Extract a connected real garment patch for coupled cloth"
    )
    contact.add_argument("ir", type=Path)
    contact.add_argument("part")
    contact.add_argument("output", type=Path)
    contact.add_argument("--side", choices=["front", "back", "either"], default="either")
    contact.add_argument("--limit", type=int, default=310)
    contact.set_defaults(func=_contact)
