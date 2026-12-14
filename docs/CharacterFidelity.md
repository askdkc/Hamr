# Matching an anime character to the original art

Keep the user's original as the likeness target throughout production. A locked
[image board](ImageBoard.md) defines shot direction. An ImageGen design or
turnaround can clarify a choice, but a newly invented back view stays a design
proposal. Identify the exact image and pose each comparison can support.

## First performance character

Inventory the entire cast and finish the required artwork first. Choose the
lead with the hardest combination of close-ups, motion and contact as the
first production milestone. If a separate lead study helps, give it its own
scoped lock. Keep the full cast lock intact. A lead study cannot approve
another performer or a shot.

### Plan artwork by what it tests

For a singing and dancing lead, this example budgets 148 studies. Adapt the
counts to the brief. Keep the [13 required panels](ImageBoard.md#required-artwork)
distinct within the inventory. Count an image once. Record its source, hash,
pose, camera, scale, intended test and approval state.

| Study | Count | What to resolve |
| --- | ---: | --- |
| Full body | 8 | Neutral stance, scale, hand spacing, locks, hem and soles |
| Head | 16 | Cranial volume, profile, jaw, nose and far eye through a turn |
| Expressions | 24 | Mouth corners, open vowels, teeth, tongue and cheek changes |
| Gaze and blink | 16 | Convergence, lid contact, iris occlusion and lash continuity |
| Hair | 12 | Roots, clump sections, negative space, movement and return |
| Anatomy | 8 | Body study, joint centres and loaded bends under clothing |
| Hands and grip | 12 | Finger lengths, opposition, reverse grip and mic clearance |
| Costume | 16 | Panels, seam returns, layers, fabric response and strain |
| Accessories | 12 | Anchors, orientation, symmetry and contact |
| Performance | 24 | Weight transfer, reach, turns, stops and duet contact |

Keep expressions, moving hair, changes of pose and other stress studies
in a separate indexed reference set. Automatic registration can pull
actor-prefixed extra panels into one rigid solve. Only supply compatible
extra projections there. Keep every required board panel in the fit.
Where a body study and dressed view demand different surfaces, document
the layer conflict. The rigid solver cannot switch outfits. Resolve the
construction and registration in an editable layered asset and keep any
unsupported checks open.

### Decide where to spend the next pass

1. **References.** Run [preflight](ImageBoard.md#reference-preflight).
   Inspect opposed drawings before touching vertices. Preserve any required
   original-video pin separately. Missing footage blocks matched production.
   An original film follows its approved art and timing.
2. **Neutral geometry.** Check body topology and joint centres, then the face,
   primary locks, garment sections, shoes and prop mounts. Inspect skin,
   clay, part IDs and the dressed outline with fixed cameras. Use the same
   geometry at every angle. Compare all eight views and the five studies.
   If a residual persists across different edits, isolate the layer or
   recheck the reference before another expensive run.
3. **Surface and rig.** After initial fit, use fixed lights and compare
   geometry A and B with identical materials. Then freeze B and vary only
   its shading. Inspect the approved asset at production detail. Check the
   far iris and lashes at open, half and closed lids, mouth interior on a
   vowel, both sides of the grip and a loaded knee. Recheck the full board
   on every revision. Obtain the required model, fit and rig reviews.
4. **Motion and budget.** After approval, test the lead through a turn, blink,
   grip, step and stop. Check contacts frame by frame. Add strand density
   and cloth complexity only where the shot exposes a deficit. Repeat with
   the partner and check cross-character collisions. Verify the full cast
   before the timed cut and [cinematic review](WorldHarness.md).

### Keep measurements comparable

Record the actor, board hash, camera, pose, source mesh digest, level of
detail, renderer, capture and metric for each value. Compare a lightweight
proxy and a production mesh on separate rows. The initial fit score includes
silhouette overlap and visible RGB structure. It cannot isolate a shader.
Use the same capture for shape and image measurements, then inspect the
isolated layers. A smooth full-frame result can conceal a broken eyelid.

For a demanding performance, pin a [quality plan](ImageBoard.md#performance-quality-checks)
before fitting. Run `astrally board quality` to diagnose the first three
rows. With a pinned plan, `board fit` enforces them alongside exact RGBA.
Keep the 90% initial check and the last row's geometry and motion review
independent.

| Example project target | Measurement per visible view or frame |
| --- | --- |
| Body and costume each ≥95% | For each separate registered mask, divide intersection by union. Pin the alpha cutoff and inspect missing and extra areas. |
| Face and accessories each ≥98% | Pin landmarks and a reference length per region, such as head width or mount width. Require each projected point's Euclidean error to be ≤2% of that length. Check orientation and depth separately. |
| Appearance ≥95% | Pin the region, color transform and reference lighting. Measure visible RGB structure in each fixed crop using the same similarity function and inspect under changed light. |
| Zero visible penetrations, broken expressions or unintended flicker | Record mesh pairs, test coverage and frame ranges. Review contacts, eyelid and lip continuity and moving highlights through every frame at speed and stepped. |

Mark missing observations as untested. A vertex sample, one angle or a
few poses cannot clear a surface or a sequence. Keep each failure open
until the corresponding view and all protected results survive together.

## Completion rule

For every character, repeat steps 1–4 below and the [full cast comparison](ImageBoard.md#character-reconstruction-loop) until all registered images match exactly on the same revision. Recheck any additional artwork and original references. A hidden feature remains open until inspected. If a stress pose or playback reveals a defect, reopen the loop and recheck every view after repair.

## Each revision

Whenever any check reveals a defect, run the
[whole-model inspection](WorldHarness.md#whole-model-inspection) before
closing the repair. Carry the scope and results into the issue record below.
Check every affected character, accessory and dependent shot.

1. **Register once.** Save the art hash, editable scene revision, shot, view,
   frame, lens, projection, pose, crop, pixel dimensions, lighting, exposure and
   display transform. Match stable landmarks before judging the silhouette.
   Reserve other landmarks for checking the fit. If all joints drift together,
   check the camera and crop. If registration changes, rerender both revisions.
2. **Look through the layers.** Put the art under a [transparent subject
   pass](ImageBoard.md#compare-a-transparent-subject). Sweep 0–100% and stop
   halfway. Check outlines, joint centres, seams, hair flow and light breaks.
   Where the source is clear, record signed offsets in original pixels from
   named landmarks, for example the sleeve peak relative to the shoulder.
   Leave hidden landmarks unscored.
   Inspect CG alone on a neutral background, then put the finished shot beside
   the art. The underlying drawing can fill a missing finger or lock perfectly.
3. **Isolate the cause.** Compare skin alone, neutral geometry, part IDs and
   finished material in the same crop. Check front, three-quarter, profile and
   rear from the same saved model, plus an unused stress pose. Match only
   corresponding source views. Mark unseen sides as consistency checks.
   Keep held-out evidence outside tuning. Once it guides an edit, retire it as
   an independent test.
4. **Change one cause.** Record the most important visible discrepancy and
   what must survive. Correct the mesh, rig, groom, simulation, shader or light
   in a fresh editable revision. Reopen it and recapture the same views.
   Compare the new render both to the original and to the best previous take.
   Keep the earlier take if a protected detail regresses. When a change has no
   visible effect, isolate the responsible layer or revisit registration.
5. **Watch the motion.** Play the decoded shot at delivery size and speed with
   sound. Step through anticipation, contact, reversal and settling with adjacent
   frames. Check clipping, missing parts, sliding, delayed motion and unstable
   glints. Repeat in the cut after the fix. A still leaves these checks open.

Keep one row per issue beside the comparison, outside locked inputs. Record
the actual result, including regressions. Carry unresolved rows into the next
iteration. This example describes a test to run.

| Take / view / frames | Observation | Proposed edit | Preserve | Recheck / result |
| --- | --- | --- | --- | --- |
| r01 / profile / [24, 36) | Thumb disappears behind the handle on the turn | Inspect the thumb base and adjust opposition in the grip rig | Mouth clearance and wrist arc | Solo CG, rear crop and playback through frame 42. Pending |

Keep technical integrity, Astra's visual finding and the user's decision
separate. Show the user the artwork, revised image and relevant playback.
For a film follow [the board GO and both CG reviews](WorldHarness.md). Report
each open issue, unsupported effect or untested view with the next concrete edit.

## Body

Fit [the body master](BodyMasters.md) before the costume. Measure stature in
head lengths with a consistent crown and chin, excluding hair and footwear.
Inspect the cranium, face and hair envelope separately. Compare the cheek arc
and depth in three-quarter and profile. Follow the neck width into the trapezius
and shoulder slope. Trace the changing fullness and taper of upper arm and
forearm through a bend. Separate rib cage, pectoral volume and garment thickness.
Check waist, hip and thigh transitions in silhouette and weight transfer. Isolate
skin before moving a sleeve. Verify the joint centres again after a fit.

## Hair

Trace the part, tie points, negative spaces and tip paths. Build the silhouette
with large locks, then independently curved middle locks, escaping fine strands
and backlit wisps. Inspect each layer alone. A dense set of parallel copies
will still turn as one block. Keep roots attached and strand IDs stable.

For twin tails, vary guide length, rest curvature, effective mass and drag by
lock. Track the root, bend and tip through a quick turn, stop and return.
Compare the onset of lag, overshoot and time to settle on each side. Inspect
hair against ears, lashes, shoulders, ribbon and hands. Use editable secondary
curves where the solver lacks controls and label the approximation.

Rotate the key, orbit the camera and turn the head in separate tests. Follow
a highlight along the fibre tangents on successive frames. Inspect anisotropic
reflection, internal transmission and absorption, shadows between locks and
multiple scattering separately. Compare a backlit thin edge and a dense core.
Use [groom comparisons](SurfaceProduction.md) and [transport tests](SurfaceHairBSDF.md).
One inter-strand bounce leaves higher-order scattering untested.

## Fabric and ribbon

Mark each seam, support, contact and free edge. Build silhouette-changing
folds and overlap in geometry before fine weave. Check a neutral side section,
then grazing light. Follow the changing tension and compression as the arm
lifts, the torso turns and the fabric settles.

For a bow, fold a band back on itself, retain the hollow returns and thickness,
and pinch the centre into radiating creases. Anchor the knot to the garment
at the chest. Check profile coverage, contact and clearance at the body.
Drive the root with the torso. Test gravity, bend resistance and delayed motion
in loops and tails without detaching the knot. Inspect the gaps in clay and
the changing highlight along the grain in the finished shot.

The singer study used these [Astrally atlas](SurfaceProduction.md) artist
seeds. They are starting values, **not measurements**. Inspect the current
record with `astrally surface show silk_satin` or the corresponding ID.
Adjust the colour, weave scale and response against the actual garment.

| Study part | Material ID | Roughness | Anisotropy | Sheen weight | Visual test |
| --- | --- | ---: | ---: | ---: | --- |
| Chest bow | `silk_satin` | 0.23 | 0.78 | 0.16 | Broad directional reflection follows each return |
| White puff sleeves | `silk_crepe` | 0.54 | 0.21 | 0.29 | Soft scattered light still describes the gathers |
| Navy bodice | `velvet` | 0.63 | 0.18 | 0.88 | Pile catches grazing light while the front stays deep |

Keep the multilayer satin skirt's pleats, lining and overlap shadows distinct.
Separate gold thread from solid metal and check local highlights at delivery
scale. Compare equal-colour swatches first, then the fitted pieces in motion.

## Hands and microphone

Give the grip the same close inspection as the face. Trace shoulder, elbow,
wrist and palm through to every fingertip. Vary finger lengths, taper and joint
angles. Shape knuckles, nail beds, pads, thumb and little-finger palm mounds.
Oppose the thumb around the handle. Inspect skin compression, gaps, contact
shadows between fingers and on the handle, and wrist continuity.

Build the microphone as an independent editable prop. In close-up, inspect
crossing metal grille wires over a black acoustic insert, a gold-plated ring,
bevels and fine roughness, and refraction and internal reflections in the gem.
Check the grille for shimmer at delivery size. Rotate the prop in isolation to
separate construction errors from hand occlusion.

Hide the art, painted inserts and post layers. Orbit the hand and prop together
in neutral material. Check depth, finger wrap and occlusion from both sides.
Track grip slip, penetration, mouth distance and microphone angle during a lift,
head turn and stop. Keep a drawn substitute explicitly open until the editable
3D hand and prop survive this test.

## Eyes and expression

Preserve the drawn iris detail and pupil separately from corneal reflection,
tear film and catchlights. Isolate pigment and specular layers. Vary gaze,
face angle and key independently. Check both eyes at each frame of the turn
and blink for moving highlights, lid occlusion and a stable iris pattern.
A painted glint plus a second moving reflection can double the light. Check
the [eye fit](AnimeEyes.md) before adjusting makeup.

## Singer study

For this design only, the chosen silhouette was **6.75 heads** with moderate
cheek fullness and athletic waist and thigh curves. Relative to its initial
model the neck was shortened **1.5 cm** while retaining width, and the puff
of the sleeve was lifted **3 cm** on the garment. Check the starting revision
before applying any offset. Never accumulate these deltas or reuse them as a
default anatomy preset.

The reported open items are twin-tail flow, three-dimensional fabric folds,
the remaining 2D grip and microphone detail. Start the next pass with those
crops and a matched turn. Reassess them from the actual current scene.
