"""Build and inspect dry-run and production fibre assets with separate evidence."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from astrally.blender_bridge.runner import blender_worker, resolve_blender
from astrally.movie.project import read_json, sha256

from . import fiber_panel, fiber_scattering, fibers
from .fiber_panel import save

CHECKS = {
    "衣装": (
        "設定画との輪郭一致",
        "縫い目・折り返し・厚み",
        "経緯方向と織り組織",
        "素材の反射と光沢",
        "しわと張力",
        "身体・重ね着との接触",
    ),
    "毛髪": (
        "髪型の輪郭",
        "毛流れと分け目",
        "毛根の固定",
        "太さと先細り",
        "主・副ハイライトと透過",
        "浮き・衝突・貫通",
    ),
    "描画": (
        "正面光・側面光・逆光",
        "接写の繊維",
        "デノイズ前後の細部",
        "動画のちらつき・消失",
        "動作時の模様のずれ",
        "ピークメモリと描画時間",
    ),
}


def worker(root, name, *, timeout=240):
    script = Path(__file__).with_name(f"fiber_{name}.py")
    cmd = [
        resolve_blender(),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "-t",
        "4",
        "--python-exit-code",
        "31",
        *blender_worker(
            script, str(root.resolve()), render=name == "inspect_blender", device="metal"
        ),
    ]
    with (root / "blender.log").open("xb") as log:
        result = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"Blender failed, see {root / 'blender.log'}")


def seal(out, kind, files):
    receipt = dict(
        version="astrally.fiber/1",
        kind=kind,
        approved=False,
        artifacts={name: sha256(out / name) for name in files},
    )
    save(out / "receipt.json", receipt)
    return sha256(out / "receipt.json")


def build(source, out, lod=None, projected_widths=None, strict=False):
    job = fiber_panel.compile_panel(source, lod, projected_widths, strict)
    fibers.textile(job)  # refuse over-budget geometry before starting Blender
    out.mkdir(parents=True, exist_ok=False)
    save(out / "job.json", job)
    worker(out, "blender")
    if job != fiber_panel.compile_panel(source, lod, projected_widths, strict):
        raise ValueError("changed panel source")
    report = read_json(out / "observed.json")
    pin = seal(out, "panel", ["job.json", "observed.json", "panel.blend"])
    return dict(
        **report,
        receipt_sha256=pin,
        lod=job["lod"],
        scene=str(out / "panel.blend"),
        approved=False,
        material=job["master"],
    )


def verify(out, pin=None, source=None):
    receipt = out / "receipt.json"
    if pin and sha256(receipt) != pin:
        raise ValueError("receipt digest mismatch")
    body = read_json(receipt)
    if body["version"] != "astrally.fiber/1" or body["approved"] is not False:
        raise ValueError("unsupported fibre evidence")
    if body["kind"] == "panel":
        required = {"job.json", "observed.json", "panel.blend"}
    elif body["kind"] == "inspection":
        required = {"inspection.json", "exposures.json", "metrics.json", "comparison.png"}
        required.update(
            f"{axis}-{mode}.png"
            for axis in ("front", "side", "back")
            for mode in ("raw", "denoised")
        )
    else:
        raise ValueError("unknown fibre artifact")
    if set(body["artifacts"]) != required:
        raise ValueError("incomplete fibre evidence")
    for name in required:
        path = out / name
        if path.is_symlink() or sha256(path) != body["artifacts"][name]:
            raise ValueError(f"artifact digest mismatch for {name}")
    if source is not None:
        if body["kind"] == "panel":
            job = read_json(out / "job.json")
            current = fiber_panel.compile_panel(source, job["lod"])
            if any(job[k] != current[k] for k in current if k != "trace"):
                raise ValueError("panel source mismatch")
        elif sha256(source) != read_json(out / "inspection.json")["scene_sha256"]:
            raise ValueError("inspection scene mismatch")
    return {
        "kind": body["kind"],
        "verified_files": len(required),
        "approved": False,
        "receipt_sha256": sha256(receipt),
    }


def _block_ssim(a, b, mask):
    """Mean SSIM over full, opaque 8×8 blocks of display-referred luma."""
    h, w = mask.shape

    def tiles(x):
        return (
            x[: h // 8 * 8, : w // 8 * 8]
            .reshape(h // 8, 8, w // 8, 8)
            .transpose(0, 2, 1, 3)
            .reshape(-1, 64)
        )

    full = tiles(mask).all(axis=1)
    if not full.any():
        return None
    x, y = [tiles(img[..., :3] @ [0.2126, 0.7152, 0.0722] / 255)[full] for img in (a, b)]
    mx, my = x.mean(axis=1), y.mean(axis=1)
    cov = (x * y).mean(axis=1) - mx * my
    lum = (2 * mx * my + 0.01**2) / (mx**2 + my**2 + 0.01**2)
    structure = (2 * cov + 0.03**2) / (x.var(axis=1) + y.var(axis=1) + 0.03**2)
    return float(np.mean(lum * structure))


def compare(a, b):
    # Work on the common visible interior, excluding silhouette contrast.
    # This measures image differences including noise, never fibre correctness.
    if a.shape != b.shape or a.ndim != 3 or a.shape[-1] != 4:
        raise ValueError("expected registered RGBA images with matching dimensions")
    left, right = a[..., 3] > 200, b[..., 3] > 200
    mask = left & right
    centers = mask[1:-1, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:] & mask[2:, 1:-1] & mask[:-2, 1:-1]
    if not centers.any():
        raise ValueError("no common visible interior for the denoise test")

    def energy(x):
        y = x[..., :3].astype(float) @ [0.2126, 0.7152, 0.0722] / 255
        lap = 4 * y[1:-1, 1:-1] - y[:-2, 1:-1] - y[2:, 1:-1] - y[1:-1, 2:] - y[1:-1, :-2]
        return float(np.mean(abs(lap[centers])))

    diff = a[mask, :3].astype(float) - b[mask, :3]
    return dict(
        visible_pixels=int(mask.sum()),
        alpha_iou=float(mask.sum() / (left | right).sum()),
        luma_ssim_8x8=_block_ssim(a, b, mask),
        rgb_mae=float(abs(diff).mean() / 255),
        raw_laplacian=energy(a),
        denoised_laplacian=energy(b),
    )


def inspect(scene, out, pixels=512, samples=32):
    if not (128 <= pixels <= 2160 and 1 <= samples <= 2048 and scene.suffix == ".blend"):
        raise ValueError("expected a .blend, 128–2160 square pixels and 1–2048 samples")
    pin = sha256(scene)
    out.mkdir(parents=True, exist_ok=False)
    save(
        out / "inspection.json",
        dict(scene=str(scene.resolve()), scene_sha256=pin, pixels=pixels, samples=samples),
    )
    worker(out, "inspect_blender", timeout=7200)
    report = read_json(out / "exposures.json")
    if not report["devices"] or sha256(scene) != pin or len(report["frames"]) != 6:
        raise ValueError("missing GPU or exposure evidence or changed scene")
    sheet = Image.new("RGB", (pixels * 3, pixels * 2), "#26212b")
    metrics = {}
    files = []
    for col, light in enumerate(("front", "side", "back")):
        pair = []
        for row, kind in enumerate(("raw", "denoised")):
            name = f"{light}-{kind}.png"
            with Image.open(out / name) as frame:
                if frame.size != (pixels, pixels) or frame.mode != "RGBA":
                    raise ValueError("unexpected Cycles frame")
                pair.append(np.asarray(frame))
                sheet.paste(frame, (pixels * col, pixels * row), frame)
            files.append(name)
        metrics[light] = compare(*pair)
    sheet.save(out / "comparison.png")
    save(out / "metrics.json", metrics)
    digest = seal(
        out,
        "inspection",
        ["inspection.json", "exposures.json", "metrics.json", "comparison.png", *files],
    )
    lines = [
        "# 衣装と毛髪の確認記録",
        "",
        f"対象の SHA-256 は `{digest}`。",
        "",
        "比較画像は左から正面光、側面光、逆光。上段が処理前、下段がデノイズ後。",
        "未確認の項目は空欄のまま残し、対象外の場合は理由を書く。",
    ]
    for title, checks in CHECKS.items():
        lines.extend(["", "## " + title, "", *["- [ ] " + check for check in checks]])
    (out / "review.md").write_text("\n".join(lines) + "\n")
    return dict(**report, metrics=metrics, receipt_sha256=digest, approved=False)


def run(args):
    try:
        if args.op == "init":
            data = fiber_panel.init(args.out, args.material, args.garment, args.piece, args.island)
        elif args.op == "build":
            data = build(args.source, args.out, args.lod, args.projected_widths, args.sourced)
        elif args.op == "compare":
            with Image.open(args.before) as a, Image.open(args.after) as b:
                if a.mode != "RGBA" or b.mode != "RGBA" or max(*a.size, *b.size) > 4096:
                    raise ValueError("use registered RGBA plates up to 4096 pixels per axis")
                data = dict(
                    **compare(np.asarray(a), np.asarray(b)),
                    approved=False,
                    before_sha256=sha256(args.before),
                    after_sha256=sha256(args.after),
                )
        elif args.op == "stage":
            from .fiber_stage import stage

            data = stage(args.calibration, args.out, strands=args.strands, points=args.points)
        elif args.op == "body-study":
            from .fiber_stage import body_study

            data = body_study(
                args.asset, args.body, args.bone, args.calibration, args.out, args.strands
            )
        elif args.op == "finish":
            from .fiber_video import finish

            data = finish(args.frames, args.out)
        elif args.op == "verify-video":
            from .fiber_video import verify_video

            data = verify_video(args.out, args.pin, args.frames)
        elif args.op == "contrast":
            from .fiber_contrast import measure

            data = measure(args.stage, args.frames, args.out)
        elif args.op == "calibrate-silk":
            from .fiber_calibration import calibrate

            data = calibrate(args.bsdf, args.out)
        elif args.op == "metal-reflection":
            from .fiber_gpu import probe

            data = probe(args.calibration, args.out)
        elif args.op == "fit-reflection":
            data = fiber_scattering.fit(args.master, args.source, args.out, steps=args.steps)
        elif args.op == "reflection":
            data = fiber_scattering.evaluate(args.model, args.wi, args.wo)
        elif args.op == "inspect":
            data = inspect(args.scene, args.out, args.pixels, args.samples)
        else:
            data = verify(args.out, args.pin, args.source)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    except (
        ImportError,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"astrally surface fiber: {exc}", file=sys.stderr)
        return 2


def register(ops):
    group = ops.add_parser("fiber", help="Build cloth panels and inspect Cycles fibre response")
    group.set_defaults(func=run)
    actions = group.add_subparsers(dest="op", required=True)
    init = actions.add_parser("init", help="Create editable diagnostic pattern and master")
    init.add_argument("out", type=Path)
    init.add_argument("--material", default="silk_satin")
    init.add_argument("--garment", type=Path)
    init.add_argument("--piece")
    init.add_argument("--island", type=int, default=0)
    compile_ = actions.add_parser("build", help="Build, reopen and measure three meshes and curves")
    compile_.add_argument("source", type=Path)
    compile_.add_argument("out", type=Path)
    tier = compile_.add_mutually_exclusive_group()
    tier.add_argument("--lod", choices=fibers.TIERS)
    tier.add_argument("--projected-widths", type=float, nargs="+", help="Panel width per frame, px")
    compile_.add_argument("--sourced", action="store_true", help="Reject artistic master values")
    pair = actions.add_parser("compare", help="Compare registered RGBA subject plates")
    pair.add_argument("before", type=Path)
    pair.add_argument("after", type=Path)
    silk = actions.add_parser("calibrate-silk", help="Calibrate against the RGL sari RGB sample")
    silk.add_argument("bsdf", type=Path)
    silk.add_argument("out", type=Path)
    gpu = actions.add_parser("metal-reflection", help="Test per-ray silk reflection on Metal")
    gpu.add_argument("calibration", type=Path)
    gpu.add_argument("out", type=Path)
    stage = actions.add_parser("stage", help="Solve the 48-frame coupled silk and hair study")
    body = actions.add_parser("body-study", help="Test a moving limb against its unchanged mesh")
    body.add_argument("asset", type=Path, help="Registered master asset.json")
    body.add_argument("--body", required=True)
    body.add_argument("--bone", required=True)
    for p in (stage, body):
        p.add_argument("calibration", type=Path)
        p.add_argument("out", type=Path)
        p.add_argument("--strands", type=int, default=768)
    stage.add_argument("--points", type=int, default=36)
    finish = actions.add_parser("finish", help="Restore, encode and audit the 2K study")
    finish.add_argument("frames", type=Path)
    finish.add_argument("out", type=Path)
    video = actions.add_parser("verify-video", help="Decode both streams again and check evidence")
    video.add_argument("out", type=Path)
    video.add_argument("--frames", type=Path, help="Also check the source plates and scene")
    video.add_argument("--pin", help="SHA-256 of the original verification.json")
    contrast = actions.add_parser(
        "contrast", help="Measure projected shaft contrast in the 2K study"
    )
    contrast.add_argument("stage", type=Path)
    contrast.add_argument("frames", type=Path)
    contrast.add_argument("out", type=Path, help="Existing finish output")
    fit = actions.add_parser(
        "fit-reflection", help="Fit an offline neural RGB BRDF to pinned angular samples"
    )
    fit.add_argument("master", type=Path)
    fit.add_argument("source", help="Angular dataset ID in master.sources")
    fit.add_argument("out", type=Path)
    fit.add_argument("--steps", type=int, default=0, help="Refine both layers with SciPy L-BFGS")
    evaluate = actions.add_parser(
        "reflection", help="Evaluate the fitted BRDF in the local yarn frame"
    )
    evaluate.add_argument("model", type=Path)
    evaluate.add_argument("--wi", nargs=3, type=float, required=True)
    evaluate.add_argument("--wo", nargs=3, type=float, required=True)
    check = actions.add_parser("verify", help="Recheck evidence and optional source or receipt pin")
    check.add_argument("out", type=Path)
    check.add_argument("--pin")
    check.add_argument("--source", type=Path)
    lights = actions.add_parser("inspect", help="Compare raw/denoised exposures on Cycles Metal")
    lights.add_argument("scene", type=Path)
    lights.add_argument("out", type=Path)
    lights.add_argument("--pixels", type=int, default=512)
    lights.add_argument("--samples", type=int, default=32)
