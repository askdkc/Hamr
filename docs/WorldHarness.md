# Astrally: one editable world

For generated environments, see [Procedural World v2](ProceduralWorld.md).
It adds shared geometry, a walkable preview, time queries, contact checks and
technical Cycles takes to the same CLI. Existing World v1 projects keep the
production and approval workflow below.

Apply the [production credo](../SOUL.md#astrallys-production-credo) at every
stage. A passing score still requires visual inspection. One defect triggers
a [whole-model inspection](#whole-model-inspection).

After artwork approval, use the [artwork-to-3D surface pass](SurfaceProduction.md#artwork-to-3d)
during model generation. Inspect the generated Metal lighting study for
each character and object before accepting the shaded model.



Astrally gives Astra a creative toolset with shared coordinates, an absolute edit
clock and common artifacts. `astrally world services` distinguishes services
composed in a scene from standalone craft tools. This workflow does not submit
work to another AI or service.

Start with [Astrally's film direction principles](../SOUL.md). Give the audience
something to follow through the cut. Carry that decision from the board into
the shot's `intent` and `beat`.

For lighting studies on an existing world, see [Astrally Studio](AstrallyStudio.md).
Its local light table, score, film and editable project archive are technical
previews. Keep the production board and review process below for final work.

For production films, apply the [mandatory cinematic review](../.agents/skills/astrally-cinematic-review/SKILL.md)
from planning through playback. After board GO, use a cheap timed preview and
review representative stills before spending the full render budget. Keep the
review log outside the sealed world. The CLI does not attest to a blind review.

## Shot-specific production guidance

Use [cinematography](../.agents/skills/astrally-cinematography/SKILL.md)
at the start of each shot. Inspect the selected research and applications locally.

```sh
astrally docs scene
astrally docs scene --task "夜のステージでマイクを持ち替える"
astrally --json docs scene --genre dialogue --genre night
astrally docs skills astrally-rigging
```

`agent run` reads `--task`. Repeat `--genre` before the program separator to
override automatic selection. Board handoff and MCP `astrally_shot` use the
selected panel's `direction`. Movie prompts and new offline briefs use each
shot's `direction`. World v1 `plan` and `run` use each shot's `intent`.
Include relevant conditions such as night in the shot itself. A project
description can cover several different scenes.

In the production response, `scene_skills.shots` maps shot IDs (or `task`)
to entries in `applications`. Read those entries alongside `essence`. For
shots listed in `rigging.shots`, also use `rigging.guide` for [performance
and deformation checks](../.agents/skills/astrally-rigging/SKILL.md).
The English and Japanese cue matcher can select several entries. It falls
back to `general` and cannot interpret negation or artistic intent. Keep the
director's choices and use only applicable suggestions. A new selection
leaves the board lock, render keys and saved handoffs intact. Keep both
`agent_context` and `scene_skills` out of blind review.

## Blender MCP setup

Honor an existing setup or prior answer first. If neither exists, ask the
user once in their language before the first Blender launch or MCP call.

> For interactive control, please set up a third-party bridge such as
> [Rust Blender MCP](https://github.com/EL4CTEO/rust-blender-mcp#install)
> or [Blender MCP](https://github.com/ahujasid/mcp-for-blender#quickstart).
> For the latter, run `uvx mcp-for-blender setup`, choose your client,
> restart it and open Blender. Is a bridge ready, or would you like to
> continue with local Blender only?

Wait for the reply. Both integrations allow scene changes.
Check the active scene with a read-only query
before editing. If the user declines, keep using the local renderer and skip MCP
operations. Record the choice in the production handoff.

The interactive `astrally` command asks when it first needs Blender.
Enter stops for setup and leaves the question open. Choosing installed or skip
saves `installed` or `skip` in `$XDG_CONFIG_HOME/astrally/blender-mcp` (default
`~/.config/astrally/blender-mcp`). Remove that preference to ask again. It records
the user's choice only. The CLI never installs or connects to MCP. JSON, quiet
and noninteractive runs leave stdin and the preference alone. For agent-driven
production, ask in chat if the choice is still open.

### Live Blender sessions

Prefer the configured `rust_blender_mcp` server for interactive work. Keep
Python execution guarded. In Codex, `codex mcp get rust_blender_mcp` shows
the registered executable. Use that exact path with `doctor` if multiple
installations are on PATH. A successful diagnostic without an instance
confirms installation only.

1. Call `session` with `{"action":"list"}`. Match the PID in Blender's MCP
   sidebar. For a new isolated job, `{"action":"launch","headless":true}`
   starts a separate session. It cannot recover unsaved edits.
2. Pass the PID as `instance` to `scene` and subsequent scene tools. Read
   the file, scene, frame, mode and object names before changing anything.
   If the intended session is missing, preserve it and use a working
   connection to that same session or defer live edits.
3. Use the specialist selected by `blender-core` to guide the operation.
   Check the result with `scene` and `look`. Save a fresh working copy
   before running the CLI checks below. Close only headless sessions
   started for the job.

## Blender tools

The [Astrally Blender workflow](../.agents/skills/astrally-blender-workflow/SKILL.md)
connects the artwork, mesh, rig and motion checks. Choose specialists through
[blender-core](../.agents/skills/blender-core/SKILL.md). Astrally includes the
[32 Blender Agent Skills and their MIT notice](../.agents/skills/blender-core/UPSTREAM.md).
The six external projects cited in the workflow provide techniques. Their
standalone programs, add-ons and dependencies are separate.

Use these commands in a checkout or the installed package. Listing the tools
and reading guides require no Blender process.

```sh
astrally docs skills astrally-blender-workflow
astrally docs skills blender-core --path
astrally blender --list
```

After the [first-use conversation](#blender-mcp-setup), use the named tools
on trusted copies. Tool options follow `--`. Even a tool's `--help` can start
Blender. A background run sees only the saved file. Use the new output path for
the next step. Keep the original and every attempted revision.

```sh
astrally blender --blend model-r01.blend --tool env_report -- --limit 20
astrally blender --blend model-r01.blend --tool qa_check --require-pass -- --objects Body Shirt
astrally blender --blend model-r01.blend --tool rig_check -- --armature rig --meshes Body Shirt
astrally blender --blend shot-r08.blend --tool camera_frame --require-pass -- --objects Body --camera Main --frames 1-96
```

These are examples. Substitute the actual object names, scene frames and
delivery profile. Use `--require-pass` only for checks that report `pass`.
Read the reported evidence and exit status. Inspect the rendered cut too.

For camera checks, map each shot's edit interval to the Blender scene clock.
For example, if edit frame 0 maps to Blender frame 1, edit frames [0,96) map
to frames 1 through 96 inclusive. `camera_frame --safe` uses a bottom-left
origin. An intended safe area expressed as top-left `[l,t,r,b]` becomes
`[l,1-b,r,1-t]`. A review note's region only locates an observation. Choose
the actual safe area from the approved composition.

### Rehearse a topology change

This small diagnostic uses Blender's factory cube. Run in a new directory.
Its origin is at the center so the lower face sits below the ground plane.
Use the actual scene ground and contact points for production work.

```sh
astrally blender --tool auto_retopo -- --objects Cube --method quadriflow --tris 1200 --save low.blend
astrally blender --blend low.blend --tool uv_pack -- --objects Cube_low --method smart --res 512 --margin-px 4 --save uv.blend
astrally blender --blend uv.blend --tool qa_check --require-pass -- --objects Cube_low --profile print
astrally blender --blend uv.blend --tool bake_maps -- --low Cube_low --high Cube --maps normal roughness --res 256 --samples 4 --margin-px 4 --out //maps
```

Inspect edge flow, UV coverage, normal seams and the roughness map before
switching to the actual asset. For garments, preserve intended openings and
use the appropriate QA profile. After a topology change, rebind from the
approved rest pose and check stress poses before rebuilding secondary motion.

## Whole-model inspection

This review applies to every production, including standalone assets and
original work without a reference video. Start it on the first observed
defect, regardless of who found it. Resume open findings before new work.

1. **Reproduce the failure.** Keep the failing revision and record the object,
   view, pose or frame, expected result and observed damage. Describe the
   condition that produced it in terms that also apply elsewhere. Check that
   the proposed test detects the known failure on the old revision. If it
   misses, improve the test before trusting a clean result.
2. **Establish coverage independently.** Inventory the whole assembly from
   the saved source. Trace the operation, data and assumptions to every user.
   Include mirrored and repeated parts, disconnected pieces, interiors,
   seams, attachments, variants and downstream shots. Inspect both the
   editable source and evaluated output. Search for the same symptom even
   where a different implementation could produce it. Never use the suspect
   selection itself to define everything that should have been selected.
3. **Check every candidate.** Run a repeatable check across the full set
   where possible. Inspect the rest directly, including occluded areas with
   other layers isolated. Exercise relevant poses, transitions and viewing
   conditions. Record each finding and the evidence for intentional exceptions.
   A spot check leaves the rest unverified. If a different cause appears,
   open a separate finding and repeat this process for it.
4. **Repair and repeat.** Correct the shared source where applicable and
   repair confirmed individual cases. Preserve intended differences. Rebuild
   affected outputs, reopen a fresh revision and repeat the same full search.
   Compare the original failure, every other occurrence and previously good
   areas. Repeat all required views and motion checks on that revision. Keep
   the test or visual comparison for future revisions.
5. **Close only with evidence.** Reconcile the inventory against checked
   items. Every candidate needs a result. Unresolved defects, missing checks
   and regressions keep the step open. Record the next action and resume there
   after any interruption. Technical checks and visual review remain separate.

Keep one record per cause alongside the existing review evidence, outside
locked inputs. Link a list of IDs or a scan report for large sets.

| Record | What to retain |
| --- | --- |
| Failure | Revision, location, expected and observed result, failing evidence |
| Cause and test | Suspected or confirmed mechanism, how the test reproduced it |
| Coverage | Inventory source, candidates, checked IDs, findings, justified exceptions and unchecked IDs |
| Repair | Shared edit, affected outputs and new revision |
| Recheck | Before and after evidence, protected results, visual findings, open items and next action |

For instance, if an attachment separates under motion, inspect every user
of the binding method, including hidden and mirrored attachments. Test the
same motion and its extremes on each. If a shared material loses detail
under grazing light, review its users and overrides under that lighting
and the shot lighting. Preserve intentional differences in finish.

## Camera motion and depth

Use the [Blender camera request](CameraRequest.md) to collect artwork, timing
and shot direction. The [movie workflow](MovieWorkflow.md) shows an aerial
match and an original indoor move, including the conversion to local cues.

Before animating, name a near edge, the subject detail to follow and a distant
landmark. Specify what the move reveals, when it happens and the intended
end framing. Use the approved artwork and the actual shot clock. Apply this
review to native, Blender, browser and composited shots alike.

In the Blender world, a camera entry can combine travel, pan and optical zoom.

```json
{
  "position": [2.45, -6.5, 2.15],
  "position_end": [1.05, -6.2, 1.86],
  "target": [-0.52, 0.35, 0.96],
  "target_end": [0.05, 0.52, 1.04],
  "lens_mm": 44,
  "end_lens_mm": 60,
  "f_stop": 6.3,
  "ease": true
}
```

- For a pan, hold position and move the aim with `target_end`. The target
  moves along a straight line, so angular speed can vary. For a pure zoom,
  hold position and aim and change focal length. Both depths magnify together.
  Omit `end_lens_mm` to keep a fixed lens. Both lens values accept 14–250 mm.
- Move the camera with `position_end` when depth should change. During lateral
  travel, nearby objects shift more than distant ones relative to the camera's
  rotation. Set both endpoints deliberately when tracking a subject.
  `ease` applies the same smooth start and stop to position, target, focal
  length and focus. With a positive `f_stop`, focus follows target distance
  unless directed with `focus_m` or `end_focus_m`.
- Render from one perspective camera. Separate passes need matching view and
  projection matrices, timing, lens distortion, shutter and display transform.
  Provide depth for translated layers and enough image beyond the edges for
  reveals. Check matte edges over light and dark areas. Match light direction,
  contact shadows, reflections, grain, atmospheric depth and defocus.
- Watch the timed preview at delivery speed. Step through acceleration,
  crossings, maximum zoom, settling and both sides of the cut. Check the
  three landmarks for jumps, unwanted tangencies, sliding and edge gaps.
  Inspect the background exposed behind the subject. Log frame ranges and
  intended occlusions. Recheck the whole move after each repair.
- The Cycles worker checks the reopened camera against each requested frame
  and records `lens_mm` and the row-major `world_to_clip` matrix in
  `device.json`. Apply it to a world point [x, y, z, 1] and divide by clip
  w to inspect projection. These values cannot establish visibility, subject
  readability or a convincing composite. Keep the visual review separate.

## Step comparison

When matching an original video, add `original_video` to the world JSON with
the local relative `file` and its `sha256`. Keep the pin across revisions.
World frame zero corresponds to the first displayed original frame. Use an
approved trimmed source for a different starting point. Original productions
without a source video retain their existing workflow.

After every visual step, capture a fresh PNG from the working camera or render
a preview clip. For example, check frame 36 at 24 fps or a clip starting there.

```sh
astrally world compare original.mov pose.png checks --step pose --offset 36/24
astrally world compare original.mov movement.mp4 checks --step motion --offset 36/24
```

The offset is in seconds and defaults to zero. Each displayed preview frame
uses the original frame on screen at that instant, including variable frame
rates. Video captures fit within 960 × 960 pixels. The comparison matches
raster sizes without cropping and computes RGB SSIM over 8 × 8 blocks.
Every frame must score at least 0.95 before rounding. This measures similarity
at preview resolution. Check faces, timing and fine detail visually as well.

Each attempt writes a new private directory with the worst pair, absolute
difference PNG and `report.json` containing hashes, original frame indices
and per-frame scores. Inspect these files and record the finding. The standalone
`compare` command only has rendered pixels. For an editable world use the
automatic repair loop from the start.

```sh
astrally world run world.json cache --technical
```

For production supply the actual `--go` file in place of `--technical`.
A score below 0.95 triggers automatic diagnosis and rerendering. The loop
estimates brightness and color error, the center of the difference and image
translation. It projects model origins into the failing camera and tries edits
to the corresponding model, material, light, sky, exposure or camera. Each trial
starts from the best editable revision. Earlier shots must still pass before
a later shot can become the next repair target. The assembled master is a
separate final comparison, even when its largest error is near the start.
Studio proof stills follow edit order within each shot.

### Keep progress across long repairs

Within a comparison, reject any trial that drops a previously passing frame
below 0.95. Among the remaining trials prefer the highest minimum score, then
more passing frames, then the higher mean. The comparison still requires every
frame to pass. Count failed revisions in `misses` for the current comparison.
The first measurement sets the baseline. An improved score still counts as a
miss when the step fails. A lost frame or regression to an earlier step counts
against the current target. Reaching a later step starts a new baseline.

After three consecutive misses, the search saves `reconstruction.json` beside
`state.json` and stops before proposing another edit. Repeating the command
keeps the block in place. Give the measurements and fixed requirements to a
[fresh designer](../AGENTS.md#zero-based-repair-after-three-consecutive-misses)
along with the original brief and approved references. Keep the journal and
edit history separate. Run a genuinely revised source through the same checks
with the original pins, edit times and thresholds. Preserve the prior cache.

Read `decision`, `lost_frames` (absolute edit frames) and `rejected` in each
`repair.json`. The journal also records the latest decision in `last`.
For example, a change from [0.95, 0.70] to [0.94, 0.92] loses the first
frame despite improving the minimum. Retain the earlier revision.

Inspect the actual original, capture and difference at the weakest frame
and any lost frames. Check the wide composition, a close detail and the
motion through the cut. Record the defect, its editable cause and what the
next trial should preserve alongside the evidence. If the same defect persists
through different probes, inspect the underlying model, camera registration
or animation. Rebuild the responsible layer in a new source revision when
parameter edits cannot express the change. Keep the original and edit clock
fixed. A numerical improvement cannot resolve a visual veto.

The source stays intact. Each attempted world is a new JSON beside it.
Inspect `repair.json` beside each failed comparison, and the final result's
`repair.revision` and `repair.journal`. Run again with the same source and
cache to resume. Verify and review recheck the selected revision without
making edits. Interrupt with Ctrl-C to inspect a trial. Missing assets,
changed pins, rendering errors and invalid evidence require correction.
A new production revision with a cast needs fresh registered captures and
its own exact fit receipt before rendering. Never carry forward old evidence.

With the pin, `world run` checks each shot before rendering the next, then
checks the assembled master. Cached shots, verification and review go through
the same tests. Studio checks proof stills and keeps local copies of the source
in the table and take. The project ZIP omits the private original and comparison
images. Restore the pinned source as directed in the archive before rebuilding.
The 95% threshold never replaces exact character fit or creative approval.

## 0. Complete the mandatory artwork pass

Inventory the cast and follow the [character art review](ImageBoard.md#character-art-review).
Approve the master before making any turnaround. Project the eight directions
from one editable design model, complete the [required artwork](ImageBoard.md#required-artwork)
and obtain independent review of all thirteen or more studies before composing
shots. Stop for missing views or details. Include the whole set in the board
submitted for GO.

## 1. Astra makes the artboard and the user gives GO

Astra reads the request and creates artwork for character, environment, lights,
and each shot; examples and diagnostics are not substitutes for approved art.
Use [image-board](ImageBoard.md) to create and lock the real board. Shot IDs in
the board must match the world exactly.

```sh
astrally board lock my-board.json
astrally world go my-board.lock.json my-go.json --user 'User name' --note 'Reviewed these exact panels; proceed'
```

Only issue the GO after the user has actually given it. Pin the lock file as
`board: {file, sha256}` in the world. The board and artwork bytes are rechecked
after production. A local GO is a recorded attestation, not authentication;
never manufacture one for an unreviewed board.

## 2. Create one world, not a separate setup for each shot

```sh
astrally world cues my-world.json
```

For a cast, run [eight-view verification](ImageBoard.md#eight-view-verification), reach at least 90% on every artwork from one revision, then complete the [character reconstruction loop](ImageBoard.md#character-reconstruction-loop) on the saved world before production. Run `astrally board fit my-board.lock.json my-world.json` after every repair. A single differing pixel in any cast view blocks production. GO remains a separate requirement.

Use this cue sheet before rendering. It reads the world JSON alone, sorts shots
by edit time and gives each inspection frame, corresponding 48 kHz sample,
score notes starting on that frame and both sides of the next cut. An onset is
a written note. Listen to the mix to check its level and timing.

For new films, use a `beat` on every shot. Here is a first shot from a two-shot
edit. The `bridge` describes what should happen across frames 35 and 36.

```json
{
  "start": 0, "end": 36, "camera": "macro",
  "intent": "Make the viewer believe this tiny globe fills the sky.",
  "beat": {
    "frame": 26,
    "focus": "Read the veins of the sun as the globe softens.",
    "motion": "Watch the equator sweep left.",
    "sound": "Leave room for one high glass note.",
    "bridge": "Continue the orbit into the wide shot on the bell.",
    "region": [0.49, 0.2, 0.87, 0.64]
  }
}
```

Use an absolute zero-based frame within `[start, end)`. Include a bridge on
each outgoing shot and omit it on the last. A world without beats retains its
midpoint inspection frames. The text guides the artist. Set actual focus,
animation and sound in the camera, model and score controls. Changing a beat
changes the review target while preserving scene, shot, audio and cut keys.

The optional `region` gives left, top, right and bottom edges from 0 to 1,
measured from the top left. Box a detail that should move. On `run` and
`verify`, inspect `region_holds` for runs of identical decoded RGB crops in
the master. A hold of `[17,20]` covers frames 17 through 19. Each shot starts
a new comparison. A held pose can be intentional. Camera movement, noise or
lighting changes can hide stutter inside the box. Play the film at speed,
step through the suspect motion and inspect the source keys before deciding.

```sh
astrally world services
astrally world schema
astrally world plan my-world.json --go my-go.json
astrally world run my-world.json output/my-world --go my-go.json
astrally world verify my-world.json output/my-world --go my-go.json
```

The JSON is the rebuild source. `world.blend` is one editable scene, in metres,
with models, packed image textures, lights, editable motion curves and
shot-camera markers on a shared timeline. Use a copy for hand edits: the sealed
world is deliberately immutable. Convert approved hand edits back into a new
authored input (or inspect them in Blender separately); there is no Blender to
world JSON importer. The harness uses data-only local mesh assets and does not
open arbitrary user-supplied Blender scripts or run commands from JSON.

- **Geometry and background:** boxes, spheres, sheet meshes, pinned JSON mesh
  packets. Custom textured meshes carry explicit UVs; atlas recipe nodes and
  image textures compile to actual Blender materials.
- **Light and camera:** sun, area lights, sky; per-shot visibility, perspective
  lenses, focus targets and keyed camera motion. Every shot uses the shared
  objects and absolute frame range. Nothing implicitly resets at a cut.
- **Motion and sound:** edit one gust and selected objects and pinned cloth
  sheets react using the same clock as the procedural PCM ambience. Flutter is
  editable shape-key motion, not an interpenetration-safe cloth solver. It does
  not drive all atmosphere, hair, fluids or reflections beyond normal rendering.
- **Render/cache:** Cycles Metal without CPU fallback; validated frames and
  lossless decoded picture/PCM. Only shots with changed effective inputs need
  re-rendering. Metadata-only changes still invalidate artistic acceptance.
  A surviving output directory with bad/missing checksums fails instead of
  silently being reused. Keep artifacts local; a checksum is not a signature.

For a disposable benchmark only:

```sh
astrally world run examples/world/terrace.json output/world-demo --technical
```

The technical sample is deliberately not an artboard-approved film. The two
shots exercise the shared scene; only the wide camera uses the fluttering
banner. The second shot deliberately excludes it so the wind revision can
demonstrate shot reuse. Blender/Cycles Metal requires GPU access on the Mac.

### Review a timed draft

Follow [the directing loop](../SOUL.md#direct-the-revision) after the required
approvals. Watch an inexpensive complete edit with sound before investing in
fine detail. Use the current world and its local preview. Keep feedback beside
the editable sources, outside the sealed run. The commands below use FFprobe.

```sh
astrally world cues my-world.json --preview draft-01.mp4 --new-notes draft-01.json
```

Keep the generated version and SHA-256 values. Replace the empty `notes` object
with entries like this one for a cut at frame 36. Give each note a short ID
starting with a lowercase letter. Record what you saw, what to change and
what to protect. Use absolute zero-based frames with the end excluded. The
optional box uses the same coordinates as `beat.region`. Omit it for sound.

```json
{
  "rim": {
    "start": 32, "end": 40, "region": [0.1, 0.25, 0.45, 0.8],
    "change": "The rim disappears into the sun. Keep its edge visible through the pan.",
    "preserve": "Keep the focus pull and the bell on frame 36."
  }
}
```

```sh
astrally world cues my-world.json --preview draft-01.mp4 --notes draft-01.json
```

At 24 fps the first shot receives edit frames `[32,36)` and the incoming shot
receives `[36,40)`, local frames `[0,4)` and samples `[72000,80000)` on the
48 kHz edit clock. Listen to the sound in context. `has_audio` only reports
stream presence. Check sync, the actual mix and motion by playing the file.

A smaller preview must retain the aspect, orientation and complete edit clock.
The tool checks decoded timestamps and duration. Verify visually that this
preview belongs to this edit before creating notes. Changed world or preview
bytes require a fresh note file. Existing notes are never overwritten.
Feedback guides the editor and grants no approval.

Before the next costly render, record the chosen response to each note in the
directing thread. Try a competing fix in its own revision at the same frames.
Update the editable source, inspect [other affected shots](#whole-model-inspection)
and [recheck the entire step](#step-comparison) when matching an original.
Play the result through the cut with handles. Record the old note ID, new
take, evidence and remaining issues. Re-anchor unresolved notes on the new
preview, especially after a retime. Keep these records out of blind review.

## 3. Astra and the user review the actual CG against step 1

For character shots, bring the chosen frame and protected detail into the
[character review](CharacterFidelity.md). Inspect an [artwork overlay](ImageBoard.md#compare-a-transparent-subject)
from the editable asset alongside the finished shot. Recheck the same contact
or silhouette through the move and the cut. Keep diagnostic captures outside
the sealed world and cite any unresolved discrepancy in the shot observation.

Compare the reconstructed art, lighting, texture, performance and motion with
the locked artwork in still crops and playback. `verify` only proves technical
integrity. Use the returned `board_sha256` (under `art`), `cut_sha256` and
`review_target_sha256` in both attested review files:

```json
{
  "version": "astrally.world-review/1",
  "board_sha256": "<approved board digest>",
  "cut_sha256": "<rendered film digest>",
  "review_target_sha256": "<review target digest>",
  "role": "astra",
  "reviewer": "Astra",
  "verdict": "revise",
  "observations": {"wide": "The bright water distracts from the face in the approved panel."}
}
```

Include an observation for every shot. Cite the frame, the readable detail,
the motion and the audible cue. Check the bridge on both sides of each cut.
The second file has role `user` and the
same reviewer name as the GO's user. Run:

```sh
astrally world review my-world.json output/my-world --go my-go.json \
  --astra-review astra.json --user-review user.json --out decision.json
```

A technical preview cannot be promoted by review. Both actual reviews must
accept the exact board/cut/direction for an accepted decision. Changes and
requests to revise are not overridden by render success. The command does not
publish or deliver a film automatically.

Character rigs, face fitting, detailed grooms, coupled cloth and native Metal
shaders are currently separate services, visible in the capability map. They
are not claimed as connected to this world yet. Their integration should
preserve the same editable source and use the same review protocol.
