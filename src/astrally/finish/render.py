"""Render independently replaceable shots, then the common edit and grade."""

from shutil import disk_usage
from time import perf_counter

import numpy as np

from astrally.movie.project import fingerprint, read_json, sha256

from .composite import blend, graph, processor, read, save_exr
from .storage import Assets, ShotCache, new_take, write
from .timeline import Edit, captions, compose, exchange, mix, title_layer


def estimate(recipe, out, proxy=False, checkpoint=None):
    """Uncompressed half RGBA and PCM budgets, grouped by destination volume."""
    edit = Edit.model_validate(read_json(recipe))
    edit.check()
    size = edit.proxy_size if proxy else edit.size
    if not size or size[0] * edit.size[1] != size[1] * edit.size[0]:
        raise ValueError("Expected matching proxy and master aspect ratios")
    pixels = size[0] * size[1] * 8
    frames = edit.frames
    shots = sum(c.end - c.start for c in edit.clips)
    audio = edit.tick(frames) * 6 * (1 + len({s.stem for s in edit.audio}))
    volumes = {}

    def add(dest, **costs):
        root = dest.resolve()
        while not root.exists():
            root = root.parent
        volume = volumes.setdefault(
            root.stat().st_dev, dict(free=disk_usage(root).free, bytes=0, paths=[])
        )
        volume["paths"].append(dict(path=str(dest), **costs))
        volume["bytes"] += sum(costs.values())
        volume["fits"] = volume["free"] >= volume["bytes"]

    add(out, master=pixels * frames, shots=pixels * shots, pcm=audio)
    if checkpoint:
        add(checkpoint, cache=pixels * shots)
    return dict(frames=frames, size=size, uncompressed_bytes=list(volumes.values()))


def run(
    recipe, out, reuse=None, proxy=False, backend="cpu", checkpoint=None, *, assets_type=Assets
):
    start = perf_counter()
    with new_take(out) as work:
        assets = assets_type(recipe, work, reuse)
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
        cache = ShotCache(checkpoint, out) if checkpoint else None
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
            pins = {}
            for n in nodes:
                if n.op in ("ocio", "lut"):
                    _, digests, files = processor(n, assets.path(n.field, f), assets)
                    hashes.extend(digests)
                    pins.update(zip(files, digests, strict=True))
                for path in (
                    (n.proxy if proxy and n.proxy else n.source),
                    n.mask,
                    n.field,
                    n.protect,
                ):
                    if path:
                        resolved = assets.path(path, f)
                        pins[resolved] = assets.digest(resolved)
                        hashes.append(pins[resolved])
            deps = ["comp/2", device, size, proxy, f, [n.model_dump() for n in nodes], hashes]

            def produce(dest):
                save_exr(dest, graph(nodes, assets, f, size, proxy, backend))

            if not cache:
                return read(assets.build(name, deps, produce))
            key = fingerprint(deps)
            dest = work / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            row = cache.restore(key, dest)
            if row:
                assets.outputs[name] = dict(key=key, sha256=row["sha256"])
                return read(dest)
            image = read(assets.build(name, deps, produce))
            if any(sha256(path) != digest for path, digest in pins.items()):
                raise ValueError("An input changed before checkpoint")
            cache.publish(dest, assets.outputs[name])
            return image

        log = []
        unexpected = []
        previous = None
        for frame, active in edit.picture_frames():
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
            **({"checkpoint_hits": cache.hits} if cache else {}),
            seconds=perf_counter() - start,
        )
    return summary
