# Astrally MCP for Astra

From an Astrally checkout with a virtual environment, install the optional SDK
once and start Codex with the project server enabled for this session.

```sh
uv pip install --python .venv/bin/python -e '.[mcp]'
./tools/astrally-codex
```

Use `./tools/astrally-codex mcp get astrally` to inspect the session configuration.
The launcher points to this checkout and leaves global client settings alone.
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
command, writes a take or grants approval. Its tools are for the production agent.
Keep the briefing and working notes out of blind review.

## A working session

1. Read the complete `astrally://agent/context` JSON once at production start
   unless the handoff already supplied it. Use `astrally agent context` if the
   client truncates resources. Inventory cast and artwork first.
2. Send `{"brief":"駅の看板がちらつく"}` to `astrally_plan`. Inspect the build,
   check and repair for the strongest one or two matches. Select explicitly
   with `{"ids":["route","clock"],"full":true}` for full guidance and sources.
   An empty match list means the catalog has no cue for this brief.
3. Call `astrally_guide` with `{}` to list names or
   `{"name":"astrally-image-board"}` to refresh one guide.
4. Call `astrally_check` with
   `{"files":["examples/minimal.yaml","examples/world/terrace.json"]}`.
   Check up to 16 character YAML, world, board, board lock or creation JSON
   files. A failed file has an error and sets the batch's `valid` to false.
   World checks cover the timeline, asset pins and board shot IDs. Creation
   plans report routing and review criteria. Rendering and assembly remain
   separate steps.
5. After locking artwork, call `astrally_shot` with
   `{"lock":"board.lock.json","shot":"hero"}` for the checked shot handoff.
   It preserves the supporting panels and omits the repeated briefing.
6. Use `astrally_fit` with `{"lock":"board.lock.json","source":"stage.blend"}`
   to compare every registered capture in `stage.blend.fit/` on CPU. Inspect
   below-target views, pixel differences and any unmeasured quality checks.
   A null quality result means no pinned quality plan was evaluated. Initial
   similarity, exact pixels and art approval are separate decisions. Run
   `astrally board fit` for saved overlays and a receipt. Retain required Metal,
   playback, source comparison and independent review steps.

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
