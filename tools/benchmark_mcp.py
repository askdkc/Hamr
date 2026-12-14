"""Measure Astra workflow lookup end to end. Run from the Astrally checkout."""

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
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


async def benchmark(tokens):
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

    server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], "mcp"])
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
    return {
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
    print(json.dumps(asyncio.run(benchmark(parser.parse_args().tokens)), indent=2))
