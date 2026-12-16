"""Freeze or verify the pre-study regression files without updating the reference."""

import argparse
from pathlib import Path

from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def snapshot(repo, art, stage):
    take = repo / "build/sakuga-fields-review"
    scores = read_json(take / "legacy.json")
    reference = stage / "review-clips/original24.mp4"
    checks = read_json(take / "verified.json")
    if sha256(reference) != checks["original"] or checks["threshold"] != 0.95:
        raise ValueError("Reference changed")
    paths = [
        take / n
        for n in ("bench.json", "verified.json", "legacy.json", "quality.json", "fields.dylib")
    ]
    for fps in (60, 120):
        movie = take / f"preview-{fps}.mp4"
        if sha256(movie) != checks["video"][str(fps)]["sha256"]:
            raise ValueError("Changed movie")
        paths.append(movie)
        for name in ("action", "line", "run"):
            test = scores[f"{name}-{fps}"]
            if (
                len(test["ssim"]) != fps // 10
                or min(test["ssim"].values()) != test["minimum"]
                or not test["minimum"] >= 0.95
            ):
                raise ValueError("Expected six passing conditions")
            sub = take / f"v4{fps}-{name}"
            rows = read_json(sub / "report.json")
            paths.extend(
                [
                    sub / "report.json",
                    sub / "strokes.json",
                    repo / f"build/sakuga-multiview-review/rigs/{name}.json",
                ]
            )
            if len(rows["frames"]) != fps // 2:
                raise ValueError("Incomplete take")
            for row in rows["frames"]:
                path = sub / "frames" / f"frame-{row['frame']:06d}.png"
                if sha256(path) != row["sha256"]:
                    raise ValueError("Changed character frame")
                paths.append(path)
    for folder in (repo / "src/astrally/direct", repo / "tools/japanimation"):
        paths.extend(
            p
            for p in folder.glob("*")
            if p.is_file()
            and p.suffix in {".py", ".metal", ".cpp", ".mm", ".json", ".swift"}
            and not p.name.startswith("school")
        )
    return dict(
        revision="0b0d1dad144d5f6fdfaef065c8471b5c19fa8170",
        files={str(p.relative_to(repo)): sha256(p) for p in paths},
        reference=sha256(reference),
        inputs={
            str(p.relative_to(art)): sha256(p) for p in (art / "cels").glob("*/*") if p.is_file()
        },
        studio={p.name: sha256(p) for p in (stage / "studio").iterdir() if p.is_file()},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "art", "stage", "lock"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.lock.exists():
        expected = read_json(args.lock)
        for label, folder in [
            ("files", args.repo),
            ("inputs", args.art),
            ("studio", args.stage / "studio"),
        ]:
            for name, pin in expected[label].items():
                if sha256(folder / name) != pin:
                    raise ValueError(f"Changed {name}")
        if expected["reference"] != sha256(args.stage / "review-clips/original24.mp4"):
            raise ValueError("Changed reference")
        print("Verified", len(expected["files"]), len(expected["inputs"]))
    else:
        save(args.lock, snapshot(args.repo, args.art, args.stage))
