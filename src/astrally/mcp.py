"""Project-scoped Astrally tools for an MCP client over stdio."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, ValidationError

from astrally.docs import astra, japanimation
from astrally.docs.production import PROMPTS, agent_context, production_root, skill_paths

Seconds = Annotated[float, Field(ge=0, le=600)]
ShotIds = Annotated[list[str], Field(min_length=1, max_length=16)]
SampleTimes = Annotated[list[Seconds], Field(min_length=1, max_length=16)]
PlanId = Annotated[str, Field(min_length=1, max_length=64)]
CatalogQuery = Annotated[str, Field(min_length=1, max_length=256)]
FrameNumber = Annotated[int, Field(ge=0, lt=1_000_000)]


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def project_path(root: Path, name: str) -> Path:
    path = root / name
    if Path(name).is_absolute() or ".." in Path(name).parts or path.resolve() != path:
        raise ValueError("Use a relative, unlinked path under the project root")
    return path


def local(root: Path, name: str) -> Path:
    path = project_path(root, name)
    if not path.is_file():
        raise ValueError(f"Missing project file: {name}")
    return path


def context_page(cursor: str, size: int) -> dict:
    """Page the exact resource text without mixing revisions or splitting code points."""
    content = compact(agent_context())
    digest = hashlib.sha256(content.encode()).hexdigest()
    start = 0
    if cursor:
        pin, _, offset = cursor.partition(":")
        if pin != digest or not offset.isdecimal() or not 0 < int(offset) < len(content):
            raise ValueError("Invalid cursor or changed briefing. Restart astrally_context.")
        start = int(offset)
    end = min(len(content), start + size)
    return {
        "sha256": digest,
        "offset": start,
        "total_chars": len(content),
        "text": content[start:end],
        "next_cursor": f"{digest}:{end}" if end < len(content) else None,
    }


def guide_lookup(root: Path, name: str, query: str) -> str:
    paths = skill_paths(root)
    paths["vfx"] = paths["astrally-cg-production"].parent / "references/vfx.md"
    for guide in ("character-modeling", "character-prompt"):
        paths[guide] = root / japanimation.REFERENCES / f"{guide}.md"
    paths.update({key: root / "docs" / file for key, file in PROMPTS.items()})
    paths.update(instructions=root / "AGENTS.md", soul=root / "SOUL.md")
    if name:
        if name not in paths:
            raise ValueError("Unknown guide. Omit name to list guides.")
        paths = {name: paths[name]}
    elif not query:
        return compact(list(paths))

    def normalize(text: str) -> str:
        return unicodedata.normalize("NFKC", text).casefold()

    needle = normalize(query.strip())
    if query and not needle:
        raise ValueError("Provide a nonempty search phrase or omit query.")
    hits = []
    for key, path in paths.items():
        if path.resolve() != path:
            raise ValueError(f"Linked guide: {key}")
        content = path.read_text(encoding="utf-8")
        if not needle:
            return content
        for number, line in enumerate(content.splitlines(), 1):
            index = normalize(line).find(needle)
            if index < 0:
                continue
            start = max(0, index - 80)
            hits.append({"name": key, "line": number, "excerpt": line[start : start + 280]})
            if not name:
                break  # One hit per guide when searching the whole catalog.
    hits.sort(key=lambda hit: needle not in normalize(hit["name"]))
    return compact({"matches": hits[:8], "total": len(hits)})


def workflow_lookup(path: Path):
    """Bound the memo to this session. Never cache project files or validation results."""
    cards = {}

    @lru_cache(maxsize=64)
    def ranked(brief: str):
        return astra.search(cards, brief)

    revision = None

    def lookup(brief: str, ids: list[str] | None, full: bool):
        nonlocal cards, revision
        info = path.stat()
        stamp = (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if stamp != revision:
            cards = astra.read_cards(path)
            ranked.cache_clear()
            revision = stamp
        if ids:
            selected = astra.select(cards, ids)
        elif not brief:
            return {key: card["title"] for key, card in cards.items()}
        else:
            matches = ranked(brief)
            if not matches:
                return {"matches": [], "available": list(cards)}
            selected = astra.select(cards, list(matches)[:2])
        if full:
            return selected
        return {
            key: {field: card[field] for field in ("title", "build", "check", "repair")}
            for key, card in selected.items()
        }

    return lookup


def check_file(path: Path) -> dict:
    from astrally.core.spec import Spec
    from astrally.creation import Creation, plan
    from astrally.harness.contracts import World
    from astrally.harness.runner import _art
    from astrally.movie.project import read_json
    from astrally.production import board

    if path.suffix.lower() in (".yml", ".yaml"):
        Spec.from_yaml(path)
        return {"kind": "character"}
    if path.suffix.lower() != ".json":
        raise ValueError("Expected a YAML character or JSON production document")
    data = read_json(path)
    version = data.get("version")
    if version in ("astrally.character-master/1", "astrally.character-sheet/1"):
        from astrally.production import art

        return {"kind": version, **art.check_file(path)}
    if version == "astrally.creation/1":
        return {"kind": "routing", **plan(Creation.model_validate(data))}
    if version == "astrally.world/2":
        from astrally.procedural.compiler import build

        return {"kind": "world", **build(path)}
    if version == "astrally.world/1":
        world = World.model_validate(data)
        pins = [
            world.original_video,
            *(m.mesh for m in world.models.values()),
            *(m.albedo for m in world.materials.values()),
        ]
        for asset in pins:
            if asset:
                asset.resolve(path.parent)
        return {
            "kind": "world",
            "fps": world.fps,
            "frames": world.timeline()[-1][1].end,
            "shots": len(world.shots),
            "original_video": world.original_video is not None,
            **_art(path, world, technical=True, approval=None),
        }
    if "digest" in data and "board" in data:
        lock = board.checked(path)
        design = lock.board
        digest = lock.digest
    elif version in ("astrally.image-board/2", "astrally.image-board/3"):
        schema = board.TurnaroundBoard if version.endswith("/3") else board.Board
        design = schema.model_validate(data)
        design.check(path.parent)
        digest = None
    else:
        raise ValueError("Expected a world, creation plan, character review, board or lock")
    return {
        "kind": design.version,
        "board_sha256": digest,
        "panels": len(design.panels),
        "shots": [p.id for p in design.panels if p.role == "shot"],
        "cast": list(design.cast) if isinstance(design, board.Board) else None,
        "art_approved": False,
    }


def check_files(root: Path, files: list[str]) -> dict:
    from yaml import YAMLError

    from astrally.core.errors import HamrError

    results = []
    for name in files:
        try:
            result = check_file(local(root, name))
        except ValidationError as exc:
            errors = exc.errors(include_input=False, include_url=False)
            result = {
                "error": [[".".join(map(str, e["loc"])), e["msg"][:240]] for e in errors[:5]],
                "error_count": len(errors),
            }
        except (OSError, ValueError, HamrError, YAMLError, TypeError, AttributeError) as exc:
            result = {"error": str(exc)[:600]}
        results.append({"file": name, **result})
    return {"valid": all("error" not in row for row in results), "results": results}


def fit_summary(root: Path, lock: str, source: str) -> dict:
    from astrally.production import board, fit

    pin = local(root, lock)
    revision = local(root, source)
    state = board.checked(pin)
    folder = revision.with_name(revision.name + ".fit")
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Expected an unlinked SOURCE.fit directory")
    if isinstance(state.board, board.Board):
        for sheets in state.board.cast.values():
            for key in sheets.model_dump().values():
                capture = folder / f"{key}.png"
                if capture.is_symlink() or not capture.is_file():
                    raise ValueError(f"Linked or missing capture: {key}")
    report = fit._report(state, pin.parent, revision, device="cpu")
    rows = report["panels"]
    quality = report.get("quality")
    return {
        "board_sha256": report["board_sha256"],
        "source_sha256": report["source_sha256"],
        "panels": len(rows),
        "initial_fit": report["initial_fit"],
        "exact": report["exact"],
        "different_pixels": {
            key: row["different_pixels"] for key, row in rows.items() if row["different_pixels"]
        },
        "weakest_bounds": rows[report["initial_fit"]["weakest"]]["bounds"],
        "quality": {k: quality[k] for k in ("passed", "failed", "unmeasured", "blockers")}
        if quality
        else None,
        "art_approved": False,
    }


def atlas_summary(root: Path, layout: str, views: int, holdout: list[int], out: str | None) -> dict:
    """Keep the full overlap matrix and image data out of the MCP response."""
    from astrally.direct.atlas import reconstruct

    plates = local(root, str(Path(layout) / "layout.json")).parent
    target = project_path(root, out) if out is not None else None
    report = reconstruct(plates, views, holdout, target)
    rows = report["frames"]
    measured = [row for row in rows if row["coverage"] is not None]
    reserved = set(report["holdout"])
    result = {
        key: report[key]
        for key in (
            "layout_sha256",
            "scene_sha256",
            "initial_selection",
            "selected",
            "holdout",
            "points",
            "surface_depth_frames",
            "visual_review",
        )
    }
    result.update(
        frames=len(rows),
        unmeasured=len(rows) - len(measured),
        lowest_coverage=min(measured, key=lambda row: row["coverage"], default=None),
        held_out_frames=[row for row in rows if row["frame"] in reserved],
        totals={
            key: sum(row[key] for row in rows)
            for key in (
                "observed",
                "consistent",
                "missing",
                "depth_conflict",
                "extra",
                "sky_pixels",
                "extended_pixels",
                "transparent_pixels",
            )
        },
        art_approved=False,
    )
    if target is not None:
        folder = target.relative_to(root)
        result.update(
            report=str(folder / "report.json"),
            cloud=str(folder / "world.ply"),
            cloud_sha256=report["cloud_sha256"],
            preview=str(folder / "preview"),
            projection=str(folder / "projection"),
            difference=str(folder / "difference"),
        )
    return result


def create_server(root: Path):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Expected a project directory")
    server = FastMCP(
        "astrally",
        instructions=(
            "Read the full astrally://agent/context once at production start. If unavailable, "
            "page through astrally_context or run astrally agent context. Keep it out of blind "
            "review. Inventory cast and artwork first. Use project-relative paths. Only "
            "astrally_atlas with out saves review files. Preserve source pins and approval gates."
        ),
        log_level="WARNING",
    )
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    guides = production_root()
    lookup = workflow_lookup(guides / ".agents/skills/astra-workflows/references/workflows.md")

    @server.resource("astrally://agent/context", mime_type="application/json")
    def context() -> str:
        """Complete production handoff for the production agent. Exclude from blind review."""
        return compact(agent_context())

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_context(
        cursor: Annotated[str, Field(max_length=96)] = "",
        size: Annotated[int, Field(ge=256, le=32000)] = 16000,
    ) -> str:
        """Fallback for clients without resources. Join text pages until next_cursor is null."""
        return compact(context_page(cursor, size))

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_plan(
        brief: Annotated[str, Field(max_length=4096)] = "",
        ids: Annotated[list[str], Field(max_length=2)] | None = None,
        full: bool = False,
    ) -> str:
        """Search an English/Japanese brief, select 1–2 IDs or list with {}. Full adds sources."""
        return compact(lookup(brief, ids, full))

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_japanimation(
        plan: Annotated[list[PlanId], Field(min_length=1, max_length=16)] | None = None,
        search: CatalogQuery | None = None,
        source: CatalogQuery | None = None,
    ) -> str:
        """List anime cards with {} or choose search, source or plan (1–16 IDs).

        Use plan=["character-modeling"] for the eight-view 設定指示書 and seven modeling steps.
        Give the production AI the full character_prompt for each anime character it builds.
        """
        cards, documents = japanimation.lookup(
            guides / japanimation.REFERENCES, ids=plan, query=search, source=source
        )
        return compact({**cards, **documents})

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_guide(name: str = "", query: Annotated[str, Field(max_length=120)] = "") -> str:
        """List guides, read one by name or find a literal phrase in one or all (up to 8 hits)."""
        return guide_lookup(guides, name, query)

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_check(files: Annotated[list[str], Field(min_length=1, max_length=16)]) -> str:
        """Check character YAML, master/sheet reviews, worlds, boards, locks or creation plans."""
        return compact(check_files(root, files))

    @server.tool(
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False),
        structured_output=False,
    )
    async def astrally_atlas(
        layout: str,
        views: Annotated[int, Field(ge=1, le=128)] = 4,
        holdout: Annotated[list[FrameNumber], Field(max_length=16)] | None = None,
        out: str | None = None,
    ) -> str:
        """Reconstruct a static background from a calibrated Cycles plate directory.

        Reserve absolute frame numbers with holdout. Omit out for in-memory diagnostics.
        Set out to a new project-relative directory to save PLY, previews, differences and report.
        """
        return compact(
            await asyncio.to_thread(atlas_summary, root, layout, views, holdout or [], out)
        )

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_world_query(
        directory: str,
        seconds: Seconds | SampleTimes = 0,
        camera: str | None = None,
        object_id: str | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 10,
    ) -> str:
        """Inspect a built World v2 at one time or up to 16 times. object_id isolates one object."""
        from astrally.procedural.compiler import load_query
        from astrally.procedural.observe import query

        path = local(root, str(Path(directory) / "manifest.json")).parent
        world = load_query(path)
        default = "main" if "main" in world["cameras"] else next(iter(world["cameras"]))
        view = camera or default
        if view not in world["cameras"]:
            raise ValueError(f"Unknown camera. Available: {', '.join(world['cameras'])}")

        def sample(t: float) -> dict:
            return query(path, world, t, view, limit=limit, object_id=object_id)

        if not isinstance(seconds, list):
            return compact(sample(seconds))
        if not object_id and limit * len(seconds) > 160:
            raise ValueError("Use limit × number of times ≤ 160 or select one object_id")
        if any(t > world["duration"] for t in seconds):
            raise ValueError(f"Times must be within 0–{world['duration']} seconds")
        materials = {}
        samples = []
        for t in seconds:
            frame = sample(t)
            for obj in frame["objects"]:
                materials[obj["id"]] = obj.pop("material")
            samples.append({k: v for k, v in frame.items() if k not in ("revision", "wind")})
        return compact(
            {
                "revision": world["revision"],
                "wind": world["environment"]["wind"],
                "materials": materials,
                "samples": samples,
            }
        )

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_shot(lock: str, shot: str | ShotIds) -> str:
        """Check one lock for a shot ID or up to 16 distinct IDs. Lists share panels and guides."""
        from astrally.production.board import shot_brief, shot_briefs

        pin = local(root, lock)
        return compact(shot_briefs(pin, shot) if isinstance(shot, list) else shot_brief(pin, shot))

    @server.tool(annotations=readonly, structured_output=False)
    def astrally_fit(lock: str, source: str) -> str:
        """Recompute CPU fit across SOURCE.fit captures. No receipt or approval is written."""
        return compact(fit_summary(root, lock, source))

    return server


def serve(args: argparse.Namespace) -> int:
    try:
        server = create_server(args.root)
    except ModuleNotFoundError as exc:
        if exc.name != "mcp":
            raise
        print("Install Astrally's MCP extra: pip install -e '.[mcp]'", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"astrally mcp: {exc}", file=sys.stderr)
        return 2
    server.run(transport="stdio")
    return 0


def register(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser("mcp", help="Serve project-scoped Astra tools over stdio")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project directory")
    parser.set_defaults(func=serve)
