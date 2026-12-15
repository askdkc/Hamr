"""Keep historical similarity, endpoint-only reconstruction and motion diagnostics separate."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from study_keys import EXTRA, SHOTS

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256

MODES = ("standalone", "registered", "geometry", "mixed")


def load(p):
    im = cv2.imread(str(p), -1)
    if im is None or im.shape != (832, 832, 4):
        raise ValueError(f"Invalid cel {p}")
    return cv2.cvtColor(im, cv2.COLOR_RGBA2mRGBA)


def gray(im):
    return cv2.cvtColor(im, cv2.COLOR_BGRA2GRAY)


def held_metrics(target, predicted, strokes):
    # Fixed-frame support. The denominator never depends on the prediction.
    visible = target[:, :, 3] > 127
    support = predicted[:, :, 3] > 127
    luma = gray(predicted)
    edges = cv2.Canny(luma, 60, 135)
    distance = cv2.distanceTransform(255 - edges, cv2.DIST_L2, 5)

    def error(pts):
        x, y = np.floor(pts).astype(int).T
        return float(distance[y, x].mean())

    return dict(
        mae=float(cv2.absdiff(target, predicted).mean()),
        silhouette_iou=float((visible & support).sum() / max(1, (visible | support).sum())),
        false_visible=int((support & ~visible).sum()),
        lost_visible=int((visible & ~support).sum()),
        guide_to_edge_px={name: error(points) for name, points in strokes.items()},
    )


def normalize(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-6)


def track(frames, rate, strokes, initial_index):
    # Independent LK tracking forward and backward from a real interior key.
    names = list(strokes)
    counts = [len(strokes[k]) for k in names]
    anchors = np.vstack([strokes[k] for k in names]).astype(np.float32) - 0.5
    tracks = np.full((len(frames), len(anchors), 2), np.nan, np.float32)
    tracks[initial_index] = anchors
    grayframes = [gray(im) for im in frames]
    for step, stop in [(1, len(frames)), (-1, -1)]:
        pts = anchors.copy()
        visible = np.ones(len(anchors), bool)
        for i in range(initial_index + step, stop, step):
            a, b = grayframes[i - step], grayframes[i]
            nxt, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None)
            prev, valid, _ = cv2.calcOpticalFlowPyrLK(b, a, nxt, None)
            visible &= ok.ravel().astype(bool) & valid.ravel().astype(bool)
            visible &= np.linalg.norm(prev - pts, axis=1) < 1.25
            visible &= ((nxt >= 0) & (nxt < 832)).all(axis=1)
            tracks[i, visible] = nxt[visible]
            pts = nxt
    result = {}
    for name, path in zip(names, np.split(tracks, np.cumsum(counts)[:-1], axis=1), strict=True):
        d2 = np.linalg.norm(np.diff(path, n=2, axis=0), axis=2) * rate**2
        tangent = normalize(np.diff(path, axis=1))
        bend = np.arccos(np.clip((tangent[:, 1:] * tangent[:, :-1]).sum(axis=2), -1, 1))
        change = abs(np.diff(bend, axis=0))

        def stats(x):
            z = x[np.isfinite(x)]
            return dict(
                valid=int(z.size),
                total=int(x.size),
                p95=float(np.percentile(z, 95)) if z.size else None,
            )

        result[name] = dict(acceleration_px_s2=stats(d2), turn_change_rad=stats(change))
        if name.startswith(("fringe", "hair", "curl")):
            # Fixed set avoids jumps when an individual point is lost.
            ok = np.isfinite(path).all(axis=(0, 2))
            result[name].update(
                tracked_points=int(ok.sum()),
                trajectory=path[:, ok].mean(axis=1).tolist() if ok.any() else None,
            )
    return result


def residual(a, b):
    x, y = (cv2.resize(gray(f), (416, 416), interpolation=cv2.INTER_AREA) for f in (a, b))
    solver = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    forward = solver.calc(x, y, None)
    reverse = solver.calc(y, x, None)
    grid = np.indices(x.shape, np.float32)[::-1].transpose(1, 2, 0) + reverse

    def warp(v):
        return cv2.remap(v, grid, None, cv2.INTER_LINEAR)

    region = cv2.resize(b[:, :, 3], x.shape) > 127
    valid = region & (warp(cv2.resize(a[:, :, 3], x.shape)) > 127)
    valid &= np.linalg.norm(warp(forward) + reverse, axis=2) < 0.75
    return dict(
        coverage=float(valid.sum() / max(1, region.sum())),
        mae=float(cv2.absdiff(y, warp(x))[valid].mean()) if valid.any() else None,
    )


def section_stats(root):
    result = {}
    for p in sorted((root / "rigs").glob("*/sections.npz")):
        data = {}
        with np.load(p) as f:
            for name in f.files:
                area = f[name]
                if np.any(area <= 0) or not np.isfinite(area).all():
                    raise ValueError("Invalid section")
                data[name] = dict(
                    arm_section_cv=float((area.std(axis=0) / area.mean(axis=0)).mean()),
                    wrist_area_mm2=float(np.median(area[:, :, -1]) * 1e6),
                )
        contacts = json.loads(p.with_name("contacts.json").read_text())
        data["sleeve_max_m"] = max(row["max_after_m"] for group in contacts for row in group)
        result[p.parent.name] = data
    return result


def evaluate(args):
    root = args.root
    result = dict(sections=section_stats(root), held={}, temporal={}, legacy={}, human="pending")
    for shot, keys in (SHOTS | EXTRA).items():
        t = keys[1] * 5
        guide = read_json(args.art / "cels" / shot / "character.json")
        key = next(k for k in guide["ideals"] if k["frame"] == keys[1])
        source = args.art / "cels" / shot / key["path"]
        if sha256(source) != key["sha256"]:
            raise ValueError("Changed held drawing")
        target = load(source)
        experiment = read_json(root / "inputs/hold" / shot / "character.json")
        if [k["frame"] for k in experiment["ideals"]] != keys[:3:2]:
            raise ValueError("Held key leaked into endpoint set")
        strokes = {}
        if shot in SHOTS:
            drawing = next(
                k
                for k in read_json(args.rigs / f"{shot}.json")["drawings"]
                if k["frame"] == keys[1]
            )
            strokes = drawing["contours"]
        result["held"][shot] = dict(tick=t, source=key, tests={})
        for mode in MODES:
            file = root / mode / ("hold-" + shot) / "frames" / f"frame-{t:06d}.png"
            if shot in EXTRA and mode != "standalone":
                continue
            result["held"][shot]["tests"][mode] = held_metrics(target, load(file), strokes)
        if shot not in SHOTS:
            continue
        begin = keys[0] * 5 if shot != "line" else 2400
        stage = read_json(args.stage / ("bound120-" + shot) / "report.json")
        clock = {r["tick_120"]: r for r in stage["frames"]}
        for mode in MODES:
            path = args.baseline if mode == "registered" else root / mode
            result["legacy"][mode] = read_json(path / "legacy.json")
            for rate in (120, 60):
                frames = []
                previous = None
                exposure_mismatch = []
                duplicates = []
                marked = []
                for tick in range(begin, begin + 60, 120 // rate):
                    number = tick * rate // 120
                    f = path / f"v4{rate}-{shot}" / "frames" / f"frame-{number:06d}.png"
                    im = load(f)
                    if rate == 60 and not np.array_equal(
                        im, load(path / f"v4120-{shot}" / "frames" / f"frame-{tick:06d}.png")
                    ):
                        raise ValueError("Mismatched cadence")
                    if tick % 5 == 0 and tick // 5 in keys:
                        original = load(args.art / "cels" / shot / f"frame-{tick // 5:06d}.png")
                        if not np.array_equal(original, im):
                            raise ValueError(("Changed key", mode, shot, tick))
                    if previous is not None:
                        duplicate = np.array_equal(previous, im)
                        if duplicate:
                            duplicates.append(tick)
                        actor = guide["character"]

                        def exposure(row, actor=actor):
                            return row["characters"][actor]["exposure"]

                        previous_tick = tick - 120 // rate
                        hold = exposure(clock[tick]) == exposure(clock[previous_tick])
                        if duplicate != hold:
                            exposure_mismatch.append(tick)
                    if clock[tick]["event"] or clock[tick]["contacts"]:
                        marked.append(tick)
                    frames.append(im)
                    previous = im
                anchor = (t - begin) * rate // 120
                if t % (120 // rate):
                    # The run midpoint lies off-grid at 60 Hz. Start from the first key instead.
                    anchor = 0
                    guides = read_json(args.rigs / f"{shot}.json")["drawings"][0]["contours"]
                else:
                    guides = strokes
                tracking = track(frames, rate, guides, anchor)
                measures = [residual(x, y) for x, y in zip(frames[:-1], frames[1:], strict=True)]
                result["temporal"][f"{mode}-{shot}-{rate}"] = dict(
                    duplicate_ticks=duplicates,
                    exposure_mismatch=exposure_mismatch,
                    stage_events=marked,
                    tracking=tracking,
                    residual=measures,
                    mean_residual=float(
                        np.mean([v["mae"] for v in measures if v["mae"] is not None])
                    ),
                    foot_contact="outside framing",
                )
                print(
                    mode,
                    shot,
                    rate,
                    result["temporal"][f"{mode}-{shot}-{rate}"]["mean_residual"],
                    flush=True,
                )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "rigs", "stage", "art", "baseline", "out"):
        parser.add_argument(name, type=Path)
    cv2.setNumThreads(2)
    options = parser.parse_args()
    save(options.out, evaluate(options))
