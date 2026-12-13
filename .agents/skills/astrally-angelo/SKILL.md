---
name: astrally-angelo
description: Use Angelo's local typed tools for Astra-led Astrally .blend inspection, targeted scene edits and verification. Use for Angelo file CLI work, existing local Angelo MCP connections, or requests to inspect and adjust a Blender scene directly with Angelo.
---

# Astrally with Angelo

Astra chooses the composition, diagnoses the issue and directs each edit. Use Angelo as a local executor. Never route the brief through `angelo_send`, an inner agent, a cloud generation service or arbitrary Python sent to Angelo. Keep the [production workflow](../astrally-cg-production/SKILL.md) in force. A new production needs a user GO on the exact board. Keep Astra and user reviews separate on the actual rendered CG. A tool receipt or a successful technical study grants neither approval.

## A saved file on macOS

Prefer `--file` for an isolated inspection or an authorized edit on a copy. It needs no running window, MCP connection or Codex configuration change. Set `ANGELO_APP` to the absolute Angelo.app path and `BLEND` to an existing trusted absolute .blend path. For a different bundle layout set `ANGELO_RESOURCES` to the versioned resource directory. Use the bundled interpreter and matching launchers.

```sh
R="${ANGELO_RESOURCES:-${ANGELO_APP:?set ANGELO_APP}/Contents/Resources/5.3}"
PY="$R/python/bin/python3.13"
CLI="$R/scripts/angelo/angelo_cli.py"
test -x "$PY" && test -f "$CLI" && test -f "${BLEND:?set BLEND}" || exit 1
"$PY" -I "$CLI" --file "$BLEND" tools
"$PY" -I "$CLI" --file "$BLEND" call angelo_inspect_scene '{}'
```

Check exit status and parse stdout as JSON separately from stderr. Require `ok=true`, `code="ok"` and `exit=0`. Read `toolset_version`, `result.tools[].inputSchema`, `result.object_count` and `result.objects`. Confirm the intended scene and unique object name. Use names across workers. Resolve ambiguous, parented, constrained or animated targets before assigning coordinates. Read-only calls omit `--output`.

For edits, hash the original and prepare a disposable copy outside sealed caches. Use regular files in real directories without symlink ancestors. Keep relative assets resolvable by copying their layout or working beside the source. Set `WORK` to the copy and `OUT` to a fresh absolute .blend sibling of WORK. Verify that WORK has the original digest. Never use `--in-place` here. An absent input with an output may start a blank project.

The following diagnostic applies only to Solstice's unparented static plinth at the origin. In another scene derive the desired absolute local XYZ from its actual transform and units. `angelo_set_transform` sets location, without a rotation or scale argument.

```sh
test -f "${WORK:?set WORK}" && test ! -e "${OUT:?set OUT}" || exit 1
shasum -a 256 "$BLEND" "$WORK"
"$PY" -I "$CLI" --file "$WORK" --output "$OUT" call angelo_set_transform \
  '{"object":"plinth","location":[0,0,0.001]}'
```

Require the successful envelope, `result.success`, expected `object` and `verified.location`, and `result.saved_to` matching OUT. Check that OUT exists. Treat `changes` as scoped to declared targets. Stop on errors, warnings of partial changes, policy refusal or an uncertain save. Inspect the destination before any retry. Never switch identities, weaken policy or bypass a refusal.

```sh
"$PY" -I "$CLI" --file "$OUT" call angelo_inspect_scene '{}'
shasum -a 256 "$BLEND" "$WORK" "$OUT"
```

Compare the reopened target within floating-point tolerance and check both input hashes. Independently reopen the files with auto-execution disabled in a separate Blender process. Compare evaluated transforms, active cameras, lens, focus, frame range and affected material or geometry data over the relevant frames. Render and review any claimed visual improvement. For a character edit with reference artwork, capture a matched transparent pass from each reopened version. [Compare both against the artwork](../../../docs/ImageBoard.md#compare-a-transparent-subject) and verify the protected landmarks in motion. Inspecting an object by name establishes its presence only. Preserve the verified copy as a new revision. Manually reflect accepted changes in the [world source](../../../docs/WorldHarness.md) before rebuilding from JSON.

## Worker limits and local MCP

- Discover tools each time. The 2.5.0 windowless edit candidates are `angelo_set_transform`, `angelo_create_cube`, `angelo_apply_batch`, `angelo_scene_program` and `angelo_apply_recipe`, subject to the actual worker schema and policy. A listed tool may still be refused. Script execution and interactive PREVIEW acceptance are unavailable in this worker.
- For shared short handles use one CLI `batch --calls-file calls.json` with 1–32 entries shaped like `[{"tool":"angelo_inspect_scene","arguments":{}}]`. Check each outcome. With a fresh output the CLI stages edits and publishes after all steps succeed. Omitting the destination on an edit normally creates a working copy. Connected clients in ASK or READ_ONLY and organization policies can block unattended edits.
- For a live document, use only an already authorized Angelo MCP connection. The app's setup uses bundled Python with `-I`, `scripts/angelo/angelo_mcp.py --client <connected-label>` over stdio and a private local socket on macOS. Use the client's advertised direct tool schemas and inspect the bound scene first. Do not register a server, read keys or change global settings. Live edits use Angelo's controller and approval UI. On `waiting_for_approval` leave the decision to the person in Angelo. A live scene change alone does not prove a saved file.
- If the connected MCP schema offers background files, explicitly request `angelo_open_file` with `{"file":"<absolute copy.blend>","mode":"background","output":"<new absolute output.blend>"}`. The default hidden window is a different mode. Check `angelo_file_status` and respect read-only status. Use direct tools only. Close the owned session with `angelo_close_file` and verify the output independently. Closing can save earlier edits, so quarantine a failed session's copy. GUI-only operations and human approvals stay in Angelo's window.

## Source checks

For version drift consult `doc/angelo/external_cli.rst`, `doc/angelo/external_mcp.rst`, and both launchers under `scripts/angelo/`. The 2.5.0 docs include older behavior. Cross-check the installed schemas and `scripts/addons_core/angelo_agent/` modules `cli_client.py`, `worker_refusals.py`, `external_background*.py`, `external_mcp_hidden_tools.py`, `external_mcp_direct.py` and `external_direct.py`. Treat the installed tool list and observed results as the capability boundary.
