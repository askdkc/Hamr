# Astrally MCP for Astra

Run `astrally` in your project folder. It starts Codex with that folder as
the Astrally MCP root for this session only. Normal Codex sessions are unchanged.
The macOS installer includes the SDK. For a manual install, use
`python -m pip install -e '.[mcp]'` from the checkout with the Codex CLI on PATH.

Other MCP clients can launch the same process over stdio. Replace both example
paths with absolute paths. Choose a trusted project directory for the root.

```json
{
  "mcpServers": {
    "astrally": {
      "command": "/path/to/astrally/.venv/bin/astrally",
      "args": ["mcp", "--root", "/path/to/project"]
    }
  }
}
```

Keep one server process per project. All file arguments are relative to its root.
The server uses local Python checks and never launches Blender, runs a submitted
command or grants approval. The atlas, event and cut tools save review files
only with an explicit `out`. Finish rendering requires the server option
`--allow-finish-render`. Its tools are for the production agent.
Keep the briefing and working notes out of blind review.

## A working session

1. Read the complete `astrally://agent/context` JSON once at production start
   unless the handoff already supplied it. Use `astrally agent context` if the
   client truncates resources. Tools-only clients can call `astrally_context`
   with `{}`, then pass each `next_cursor` as `cursor` until it is null. Join the
   decoded `text` values in order. The result is the same JSON as the resource.
   Set `size` to 256–32000 characters per page (default 16000). Restart from
   the beginning if the briefing changes. Inventory cast and artwork first.
2. Send `{"brief":"駅の看板がちらつく"}` to `astrally_plan`. Inspect the build,
   check and repair for the strongest one or two matches. Select explicitly
   with `{"ids":["route","clock"],"full":true}` for full guidance and sources.
   An empty match list means the catalog has no cue for this brief. Send
   `{}` to list all workflow IDs and titles.

   For anime production, call `astrally_japanimation` with
   `{"plan":["character-modeling"]}` before building a character. The JSON
   matches `astrally --json docs japanimation --plan character-modeling`.
   Its `template` is a blank 設定指示書 with eight full-body views and five
   studies. For each character, give the production AI the entire
   `character_prompt` with the project root, character ID, artwork and approval
   status. If truncated, request `astrally_guide` with `{"name":"character-prompt"}`.
   Use `{"plan":["model-sheet"]}` for just the sheet. Follow the seven linked
   `techniques` in order. Supply and review the actual artwork separately. Read the video notes and reference checks
   with `astrally_guide` and `{"name":"character-modeling"}`.

   Send `{}` to `astrally_japanimation` to list scene and technique IDs.
   Choose one mode per request. Use `{"search":"全身８方向"}` to find cards,
   `{"source":"manaimovie"}` to trace the production example, or
   `{"plan":["character-modeling","world-first"]}` to get both worksheets.
   A plan accepts 1–16 scene or technique IDs.
3. Call `astrally_guide` with `{}` to list names or
   `{"name":"astrally-image-board"}` to refresh one guide. For a quick lookup,
   send `{"query":"board fit"}` for one matching line per guide or include
   `name` for matching lines in one guide. Search ignores case and character
   width. Results include up to eight excerpts, line numbers and the total
   match count. Narrow the phrase or read a named guide for more detail.
4. Call `astrally_check` with
   `{"files":["examples/minimal.yaml","examples/world/terrace.json"]}`.
   Check up to 16 character YAML, character master or sheet reviews, world,
   board, board lock, event plan or creation JSON files. A failed file has an error and sets the batch's `valid` to false.
   World checks cover the timeline, asset pins and board shot IDs. Creation
   plans report routing and review criteria. Rendering and assembly remain
   separate steps.
5. After locking artwork, call `astrally_shot` with
   `{"lock":"board.lock.json","shot":"hero"}` for the checked shot handoff.
   It preserves the supporting panels and omits the repeated briefing.
   Pass `"shot":["wide","close"]` for up to 16 distinct IDs in order. The
   `shots` array contains each panel and reference path. The response shares
   the board digest, cast, supporting panels and scene guidance across shots.
   A missing ID or stale pin fails the whole request.
6. Use `astrally_fit` with `{"lock":"board.lock.json","source":"stage.blend"}`
   to compare every registered capture in `stage.blend.fit/` on CPU. Inspect
   below-target views, pixel differences and any unmeasured quality checks.
   A null quality result means no pinned quality plan was evaluated. Initial
   similarity, exact pixels and art approval are separate decisions. Run
   `astrally board fit` for saved overlays and a receipt. Retain required Metal,
   playback, source comparison and independent review steps.
7. For a compiled World v2, call `astrally_world_query` with
   `{"directory":"build/station","seconds":[0,0.25,0.5],"object_id":"train/coach/0"}`.
   Pass up to 16 absolute times. The response shares the revision, wind and
   materials by object ID across ordered `samples`. Without an object ID, keep
   the per-sample `limit` times the number of samples at or below 160.
8. To reconstruct a static background, call `astrally_atlas` with
   `{"layout":"build/plates","views":4,"holdout":[4]}`. Use the directory
   containing the calibrated `layout.json`, RGB PNGs and depth NPYs from
   [Cycles plate export](../../../../docs/ProceduralWorld.md#atlas-background-reconstruction).
   Choose up to 16 absolute frame numbers to reserve for evaluation and
   leave at least one source frame. `views` caps the selected sources at
   1–128 (default 4). The tool checks every frame in memory and reports
   source IDs, point count, held-out results, lowest measured coverage,
   unmeasured frame count and totals for missing, conflicting and extra samples.

   To keep the reconstruction, include `"out":"build/review-01"` in the same
   call. The destination must be a new directory. Both paths must be relative
   to the project root and free of symlinks. Inspect `world.ply`, `projection/`,
   `preview/`, `difference/` and `report.json` using the returned paths.
   Compare the raw projection with the preview's color extension. Read
   `surface_depth_frames` for separate fog-free depth captures and `totals`
   for sky, extended and transparent pixel counts. A successful
   reconstruction leaves visual review pending.

9. Call `astrally_review_events` with
   `{"plan":"events.json","cut":"C10"}` for an in-memory page of events.
   Pass `next_offset` as `offset` for the next page and use `limit` from 1 to 32.
   Check the same `plan_sha256` across pages. Add `"out":"reviews/events-01"`
   to save a full report and HTML viewer. Optional directory arguments are
   `frames`, `sources`, `compare` and `stills`. The cut and page filter the reply
   only. Check the inspected count and compare clock mismatches separately
   from luma peaks. Read `astrally_guide` with `{"name":"event-review"}` for the
   [plan and media formats](../../../../docs/EventReview.md).
10. Call `astrally_cut_report` with `{"checks":"checks.json"}` for world
    blocking and occlusion checks. Summaries include counts and the first
    eight findings per list. Add a fresh `out` directory for full details
    or standalone artwork comparisons. Use the CLI for take, pan, playback,
    phase and asset registry checks.
11. Call `astrally_finish_estimate` with
    `{"source":"edit.json","out":"takes/one","checkpoint":"work/cache"}`
    to check storage without creating files. For rendering, launch the server
    with `astrally mcp --root PROJECT --allow-finish-render` and install the
    `finish` extra. Use `astrally_finish_render` with the same arguments to
    render or resume into a fresh take. The cache must be separate. Check
    `checkpoint_hits`, `unexpected_count` and the saved report. Set `proxy`
    to true for a proxy and choose `device` as cpu or metal. Use the CLI for
    OCIO and LUT files with external dependencies. See the `finishing` guide.

Only the workflow lookup caches briefs, up to 64 in memory. Changes to the
workflow catalog invalidate the ranking cache. Project evidence is read again
on each request.

## Reproduce the measurements

```sh
.venv/bin/python -m pytest -q tests/test_mcp.py
.venv/bin/python tools/benchmark_mcp.py
```

Add `--tokens` with `tiktoken` installed to count output with `o200k_base`.
The tokenizer may download its vocabulary on first use. The benchmark checks
12 English and Japanese briefs. It times two fresh CLI processes for search
and plan against one full MCP call over stdio, verifying identical selected
cards. Startup, unseen queries and repeated queries are reported separately.
The compact default drops cues, applicability notes and source text. Counts
cover returned content only. They exclude tool schemas, transport envelopes,
model input, the one-time briefing and model generation. No timing here
measures rendering or visual quality.

The world benchmark compares eight individual calls with one batch on five
moving proxies in a temporary project. It checks reconstructed samples against
each individual response and reports median elapsed time over five warm runs.
