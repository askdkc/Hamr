# Image-board-first Astrally production

## Character art review

Inventory the cast, then apply the [Character Art Quality Gate](../.agents/skills/astrally-image-board/SKILL.md#character-art-quality-gate)
per character, including standalone model sheets. Keep the brief and user references
separate from rejected examples. Preserve independent review records with the
exact files inspected. Use relative `file` and `sha256` for each asset, resolved
from its containing JSON file. Use new paths for revisions.

### Before building the design model

```sh
astrally board schema --for master
astrally board art-check master.json
```

The creator supplies two or more distinct proposals. In
`astrally.character-master/1`, each entry of `candidates` has a short ID,
`front` and `three_quarter` image assets and the independent director's
`critique`. Record the actor ID, the creator and director IDs, the selected
candidate ID, and visible evidence for identity, acting, silhouette, costume,
line and color. Only `decision` set to `accept` allows building the editable
design model. If no proposal works, archive the rejection and start over.
Do not generate turnarounds for rejected candidates.

### Before releasing the character sheet

```sh
astrally board schema --for sheet
astrally board art-check sheet.json
```

Use `astrally.character-sheet/1`. Pin the accepted `master` JSON and a
self-contained editable `model`. For each of the eight named `views`, record
the actual exported image, model digest, pose ID and camera values. Use
orthographic projection, zero roll and elevation, a shared target, scale and
canvas. Measure azimuth from −Y toward +X, starting at front with 0° and
continuing in the cast order below through 315°. Negative equivalents work.
The loose angle tolerance in reconstruction diagnostics does not apply here.
Put the five other image assets in `studies`, keyed by the same names as in
the cast. A third agent inspects the individual images, approved design pair
and editable source and records the observations and final decision.

A standalone sheet needs no dummy shot. For shot production, add a top-level
`character_art` mapping to a version 3 board. For example, the value for
`lead` is the asset pointing to the reviewed `sheet.json`. Cover exactly the
cast. Each reviewed image must match the corresponding panel by SHA-256.
Locking and reopening recheck the review chain including the candidate files,
design model and studies. Keep these review records out of blind review inputs.

These are local attestations. The CLI checks pins, distinct declared roles,
decisions, coverage and camera records. It cannot authenticate reviewers,
establish how the images were made or judge appeal. Inspect the reopened
scene and reproduce the views. A successful check reports `evidence_valid`
and leaves `art_approved` false. Keep the later fit, performance quality,
user GO and final review requirements. Legacy locks remain readable for
diagnostics. A new character production requires reviewed version 3 artwork.

## Required artwork

After master approval, use the design model to create and
inspect at least thirteen separate images per character before composing shots.
Use a consistent neutral pose, scale and hairstyle. Include the feet and
crown in all eight views. Study the unclothed silhouette using a non-explicit
stylized mannequin, with an opaque fitted layer for minors or realistic
human designs. Show strand texture and growth, lid contours, nose bridge
and tip, and lip contours and corners in separate close-ups. Add images
for obscured features, asymmetry, costume changes and other design needs.

Declare every character in `cast`. Each value below names a panel ID.
The eight views and body study use role `character`. The last four use
`detail`. Use an empty object only for a production without characters.

```json
{
  "cast": {
    "lead": {
      "front": "lead-front",
      "front_right": "lead-front-right",
      "right": "lead-right",
      "back_right": "lead-back-right",
      "back": "lead-back",
      "back_left": "lead-back-left",
      "left": "lead-left",
      "front_left": "lead-front-left",
      "body_base": "lead-body",
      "hair_texture": "lead-hair",
      "eye_shape": "lead-eyes",
      "nose_shape": "lead-nose",
      "mouth_shape": "lead-mouth"
    }
  }
}
```

Locking checks panel references, roles and image hashes. Each required
image must differ from every other required image and shot. Astra must
visually check the cast list, angles, content and consistency. Stop and
complete any gaps before proceeding. Existing version 1 and 2 locks remain
readable. Version 2 uses the original five full views and cannot certify all eight directions. For a new revision, copy the source board, update its version,
add the cast and missing artwork, then obtain fresh approval.

## Shot board

For a film, start with [the direction principles](../SOUL.md). In each shot
panel's `direction`, describe what draws the eye, what changes and how the next
shot picks up the action or sound. In `preserve`, name the detail that must
survive the move. Compare adjacent panels before locking them. Put frame numbers
and music cues in the [world's shot beats](WorldHarness.md) once timing is set.

Astra reads the user's request and authors visual panels before building shot assets. Astrally locks the brief and the exact stills, hands them back as explicit visual targets, and links the chosen panel to the actual authored Metal or Blender render. No image-model API, upload, or authentication is performed by this CLI.

Put the board, source images and shot recipes in one production directory. Each panel declares `id`, `role`, `image` (`file` and `sha256`), `direction` and a nonempty `preserve` list. The board declares `version: "astrally.image-board/3"`, `author: "Astra"`, the original `request`, `cast`, and one or more `panels`. This author field is a declaration, not model attestation. At least one panel must be a `shot`. Include all required cast panels and any additional artwork the brief needs.

```sh
astrally board schema
astrally board lock board.json
astrally board handoff board.lock.json reveal
astrally board render board.lock.json reveal reveal.json take-01
astrally board verify board.lock.json reveal take-01
```

Set `reveal.json`'s `reference` to the exact image and digest returned for `reveal`. Use the existing [authored shot recipe](AuthoredShots.md) for editable 3D assets. The rendered take gets a separate `image-board.json` binding the board, panel and rendering receipt. A changed still or a recipe targeting another panel fails the board-backed route. The ordinary direct command remains available for already-supplied artwork and isolated diagnostics.

For any defect found during construction, fitting or review, follow the
[whole-model inspection](WorldHarness.md#whole-model-inspection). Keep the
finding open until the same check covers the entire affected set on the
reopened revision.

## Reference preflight

Check the eight full-body drawings together before starting a mesh search.
Use the approved cameras when available. To estimate them once and keep
them through reconstruction, run the first command below. Inspect its
evidence and resolve any issues before running the second.

```sh
astrally board preflight board.lock.json work/reference
astrally board reconstruct board.lock.json work/reference/registration/cameras.json work/geometry
```

For an existing setup, pass the camera file or the saved assembly instead.
An assembly supplies camera registrations only. The check never opens its
meshes. A stricter project can request a higher diagnostic threshold.

```sh
astrally board preflight board.lock.json cameras.json work/reference-r02 --target 0.95
astrally board preflight board.lock.json path/to/model.json work/reference-r03
```

Read `report.json` in the fresh output directory. Each row names two panels.
In the common field of view, green shows shared coverage, red shows the
first drawing's excess and blue shows the second's. The second **mask** is
reflected for this test of opposite orthographic rays only. Both drawings
must be independently authored. Never reflect a candidate to supply a view.

| Result | Next action |
| --- | --- |
| `conflict` | Even the optimistic bound falls short. Check guide lines in alpha, lost pale regions, landmarks, stance, curl gaps and camera targets. Resolve the discrepancy before more fitting. |
| `unmeasured` | Check the reason. Different scales, non-opposing axes or fractional pixel shifts need separate registration evidence. Preserve intentional angles and request or author additional views where necessary. |
| `no_conflict_detected` | Inspect both drawings and the map. This test alone cannot establish a physically consistent design. |

Exit 1 indicates a conflict or missing coverage, 2 invalid input and 0
complete pair coverage with no detected conflict. Keep the original art.
Record any segmentation corrections separately and approve a fresh lock or
camera setup before restarting. Never change the scoring target to fit a mesh.

For each aligned pair, let A be the summed foreground area of both drawings
and D the sum of absolute coverage differences on coincident rays. A shared
opaque shape must incur at least D total absolute error E. Summed IoU
denominators cannot exceed A + E. Thus the weaker view's intersection over
union (IoU) is at most A / (A + D). This bound assumes a fixed pose, common
geometry and identical coverage sampling. It says nothing about color,
expressions, perspective views or the quality of a particular model.

For a version 3 cast, reconstruction also checks all measurable pairs before
starting the first actor. A proven conflict at the 90% initial threshold stops
the search. Boards with a pinned [performance plan](#performance-quality-checks)
also check binary silhouette IoU at 95%. For those boards the report has two
rows per pair, one for each metric. A higher `--target` raises the diagnostic
threshold for binary masks. Unmeasured pairs require separate inspection.

## Performance quality checks

Use this for an eight-view performance character. Existing board locks keep
their original behavior. A new version 3 board opts in by including a
top-level `quality` asset, with `file` relative to the board and `sha256`
of the plan file. Pin the plan before fitting. Keep the plan outside the
CG capture directory. The board lock also verifies the plan's mask assets.

```sh
astrally board schema --for quality
astrally board schema --for observations
astrally board lock board.json
astrally board preflight board.lock.json cameras.json work/preflight
astrally board quality board.lock.json take.blend work/quality --device metal
astrally board fit board.lock.json take.blend --device metal
```

Run the last two commands after capturing the same saved revision. Use
`--device auto` (the default) for portable jobs. See [Metal scoring](Metal.md#character-quality).
The standalone check writes `quality.json` in a fresh directory. It never
authorizes rendering. The fit command independently recomputes the checks,
embeds them in `fit.json` and still requires exact RGBA on **all 13 panels**
per character. Downstream consumers replay the comparison. A failed or
incomplete quality check blocks production even when RGBA matches exactly.

### Reference plan

This excerpt shows one full-length panel. Supply all eight panel IDs per
actor. Replace the example strings in angle brackets with actual digests.
Use a digest of the agreed camera setup independent of the board lock.

```json
{
  "version": "astrally.quality-plan/1",
  "cameras_sha256": "<camera setup SHA-256>",
  "lighting": "neutral studio A",
  "display_transform": "sRGB",
  "panels": {
    "lead-front": {
      "body": {"file": "art/skin.png", "sha256": "<mask SHA-256>"},
      "costume": {"file": "art/dress.png", "sha256": "<mask SHA-256>"},
      "face": {
        "baseline": [[200, 100], [300, 100]],
        "points": {"eye.L": [275, 110], "chin": [250, 152]}
      },
      "accessories": {
        "baseline": [[230, 200], [270, 200]],
        "points": {"brooch": [250, 200]}
      },
      "crops": {"eyes": [210, 95, 290, 125], "bow": [210, 180, 290, 220]}
    }
  }
}
```

Use registered single-channel 8-bit PNG masks for body and costume. All
mask paths are relative to the JSON file that declares them. Full-figure
silhouettes use alpha. For opaque plates add a separate `silhouette` mask
to both the plan and the observation. Maintain the same definition of
visible parts in both passes. Pin crops as [left, top, right, bottom] with
exclusive right and bottom edges, using upright source pixels. Keep the
reference and capture in the same display transform.

For each visible landmark group use two reference endpoints to establish
the normalization length, such as head width or mount width. Use
`{"hidden":"Face occluded in rear view"}` for a fully hidden group only.
Each actor needs visible measurements for both groups somewhere in the
turnaround. Inspect visibility, depth and orientation independently.

### Capture observations

Use `take.blend.fit/PANEL.png` for each registered RGBA render and
`take.blend.fit/observations.json` for the corresponding CG measurements.
Export points from the same posed mesh in source pixel coordinates with
the origin at the top left. Export separate masks from the render passes.
This excerpt corresponds to the reference panel above.

```json
{
  "version": "astrally.quality-observations/1",
  "board_sha256": "<digest field of the board lock>",
  "source_sha256": "<take.blend SHA-256>",
  "cameras_sha256": "<camera setup SHA-256>",
  "lighting": "neutral studio A",
  "display_transform": "sRGB",
  "renderer": "Cycles",
  "detail": "production",
  "panels": {
    "lead-front": {
      "capture_sha256": "<lead-front.png SHA-256>",
      "mesh_sha256": "<actor mesh SHA-256>",
      "body": {"file": "skin.png", "sha256": "<CG mask SHA-256>"},
      "costume": {"file": "dress.png", "sha256": "<CG mask SHA-256>"},
      "face": {"eye.L": [274, 110], "chin": [250, 153]},
      "accessories": {"brooch": [250.5, 200]}
    }
  }
}
```

Use the same mesh digest across all eight views of an actor. Omit projected
points for groups marked hidden. Camera, renderer, mesh and lighting metadata
are exporter declarations. Verify them against the editable scene. Astrally
checks consistency and rehashes the actual board, source, captures, plan,
observations and masks. It does not infer anatomy or material IDs from color.

Each silhouette and layer mask must achieve IoU ≥0.95 at the inclusive 128
cutoff. Each point must score ≥0.98 using one minus its Euclidean error
divided by the locked baseline length, floored at zero. RGB SSIM must reach
0.95 separately within the reference alpha bounds and in every named crop.
The separate line score must also reach 0.95 on the full panel and in each
crop. Register named face and hand crops for local checks.
The report identifies failing panels, lost and extra mask pixels, point
distances, the weakest named crop and unmeasured inputs. Never pool scores
across views, points or crops.

For an existing lock without a quality plan, use `board quality` alone for
silhouette and appearance diagnostics. Add `--plan study.json` to measure
available regions or points. Missing inputs remain unmeasured. An unpinned
study or `"detail": "proxy"` can never pass. Exit 0 means the requested
technical checks passed, 1 means failed or incomplete, and 2 indicates
invalid evidence or a device error. Review expression, penetration and
flicker separately on geometry and timed playback.

## Automatic geometry reconstruction

After artwork approval, use the [artwork-to-3D surface pass](SurfaceProduction.md#artwork-to-3d)
during model generation. Inspect the generated Metal lighting study for
each character and object before accepting the shaded model.


After artwork approval, reuse the registration from preflight. For projects
without a camera file, the combined command is also available.

```sh
astrally board reconstruct board.lock.json work/geometry
```

This command needs no camera file. It groups the cast sheets by subject and
uses all required panels. Additional panels named with the subject prefix
such as `lead-overhead` join that subject. A board without a cast uses its
detail and environment panels as views of one object. Shot and lighting
panels stay outside the shape comparison.

Use upright, consistently posed artwork with transparency or a plain background.
The solver estimates an opaque background from border colors. Each subject
needs two or more nonparallel full views with margin around the silhouette.
The front and side sheets establish a coordinate frame. For unnamed objects,
the first full view serves as the front and relative silhouette proportions
help identify the other axes. Angular searches compare projected outlines
of a coarse volume or the shape of an elliptical contour. For close-ups the
solver fits partial contours or searches the full views at different scales
for a matching detail. The camera registration is fixed before scoring begins.

- `registration/cameras.json` holds the inferred setup. The same command
  resumes with that file and checks its digest and the board digest.
- `registration/evidence.json` records the method, camera position, target,
  azimuth, elevation, horizontal span and pixels per unit for each view.
- Reconstruction then adjusts shared geometry until every registered view
  simultaneously reaches 90%. A high score cannot distinguish symmetric
  camera poses. Inspect unseen angles separately.

An orthographic projection does not determine physical size or distance along
the viewing axis. The longest estimated dimension is normalized to 0.8 units.
The camera is placed two units from its target. Substantial perspective, roll,
varying poses, ambiguous crops or contradictory drawings can prevent convergence.

### Existing camera setups

The explicit setup form remains available for projects with known cameras.
For example, a non-character object with three locked detail panels can use
this `cameras.json`.

```json
{
  "version": "astrally.reconstruct/1",
  "subjects": {
    "ring": {
      "span": 1.0,
      "center": [0.0, 0.0, 0.0],
      "views": {
        "front": {"azimuth": 0.0},
        "side": {"azimuth": 90.0},
        "top": {"azimuth": 0.0, "elevation": 90.0}
      }
    }
  }
}
```

```sh
astrally board reconstruct board.lock.json cameras.json work/geometry
```

For a cast, name subjects exactly as in `cast`. Supply every required panel
ID under its subject's `views`, including all eight full views, body study and
four details. Additional shape views are allowed. Use at least two nonparallel
full views per subject. Do not split angles of the same object into separate
models. The command checks that registered images are distinct.

- The reconstruction cube spans `span` meters about `center`. Camera azimuth
  starts at −Y and rotates toward +X. Angles are in degrees with +Z up.
  Each view defaults to elevation zero, `width` one meter across the image
  and `target` at the origin. For a close-up, supply its actual smaller
  `width`, 3D `target` and `"crop": true` so offscreen regions stay unconstrained.
- Use upright images with an alpha channel or specify the uniform opaque
  background per view, for example `"background": [255, 255, 255]`.
  Opaque pixels more than eight RGB levels away in any channel count as foreground.
- Optional `seed` on the subject takes a relative `file` and `sha256` for an
  existing Astrally world mesh beside the camera file. Work on a copy.
  Remeshing can replace connectivity and UVs. Use this before rigging.
- Without a seed the solver intersects the registered silhouette volumes.
  It extracts a connected surface wherever occupied cells meet empty cells.
  Signed boundary errors drive shared vertex displacements. Remeshing changes
  topology and can recover openings visible in the references. Visible surface
  samples across cameras estimate one shared sRGB color per vertex.
- Every trial reopens its mesh and renders every panel through a depth buffer.
  Each panel must independently reach 0.90 in foreground overlap and the
  initial fit metric below. Candidates that regress a passing angle are
  rejected. The remaining candidates compete on the weakest score first.
  The unlit previews assess initial shape and color. Inspect the geometry
  from additional views in Blender and recheck the lit production scene.

Each subject directory holds all revisions with `mesh.json`, captures, overlays,
masks and `report.json`. The result identifies the selected mesh and digest.
Use them for the world's `geometry` value `mesh` and its pinned `mesh` asset.
The assembly directory includes a copy per subject, camera registrations
and, for a cast, `model.json.fit/review/fit.json`. Initial fit never grants
art approval or substitutes for exact fit on the production revision.

Repeat the same command to resume an interrupted trial. After the baseline and
three failed repairs of one subject, rebuild once from the registered masks
and cameras without the seed, previous mesh or residual corrections. Score
that independent mesh against every original panel. If it also fails, inspect
`reconstruction.json` in the subject directory and follow the
[zero-based repair rule](../AGENTS.md#zero-based-repair-after-three-consecutive-misses).
Keep the best mesh and all evidence. Test a new construction in a separate
output directory with the same approved artwork and cameras. A different locked
board or camera setup needs a new output directory. Hidden concavities, poses
that change between images, dressed versus undressed silhouettes and
perspective distortion may require additional modeling or registration.
A single rigid surface cannot always satisfy these constraints. The solver
never relaxes the threshold.

## Eight-view verification

New character boards use `astrally.image-board/3`. For each subject, compare
all eight full-length panels against the **same reopened 3D mesh**. Keep the
face, pose, costume and scale consistent. Leave a margin around the silhouette.
Left and right describe camera positions relative to the front view. With
the front camera on −Y, a positive angle moves the camera toward +X.

| Camera direction | Panel field | Azimuth |
| --- | --- | ---: |
| Front | `front` | 0° |
| Front right | `front_right` | 45° |
| Right | `right` | 90° |
| Back right | `back_right` | 135° |
| Back | `back` | 180° |
| Back left | `back_left` | −135° |
| Left | `left` | −90° |
| Front left | `front_left` | −45° |

The camera must be within its own sector, less than 22.5° from the stated
azimuth and less than 22.5° above or below horizontal. Crops are invalid.
Never reuse the right drawing for the left view or mirror the CG.

`astrally board reconstruct` runs this check automatically for a version 3
cast. For an independent check after editing, save a fresh assembly with
the revised mesh digest and unchanged cameras. Use the `model.json` path
returned under `assembly` and a fresh output directory.

```sh
astrally board turnaround board.lock.json path/to/model.json work/check-r02
```

Inspect `<actor>/turnaround.png` and `report.json`. Each row shows the
artwork, CG, overlay and silhouette comparison. Coral marks missing geometry
in the projection and blue marks excess. The raw RGBA difference mask remains
in the panel folder. The report lists each measured score, camera angles,
mesh digest, weakest direction and all failing directions. Exit 0 requires
every direction of every subject to reach 90% on both foreground overlap and
initial fit. Exit 1 preserves a failed comparison. Exit 2 means invalid inputs
or evidence. Repair the shared geometry and repeat all directions.
The five other studies still count for initial fit. Continue through exact
RGBA fit and independent review before production.

## Editable mechanisms and close-ups

Use this for articulated props and rigid assemblies on characters. Start from
the strongest supplied image. Keep it independently pinned. A single image
can show a seam or the end of a pin, but the depth, back, axis and travel
may still be unknown. Record those as design decisions until measured.

### From the image to separate parts

1. Before locking the v3 board, inventory visible parts and their attachments.
   Add a `detail` panel for each area that must survive a close-up. Include a
   reverse view where one part hides another. In `direction` identify observed
   and inferred features. In `preserve` name the edge, gap, attachment and
   material transition to keep. The full cast sheets are still required.
2. At artwork GO and handoff, establish scale from a known dimension or
   document the chosen scale. Run the shared reconstruction and surface
   passes. Use the fitted volume to constrain the envelope. Break down the
   design from support to moving member, bearing, cover and fasteners. Save
   named, separately editable meshes. Model the thickness, returns and space
   behind a cover. Inspect with the cover hidden, then restore it and check
   the assembled silhouette. Keep pigment and reflections separate.
3. Register static Blender cameras to the detail artwork at the rest pose.
   Use the same camera and image dimensions through repairs. Recheck all
   required views and character fit on each revision. After model and rig
   approval, exercise the actual rig from rest to its intended limit. Choose
   targets before testing. An angle seen in perspective alone cannot establish
   a physical dimension.
4. Inspect the saved revision below. Start with the first failed frame. Fix
   the pivot, guide, attachment or mesh responsible. For a visual discrepancy,
   inspect CG alone, the overlay and the reverse angle before adjusting shape or
   finish. Save a new revision, rerun all views and the entire sweep, and keep
   the previous evidence. Never trade a passing view for a better average.
   Original-video comparisons, character checks and independent reviews still
   apply. This inspection cannot approve a shot.

For a rest rig, [bake the shot controls](MovieWorkflow.md#blender-motion) to a new Blender scene and run this inspection automatically. To check existing keys, use the inspection below.

### Run a mechanism inspection

Use a trusted, self-contained Blender scene with packed images, square pixels
and applied object scales. Each inspected component must have its own local
mesh. Use the scene's unit scale (meters per Blender unit). Set up a single
stroke in the saved scene using keyframes or constraints. The command never
edits the saved rig or generates motion. Embedded scripts are disabled.

In `mechanism.json`, replace the example digest with `digest` from
`board.lock.json`. Keys of `cameras` are locked detail panel IDs. Values are
Blender camera names. Use static, unparented perspective or orthographic
cameras without constraints. Additional camera entries can show reverse
views. Each joint names its main detail panel and two mesh objects. These
are measurement frames, so Blender parenting through a rig is fine. The
moving member's bounding box must intersect the main camera frustum at
each capture. Check for partial cropping and occlusion by eye.

```json
{
  "version": "astrally.mechanism/1",
  "board_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
  "first_frame": 1,
  "last_frame": 25,
  "cameras": {"linkage": "Detail.Linkage", "return": "Detail.Reverse"},
  "joints": {
    "arm": {
      "kind": "hinge", "panel": "linkage",
      "parent": "Bracket", "child": "Arm",
      "axis": [0, 0, 1], "pivot_mm": [10, 0, 0], "degrees": -60
    },
    "extension": {
      "kind": "slider", "panel": "linkage",
      "parent": "Sleeve", "child": "Rod",
      "axis": [1, 0, 0], "millimeters": 12
    }
  },
  "guards": ["Cover"],
  "tolerance_mm": 0.05,
  "tolerance_deg": 0.1
}
```

Use a unit axis in parent coordinates. A hinge rotates about the line through
`pivot_mm` relative to the parent's origin, with right-hand signed travel
strictly between −180° and 180°. Slider travel is signed along its axis.
Travel is zero at the first frame and must reach the target at the last.
Intermediate frames can ease or pause within that interval. Split larger
turns and return strokes into separate plans. The optional tolerances default
to the values shown. `guards` adds surrounding rigid parts for intersection
tests. Every pair of named parts is checked.

```sh
astrally board mechanism board.lock.json mechanism.json rig-r01.blend work/check-01
astrally board mechanism board.lock.json mechanism.json rig-r02.blend work/check-02 \
  --previous work/check-01
```

- Open `<panel>/review/sheet.png`. Compare the artwork, rest CG, overlay,
  previous rest (or difference mask), first failing pose (otherwise middle)
  and end pose. The strip marks mechanical issues across all joints in red.
  Check the full-size PNGs for occlusion, scale, clipping and surface quality.
  Captures use four-sample Cycles (explicit Metal by default on macOS) with transparent film, no motion blur,
  sequencer or compositing. Only the rest pose is scored against the art.
- Read `report.json` for input hashes, end travel, failed frames, first
  failure and per-panel differences. With `--previous`, the board, plan and
  camera matrices must match. A higher similarity score and fewer differing
  pixels indicate improvement in their respective metrics.
- `measurements.json` records every integer frame, including off-axis rotation,
  pivot or guide drift, changes in evaluated local geometry and triangle
  intersections. Checks use the viewport dependency graph. Match render and
  viewport modifiers. Surface tests can flag intentional contact and miss
  containment, coplanar faces and motion between frames. They cannot certify
  clearances, undeclared parts, physically correct motion or what the camera
  actually shows. Inspect these separately.
- Exit 0 means the declared mechanical checks passed. Exit 1 preserves failed
  mechanical evidence. Exit 2 means invalid input or incomplete inspection.
  Artistic approval always remains open. Use a fresh directory for each run.

## Character reconstruction loop

After GO and handoff, fix the approved artwork as the bottom layer. In the
editable scene register the camera, pose, expression, lighting, crop and
display transform for each panel. Keep reference layers out of the render.
Use a common color space and a reproducible render seed.

**Initial modeling target.** Build the volume from all approved angles together.
Each required panel of each character must reach 90% on the same revision.
Read `panels.<id>.similarity` in the fit report. It uses the lower of soft alpha
intersection over union and RGB SSIM on black within the shared visible bounds.
The initial gate also takes the minimum with `line_detail.score` and each
locked crop score. Check estimated line widths, ink mass, and the symmetric
mean contour distances in pixels. At 90% the distance limits are 0.5 px
for dark lines and 1 px for silhouettes. The width and mass ratios must
each reach 0.90. Opaque panels retain the full frame. Review silhouettes and depth in the actual
scene as well. `initial_fit.below_target` lists failing panels weakest first.
Fix shared proportions and depth using the weakest angle and its neighbors,
then recapture the entire set. Discard a change that breaks a passing view.
Return to this stage on regression. Never pool scores or take the best panel
from each revision.

`initial_fit.passed` permits fine matching only. The CLI still returns 1 until
every RGBA pixel matches. Original-video checks remain separate at 95%.

For each revision:

1. Save and reopen the edited model. Update its hashes in the shot recipe
   or world. Render every cast panel from that revision, including the body
   study and close-ups. Keep the subject pass for the opacity sweep below.
   Export independent 8-bit RGBA PNG captures at the artwork's dimensions.
   Match opaque backgrounds in 3D where required. Never composite the
   reference into a capture, warp the image or reuse a previous view.
2. For a source named `shot.json`, put the captures in
   `shot.json.fit/<panel-id>.png` beside the source. Use panel IDs from
   `cast`, for example `shot.json.fit/lead-front.png`. Use the actual
   production input for each route. For a standalone editable model use
   its file as the source. Run the corresponding command.

   ```sh
   astrally board fit board.lock.json r01/shot.json
   astrally board fit board.lock.json r01/world.json
   ```

3. Read `<source>.fit/review/fit.json`. Exit 1 means repair. Each panel's
   `difference.png` marks every differing pixel in white. Bounds are
   left, top, right and bottom with exclusive right and bottom edges.
   Inspect `overlay-50.png`, sweep opacity and inspect CG alone. Exit 2
   means invalid or missing evidence. Resolve the error before continuing.
4. Repair the [underlying 3D cause](CharacterFidelity.md#each-revision).
   Save r02 in a fresh directory, recapture all views and repeat from step 1.
   Apply the [three-miss rule](../AGENTS.md#zero-based-repair-after-three-consecutive-misses).
   Never average errors or accept the closest take.
   If projections contradict each other, record the conflict and keep
   production blocked pending resolution. Never change the locked target.
5. Exit 0 requires identical decoded RGBA pixels in every cast slot before
   blending. Check additional views, original references, geometry and
   motion separately. Any defect reopens the loop. The CLI measures files.
   Astra must perform the edits, verify capture provenance and inspect the
   actual model. Matching pixels alone cannot establish a correct 3D volume.

Board-backed renders and production worlds with a declared cast recompute
the comparison and check the board, source and capture hashes. A changed
revision needs new evidence. Preserve old revisions. Technical previews
remain available for repairs. Legacy boards lack a cast manifest and must
be upgraded for new character work.

## Compare a transparent subject

Run this local diagnostic after each targeted edit to an editable character
or prop. Keep the original artwork fixed. When a panel interprets a supplied
original, run separate comparisons for the original and the locked direction.

1. Match the pose, lens, projection, image gate, frame and crop. Export upright
   pixels in the same display colour space, preferably sRGB. Preserve the
   original and record any registration transform. Never stretch the candidate
   to fit. Equal dimensions alone cannot establish registration.
2. In a Blender working copy, keep the shot camera, lighting and interacting
   subjects. Hide background geometry from the camera, enable Film → Transparent
   and save a PNG in RGBA at 100% resolution. Keep contact and shadow evidence
   in the finished shot. For a [Three.js capture](../.agents/skills/astrally-threejs/SKILL.md)
   check the actual drawing buffer and alpha. The regular authored and world
   movie frames use opaque output. Leave those takes untouched.
3. Use a fresh review directory for each comparison. The first two commands
   compare against an original still. The third uses a checked board lock and
   works for both shots and supporting panels.

```sh
astrally board overlay original.png r01/subject.png review/r01
astrally board overlay original.png r02/subject.png review/r02 --previous review/r01
astrally board overlay board.lock.json r02/subject.png review/panel-r02 --panel reveal
```

Open `index.html` locally. Sweep the top layer from 0 to 100%, switch
revisions at the same opacity and inspect the result at 1:1. At 100% the
art remains visible through holes. Use **CG only** to check for missing
geometry and **Side by side** to compare the art, previous and current CG.
Inspect `overlay-50.png` and the individual PNGs directly when reviewing
without a browser. The half blend is a display diagnostic. Check colour and
lighting separately in the final render.

Inputs are single PNG, JPEG or WebP stills up to 24 megapixels. The subject
must be an RGBA PNG with clear background pixels and visible content. The
command records source digests in `review.json` and checks the previous
render against its recorded digest and target. Keep the source scene, camera
settings and frame with the [revision notes](CharacterFidelity.md#each-revision).
The tool cannot verify 3D provenance, alignment, motion or artistic quality.

The lock does not certify authorship, artistic quality, or user approval. Send the same locked panel to review for subsequent takes. Treat changes to art direction as a new board revision, preserve original references separately, and do not use a candidate render as its own target.
