"""Run the learned silk reflection function for arbitrary ray pairs on Apple GPUs."""

import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from astrally.movie.project import read_json, sha256

from . import fiber_scattering as brdf
from .fiber_panel import save
from .native_materials import _run

ROOT = Path(__file__).resolve().parent
HOST = ROOT / "fiber_reflection.mm"
KERNEL = ROOT / "fiber_reflection.metal"


def packet(model, wi, wo, pdf):
    """Return packed weights and local rays. PDF zero means evaluate f without weighting."""
    if not 1 <= len(wi) <= 4194304:
        raise ValueError("ray budget exceeded")
    wi, wo = np.asarray(wi, dtype="<f4"), np.asarray(wo, dtype="<f4")
    if wi.shape != (len(wi), 3) or wi.shape != wo.shape:
        raise ValueError("expected paired XYZ directions")
    for w in (wi, wo):
        if (
            not np.isfinite(w).all()
            or not np.allclose(np.linalg.norm(w, axis=1), 1, atol=1e-5)
            or np.any(w[:, 2] <= 0)
        ):
            raise ValueError("expected outward unit rays")
    pdf = np.asarray(pdf, dtype="<f4")
    if pdf.shape != (len(wi),) or not np.isfinite(pdf).all() or np.any(pdf < 0):
        raise ValueError("expected nonnegative solid angle densities")
    brdf.predict(model, wi[:1], wo[:1])
    net = np.concatenate([np.ravel(model[k]) for k in ("hidden", "readout")]).astype("<f4")
    events = np.zeros((len(wi), 8), "<f4")
    events[:, :3] = wi
    events[:, 3] = pdf
    events[:, 4:7] = wo
    return net, events


def scatter(model, wi, wo, pdf):
    net, events = packet(model, wi, wo, pdf)
    if sys.platform != "darwin" or not (clang := shutil.which("clang++")):
        raise RuntimeError("native silk kernel requires macOS, Metal and clang++")
    with TemporaryDirectory(prefix="astrally-silk-") as tmp:
        exe, weights, rays, result = [Path(tmp) / s for s in ("silk", "weights", "rays", "rgb")]
        net.tofile(weights)
        events.tofile(rays)
        _run(
            [
                clang,
                "-std=c++20",
                "-O2",
                "-fobjc-arc",
                "-framework",
                "Foundation",
                "-framework",
                "Metal",
                str(HOST),
                "-o",
                str(exe),
            ]
        )
        proof = json.loads(_run([str(exe), str(KERNEL), str(weights), str(rays), str(result)]))
        rgb = np.fromfile(result, dtype="<f4").reshape(-1, 4)
    if (
        not proof["device"]
        or proof["events"] != len(wi)
        or len(rgb) != len(wi)
        or not np.isfinite(rgb).all()
        or np.any(rgb < 0)
    ):
        raise ValueError("invalid GPU response")
    return rgb[:, :3], proof


def cosine_grid(nmu=30, nphi=36):
    # Truncated cosine sampling on the measured cap. Integral of cosine is pi*(1-0.32²).
    u, v = np.meshgrid((np.arange(nmu) + 0.5) / nmu, (np.arange(nphi) + 0.5) / nphi)
    r = np.sqrt((1 - 0.32**2) * u.ravel())
    phi = 2 * np.pi * v.ravel()
    wi = np.stack((r * np.cos(phi), r * np.sin(phi), np.sqrt(1 - r * r)), axis=1)
    return wi, wi[:, 2] / (np.pi * (1 - 0.32**2))


def probe(root, out):
    model = read_json(root / "network.json")
    report = read_json(root / "evaluation.json")
    if (
        sha256(root / "network.json") != report["model_sha256"]
        or sha256(root / "angles.json") != model["source_sha256"]
        or report["sampled_energy_excess"]
    ):
        raise ValueError("unverified angular input")
    a = np.asarray(read_json(root / "angles.json")["holdout"], float)
    if a.shape != (2048, 9):
        raise ValueError("expected the calibrated silk holdout")
    wi, wo = a[:, :3], a[:, 3:6]
    inc, pdf = cosine_grid()
    n = len(wi)
    m = len(inc)
    # Include both orders of every held-out pair, then integrate a unit-radiance field.
    values, receipt = scatter(
        model,
        np.vstack((wi, wo, np.tile(inc, (n, 1)))),
        np.vstack((wo, wi, np.repeat(wo, m, axis=0))),
        np.r_[np.zeros(n * 2), np.tile(pdf, n)],
    )
    raw = values[:n]
    diff = float(abs(raw - brdf.predict(model, wi, wo)).max())
    reciprocal = float(abs(raw - values[n : 2 * n]).max())
    energy = values[2 * n :].reshape(n, m, 3).mean(axis=1, dtype=np.float64)
    estimates = np.stack(
        [
            brdf.predict(model, inc, np.broadcast_to(view, inc.shape)).mean(axis=0)
            for view in wo[::128]
        ]
    )
    integration = float(abs(energy[::128] - np.pi * (1 - 0.32**2) * estimates).max())
    if max(diff, reciprocal, integration) > 1e-4 or energy.max() > 1:
        raise ValueError("GPU mismatch or excess energy")
    out.mkdir(parents=True, exist_ok=False)
    path = out / "response.npz"
    np.savez(path, holdout=raw, cap_reflectance=energy)
    proof = dict(
        **receipt,
        version="astrally.silk-metal/1",
        model_sha256=report["model_sha256"],
        kernel_sha256=sha256(KERNEL),
        host_sha256=sha256(HOST),
        response_sha256=sha256(path),
        pairs=n,
        incident_per_view=m,
        minimum_cosine=0.32,
        max_abs_error=diff,
        max_reciprocity_error=reciprocal,
        rmse=float(np.sqrt(np.mean((raw - a[:, 6:]) ** 2))),
        max_cap_reflectance=float(energy.max()),
        integration_max_abs_error=integration,
        cpu_reference_views=len(estimates),
        approved=False,
    )
    save(out / "metal.json", proof)
    return proof
