---
name: astrally-anime-character-studio
description: Reconstruct or repair an editable stylized Blender character from approved art or turnaround footage, and verify identity across views and action. Use in CG or JAPANIMATION for face, eyes, profile, hair, hands, or rig deformation. Do not start modeling for a discussion or prompt-only request.
---

# Astrally Anime Character Studio

Read [the production procedure](../../../docs/AnimeCharacterStudio.md) for reference
selection, matched renders and review. Keep the approved board, editable master,
scope and existing director gates. This is not a new renderer or a preset face.

1. Inspect the actual media. Record observed, inferred and held-out views
   separately. Preserve left/right differences. Do not request another video if
   existing footage covers the relevant question or the user selected stills
   only. Ask only about unresolved design choices that affect the work.
2. Save a baseline with matched pose, expression and framing. Compare neutral
   and final materials before deciding whether to change form, hair, lighting,
   or linework. Protect the approved front and reserve an unfitted nearby view.
3. Fix the worst visible defect in a separate editable candidate. Run a
   camera-only orbit with the pose locked and a fixed-camera character turn
   as separate tests. Check nearby poses, the opposite side, and the loop
   seam. For a body, include contacts and relevant costume and props.
4. Reopen the selected file and review the actual moving result. Do not count
   a static sample as motion verification. Reject protected-view regressions
   even when an aggregate score improves. Follow the existing
   [zero-based repair rule](../../../AGENTS.md#zero-based-repair-after-three-consecutive-misses)
   after three verified misses. Separate visual review, technical checks and
   director approval. Do not assign a likeness score to inferred views.

## Before requesting final review

Run `astrally docs studio --character-gate REVIEW.json`. First bind the selected
editable revision and the approved artwork; then record separate evidence for the
protected front, a nearby camera reserved before fitting, and real character action.
Record results by component; unknown or regressed results block a completion claim
even if another angle improves. Where the gate is unavailable, mark review unverified.
A zero exit code prepares a review for the director; it is never director approval.
