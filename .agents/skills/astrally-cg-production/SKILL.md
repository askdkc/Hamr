---
name: astrally-cg-production
description: Direct Astra-led 3D production in Astrally. Use to turn reference images or an art brief into editable assets and moving scenes, diagnose visual mismatches, drive local render-and-repair loops, and verify scene, character or object quality. Astra owns the editable scene and production renders.
---

# Astra CG production

Follow [Astrally’s production credo](../../../SOUL.md#astrallys-production-credo)
through every revision. Inspect the saved work yourself, investigate each
defect across the whole model and keep working if a visible flaw survives a
passing score.

Before the first Blender run, follow [Blender MCP setup](../../../docs/WorldHarness.md#blender-mcp-setup).
Honor a prior choice. For live scenes prefer `rust_blender_mcp` and check the
target with a read-only `scene` query before editing. If no setup or choice
exists, offer [Rust Blender MCP](https://github.com/EL4CTEO/rust-blender-mcp)
or [Blender MCP](https://github.com/ahujasid/mcp-for-blender#quickstart)
and wait for the user's choice. Never install automatically.

Use [Astrally’s Blender workflow](../astrally-blender-workflow/SKILL.md) for
body proportions, mesh inspection, retopology, baking, skinning and secondary
motion. Choose the specialist through [blender-core](../blender-core/SKILL.md).
Run [named tools](../../../docs/WorldHarness.md#blender-tools) on work copies.
When topology changes, rebuild dependent maps, weights and motion caches.

## Highest priority — artwork comes first

For every new production or design revision, first inventory the cast and all
required artwork. Apply the [Character Art Quality Gate](../astrally-image-board/SKILL.md#character-art-quality-gate)
even for a standalone character sheet. Separate character creation, art direction
and visual QA across independent agents. Compare distinct designs. Reject generic
work and restart a failed master from scratch, regardless of downstream cost.
No turnaround before approval of the front and three-quarter master. Only then
build the editable design model and project all eight orthographic views from
that same revision. Require independent visual acceptance before releasing
the sheet, composing shots, production modeling, rigging or animation.
A polished layout, SSIM, FPS, test counts and render speed cannot grant approval.

For **every character**, require at
least thirteen distinct images. Show the whole figure in eight directions
using a common pose and scale. Include front, back, both profiles and the
four diagonals on a version 3 board. Add one
neutral unclothed body design study and detailed close-ups of hair texture,
eye shape, nose shape and mouth shape. Use a non-explicit stylized mannequin
for the body study, with a fitted opaque base layer for minors or realistic
human designs. Add views until every required detail is visible. Missing
artwork blocks production. Follow the [image board contract](../../../docs/ImageBoard.md).

## Editable artwork and 3D assets

Use OpenAI [SVG & 3D Design](plugin://svg-3d-design@openai-curated-remote)
through `svg-3d-design:svg-3d-design` when the asset inventory calls for a vector
design or original 3D object. Start with the requested size, references and
protected contours. After artwork approval, [route each component](../astrally-3d-engine-routing/SKILL.md)
to Sculta for measured rigid forms or Blender for sculpting and deformation.
Finish mixed assemblies in Blender. Use the plugin's physical design guide for measured fits.

- For SVG, group editable paths by part, render the intended PNG size and compare
  silhouette, overlaps and transparency. Check the uncompressed SVG fits within
  the byte size of the actual PNG export.
- For 3D, model thickness and connections, inspect the shot angle and a second
  angle, and reopen the export to check materials, normals and contacts.
- Test a representative edit on a copy. Record the source, preview, dimensions,
  hashes and outstanding checks in the handoff. Keep the evidence out of blind review.
  If the skill is unavailable, record the local method actually used.

## Whole-model inspection after any defect

At every stage, treat one defect as a reason to check the entire model.
Follow the [whole-model inspection](../../../docs/WorldHarness.md#whole-model-inspection).
Prove the check catches the original defect. Inventory candidates independently
of the suspect operation, trace all uses and inspect hidden and previously
passing areas. Repair the shared cause and all confirmed cases. Reopen a fresh
revision and repeat the search and regression checks. Carry each cause,
coverage, evidence and unresolved item into the next handoff. Missing coverage
or a remaining defect blocks completion even when scores pass.

## Mandatory character reconstruction loop

For a 3D face/head/bust with an approved real 360° turntable, load
`astrally docs prompts face` or the [turntable portrait prompt](../../../docs/PortraitTurntablePrompt.md)
before building the base mesh. Preserve source frames and observed camera
coverage; save base, face-HD and final-HD revisions. Inspect matched clay
renders with texture and normal maps disabled. Do not use the turntable
reconstruction for single images, synthesize missing views, or run external
model/guide stages without separate approval. The existing portrait route
and artwork acceptance checks remain applicable.

For stylized characters or heads, apply [Anime Character Studio](../astrally-anime-character-studio/SKILL.md)
for reference intake, held-out views, and separate camera and acting tests.
It supplements, not replaces, the gates below.

For a version 3 cast, check [opposing references](../../../docs/ImageBoard.md#reference-preflight)
before solving. Use approved cameras or infer them with
`astrally board preflight board.lock.json work/reference`. Resolve conflicts
and unmeasured pairs. For a performance cast, [prove the lead](../../../docs/CharacterFidelity.md#first-performance-character)
in neutral light before detailed simulation or shot work. Compare shape
and image fit on the same capture and keep proxy scores separate.
After artwork approval, run `astrally board reconstruct board.lock.json work/geometry`
with the preflight camera file inserted before the output path when available.
Inspect the [eight-view report](../../../docs/ImageBoard.md#eight-view-verification)
for every character. Recheck each revised assembly with `astrally board turnaround`.
Every view must independently reach 90% on the same mesh before fine matching.

Lock the art as the bottom comparison layer. Place
the registered CG above it. For every character, render all required views
from one saved editable revision. Run `astrally board fit` and inspect each
overlay, difference mask and CG alone. If even one pixel differs in any
RGBA channel, repair the responsible 3D layer, reopen a fresh revision,
rerender **every** view and repeat the checks. Never average
errors, relax the target, trace over the render or use art to fill holes.
After three consecutive failed repairs of the same issue, apply the
[zero-based repair rule](../../../AGENTS.md#zero-based-repair-after-three-consecutive-misses).
Preserve evidence and keep blocked work open.
Do not advance to animation, final rendering or delivery until all views
match and independent visual and geometry checks pass.

## Production setup

For films, interactive scenes and shot revisions, open `astrally docs studio`
or the [CG studio production workflow](../../../docs/CG-Studio-Production.md).
Lock the brief and timed inputs, prove the hardest action first, and review matched
wire, clay and beauty frames before final export. Check the captured PNGs with
`astrally docs studio --check PROOF.json`. A technical evidence pass never grants
visual approval. Preserve the approved art, reuse the existing assets, and do not
install tools or hand off assets to external suppliers without authorization.

Start from the requested deliverable, approved references, intended display size and motion. Preserve earlier work. Record the input hashes, required checks and budget before changing the asset. Keep working autonomously through measurable repairs within that budget.

For every new or revised film, animation or walkthrough, follow the mandatory [cinematic review](../astrally-cinematic-review/SKILL.md) from planning through playback. Reserve the full-quality sequence for a passing independent still review.

For a new production brief, start with [Astra’s image-board workflow](../astrally-image-board/SKILL.md) before building shot assets. Keep any supplied source art as a separate fidelity target. This is not required for isolated diagnostics of an existing take.

## VFX for CG Movie and JAPANIMATION

Use the [VFX checklist](references/vfx.md) for every shot. Compare the art with
`scene_skills.vfx.shots`, add missing cues and record the implementation or reason
for each omission. Check light, water, clouds, fog, smoke and particles in the world
and composite. Inspect both native 60/120 fps tests and the delivery cadence.
See [Metal VFX and time checks](../../../docs/DirectRendering.md#vfx).

## Photoreal CG creation workflow

Apply the [shared photoreal prompt](../../../docs/PhotorealWalkthrough.md#実写調cgの共通プロンプト)
to new scenes and revisions, including interactive worlds. Preserve the approved
style for stylized work.

1. Render in HDR to retain detail in highlights and shadows. Use global
   illumination (GI) for bounced light. Compare against direct light alone at
   fixed exposure to check shadow detail and color bleeding.
2. Before building, research real examples on the web. Record sources and use
   observed construction, finishes, spacing and planting to guide the first
   pass. For an existing scene, save the baseline before editing. Give ChatGPT
   image generation a representative screenshot and ask for a photograph of
   the same view, preserving framing, layout and time of day.
3. Keep that image as a fixed visual target. Compare it with the screenshot,
   trace each visible gap to geometry, materials, lighting or rendering code,
   and edit the shared 3D source. Compare baseline, target and rerender side
   by side at the same camera, time and exposure. Check another angle and
   motion. Repeat within the review budget, recording remaining differences.
   Keep the generated study out of scene assets, blind review and final frames.
   Approved artwork and pinned originals retain priority.

## Match the artwork on every character revision

Use the [character review](../../../docs/CharacterFidelity.md#each-revision) for the initial fit and each repair. For matching artwork, run [`astrally board overlay`](../../../docs/ImageBoard.md#compare-a-transparent-subject) with a registered transparent subject pass. Sweep 0–100%, check CG alone, then compare the art, previous take and revision side by side. Repair the responsible 3D layer. Inspect protected details from another angle and through motion before keeping the change. Carry the remaining issues and the best editable take forward. The [singer study](../../../docs/CharacterFidelity.md#singer-study) records project-specific choices and open repairs.

## Direct the current cut

Use [the directing loop](../../../SOUL.md#direct-the-revision) from the production
handoff (`agent_context.soul`). Mark the source moment behind each chosen beat,
the visual or sound connection to the next shot and what must survive a change.
After the required gates, watch a complete draft with effects and a rough mix.
Keep one current cut. Test alternatives separately at matching times. Record
the choice and update the editable scene, sound and cut before rechecking.

## Route to the requested production, not the benchmark

Astra authors, renders, inspects and revises the requested work directly; Blender/Hamr are local production tools. Fix the chosen target instead of substituting a new unrelated demo. Only run a benchmark when the task is evaluating the system or when an isolated regression would answer a specific question.

- For **shot design**, use [cinematography](../astrally-cinematography/SKILL.md). Read the current shot’s `scene_skills` for camera, light placement and view-dependent shading. Keep this material out of blind review.
- For **background reveals**, reserve stress views and run [Atlas view selection and reprojection](../../../docs/ProceduralWorld.md#atlas-background-reconstruction) on calibrated static Cycles plates. Check gaps against the editable set before changing geometry. Review motion and lighting on the original CG pass.
- For **character rigging**, use [performance and deformation](../astrally-rigging/SKILL.md) to identify editable poses, contact spaces, switch timing and deformation checks before choosing Blender tools.
- For **physical world construction and look development**, use [physical structure, material masters and light transport](../astrally-physical-world/SKILL.md) to choose detail by projected size, distinguish measured properties from artist seeds, and check contact and appearance under changing light and motion.
- For **Three.js** use [browser shot development](../astrally-threejs/SKILL.md) to match the loaded camera, isolate lighting and post effects, export transparent CG and check playback.
- For **hands and held props** use [grip and microphone checks](../../../docs/CharacterFidelity.md#hands-and-microphone). Require the fingers and prop to work as editable geometry from the reverse angle when delivering 3D.
- **Hair, fur, cloth optics and wardrobe masters:** use [surface production](../astrally-surface-production/SKILL.md) and the shared groom packet; keep source art, construction and shading separately reviewable.
- **Interactive camera checks** — for authored `.astrmesh` shots, [preview the Metal recipe in Three.js](../../../docs/AuthoredShots.md#interactive-camera-preview). Keep approved angles in the recipe. Use C++/Metal for the production take and evaluate that output separately.

- **Authored Metal or Blender shots** — follow [authored shots](../../../docs/AuthoredShots.md). Pin the exact artwork and an independently editable source. Use `astrally direct render recipe.json fresh-take --backend metal` for an opaque `.astrmesh` pose or sequence and `--backend blender` for a self-contained scene. Check `astrally direct check-render fresh-take`, inspect the decoded clip and compare the actual hair, eyes, exposed joints and layers to the reference. If comparing two independently authored candidates, use `astrally direct compare-renders metal-take blender-take review`, inspect every frame, and submit a digest-bound assessment. Defer both if the quality gate fails. Keep device timing and release decisions separate. Use `direct character` only to test transport of shared evaluated geometry. Never downgrade a requested GPU job silently.
- For lake environments and paired backend evaluation use [matched Metal and Cycles renders](../../../docs/DirectRendering.md). Run `astrally direct mock` on one locked brief, inspect both sequences at equal size, record quality, reference fidelity and motion independently, then use `direct decide`, `finish` and `verify`. Defer or revise weak candidates. A failed or isolated render cannot win.
- **Filmed location:** use [measured footage reconstruction](../astrally-blender-anything/SKILL.md) to recover camera and scale evidence before modeling or placing contact surfaces.
- **Original city, town, harbor or landscape:** use [cinematic landscape production](../astrally-cinematic-landscapes/SKILL.md) for the blockout, detail budget and full-size review.
- **Environment / scene:** use [environment production](../astrally-environment-production/SKILL.md) for editable set structure, layered lighting/materials/optics and matched camera/geometry checks. Its audit is not an aesthetic gate. For a photoreal Blender walkthrough or a realism pass on an existing cut, select the corresponding [Cycles and AgX prompt](../../../docs/PhotorealWalkthrough.md).
- **Angelo scene work** — use [Astrally Angelo](../astrally-angelo/SKILL.md) for local typed inspection and scoped edits to a working copy or an authorized live scene. Astra directs each operation. Verify saved changes independently and retain the board GO and both CG reviews.
- **Shared world lighting, lens and score** — use [Astrally Studio](../../../docs/AstrallyStudio.md) on the actual world. Compare two or more lighting directions at locked frame times, inspect the focus pull and cut with the mix, record a reason for the selection, and render the chosen study. Check the decoded motion and sound. Keep its technical status separate from the board GO and both production reviews. Use the Solstice starter only when a tool demonstration or a fresh original study is appropriate.
- **Human body or repeated cast member** — check [proportions and joint transitions](../../../docs/CharacterFidelity.md#body) on [versioned body masters](../../../docs/BodyMasters.md) before fitting the face, hair or wardrobe. Inspect the registered anatomy, rights, rig and pinned revision. Author a bounded fit, verify the reopened scene and sample unilateral motion against fixed landmarks. Use separate fitting channels for the outfit. Keep the original when a local gate regresses.
- **Anime face proportions and textile close-ups** — use [face traces and textile detail](../../../docs/PortraitTextiles.md) after camera and body registration. Compare the intended nose silhouette, shading and jaw angles before accepting makeup. Generate selected trim fibres only on supported attachments, compare both detail levels and keep unresolved views open.
- **Anime eyes and blinks** — use [anime eyes](../astrally-anime-eyes/SKILL.md) for measured T-series eyelid curves, lash groups, iris occlusion and asymmetric reference fitting. Inspect `astrally eyes list`, check the source side and confidence, then test the chosen fit on the saved actor.
- **Character:** use [portrait layers](../../../docs/PortraitLayers.md) for the actual lid/iris/lash/lock controls, direct curve or mesh corrections and per-feature tests. A named character experiment is not the default generator.
- **Costume, clothing, shoes, gloves, jewelry, trim and nonfunctional decorative equipment** use [reference costume production](../astrally-reference-costume/SKILL.md). Start with `astrally costume validate brief.json` and `astrally costume plan brief.json`. The plan assigns applicable part IDs to ordered craft instructions and dependencies. For a raised or pinched shoulder, register each visible shoulder arc on its own owner, compare a skin-only pass with the dressed silhouette, and check arm elevation. For openings, separate sleeves, overlapping collars and cutouts, lock [the physical sections](../astrally-reference-costume/references/costume-structure.md) and review neutral geometry before shading. Have Astra author the requested editable asset, capture a fit revision, diagnose each part, then perform a locked audit and independently reviewed verification. Route mixed requests through both portrait and costume work. Keep the original body, bind a dedicated proxy to its rig and use matched poses.
- **Articulated props and rigid character parts** — follow [editable mechanisms and close-ups](../../../docs/ImageBoard.md#editable-mechanisms-and-close-ups). Map each visible part to a support, moving member or cover. Separate observed details from inferred structure. Lock detail and reverse views before building. After model and rig approval run `astrally board mechanism LOCK PLAN SCENE.blend NEW_DIR` for hinges and sliders. Inspect each sheet, the full frame measurements and contact regions. Repair the editable source and rerun with `--previous` on the next saved revision. Keep character fit and visual approval separate.
- **Other mechanical assets** select the subject's own producer. Review construction, material, contacts and motion. Report any missing capability explicitly.

For a new subject, freeze a brief with reference provenance, camera/view roles (fit, held-out, diagnostic), feature-specific positive and negative criteria and protected regions. Save the first editable scene and its render. On each iteration, measure and visually inspect each failing region, choose an edit to the cause, then make a new saved revision and rerender a matched view and an unfit/stress view. Retain earlier successful features. A prettier average must not override a local quality veto. If successive edits do not alter the observed defect, change the underlying construction or check registration rather than repeating the adjustment. Separate technical, likeness, motion and aesthetic judgments; require evidence and leave untested axes explicitly open.

## Execute the casket benchmark when relevant

The local `astrally.production` fixture builds **Nocturne**, an original deep teal jewelry casket with a hinged lid and pearls. From the checkout use `source .venv/bin/activate`, then confirm the available commands with `--help`. Choose a fresh directory for a new brief. For an existing job, inspect `status` first and verify any existing evidence before resuming.

```sh
python -m astrally.production --help
job=output/nocturne-study-01
python -m astrally.production init "$job"
```

If initialization fails, diagnose it before continuing. Keep the returned `reference` digest outside the job. Check `brief.json` against the request. Use `python -m astrally.production run "$job" --one` for a single inspection round or the following commands for the bounded loop.

```sh
python -m astrally.production run "$job"
python -m astrally.production status "$job"
python -m astrally.production verify "$job"
```

Use `python -m astrally.production verify "$job" --pin "$reference"` with the separately retained reference hash when available. Keep the `run` result as well as `status`. The run result can request manual diagnosis even if the stored state says `repair`.

Nocturne cannot fit an arbitrary photograph, certify a character or simulate a garment. The commands below apply only to this benchmark.

## Inspect, repair and hand off

1. [Register the references](references/registration.md). Read `brief.json` and check the fixed cameras, measured dimensions, fit view and holdouts. Never use the candidate as its own target.
2. [Inspect geometry and motion](references/geometry-motion.md). Examine each relevant revision’s `scene.blend`, `views.png`, `overlays.png` and `report.json` in `r01/`, `r02/` and subsequent directories without saving over them. Match every defect to a view or frame and the saved asset.
3. [Compare and repair](references/repair-review.md). Let `run` perform its bounded iterations. At a blocker, diagnose the actual failed check and protect prior passes. Preserve the best revision and unresolved defects when the budget ends. For a fitted draft, inspect the finish and decide whether the optional atelier pass is warranted.
4. When status is `awaiting_motion_proof`, run `python -m astrally.production finish "$job"` for the motion proof in `rNN-film/`. [Check materials, optics and timing](references/light-and-motion.md) on the selected revision and decoded movie.
5. Report integrity, technical results, likeness, motion and art direction separately. When `awaiting_independent_review`, set `review_file` to the independent reviewer’s JSON file and submit it with `python -m astrally.production review "$job" "$review_file"`. Keep required human decisions pending until received. Recheck `status` and `verify` after each handoff. A nonzero verification result means the evidence needs investigation. Integrity checks alone cannot grant artistic approval.

Return the selected revision, paths to editable and rendered evidence, measured improvements, remaining gates, N/A reasons and the next concrete repair if blocked. The proof stays local. No publication is implied.
