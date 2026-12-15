"""Measure Astra workflow lookup and world sampling. Run from the Astrally checkout."""

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

BRIEFS = (
    "Three.js station signs flicker",
    "駅の看板がちらつく",
    "C++ Metal offline frame export",
    "雨雲の光の散乱を検証",
    "UI theme switch",
    "ナレーションと字幕の図解",
    "music instrument audio sync",
    "Ｂｌｅｎｄｅｒの図面から建築を復元",
    "offline single-file HTML",
    "看板のちらつきと音声の同期",
    "cinematic launch video",
    "WebGPU racing game controls",
)
CLI = [sys.executable, "-m", "astrally.cli"]


def cli(*args):
    return subprocess.check_output([*CLI, "--json", "docs", "astra", *args], timeout=30)


async def measure_samples(client, size, median):
    times = [i / 8 for i in range(8)]

    async def query(seconds):
        args = {"directory": "graph", "seconds": seconds}
        result = await client.call_tool("astrally_world_query", args)
        if result.isError:
            raise RuntimeError(result.content)
        return result.content[0].text.encode()

    await query(times)
    single_ms, batch_ms = [], []
    for _ in range(5):
        start = perf_counter()
        singles = [await query(t) for t in times]
        single_ms.append(perf_counter() - start)
        start = perf_counter()
        batch = await query(times)
        batch_ms.append(perf_counter() - start)
        result = json.loads(batch)
        for raw, frame in zip(singles, result["samples"], strict=True):
            for obj in frame["objects"]:
                obj["material"] = result["materials"][obj["id"]]
            assert dict(frame, revision=result["revision"], wind=result["wind"]) == json.loads(raw)
    return {
        "separate": {"calls": len(times), "median_ms": median(single_ms), **size(singles)},
        "batch": {"calls": 1, "median_ms": median(batch_ms), **size([batch])},
    }


async def benchmark(tokens, root):
    from astrally.procedural.compiler import build

    encoder = None
    if tokens:
        import tiktoken

        encoder = tiktoken.get_encoding("o200k_base")

    def size(messages):
        stats = {"bytes": sum(map(len, messages))}
        if encoder:
            stats["o200k_base"] = sum(len(encoder.encode_ordinary(m.decode())) for m in messages)
        return stats

    def median(times):
        return round(1000 * statistics.median(times), 3)

    cold, cli_output, expected = [], [], {}
    for brief in BRIEFS:
        start = perf_counter()
        search = cli("--search", brief)
        cards = cli("--plan", *list(json.loads(search))[:2])
        cold.append(perf_counter() - start)
        cli_output.extend([search, cards])
        expected[brief] = json.loads(cards)

    source = root / "world.json"
    bodies = {
        f"body{i}": dict(type="physics.body", size_m=[1, 1, 1], velocity_m_s=[i, 0, 0])
        for i in range(1, 6)
    }
    source.write_text(json.dumps(dict(version="astrally.world/2", seed=1, generators=bodies)))
    build(source, root / "graph")
    server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], "mcp", "--root", str(root)])
    start = perf_counter()
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def query(brief, full):
            result = await client.call_tool("astrally_plan", {"brief": brief, "full": full})
            if result.isError:
                raise RuntimeError(result.content)
            return result.content[0].text.encode()

        await query("walkthrough", True)
        startup = perf_counter() - start
        warm, fresh, full_output, compact_output = [], [], [], []
        for times in (fresh, warm):
            for brief in BRIEFS:
                start = perf_counter()
                result = await query(brief, True)
                times.append(perf_counter() - start)
                assert json.loads(result) == expected[brief]
                if times is fresh:
                    full_output.append(result)
        for brief in BRIEFS:
            concise = await query(brief, False)
            assert json.loads(concise) == {
                key: {k: row[k] for k in ("title", "build", "check", "repair")}
                for key, row in expected[brief].items()
            }
            compact_output.append(concise)
        samples = await measure_samples(client, size, median)
    return {
        "world_samples": samples,
        "briefs": len(BRIEFS),
        "cli_search_then_plan_median_ms": median(cold),
        "mcp_start_to_first_plan_ms": round(1000 * startup, 3),
        "mcp_repeat_median_ms": median(warm),
        "mcp_new_query_median_ms": median(fresh),
        "repeat_speedup": round(statistics.median(cold) / statistics.median(warm), 1),
        "new_query_speedup": round(statistics.median(cold) / statistics.median(fresh), 1),
        "total_output": {
            "cli_search_and_plan": size(cli_output),
            "mcp_full": size(full_output),
            "mcp_default": size(compact_output),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", action="store_true", help="Also count with optional tiktoken")
    with TemporaryDirectory() as folder:
        print(
            json.dumps(asyncio.run(benchmark(parser.parse_args().tokens, Path(folder))), indent=2)
        )
