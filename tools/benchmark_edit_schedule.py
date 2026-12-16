"""Compare a trusted prior finish/timeline.py with the installed scheduler.

Time validation and active clip IDs for every frame. Exclude parsing, media,
rendering and OTIO serialization. Warm once, then alternate six paired runs.
"""

import argparse
import importlib.util
import json
import statistics
import time
from pathlib import Path

from astrally.finish import timeline


def measure(baseline, spans, repeat):
    raw = dict(
        fps="60",
        size=[1920, 1080],
        clips=[
            dict(id=f"c{i}", start=a, end=b, nodes=[dict(id="a", op="source", source="f.png")])
            for i, (a, b) in enumerate(spans)
        ],
    )
    old, new = [m.Edit.model_validate(raw) for m in (baseline, timeline)]

    def before():
        old.check()
        return [
            (i, tuple(c.id for c in old.clips if c.start <= i < c.end)) for i in range(old.frames)
        ]

    def after():
        new.check()
        return [(i, tuple(c.id for c in active)) for i, active in new.picture_frames()]

    times = {"before": [], "after": []}
    reference = before()
    if reference != after():
        raise ValueError("Warmup frame schedule changed")
    for i in range(6):
        for fn in (after, before) if i % 2 == 0 else (before, after):
            start = time.perf_counter()
            for _ in range(repeat):
                value = fn()
            elapsed = (time.perf_counter() - start) / repeat
            if reference != value or len(value) != old.frames:
                raise ValueError("Frame schedule changed")
            times[fn.__name__].append(elapsed)
    return dict(
        shots=len(spans),
        frames=old.frames,
        repeat=repeat,
        seconds=times,
        ratio=statistics.median(times["before"]) / statistics.median(times["after"]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="Trusted prior timeline.py (executed locally)")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("astrally.finish.baseline", args.baseline)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    path = Path(__file__).resolve().parents[1] / "examples/skychime-events.json"
    shots = json.loads(path.read_bytes())["shots"]
    spans = [(c["start"] // 4, c["end"] // 4) for c in shots]
    print(json.dumps(measure(baseline, spans, 25)), flush=True)
    for count in (3600, 5400):
        spans = [(i * 6, i * 6 + 6) for i in range(count)]
        print(json.dumps(measure(baseline, spans, 1)), flush=True)


if __name__ == "__main__":
    main()
