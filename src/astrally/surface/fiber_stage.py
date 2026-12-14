"""Reproducible macro fixture. All coordinates use a single Y-up, metre-scale chart."""

from pathlib import Path

import numpy as np

from astrally.movie.project import read_json, sha256

from . import fiber_contact, master
from .fiber_calibration import SILK_SHA
from .fiber_panel import save

SPAN = 0.060
FRAMES = 48
FPS = 24
CHART = fiber_contact.Chart((-0.042, -0.024), (0.00075, 0.00075), (65, 113))


def border(x):
    u = (x / SPAN + 0.5) * 1024
    return (270 - (378 - 0.09 * (u - 512) + 58 * np.sin(u / 172))) * SPAN / 1024


def fabric(x, y):
    return (
        0.0019 * np.sin(176 * x + 92 * y + 0.33 * np.sin(95 * y))
        + 0.00057 * np.cos(410 * x + 156 * y)
        + 0.00026 * np.sin(647 * x - 91 * y)
        + 0.00013 * np.cos(1230 * y - 710 * x)
    )


def lock(n, points, diameter):
    rng = np.random.default_rng(184)
    u = (np.arange(n)[:, None] + rng.uniform(size=(n, 1))) / n
    t = np.linspace(0, 1, points)
    fly = rng.random((n, 1)) < 0.045
    phase = rng.uniform(0, 6.28, (n, 1))
    group = np.sin(u * 62 + 1.3 * np.cos(19 * u))
    length = rng.normal(0, 10, (n, 1)) + 11 * group + 9 * np.cos(u * 13)
    free = rng.normal(size=(n, 1)) * 6 + fly * 55 * rng.normal(size=(n, 1))

    # Curves continue beyond the top of the camera. Disconnect fine ends from the primary lock.
    def bezier(a, b, c, d):
        return (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t**2 * c + t**3 * d

    x = bezier(486 + 410 * u, 574 + 284 * u, 296 + 215 * u, 142 + 217 * u + length + free)
    y = bezier(
        -71 + np.cos(35 * u) * 11,
        214 + 28 * u,
        139 + 76 * u,
        483 - 195 * np.clip((u - 0.29) / 0.71, 0, 1) ** 0.72 + 0.73 * length,
    )
    x += np.sin(t * 8 + u * 14) * 13 + group * 6 * np.sin(t * 6) + free * t * (1 - t)
    y += 12 * np.cos(u * 19 + t * 6) + 4 * np.sin(phase + t * 9)
    x = (x - 512) * SPAN / 1024
    y = (270 - y) * SPAN / 1024
    layers = rng.uniform(0, 0.0013, (n, 1))
    z = (
        0.0038 * (1 - t)
        + layers
        + 0.0005 * (1 + np.cos(45 * u + t * 8))
        + 0.00038 * np.sin(phase + t * 8)
        + fly * 0.0013 * (1 - t)
        + fabric(x, y) * t
    )
    z += 0.0014 * (1 - t**2)
    radius = (
        diameter
        * 0.5
        * np.clip(rng.normal(1, 0.10, (n, 1)), 0.66, 1.33)
        * (0.12 + 0.88 * (1 - t**10) ** 0.58)
    )
    pigment = np.clip(0.41 + 0.056 * np.cos(49 * u) + rng.normal(0, 0.11, (n, 1)), 0.12, 0.74)
    return np.stack((x, y, z), axis=2), radius, pigment.ravel()


def poses(rest, skin, x, y, frames):
    phase = np.linspace(0, 1, rest.shape[1])
    local = np.linspace(0, 1, len(rest))[:, None]
    start = rest[:, :1, :]
    rel = rest - start
    for f in range(-9, frames):
        t = f / (frames - 1)
        delay = 0.11 * phase + 0.035 * np.cos(local * 9)
        u = np.clip((t - delay) / 0.83, 0, 1)
        gust = np.sin(u * np.pi) ** 2 * (0.067 + 0.006 * np.sin(22 * local))
        angle = gust - 0.019 * np.sin(4 * np.pi * u) * np.sin(u * np.pi)
        c, s = np.cos(angle), np.sin(angle)
        h = rest.copy()
        h[..., 0] = start[..., 0] + rel[..., 0] * c - rel[..., 1] * s
        h[..., 1] = start[..., 1] + rel[..., 0] * s + rel[..., 1] * c
        h[..., 2] += gust * phase * 0.009
        pressure = np.exp(-(((x + 0.006) / 0.014) ** 2) - ((y + 0.005) / 0.013) ** 2)
        yield h, skin + 0.00088 * pressure * np.sin(np.pi * np.clip(t, 0, 1)) ** 2


def stage(calibration: Path, out: Path, *, strands=768, points=36):
    if not (16 <= strands <= 4096 and 12 <= points <= 80 and strands * points <= 120000):
        raise ValueError("unsupported diagnostic density")
    material = master.load(calibration / "master.json")
    optics = read_json(calibration / "network.json")
    report = read_json(calibration / "evaluation.json")
    if (
        material.digest != optics["master_sha256"]
        or material.sources["rgl"].sha256 != SILK_SHA
        or report["source_sha256"] != SILK_SHA
        or report["master_sha256"] != material.digest
        or optics["basis"] != "measured"
        or any(report[k] != v for k, v in optics["diagnostics"].items())
        or report["model_sha256"] != sha256(calibration / "network.json")
        or optics["source_sha256"] != material.sources["scan"].sha256
        or report["sampled_energy_excess"]
    ):
        raise ValueError("stale or invalid measured fit")
    properties = dict(master.load(calibration / "mulberry_s9.json").properties())
    hair = dict(master.load(calibration / "hair_shaft.json").properties())
    diameter = hair["fiber_diameter"].value * 1e-6
    thickness = properties["thickness_mm"].value * 0.001
    density = properties["areal_density"].value
    out.mkdir(parents=True, exist_ok=False)
    yy, xx = np.indices(CHART.shape)
    x = xx * CHART.pitch[0] + CHART.origin[0]
    y = yy * CHART.pitch[1] + CHART.origin[1]
    sheet = fabric(x, y)
    skin = sheet - 0.5 * thickness - 0.00012
    band = border(x) - y
    trim = np.where((band > -0.0014) & (band < 0.0049), 0.00039, 0.000026)
    rest, radii, pigment = lock(strands, points, diameter)
    results = []
    hair_positions = []
    cloth = []
    body = []
    for h, c, b, metrics in fiber_contact.solve(
        CHART,
        rest,
        radii,
        sheet,
        skin,
        trim,
        poses(rest, skin, x, y, FRAMES),
        thickness=thickness,
        areal_density=density,
        fps=FPS,
        substeps=8,
        iterations=4,
        friction=0.11,
    ):
        if metrics["frame"] <= 9:
            continue
        metrics["frame"] -= 9
        results.append(metrics)
        hair_positions.append(h.astype("<f4"))
        cloth.append(c.astype("<f4"))
        body.append(b.astype("<f4"))
    data = out / "stage.npz"
    np.savez(
        data,
        x=x,
        y=y,
        radius=radii,
        pigment=pigment,
        hair=hair_positions,
        cloth=cloth,
        body=body,
        trim=trim,
    )
    summary = dict(
        version="astrally.fiber-stage/1",
        frames=results,
        fps=FPS,
        span_m=SPAN,
        thickness_m=thickness,
        areal_density=density,
        hair_diameter_m=diameter,
        pitch_m=[properties[k + "_spacing"].value * 0.001 for k in ("warp", "weft")],
        stage_sha256=sha256(data),
        model_sha256=report["model_sha256"],
        geometry_masters={
            name: sha256(calibration / (name + ".json")) for name in ("mulberry_s9", "hair_shaft")
        },
        max_tip_travel_m=float(
            np.linalg.norm(
                np.array(hair_positions)[:, :, -1] - hair_positions[0][:, -1], axis=-1
            ).max()
        ),
        limit=(
            "height-field skin, trim envelope and fabric, sampled time, "
            "no overhangs or hair-hair friction"
        ),
        approved=False,
    )
    save(out / "contact.json", summary)
    return summary


def body_study(asset_path, body, bone, calibration, out, strands=768):
    """Run the same all-strand load on a registered body surface at each rig pose."""
    import subprocess
    from dataclasses import asdict

    from astrally.blender_bridge.runner import blender_worker, resolve_blender

    asset = read_json(asset_path)
    source = asset_path.parent / "master.blend"
    pin = sha256(source)
    if (
        asset["version"] != "astrally.master/1"
        or pin != asset["source_sha256"]
        or body not in asset["body"]
        or not 16 <= strands <= 4096
    ):
        raise ValueError("invalid body, source digest or strand count")
    poses_list = asset["poses"]
    if (
        not poses_list
        or any(type(k) is not int for k in poses_list)
        or not 2 <= max(poses_list) - min(poses_list) + 1 <= 120
    ):
        raise ValueError("need 2 to 120 frames for a body test")
    timeline = list(range(min(poses_list), max(poses_list) + 1))
    out.mkdir(parents=True, exist_ok=False)
    request = dict(
        source_sha256=pin,
        asset_sha256=sha256(asset_path),
        body=body,
        rig=asset["rig"],
        bone=bone,
        frames=timeline,
        chart=asdict(CHART),
    )
    save(out / "body-request.json", request)
    worker = Path(__file__).with_name("fiber_body_blender.py")

    def run_worker(mode):
        cmd = [
            resolve_blender(),
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            str(source.resolve()),
            "--python-exit-code",
            "1",
            *blender_worker(
                worker,
                mode,
                str(out.resolve()),
            ),
        ]
        path = out / (mode + ".log")
        with path.open("xb") as log:
            result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode or sha256(source) != pin:
            raise ValueError(f"body {mode} failed, inspect {path}")

    run_worker("sampling")
    sampled = read_json(out / "body-measurements.json")
    if sha256(out / "body.npz") != sampled["body_data_sha256"]:
        raise ValueError("changed body surfaces")
    with np.load(out / "body.npz", allow_pickle=False) as data:
        skin, basis = data["skin"], data["basis"]
    props = dict(master.load(calibration / "mulberry_s9.json").properties())
    hair = dict(master.load(calibration / "hair_shaft.json").properties())
    thickness = props["thickness_mm"].value * 0.001
    clearance = 0.00035
    # The original rig is immutable. Deflection is confined to an outer contact shell.
    shell = skin + clearance
    sheet = shell[0] + 0.5 * thickness + 0.00012
    rest, radii, _ = lock(strands, 36, hair["fiber_diameter"].value * 1e-6)
    ids, w = CHART.mapping(rest[..., :2].reshape(-1, 2))
    local = np.sum(sheet.ravel()[ids] * w, axis=1).reshape(radii.shape)
    rest[..., 2] += local - fabric(rest[..., 0], rest[..., 1]) * np.linspace(0, 1, radii.shape[1])
    targets = ((rest, shell[i]) for i in [0] * 6 + list(range(len(skin))))
    run = fiber_contact.solve(
        CHART,
        rest,
        radii,
        sheet,
        shell[0],
        np.zeros_like(sheet),
        targets,
        thickness=thickness,
        areal_density=props["areal_density"].value,
        follow_skin=True,
        fps=FPS,
        substeps=8,
        iterations=4,
    )
    proof = []
    solved = []
    for h, c, s, row in run:
        if row["frame"] <= 6:
            continue
        idx = row["frame"] - 7
        row["frame"] = timeline[idx]
        row["max_skin_deformation_m"] = float(abs(shell[idx] - s).max())
        row["min_original_body_gap_m"] = float((c - thickness / 2 - skin[idx]).min())
        row["min_hair_body_gap_m"] = float(CHART.gaps(h, skin[idx], radii)[0].min())
        if min(row["min_original_body_gap_m"], row["min_hair_body_gap_m"]) < 0:
            raise ValueError(f"contact penetrated original rig at {timeline[idx]}")
        proof.append(row)
        solved.append((h, c, s))
    packet = out / "coupled.npz"
    np.savez(
        packet,
        hair=[a for a, _, _ in solved],
        cloth=[b for _, b, _ in solved],
        compliant_skin=[c for _, _, c in solved],
        radius=radii,
        thickness=thickness,
        local_to_world=basis,
    )
    run_worker("audit")
    report = dict(
        version="astrally.fiber-body/1",
        shell_clearance_m=clearance,
        source_sha256=pin,
        sample=sampled,
        frames=proof,
        packet_sha256=sha256(packet),
        audit_sha256=sha256(out / "body-audit.json"),
        max_bone_travel_m=float(np.linalg.norm(basis[:, :3, 3] - basis[0, :3, 3], axis=1).max()),
        max_skin_shape_change_m=float(abs(skin - skin[0]).max()),
        approved=False,
    )
    save(out / "body-contact.json", report)
    return report
