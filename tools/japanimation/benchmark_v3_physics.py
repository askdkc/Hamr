"""Time only calls to the existing native contact sweep. Verify the whole state."""

from argparse import ArgumentParser, Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import numpy as np

from astrally.direct import world, world_surface
from astrally.direct.backends import save
from astrally.movie.project import read_json, sha256


def measure(root, shot):
    src = root / (shot + "-rig-world.json")
    stage = root / ("bound120-" + shot)
    rep = read_json(stage / "report.json")
    actor = next(iter(rep["characters"]))
    reference = stage / (actor + "-state.npy")
    if sha256(reference) != rep["characters"][actor]["surface"]["state_sha256"]:
        raise ValueError("Unpinned world state")
    elapsed = []
    original = world_surface.native_step
    calls = []

    def factory(*args, **kwargs):
        step = original(*args, **kwargs)

        def timed(*inputs, **options):
            start = perf_counter()
            value = step(*inputs, **options)
            calls.append(perf_counter() - start)
            return value

        return timed

    with patch.object(world_surface, "native_step", factory):
        for i in range(6):
            with TemporaryDirectory() as tmp:
                calls.clear()
                out = Path(tmp) / "stage"
                world.command(
                    Namespace(
                        recipe=src,
                        out=out,
                        output_fps=120,
                        edit=None,
                        project=root,
                        guides=False,
                        device="native",
                        reuse=None,
                    )
                )
                if not calls:
                    raise ValueError("No contact steps")
                np.testing.assert_allclose(
                    np.load(reference), np.load(out / reference.name), rtol=0, atol=1e-10
                )
                if i:
                    elapsed.append(sum(calls))
    return dict(
        samples_s=elapsed,
        median_s=float(np.median(elapsed)),
        calls=len(calls),
        pin=sha256(reference),
        clock=rep["clock"],
    )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("review", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    save(args.out, {s: measure(args.review, s) for s in ("action", "line", "run")})
