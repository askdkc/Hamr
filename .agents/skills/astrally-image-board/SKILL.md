---
name: astrally-image-board
description: Apply the Character Art Quality Gate to Astrally character design, model sheets, turnarounds and revisions. Review masters before projecting views and lock image boards before shot production.
---

# Image-board-first CG production

For a film, animation or walkthrough, start the required [cinematic review](../astrally-cinematic-review/SKILL.md) before planning the board. Name the shots and details to inspect so the same frames can be reviewed after the camera preview.

Whenever a defect appears, apply the [whole-model inspection](../../../docs/WorldHarness.md#whole-model-inspection) across every affected asset and view. Recheck the full scope on the saved repair before advancing.

## Character Art Quality Gate

Apply to each new or revised design, including sheet-only requests. Assign three
independent agents to character creation, art direction and final visual QA.
Use separate histories. Reviewers inspect the actual files. Never let the maker
approve their work, simulate a second opinion or infer consent from silence.
If independent review is unavailable, keep the work at draft status.

1. **Compare designs before making views.** Preserve the brief and user-approved
   constraints. Treat rejected examples as failure cases. The creator draws at
   least two genuinely different candidates with front and three-quarter art,
   a readable face and full silhouette. Vary shape language, posture, hair masses
   and costume construction. Recolors and different accessories do not count.
   Give the director anonymous, equally scaled drawings and the brief, without
   rankings, production history, decorative framing or metrics.
2. **The art director may reject all.** Hide titles, accessories and palette.
   What gesture, contour and expression still identify this person? For an
   ordinary commuter, which visible choice reveals a particular habit or mood?
   Reject generic NPC-like designs. Compare full figure and face at native size.
   Check eyelid taper, lashes, iris and gaze, nose line and shadow, mouth acting,
   hair breaks and negative space, neck-to-shoulder proportions, garment weight,
   line variation and color hierarchy against the intended film style. Record
   concrete differences, why each alternative lost and what to preserve.
   Explicitly approve one exact front and three-quarter pair as the master.
   Run `astrally board art-check master.json` before **any** turnaround.
3. **A failed master ends that design.** Archive it as rejected, invalidate
   dependent approvals and start on a blank page with the brief and protected
   user constraints. No repaint, tracing, inherited mesh or sunk-cost exception.
   Keep user originals intact. Escalate any conflict with a fixed user design.
4. **Build the design model.** Only after master approval, construct one editable
   body, face, hair and garment assembly. Reopen it, test component edits on a
   copy and compare both master angles. Pin the source revision and export
   full-resolution stills with a fixed orthographic camera scale, target, pose,
   level horizon and canvas. Orbit in exact 45° steps. No independent drawings,
   flips, per-angle geometry, perspective approximations or cropped atlas cells.
   Keep design projections separate from later production fit captures.
5. **Independent visual QA before release.** Supply the brief, approved pair,
   reopened model, individual images and construction details. Withhold maker
   notes, previous verdicts and scores. Inspect opposing and adjacent angles,
   overlay the base and clothed figure, compare facial landmarks in close-ups
   and full figures, and follow asymmetries through the turn. Require readable
   hairline, roots, clump overlaps, seams, thickness, materials and attachment
   points. Check what a modeler can resolve at 100% at the requested scale.
   A small figure under a large title or a page of enlarged crops fails.
   Record visible evidence for every criterion. Reject drift, missing detail
   or poor appeal. Repair a projection defect on the shared source, recapture
   all views and repeat QA. If the design fails, return to step 3.
   Run `astrally board art-check sheet.json` and pin the [review files](../../../docs/ImageBoard.md#character-art-review).
   No release or production success claim with any failed or missing review.
   Presentation, SSIM, FPS, test counts and rendering speed never establish
   artistic quality. Technical checks and required user approvals still apply.

## Production board

1. Read the user's original request. Preserve supplied reference artwork as an independent, higher-priority check; do not silently replace it with a generated interpretation. Identify explicit requirements, open choices, and any output constraints.
2. **Inventory first.** List every character and count all required images. Apply the gate above to each character before composing shots. Use the thirteen or more distinct reviewed stills per character. In the version 3 board's `cast`, map `front`, `front_right`, `right`, `back_right`, `back`, `back_left`, `left`, `front_left` to head-to-toe views at a common scale and `body_base` to a neutral, non-explicit unclothed mannequin study (use an opaque fitted layer for minors or realistic human designs). These nine panels have role `character`. Map `hair_texture`, `eye_shape`, `nose_shape`, `mouth_shape` to separate close-ups with role `detail`. Inspect every image against the cast and brief. Fill gaps before making shot compositions, costume studies, environment plates and lighting keys. Use `cast: {}` only when there are no characters. Keep the character design consistent across views. Local vector art is suitable for concept work. Keep all eight views as model projections. Do not call a different generative model, substitute prompts for images, or present placeholders as a board. A generated board expresses art direction; it does not establish unseen features of supplied artwork.
3. Recapture undersized character views from the model. For other artwork that falls short of the required camera resolution, use [local AI super-resolution](../astrally-upscale/SKILL.md) on a separate copy before review. Preserve the originals. Inspect the actual stills at delivery scale. Lock the framing, expression, silhouettes, costume and lighting decisions in per-panel `direction` and `preserve` fields. Use a fresh board revision if correcting it. Share or wait for sign-off when the brief calls for it; the lock itself is not approval.
4. Run `astrally board schema`, write the board JSON beside its images, then run `astrally board lock board.json`. Run `astrally board handoff board.lock.json SHOT_ID` before authoring shot geometry. For Blender or native Metal, set the authored shot recipe's `reference` to that shot's actual locked image (keep board and recipes in the same work directory). Apply supporting panels to modeling/look development rather than treating their images as geometry.
   For new performance boards, include the [quality plan](../../../docs/ImageBoard.md#performance-quality-checks) in the lock. Keep all eight directions per actor, with body and costume masks, landmark baselines and fixed appearance crops. Run `astrally board quality` on the production captures before `board fit`.
   For a version 3 cast, run [reference preflight](../../../docs/ImageBoard.md#reference-preflight) before fitting. Use approved cameras or run `astrally board preflight board.lock.json work/reference` to infer them. Resolve conflicting masks and review all unmeasured pairs. Keep additional performance poses separate from fixed-pose projections.
   After approval, run `astrally board reconstruct board.lock.json work/reference/registration/cameras.json work/geometry` with the inferred cameras or substitute the approved camera file. For a board without a cast, omit the camera file to infer it. Inspect every row of the [eight-view comparison](../../../docs/ImageBoard.md#eight-view-verification). Recheck each edited assembly with `astrally board turnaround board.lock.json path/to/model.json work/check-r02` in a fresh directory. Use one mesh across all eight directions. Repair any view below 90% and rerender all views. Keep the body and four details in initial fit.
   **Before step 5**, follow the [character reconstruction loop](../../../docs/ImageBoard.md#character-reconstruction-loop). Keep artwork beneath the transparent CG. Run `astrally board fit` for the whole cast on every revision. Repair the editable 3D and recapture every view until zero pixels differ. After three consecutive failed repairs, [rethink the approach](../../../AGENTS.md#zero-based-repair-after-three-consecutive-misses). Keep the target fixed.

5. Render authored Blender or Metal shots through `astrally board render board.lock.json SHOT_ID shot.json take-01`. For [Three.js](../astrally-threejs/SKILL.md), keep the same handoff and capture the scene in its browser runtime. Inspect the decoded frames against both the board and any original user reference, including protected regions and temporal consistency. If a take fails, fix the model, motion, or lighting and rerender; do not replace the target with a render. Pick a backend based on this comparison, not an assumption. Use the normal review/assembly workflow after the shot passes. No technical receipt grants artistic approval.

For character panels, choose a pose that can be matched, name the landmarks and specify what must stay readable in motion. Use supporting detail panels for a hair tie, bow return or grip where needed. Record the original separately from inferred angles. At each repair [overlay the transparent subject](../../../docs/ImageBoard.md#compare-a-transparent-subject) against the matching artwork, then inspect CG alone and the revised shot in playback.

See [the data and command contract](../../../docs/ImageBoard.md).
