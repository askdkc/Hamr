"""Render independently replaceable shots, then the common edit and grade."""

from time import perf_counter

import numpy as np

from .composite import blend, graph, processor, read, save_exr
from .storage import Assets, new_take, write
from .timeline import Edit, captions, compose, exchange, mix, title_layer


def run(recipe, out, reuse=None, proxy=False, backend="cpu"):
    start = perf_counter()
    with new_take(out) as work:
        assets = Assets(recipe, work, reuse)
        edit = Edit.model_validate(assets.sources)
        edit.check()
        size = edit.proxy_size if proxy else edit.size
        if not size or size[0] * edit.size[1] != size[1] * edit.size[0]:
            raise ValueError("Expected matching proxy and master aspect ratios")
        if backend == "metal":
            from astrally.core.mlx_backend import runtime

            device = runtime().device_info()["device_name"]
        else:
            device = "cpu"
        audio = mix(edit, assets)
        captions(edit, work)
        exchange(edit, work)
        (work / "master").mkdir()

        def fetch(c, f):
            nodes = c.proxy_nodes if proxy and c.proxy_nodes else c.nodes
            name = f"shots/{c.id}/frame-{f:06}.exr"
            if name in assets.outputs:
                return read(work / name)
            hashes = []
            for n in nodes:
                if n.op in ("ocio", "lut"):
                    hashes.extend(processor(n, assets.path(n.field, f), assets)[1])
                for path in (
                    (n.proxy if proxy and n.proxy else n.source),
                    n.mask,
                    n.field,
                    n.protect,
                ):
                    if path:
                        hashes.append(assets.digest(assets.path(path, f)))
            deps = ["comp/2", device, size, proxy, f, [n.model_dump() for n in nodes], hashes]

            def produce(dest):
                save_exr(dest, graph(nodes, assets, f, size, proxy, backend))

            return read(assets.build(name, deps, produce))

        log = []
        unexpected = []
        previous = None
        for frame in range(edit.frames):
            active = [c for c in edit.clips if c.start <= frame < c.end]
            p = compose(active, frame, fetch)
            if edit.grade:
                p = graph(edit.grade, assets, frame, size, proxy, backend, p)
            for t in edit.titles:
                if t.burn and t.start <= frame < t.end:
                    layer = title_layer(
                        t, assets.path(edit.font), size, size[0] / edit.size[0], frame
                    )
                    p = blend(p, layer, 1, over=True)
            dest = work / f"master/frame-{frame:06}.exr"
            save_exr(dest, p)
            half = p.astype("e")
            black = bool(np.max(half[..., :3]) == 0)
            repeat = np.array_equal(half, previous)
            for flag, allowed, label in [
                (black, edit.black, "black"),
                (repeat, edit.holds, "duplicate"),
            ]:
                if flag and not any(a.start <= frame < a.end for a in allowed):
                    unexpected.append(dict(frame=frame, issue=label))
            previous = half
            log.append(
                dict(
                    frame=frame,
                    sources={c.id: c.source_frame(frame) for c in active},
                    sample=edit.tick(frame),
                    black=black,
                    duplicate=repeat,
                    outside_sdr=int(np.any((p[..., :3] < 0) | (p[..., :3] > 1), axis=-1).sum()),
                    transparent=int((half[..., 3] < 1).sum()),
                )
            )
        write(work / "frames.json", log)
        summary = assets.report(
            version="astrally.finish/1",
            device=device,
            proxy=proxy,
            size=size,
            frames=edit.frames,
            fps=edit.fps,
            audio=audio,
            unexpected=unexpected,
            seconds=perf_counter() - start,
        )
    return summary
