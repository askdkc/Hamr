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
from typing import Annotated, Literal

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
    paths["event-review"] = root / "docs/EventReview.md"
    paths["anime-character-studio"] = root / "docs/AnimeCharacterStudio.md"
    paths["finishing"] = root / "docs/Finishing.md"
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
    if "ticks_per_second" in data and "shots" in data:
        summary = event_summary(path.parent, path.name)
        return dict(
            kind="event-plan",
            **{
                k: summary[k]
                for k in (
                    "plan_sha256",
                    "total_frames",
                    "events",
                    "planned",
                    "inspected",
                    "art_approved",
                )
            },
        )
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


def event_summary(
    root,
    plan,
    out=None,
    frames=None,
    compare=None,
    sources=None,
    stills=None,
    cut=None,
    offset=0,
    limit=16,
):
    from astrally.direct import event_review

    path = local(root, plan)

    def directory(name):
        if name is None:
            return None
        folder = project_path(root, name)
        if not folder.is_dir():
            raise ValueError(f"Missing project directory: {name}")
        return folder

    args = argparse.Namespace(
        plan=path,
        out=project_path(root, out) if out is not None else None,
        frames=directory(frames),
        compare=directory(compare),
        sources=directory(sources),
        stills=directory(stills),
    )

    def validate(spec):
        for take in spec.takes.values():
            local(path.parent, take.report)
        if cut is not None and not any(s.id == cut for s in spec.shots):
            raise ValueError("Unknown cut")
        if args.sources:
            for key in {seg.source for shot in spec.shots for seg in shot.segments}:
                project_path(args.sources, key)

    report = event_review.review(args, validate=validate)
    events = report["events"]
    matches = [e for e in events if e["cut"] == cut] if cut is not None else events
    planned = report["planned"]
    result = dict(
        plan_sha256=report["plan_sha256"],
        fps=report["fps"],
        compare_fps=report["compare_fps"],
        total_frames=planned["total"],
        regular=report["regular"]["frames"],
        planned=planned["frames"],
        outside_plan=planned["total"] - planned["frames"],
        inspected=report["inspected"]["frames"] if report["inspected"] else 0,
        events=len(events),
        matched=len(matches),
        items=matches[offset : offset + limit],
        next_offset=offset + limit if offset + limit < len(matches) else None,
        clock_comparison=None,
        review="pending",
        independent_review="pending",
        director_approval="pending",
        art_approved=False,
    )
    if report["inspected"]:
        result.update(source_samples=report["source_samples"], luma_peak=report["luma"]["peak"])
    if report["clock_comparison"]:
        check = report["clock_comparison"]
        bad = check["mismatched"]
        result.update(
            compare_luma_peak=report["compare_luma"]["peak"],
            clock_comparison=dict(
                pairs=check["pairs"], mismatch_count=len(bad), mismatched=bad[:16], matched=not bad
            ),
        )
    if args.out:
        folder = args.out.relative_to(root)
        result.update(report=str(folder / "report.json"), viewer=str(folder / "index.html"))
    return result


def cut_summary(root, checks, out):
    from astrally.direct import cut_report

    path = local(root, checks)

    def validate(plan):
        if plan.alignment:
            raise ValueError("Use the CLI for strict Blender alignment")
        if plan.assets or plan.pan or plan.playback or plan.phases:
            raise ValueError("Use the CLI for asset registries, video, playback or phase checks")
        if plan.blocking:
            local(path.parent, plan.blocking.report)
        for masks in plan.occlusion.values():
            for name in (masks.protected, masks.foreground):
                project_path(path.parent, name)
        for key in plan.artwork:
            for name in (key.artwork, key.previous, key.current):
                if name:
                    local(path.parent, name)
            for part in key.parts.values():
                for name in (*part.masks.values(), *part.phase_masks.values()):
                    local(path.parent, name)

    args = argparse.Namespace(
        checks=path,
        out=project_path(root, out) if out is not None else None,
        take=None,
        reference=None,
        clip=None,
        baseline=None,
        roi=None,
    )
    report = cut_report.assess(args, validate=validate)
    result = {
        k: report[k]
        for k in ("cut", "checks_sha256", "frames", "fps", "review", "director_approval")
    }
    result.update(art_approved=False, artwork_frames=len(report.get("artwork", [])))
    if args.out:
        result["report"] = str(args.out.relative_to(root) / "report.json")

    def brief(rows):
        return dict(count=len(rows), first=rows[:8])

    if "blocking" in report:
        block = report["blocking"]
        tracks = {}
        for name, row in block["tracks"].items():
            tracks[name] = {k: v for k, v in row.items() if k != "samples"}
            for field in ("missing_views", "offscreen"):
                tracks[name][field] = brief(row[field])
        pairs = {
            name: dict(
                motion_m=p["motion_m"],
                below_motion_target=p["below_motion_target"],
                outside_reference=brief(p["outside_reference"]),
            )
            for name, p in block["pairs"].items()
        }
        result["blocking"] = dict(
            world_sha256=block["world_sha256"],
            tracks=tracks,
            pairs=pairs,
            depth_order_errors=brief(block["depth_order_errors"]),
            travel_order_matches=block["travel_order_matches"],
        )
    if "occlusion" in report:
        result["occlusion"] = {
            name: dict(kind=r["kind"], hits=brief(r["hits"]), absent=brief(r["absent"]))
            for name, r in report["occlusion"]["regions"].items()
        }
    return result


def finish_estimate(root, source, out, proxy, checkpoint):
    from astrally.finish.render import estimate

    target = project_path(root, out)
    cache = project_path(root, checkpoint) if checkpoint is not None else None
    result = estimate(local(root, source), target, proxy, cache)
    for volume in result["uncompressed_bytes"]:
        for entry in volume["paths"]:
            entry["path"] = str(Path(entry["path"]).relative_to(root))
    return result


def finish_render(root, source, out, proxy, checkpoint, device):
    from astrally.finish.render import run
    from astrally.finish.storage import Assets

    class ProjectAssets(Assets):
        def __init__(self, recipe, work, reuse):
            super().__init__(recipe, work, reuse)
            # A color configuration can reference files outside the recipe.
            groups = [self.sources.get("grade", [])]
            for clip in self.sources["clips"]:
                groups.extend([clip["nodes"], clip.get("proxy_nodes") or []])
            if any(n["op"] in ("ocio", "lut") for nodes in groups for n in nodes):
                raise ValueError("Use finish render CLI for external OCIO or LUT dependencies")

        def resolve_input(self, name):
            return local(self.recipe.parent, name)

    target = project_path(root, out)
    cache = project_path(root, checkpoint) if checkpoint is not None else None
    result = run(
        local(root, source),
        target,
        proxy=proxy,
        checkpoint=cache,
        backend=device,
        assets_type=ProjectAssets,
    )
    return dict(
        report=str(target.relative_to(root) / "report.json"),
        frames=result["frames"],
        fps=result["fps"],
        size=result["size"],
        device=result["device"],
        checkpoint_hits=result.get("checkpoint_hits", 0),
        unexpected_count=len(result["unexpected"]),
        unexpected=result["unexpected"][:16],
        review=result["review"],
        art_approved=False,
    )


def create_server(root: Path, *, allow_finish_render: bool = False):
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
            "review. Inventory cast and artwork first. Use project-relative paths. "
            "Atlas, event and cut reviews save evidence only with out. "
            "Preserve source pins and approval gates."
        ),
        log_level="WARNING",
    )
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    evidence = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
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
        """Check character YAML, reviews, worlds, boards, locks, creation or event plans."""
        return compact(check_files(root, files))

    @server.tool(annotations=evidence, structured_output=False)
    async def astrally_review_events(
        plan: str,
        out: str | None = None,
        frames: str | None = None,
        compare: str | None = None,
        sources: str | None = None,
        stills: str | None = None,
        cut: str | None = None,
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=32)] = 16,
    ) -> str:
        """Plan retimed cel and edit windows. Omit out for an in-memory event page.

        Set a new out for the viewer and full report. Optional frames, compare, sources and
        stills are directories. cut and offset filter only the response. Read guide event-review.
        """
        return compact(
            await asyncio.to_thread(
                event_summary, root, plan, out, frames, compare, sources, stills, cut, offset, limit
            )
        )

    @server.tool(annotations=evidence, structured_output=False)
    async def astrally_cut_report(checks: str, out: str | None = None) -> str:
        """Measure pinned world blocking and protected mask overlaps from cut checks JSON.

        Set a new out for full evidence or standalone artwork comparisons. Lists show first 8.
        """
        return compact(await asyncio.to_thread(cut_summary, root, checks, out))

    @server.tool(annotations=readonly, structured_output=False)
    async def astrally_finish_estimate(
        source: str, out: str, proxy: bool = False, checkpoint: str | None = None
    ) -> str:
        """Estimate EXR, PCM and optional checkpoint space by volume without writing files."""
        return compact(
            await asyncio.to_thread(finish_estimate, root, source, out, proxy, checkpoint)
        )

    if allow_finish_render:

        @server.tool(annotations=evidence, structured_output=False)
        async def astrally_finish_render(
            source: str,
            out: str,
            proxy: bool = False,
            checkpoint: str | None = None,
            device: Literal["cpu", "metal"] = "cpu",
        ) -> str:
            """Render a new finish take. Set checkpoint to retain and recover shot EXRs.

            Use a dedicated cache. Requires local finish extras. External color configurations
            require the CLI. Unexpected frames require review before delivery.
            """
            return compact(
                await asyncio.to_thread(finish_render, root, source, out, proxy, checkpoint, device)
            )

    @server.tool(annotations=evidence, structured_output=False)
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
        server = create_server(args.root, allow_finish_render=args.allow_finish_render)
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
    parser.add_argument(
        "--allow-finish-render",
        action="store_true",
        help="Expose local finish rendering and checkpoint writes for this session",
    )
    parser.set_defaults(func=serve)
