"""Exercise the installed SDK over real pipes and check the underlying production results."""

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

from astrally.docs.astra import read_cards, search
from astrally.docs.production import agent_context, production_root
from astrally.mcp import check_files, fit_summary, workflow_lookup
from astrally.movie.project import sha256
from astrally.production import board

ROOT = Path(__file__).resolve().parents[1]
CARDS = production_root() / ".agents/skills/astra-workflows/references/workflows.md"


def make_lock(root):
    cast = {}
    panels = []
    for i, key in enumerate(["hero", *board.TurnaroundSheets.model_fields]):
        image = root / f"{key}.png"
        Image.new("RGB", (32, 32), (60, i, 100)).save(image)
        if i:
            cast[key] = key
        panels.append(
            dict(
                id=key,
                image=dict(file=image.name, sha256=sha256(image)),
                role="shot" if not i else "character" if i <= 9 else "detail",
                direction="Moonlight",
                preserve=["Outline"],
            )
        )
    path = root / "board.json"
    path.write_text(
        json.dumps(
            dict(
                version="astrally.image-board/3",
                author="Astra",
                request="Film",
                cast={"lead": cast},
                panels=panels,
            )
        )
    )
    return board.freeze(path)


def make_captures(tmp_path):
    source = tmp_path / "revision.blend"
    source.write_bytes(b"fixture")
    folder = tmp_path / "revision.blend.fit"
    folder.mkdir()
    for key in board.TurnaroundSheets.model_fields:
        with Image.open(tmp_path / f"{key}.png") as image:
            image.convert("RGBA").save(folder / f"{key}.png")
    return source, folder


def test_stdio(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    lock = make_lock(tmp_path)
    shutil.copy(ROOT / "examples/minimal.yaml", tmp_path)
    params = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-m", "astrally.cli", "mcp", "--root", str(tmp_path)],
    )

    async def exercise():
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == {
                "astrally_plan",
                "astrally_guide",
                "astrally_shot",
                "astrally_fit",
                "astrally_check",
                "astrally_world_query",
            }
            assert all(t.annotations.readOnlyHint for t in tools)
            resource = (await client.list_resources()).resources[0]
            assert str(resource.uri) == "astrally://agent/context"
            result = await client.read_resource(resource.uri)
            assert json.loads(result.contents[0].text) == agent_context()

            async def call(tool, **args):
                response = await client.call_tool(tool, args)
                assert not response.isError, response.content
                assert response.structuredContent is None and len(response.content) == 1
                return response.content[0].text

            from astrally.procedural.compiler import build

            source = tmp_path / "world.json"
            source.write_text(
                json.dumps(
                    dict(
                        version="astrally.world/2",
                        seed=1,
                        generators=dict(
                            trolley=dict(
                                type="physics.body", size_m=[1, 1, 1], velocity_m_s=[1, 0, 0]
                            )
                        ),
                    )
                )
            )
            assert json.loads(await call("astrally_check", files=["world.json"]))["valid"]
            build(source, tmp_path / "graph")
            status = json.loads(await call("astrally_world_query", directory="graph", seconds=0.5))
            assert status["objects"][0]["position"] == [0.5, 0, 0]
            assert not (tmp_path / "graph/lock").exists()
            assert (await client.call_tool("astrally_world_query", {"directory": ".."})).isError

            brief = "駅の看板がちらつく"
            summary = json.loads(await call("astrally_plan", brief=brief))
            assert list(summary) == ["route"]
            card = read_cards(CARDS)["route"]
            assert summary["route"] == {k: card[k] for k in ("title", "build", "check", "repair")}
            full = await call("astrally_plan", ids=["route"], full=True)
            assert json.loads(full) == {"route": card}
            assert (await client.call_tool("astrally_plan", {"ids": ["route", "invalid"]})).isError
            assert (await client.call_tool("astrally_guide", {"name": "../private"})).isError
            skill = "astrally-image-board"
            assert skill in json.loads(await call("astrally_guide"))
            assert await call("astrally_guide", name=skill) == agent_context()["skills"][skill]
            assert (await client.call_tool("astrally_check", {"files": []})).isError
            response = await call("astrally_check", files=["minimal.yaml", lock.name])
            assert json.loads(response)["valid"]
            args = dict(lock=lock.name, shot="hero")
            shot = json.loads(await call("astrally_shot", **args))
            original = board.handoff(lock, "hero")
            original.pop("agent_context")
            assert shot == original
            source, folder = make_captures(tmp_path)
            fit = json.loads(await call("astrally_fit", lock=lock.name, source=source.name))
            assert fit["exact"] and not fit["art_approved"] and not (folder / "review").exists()
            (tmp_path / "back.png").write_bytes(b"changed")
            assert (await client.call_tool("astrally_shot", args)).isError
            result = json.loads(await call("astrally_check", files=[lock.name, "minimal.yaml"]))
            assert not result["valid"] and "stale" in result["results"][0]["error"]
            assert result["results"][1]["kind"] == "character"

    asyncio.run(asyncio.wait_for(exercise(), timeout=30))


def test_workflow_cache_invalidates(tmp_path):
    path = tmp_path / "cards.md"
    shutil.copy(CARDS, path)
    lookup = workflow_lookup(path)
    brief = "Three JS city sign"
    hits = search(read_cards(path), brief)
    assert list(lookup(brief, None, False)) == list(hits)[:2]
    assert lookup("credit calculator", None, False)["matches"] == []
    path.write_text(path.read_text().replace("station signs", "credit station signs"))
    assert "route" in lookup("credit calculator", None, False)
    path.write_text("")
    with pytest.raises(ValueError, match="No workflows"):
        lookup(brief, None, False)


def test_batch_scope_and_pins(tmp_path):
    shutil.copytree(ROOT / "examples/world", tmp_path / "world")
    parts = tmp_path / "parts.json"
    parts.write_text(
        json.dumps(
            {
                "version": "astrally.creation/1",
                "parts": {"base": {"kind": "prop"}, "hero": {"kind": "character"}},
            }
        )
    )
    files = ["world/terrace.json", "parts.json"]
    result = check_files(tmp_path, files)
    assert result["valid"]
    world, plan = result["results"]
    assert world["technical_only"] and world["shots"] == 2
    assert plan["parts"]["hero"]["geometry"] == "Blender"
    assert plan["parts"]["base"]["geometry"] == "Sculta"
    (tmp_path / "world/banner.jpg").write_bytes(b"changed")
    (tmp_path / "linked.json").symlink_to(parts)
    parts.write_text('{"version":"astrally.creation/1","parts":{}}')
    bad = check_files(tmp_path, [*files, "../parts.json", "linked.json", str(parts)])
    assert not bad["valid"] and all("error" in row for row in bad["results"])
    assert "stale" in bad["results"][0]["error"]
    assert bad["results"][1]["error"][0][0] == "parts"


def test_fit_rechecks_all_views_without_writing(tmp_path):
    lock = make_lock(tmp_path)
    source, folder = make_captures(tmp_path)
    report = fit_summary(tmp_path, lock.name, source.name)
    assert report["exact"] and report["panels"] == 13
    assert report["quality"] is None and not report["art_approved"]
    path = folder / "back_left.png"
    with Image.open(path) as image:
        cg = image.copy()
    cg.putpixel((0, 0), (60, 6, 100, 254))
    cg.save(path)
    report = fit_summary(tmp_path, lock.name, source.name)
    assert report["initial_fit"]["passed"] and not report["exact"]
    assert report["different_pixels"] == {"back_left": 1}
    cg.putalpha(100)
    cg.save(path)
    report = fit_summary(tmp_path, lock.name, source.name)
    assert report["initial_fit"]["below_target"] == ["back_left"]
    assert report["weakest_bounds"] == [0, 0, 32, 32]
    assert not (folder / "review").exists()
    path.unlink()
    path.symlink_to(tmp_path / "back_left.png")
    with pytest.raises(ValueError, match="Linked"):
        fit_summary(tmp_path, lock.name, source.name)
