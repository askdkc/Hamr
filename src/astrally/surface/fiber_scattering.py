"""Offline, reciprocal RGB reflection fit. The only targets are pinned angular samples.

This is a random-feature network with a ridge-fitted readout and optional
joint optimization. The held-out residual and finite directional energy audit
must accompany the weights, even when the fit is poor.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field

from astrally.movie.project import Record, read_json, sha256

from . import catalog, master
from .fiber_panel import save

Row = Annotated[list[float], Field(min_length=9, max_length=9)]
WIDTH = 64


class Measurements(Record):
    version: Literal["astrally.angular-reflection/1"]
    basis: Literal["measured", "offline_render", "synthetic_test"]
    unit: Literal["sr^-1"]
    training: list[Row] = Field(min_length=80, max_length=100000)
    holdout: list[Row] = Field(min_length=8, max_length=20000)


def features(wi, wo):
    """Directions point away from the surface, expressed in warp, weft, normal axes."""
    if wi.shape != wo.shape or wi.ndim != 2 or wi.shape[1] != 3:
        raise ValueError("expected paired XYZ directions")
    for w in (wi, wo):
        if np.any(w[:, 2] <= 0) or not np.allclose(np.linalg.norm(w, axis=1), 1, atol=1e-5):
            raise ValueError("expected unit directions in the upper hemisphere")
    # Sums and upper triangle of the difference outer product are invariant
    # to exchanging light and view. Preserve azimuth relative to the warp.
    i, j = np.triu_indices(3)
    diff = wi - wo
    return np.column_stack((wi + wo, diff[:, i] * diff[:, j]))


def hidden(x, weights):
    return np.column_stack((np.ones(len(x)), np.tanh(x @ weights[:, :-1].T + weights[:, -1])))


def predict(model, wi, wo):
    if model["version"] != "astrally.fiber-reflection-net/1":
        raise ValueError("unsupported fibre reflection model")
    inputs = np.asarray(model["hidden"], float)
    outputs = np.asarray(model["readout"], float)
    if (
        inputs.shape != (WIDTH, 10)
        or outputs.shape != (WIDTH + 1, 3)
        or not np.isfinite(inputs).all()
        or not np.isfinite(outputs).all()
    ):
        raise ValueError("invalid model weights")
    x = features(np.asarray(wi, float), np.asarray(wo, float))
    return np.expm1(np.clip(hidden(x, inputs) @ outputs, 0, np.log1p(10000)))


def audit(model):
    # Equal solid-angle quadrature of f(wi,wo) * cos(theta_i).
    mu, phi = np.meshgrid((np.arange(24) + 0.5) / 24, np.arange(48) * np.pi / 24)
    r = np.sqrt(1 - mu**2)
    wi = np.stack((r * np.cos(phi), r * np.sin(phi), mu), axis=-1).reshape(-1, 3)
    estimates = []
    for z in (1, 0.7, 0.2):
        for angle in (0, np.pi / 4, np.pi / 2, 3 * np.pi / 4):
            t = np.sqrt(1 - z * z)
            wo = np.broadcast_to([t * np.cos(angle), t * np.sin(angle), z], wi.shape)
            result = predict(model, wi, wo) * wi[:, 2:3]
            estimates.append(2 * np.pi * result.mean(axis=0))
    return float(np.max(estimates))


def refine(x, target, weights, coeff, steps):
    """Fit both layers to log response, leaving the evaluation set untouched."""
    from scipy.optimize import minimize

    design = np.column_stack((x, np.ones(len(x))))
    split = weights.size

    def unpack(v):
        return v[:split].reshape(weights.shape), v[split:].reshape(coeff.shape)

    def objective(v):
        w, c = unpack(v)
        z = np.tanh(design @ w.T)
        residual = z @ c[1:] + c[0] - target
        back = (residual @ c[1:].T) * (1 - z * z)
        grad = np.concatenate(
            ((back.T @ design).ravel(), residual.sum(axis=0), (z.T @ residual).ravel())
        )
        return 0.5 * (np.sum(residual**2) + 1e-5 * (v @ v)), grad + 1e-5 * v

    result = minimize(
        objective,
        np.r_[weights.ravel(), coeff.ravel()],
        jac=True,
        method="L-BFGS-B",
        options={"maxiter": steps},
    )
    if not np.isfinite(result.fun) or not np.isfinite(result.x).all():
        raise ValueError("nonfinite angular fit")
    return unpack(result.x)


def fit(path: Path, source: str, out: Path, *, steps=0):
    record = master.load(path)
    item = record.sources[source]
    samples = catalog.resolve_path(path.parent, item.file, item.sha256)
    if samples.stat().st_size > 40_000_000:
        raise ValueError("angular table exceeds 40 MB")
    dataset = Measurements.model_validate(read_json(samples))
    if item.sha256 != sha256(samples):
        raise ValueError("angular data changed during read")
    train, test = (np.asarray(part, float) for part in (dataset.training, dataset.holdout))
    for data in (train, test):
        if not np.isfinite(data).all() or np.any((data[:, 6:] < 0) | (data[:, 6:] > 10000)):
            raise ValueError("expected finite nonnegative RGB BRDF values up to 10000")
    x = features(train[:, :3], train[:, 3:6])
    hold = features(test[:, :3], test[:, 3:6])
    keys = {tuple(row) for row in x.round(7)}
    if len(keys) < 80 or any(tuple(row) in keys for row in hold.round(7)):
        raise ValueError("use distinct angular training and holdout pairs, including reciprocals")
    rng = np.random.default_rng(73)
    weights = rng.normal(0, 0.8, (WIDTH, 10)).astype(np.float32)
    h = hidden(x, weights)
    coeff = np.linalg.solve(h.T @ h + 1e-4 * np.eye(WIDTH + 1), h.T @ np.log1p(train[:, 6:]))
    if not 0 <= steps <= 2000:
        raise ValueError("expected 0 to 2000 optimizer iterations")
    if steps:
        weights, coeff = refine(x, np.log1p(train[:, 6:]), weights, coeff, steps)
    model = dict(
        version="astrally.fiber-reflection-net/1",
        master_sha256=record.digest,
        source_sha256=item.sha256,
        basis=dataset.basis,
        conditions=item.conditions,
        hidden=weights.astype(np.float32).tolist(),
        readout=coeff.astype(np.float32).tolist(),
    )
    pred = predict(model, test[:, :3], test[:, 3:6])
    error = pred - test[:, 6:]
    peak = audit(model)
    metrics = dict(
        train=len(train),
        optimizer_steps_limit=steps,
        holdout=len(test),
        holdout_rmse=float(np.sqrt(np.mean(error**2))),
        holdout_max_abs=float(np.max(abs(error))),
        max_sampled_reflectance=peak,
        sampled_energy_excess=peak > 1,
        approved=False,
    )
    model["diagnostics"] = metrics
    save(out, model)
    return dict(
        **metrics,
        model_sha256=sha256(out),
        basis=dataset.basis,
        weight_bytes_float32=4 * (weights.size + coeff.size),
    )


def evaluate(model_file, wi, wo):
    model = read_json(model_file)
    return dict(
        rgb_per_sr=predict(model, [wi], [wo])[0].tolist(),
        basis=model["basis"],
        master_sha256=model["master_sha256"],
        diagnostics=model["diagnostics"],
    )
