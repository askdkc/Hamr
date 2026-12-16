"""Import calibrated RGB angles from a pinned RGL BSDF, keeping distinct specimens separate."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

from astrally.movie.project import sha256

from . import fiber_scattering, master
from .fiber_panel import save

SILK_URL = "https://d38rqfq1h7iukm.cloudfront.net/media/materials/aniso_sari_silk_2color/aniso_sari_silk_2color_rgb.bsdf"
SILK_SHA = "9340fa1d6dcd2fa281b62f4882f739634c50c097a27ba6eef4332e051301b192"


def angles(path, count=16384):
    import mitsuba as mi

    mi.set_variant("scalar_rgb")
    bsdf = mi.load_dict(dict(type="measured", filename=str(path.resolve())))
    si = mi.SurfaceInteraction3f()
    ctx = mi.BSDFContext()
    rng = np.random.default_rng(1729)
    # Restrict the calibration to usable studio angles. Sample uniform solid angles.
    z = rng.uniform(0.32, 1, (count, 2))
    phi = rng.uniform(-np.pi, np.pi, z.shape)
    r = np.sqrt(1 - z * z)
    pairs = np.stack([r * np.cos(phi), r * np.sin(phi), z], axis=-1)
    values = []
    for wi, wo in pairs:
        si.wi = mi.Vector3f(*wi)
        # Mitsuba's eval includes the cosine on the sampled direction.
        values.append(np.asarray(bsdf.eval(ctx, si, mi.Vector3f(*wo)), float) / wo[2])
    values = np.asarray(values)
    if not np.isfinite(values).all():
        raise ValueError("non-finite BSDF data")
    return np.column_stack((pairs.reshape(count, 6), np.maximum(0, values))), int(
        (values < 0).sum()
    )


def reference_masters(out):
    # These are geometrical references, not measured properties of the RGL optical sample.
    records = [
        (
            "mulberry_s9",
            "https://www.ijert.org/drape-behaviour-of-silk-apparel-fabrics-with-radial-seams",
            "Table 1, S9, mulberry satin-sateen B. Conversion from 126 EPI, 96 PPI, 150 g/m².",
            {
                "warp_spacing": 25.4 / 126,
                "weft_spacing": 25.4 / 96,
                "areal_density": 0.150,
                "thickness_mm": 0.40,
            },
        ),
        (
            "hair_shaft",
            "https://pmc.ncbi.nlm.nih.gov/articles/PMC9672870/",
            "Table 1, mean frontal shaft diameter, 63 ± 8 micrometres in this study.",
            {"fiber_diameter": 63.0},
        ),
    ]
    for ident, url, conditions, props in records:
        m = master.template(ident, custom=True)
        ref = out / (ident + "-source.json")
        save(ref, dict(url=url, conditions=conditions, values=props))
        m.construction = conditions
        m.sources["paper"] = master.Evidence(
            file=ref.name, sha256=sha256(ref), conditions=conditions
        )
        for name, prop in m.properties():
            if name in props:
                prop.basis = "reference"
                prop.source = "paper"
                prop.value = props[name]
        m.check(out)
        save(out / (ident + ".json"), m.model_dump())


def calibrate(source: Path, out: Path):
    if sha256(source) != SILK_SHA:
        raise ValueError("expected the pinned RGL sari silk RGB BSDF")
    out.mkdir(parents=True, exist_ok=False)
    copied = out / "sari.bsdf"
    shutil.copyfile(source, copied)
    if sha256(copied) != SILK_SHA:
        raise ValueError("changed RGL data")
    rows, negative = angles(copied)
    train, test = rows[:-2048], rows[-2048:]
    samples = out / "angles.json"
    save(
        samples,
        dict(
            version="astrally.angular-reflection/1",
            basis="measured",
            unit="sr^-1",
            training=train.tolist(),
            holdout=test.tolist(),
        ),
    )
    m = master.template("sari_silk", custom=True)
    m.construction = "EPFL RGL two-color Indian sari. Use the processed RGB data in sample axes."
    m.sources["rgl"] = master.Evidence(
        file=copied.name,
        sha256=SILK_SHA,
        conditions=SILK_URL + " measured 2018-06-05, pipeline 2.0, 512 ms integration",
    )
    m.sources["scan"] = master.Evidence(
        file=samples.name,
        sha256=sha256(samples),
        conditions=(
            "RGL interpolated RGB, Mitsuba measured, cosines >= 0.32, clamped negative "
            "channels. Uniform solid angles, seed 1729, last 2048 withheld."
        ),
    )
    # Least-squares Lambert baseline. Fitting and evaluating it on disjoint pairs is intentional.
    diffuse = np.clip(np.pi * train[:, 6:].mean(axis=0), 0, 1)
    m.optical["base_color_linear"] = master.Property(
        value=diffuse.tolist(),
        unit="lin_rec709",
        basis="calibrated",
        source="scan",
        note=(
            "Lambert least-squares fit to training samples only. See evaluation.json for residuals."
        ),
    )
    m.check(out)
    path = out / "master.json"
    save(path, m.model_dump())
    report = fiber_scattering.fit(path, "scan", out / "network.json", steps=500)
    report.update(
        negative_channels=negative,
        lambert_holdout_rmse=float(np.sqrt(np.mean((test[:, 6:] - diffuse / np.pi) ** 2))),
        master_sha256=m.digest,
        source_sha256=SILK_SHA,
    )
    save(out / "evaluation.json", report)
    reference_masters(out)
    return report
