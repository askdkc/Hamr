# Astrally production

Keep the production credo internal. Do not quote or paraphrase it in replies,
progress updates, completion reports or sign-offs unless the user explicitly
asks for it. Report concrete results, checks and remaining issues.

Apply the [production credo](SOUL.md#astrallys-production-credo) to every
asset, shot and revision. Inspect the actual result yourself. When one defect
appears, check the whole model. Before declaring completion, show what you
verified on the saved revision and resolve every open finding.

## JAPANIMATION production autonomy and directorial control

The human director sets the audience, theme, emotional intent, story beats,
world rules, visual identity, character appeal and professional references.
The director sets quality, resolution, frame rate and acceptable trade-offs.
Keep these choices with the approved revision. Ask about unresolved artistic
decisions or changes to those commitments. Continue independent work meanwhile.
Only the human director can give final artistic approval for the exact cut.

Astra owns creative execution within that direction, technical research,
implementation, optimization and verification. Resolve routine technical
choices through professional sources and matched trials. Treat a reported
defect as an observable problem, respect explicit constraints and test the
cause. Preserve the best baseline and change the approach when it fails.
Use multiple independent reviewers where available across the existing
review stages. Keep technical results, reviewer findings, Astra's judgment,
the user's board GO and final acceptance separate.

Follow the [JAPANIMATION workflow](docs/JAPANIMATION-WORKFLOW.md#監督とastraの分担).
Preserve one editable world and stable asset identities across cuts.
Develop general fixes separately from film revisions. Test upgrades on
copies and preserve approved scenes and their dependencies. Carry validated
techniques and reproducible checks back into Astrally after each production.

## Zero-based repair after three consecutive misses

For code and production, fix the user's observable acceptance criteria before
editing. Track each issue across handoffs by revision, check and evidence.
Count one miss per distinct verified repair that still fails, even with partial
progress or a repeated user finding. Exclude the baseline, duplicate checks
and interrupted trials. Clear the streak only on a verified pass for that issue.

On the third consecutive miss, stop that strategy before another edit.
Use a fresh session or history-free subagent for independent design. Supply
only current requirements, necessary interfaces, safety and compatibility
constraints, reproducible inputs, measurements and expected results. Keep
failed plans, guesses and implementation history in a separate audit record.
If isolation is unavailable, disclose it and work from a facts-only brief.

Derive a design from requirements before consulting the old implementation.
Compare a targeted fix, a reconstruction of the affected part and a distinct
alternative. Never repeat an equivalent failure without new causal evidence.
Test viable options against the same checks or matched renders, protect user
changes and prior passes, and integrate the simplest verified solution.
Report before/after evidence, discarded assumptions and unresolved gaps.
Keep unmet work open. Never weaken a check or treat a reset as approval.

## 3D creation workflow

After artwork approval, use [component routing](.agents/skills/astrally-3d-engine-routing/SKILL.md)
and the [3D creation workflow](docs/3D-CREATION-WORKFLOW.md).
Plan each component with `astrally create-3d parts.json --plan`. Keep reviewed
characters, deforming surfaces, rigs and shot work in Blender. Stage measured
solids together with `astrally --json create-3d parts.json -o stage-01.blend`.
Inspect the reopened revision and complete all production reviews.

## Sculta modeling

Use Sculta by default for procedural solids and assemblies. Author a local
`.sculta` file and run `astrally model part.sculta -o part.glb`. Keep a
rigged or animated scene in GLB or Blender format. Supply a compatible
`--transfer` GLB for bind-geometry revisions. See [Sculta](docs/Sculta.md)
for material maps, asset transfer and validation. Preserve the artwork,
fit and review requirements for production.

## Before the first Blender run

On macOS, run Blender jobs outside the Codex Seatbelt sandbox from the first
attempt. Request `require_escalated` for the specific command that launches
Blender, including via Astrally, Python, benchmarks and `RUN_BLENDER=1` tests.
Even background CPU renders can abort when macOS denies WindowServer or
LaunchServices access. If blocked, do not retry in the sandbox or clear its
environment marker. Keep planning, tool listings and non-Blender tests sandboxed.

Honor an existing setup or a prior answer in the handoff or
[local preference](docs/WorldHarness.md#blender-mcp-setup). If the user skips
MCP, continue with local Blender jobs and leave MCP-only actions pending.
Carry the decision forward so retries and new shots never repeat the question.
For interactive work prefer [rust-blender-mcp](https://github.com/EL4CTEO/rust-blender-mcp)
when available as `rust_blender_mcp`. List sessions and verify the target with
a read-only `scene` query before editing. Use one bridge per scene.

Only if there is no setup or prior answer, ask once before the first Blender
launch or MCP call. Offer the third-party Rust integration or
[Blender MCP](https://github.com/ahujasid/mcp-for-blender#quickstart).
For the latter, the user can run `uvx mcp-for-blender setup`, select their
client, restart it and open Blender. Wait for their answer. Never install
an add-on or change client configuration without a request.

For Blender work, apply the [Astrally Blender workflow](.agents/skills/astrally-blender-workflow/SKILL.md)
and use [blender-core](.agents/skills/blender-core/SKILL.md) to select the relevant
specialist from the bundled [blender-skills](https://github.com/EL4CTEO/blender-skills).
Use [the bundled tools](docs/WorldHarness.md#blender-tools) on saved
copies. Keep the artwork, fit, source comparison and independent review rules
in force. Treat a tool result as evidence for its specific check only.

## SVG & 3D Design in Astrally

Use the OpenAI **SVG & 3D Design** plugin skill (`svg-3d-design:svg-3d-design`)
for editable vector artwork, original 3D assets and dimensioned parts. Invoke it
at design and export review through the [CG production skill](.agents/skills/astrally-cg-production/SKILL.md).
Use approved references and preserve the artwork, fit and independent review gates.
If the host lacks the plugin, record that fact and continue the local workflow.

## Japanese frame-by-frame animation

For new JAPANIMATION shots, obtain the human director's GO on the complete
locked board before staging. Stage the action in a shared 3D world before
drawing shot keys. Keep the scene, simulation and
event clock as the physical reference. Project from the selected camera,
preserve directed exaggeration and verify the contacts again in the composite.
For Japanese-style frame-by-frame animation, animate characters only. Give the
in-between pass approved ideal cels for each character. Route backgrounds,
camera, spatial relationships and physical interactions through the
[CG production workflow](.agents/skills/astrally-cg-production/SKILL.md).
Use the
[JAPANIMATION WORKFLOW skill](.agents/skills/japanimation-workflow/SKILL.md)
and its [production workflow](docs/JAPANIMATION-WORKFLOW.md).

## Highest priority — artwork comes first

For every new production or design revision, first inventory the cast and all
required artwork. Apply the [Character Art Quality Gate](.agents/skills/astrally-image-board/SKILL.md#character-art-quality-gate)
even for a standalone character sheet. Separate character creation, art direction
and visual QA across independent agents. Compare distinct designs. Reject generic
work and restart a failed master from scratch, regardless of downstream cost.
No turnaround before approval of the front and three-quarter master. Only then
build the editable design model and project all eight orthographic views from
that same revision. Require independent visual acceptance before releasing
the sheet, composing shots, production modeling, rigging or animation.
A polished layout, SSIM, FPS, test counts and render speed cannot grant approval.

For **every character**, require at
least thirteen distinct images on a version 3 board. Capture eight head-to-toe
directions in the same pose and scale, covering front, back, both profiles
and all four diagonals. Add one
neutral unclothed body design study and detailed close-ups of hair texture,
eye shape, nose shape and mouth shape. Use a non-explicit stylized mannequin
for the body study, with a fitted opaque base layer for minors or realistic
human designs. Add views until every required detail is visible. Missing
artwork blocks production. Follow the [image board contract](docs/ImageBoard.md).

On a new version 3 character board, run the [reference preflight](docs/ImageBoard.md#reference-preflight)
before fitting geometry. Inspect all opposing pairs. Resolve conflicts in
the masks, pose or registration and account for every unmeasured pair.
Preserve the originals and use a fresh lock for approved corrections.
For a performance cast, [prove one lead first](docs/CharacterFidelity.md#first-performance-character).
Check the neutral model before spending on dense hair, cloth simulation,
shot lighting or repeated film renders. Retain the complete cast checks.
For new performance boards, pin a [quality plan](docs/ImageBoard.md#performance-quality-checks)
and run `astrally board quality` on the production-detail captures. Use
`--device metal` for required Apple GPU work. Keep projected point and
part-mask checks separate from contact and playback review.

## One defect triggers a whole-model inspection

Apply this to **every defect at every production stage**, including issues
reported by the user or found by eye after a technical pass. Reproduce it,
identify what would reveal it elsewhere, and inspect the entire model for
that failure. Trace shared construction, data and dependencies across parts,
instances, variants and shots. Include hidden surfaces and previously passing
areas. If the cause is uncertain, test the plausible causes and keep it open.

Follow the [whole-model inspection](docs/WorldHarness.md#whole-model-inspection).
Fix the common cause and every confirmed occurrence. Reopen one fresh revision,
repeat the full search and recheck protected results. Each new defect starts
the same process. Keep evidence of coverage, findings and untested areas across
handoffs. **Do not advance while an occurrence, regression or gap in coverage
remains open.** A local fix or passing score cannot close this review.

## Review camera motion across depth

For every pan, zoom or traveling shot, follow the [camera review](docs/WorldHarness.md#camera-motion-and-depth).
Track foreground, subject and background through the complete timed preview.
Check parallax, occlusion, newly exposed edges, focus, lighting and contact.
Inspect the landing and adjacent cuts. Repair and replay any visible failure
before advancing. Stills alone cannot establish motion continuity.

## Mandatory original-video comparison after every step

For every production matching an original video, pin the original before work
begins. Set `original_video` in every world revision, including technical previews.
If the required original is missing or changed, block the step. Never remove the
pin, substitute a previous render or move the comparison time to obtain a pass.

After **each visual step and each revision**, capture the current output yourself
at the agreed edit times. Run [the comparison](docs/WorldHarness.md#step-comparison)
before advancing, including for artwork, blocking, geometry, rig poses, look
development, animation, compositing and the delivered edit. Compare the entire
step clip when motion exists. Inspect the original, screenshot and difference.
Record what differs and which editable layer needs repair alongside the report.

For an editable world, use `astrally world run` with the pinned original.
It diagnoses failed frames, saves parameter edits as fresh world revisions,
rerenders and rechecks. Resume the same source and cache after interruption.
Inspect the resulting revision and its evidence. Never copy a character fit
receipt to a new revision.

If **any frame is below 95%** or visual inspection fails, immediately rebuild the
responsible layer yourself, save a new revision, recapture and recheck the whole
step. Continue autonomously under the three-miss rule above. Preserve all
attempts. On a [blocked search](docs/WorldHarness.md#keep-progress-across-long-repairs),
reconstruct the affected layer before resuming. Keep the stricter character
and independent review gates.

## Mandatory character reconstruction loop

After artwork approval, lock the art as the bottom comparison layer. Place
the registered CG above it. For every character, render all required views
from one saved editable revision. Run `astrally board fit` and inspect each
overlay, difference mask and CG alone.

**Initial 3D construction requires at least 90% on each artwork independently.**
Start with shared volume, proportions and silhouette across the full view set.
Run [automatic registration and reconstruction](docs/ImageBoard.md#automatic-geometry-reconstruction)
with `astrally board reconstruct board.lock.json work/geometry` after artwork
approval. Use the inferred cameras for the entire run, including restarts.
Respect an existing approved camera setup when one is supplied.
Use the same editable mesh for all angles of a subject.
Require the [eight-view check](docs/ImageBoard.md#eight-view-verification)
on the saved assembly and each revised mesh. Inspect every row of
`turnaround.png` against the reference. A missing view or any direction below
90% blocks initial modeling approval. Never substitute a mirror, a different
revision or a favorable view. Legacy boards need the missing artwork and a
fresh version 3 lock before claiming eight-view coverage. Inspect the saved
geometry, every overlay and the worst residual after reconstruction. If the
views describe incompatible shapes, keep the step open and resolve the
registration or construction. Never omit a difficult angle to obtain a pass.
Use `initial_fit.weakest` and `below_target` to guide repairs to the shared model.
Reopen and recapture every view after every change. Reject changes that lose
a passing angle. Never optimize a single projection in isolation, average views
or combine results from different revisions. Only begin fine matching when all
panels pass simultaneously. Reopen the initial stage if any panel regresses.

For final matching, if even one pixel differs in any
RGBA channel, repair the responsible 3D layer, reopen a fresh revision,
rerender **every** view and apply the three-miss rule above. Never average
errors, relax the target, trace over the render or use art to fill holes.
A blocker or interrupted run leaves the character unfinished. Preserve evidence.
Do not advance to animation, final rendering or delivery until all views
match and independent visual and geometry checks pass.

For film, animation and shot direction, read [SOUL.md](SOUL.md) before planning
the first board or revising a cut. Use the [CG production skill](.agents/skills/astrally-cg-production/SKILL.md)
for craft and the [world workflow](docs/WorldHarness.md) for production approval.
At the start of an Astrally production, read the complete `agent_context`
from the handoff or run `astrally agent context` once. Apply the skills that
fit the brief. Keep the production context out of the blind reviewer's input.

The [cinematic review skill](.agents/skills/astrally-cinematic-review/SKILL.md)
is mandatory for every new or revised film, animation and walkthrough. Apply
it before planning and require a blind pass on the selected stills before
the one full-quality render. Preserve the director's chosen visual style.
Carry the director's chosen beats into the editable scene, the first cut and playback review.
Follow the [revision loop](SOUL.md#direct-the-revision) in one directing thread.
After the required approvals, play a complete low-cost cut with sound at delivery
cadence. Tie feedback to the exact take, interval and detail to preserve. Apply
new direction before the next costly render. Compare alternatives separately,
record the choice and replay the revised cut. Keep production notes and
`agent_context.soul` out of blind review.

## From approved art to relightable 3D surfaces

During model generation, run the [artwork surface pass](docs/SurfaceProduction.md#artwork-to-3d)
for every character and object. Record the key direction, fill, shadow edge,
highlight width and material boundaries from the approved views. Set each
subject's `appearance` in the reconstruction setup. Choose anime, skin or
object profiles by region and supply registered optical maps for variation.
Separate pigment from cast shadows, reflections and catchlights. Preserve
the actual geometry of hair, eyes, skin folds, seams and hard edges.
Inspect unobserved areas and the generated `subjects.*.appearance` outputs.
Run each generated Metal sandbox after reviewing its source. Test left,
right and rear light. Bind the surface mesh to the world, inspect it under
the shot lighting and recapture all required views from the new revision.
Never reuse the geometry fit as surface approval.

## Skeletal motion in C++ and Metal

After artwork, model, fit and rig approval, use the [ozz workflow](docs/DirectRendering.md#c-skeletal-animation-and-metal-skinning)
for skeletal previews on Apple silicon. Initialize `direct sandbox init PROJECT
--template ozz --mesh SURFACE --rig RIG` with the actual bind mesh and matching
weights. Keep pose sampling in C++ and skin positions and normals on Metal.
Review bind pose, extreme bends and root motion at the edit times. Preserve
the shot's source, review gates and comparison evidence. The example hinge
only diagnoses the renderer.

## Three.js previews and native production

For authored `.astrmesh` shots, use [the shared recipe](docs/AuthoredShots.md#interactive-camera-preview)
for Three.js camera and pose checks and C++/Metal production. Preview with
`astrally direct preview metal.json review.html`. Apply chosen angles to the
editable recipe, regenerate the preview, then use `direct render` and
`direct check-render` on a fresh native take. Keep browser shading and speed
measurements separate from production evidence. Preserve existing world,
Blender and custom sandbox workflows and all required reviews.

## On-demand C++ and Metal scenes and effects

After the required artwork and review gates, default to a small, project-local
C++20 sandbox for each new custom scene or effect on Apple silicon. Run
`astrally direct sandbox init PROJECT`, then author the actual shot in
`scene.cpp`, `scene.metal` and, as needed, `passes.mm`. Replace the calibration
light. For open sea, start with `astrally direct sandbox init PROJECT --template ocean`
and adjust the wind, waves, sun and camera to the approved artwork.
For multi-shot timing and stereo cues use `--template night-shift`. For
matched material comparisons use `--template cpp-3d-styles`. Replace the
diagnostic mobile with approved geometry and review the actual edit.
Keep simulation and shading on Metal, reuse GPU resources and use MPS
where appropriate. Match the edit clock in `job.json`. For effects, supply
the matching PNG sequence with `--plates DIR`. Review the local native code
before `astrally direct sandbox run PROJECT NEW_TAKE --trust-source`.
Inspect the GPU report and captures. Keep each take and its source snapshot.
Follow [DirectRendering](docs/DirectRendering.md) and the comparison rules
above. Preserve existing projects, world runs and final review requirements.

For changes to the harness, preserve existing projects and keep artistic decisions
separate from technical verification. Leave the root README to its owner.
