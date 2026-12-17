---
name: astrally-hair-coherence
description: Preserve illustrated hair clumps across JAPANIMATION character frames. Use for 毛束の形状崩れ, sliding roots, collapsing tips, stray highlights, secondary motion and temporal quality checks.
---

# Hair dynamics and continuity

Use [JAPANIMATION](../japanimation-workflow/SKILL.md) and its
[motion recipe](../../../docs/JAPANIMATION-WORKFLOW.md#hair-dynamics).
Keep the character, artwork, source pins, fixed edit, shot boundaries and review order.
Record the lock IDs, protected features, acceptable exaggeration and intended occlusions
in the [cut sheet](../japanimation-workflow/references/cut.md).

1. Locate the first bad stage. At matched times compare adjacent approved keys, generated
   in-betweens, clean poses, composite and decoded movie. Account for any time remap.
   For Nagi60 check all 120 frames at 60 fps, especially 44–55, the right locks, crown,
   thin tips and highlights. A finished movie alone cannot identify the failing stage.
2. For a moving lock, approve a separate transparent cel with its ink, shadows and glints.
   Remove that lock from the base drawing and approve any newly exposed surface.
   Keep one ID, anchor, rest curve, width profile and layer order per lock throughout the shot.
   Attach wisps to a primary guide. Keep facial acting independent. Never interpolate a
   flattened portrait to regenerate a protected lock. If depth order changes or twist exposes
   new surfaces, use approved breakdowns or a [3D groom](../hair-dynamics/SKILL.md).
3. Run `direct motion` with `--guides-only`, inspect the per-frame coordinates, then render
   into a fresh take without that flag. Check the first pose, fastest turn, reversal, wind
   change and settling. Inspect the complete saved take and the composite. Check every
   ID for disappearance, swaps, accidental fusion and changes of overlap. Require zero
   unintended contacts and folds. Measure painted roots in the head frame within 1 px.
   Verify the timing and amplitude of tip lag, the fine ink and the original face.
4. Run `direct hair-quality` on each protected crop with the matched baseline. Inspect the
   worst pair, all exclusions and the full playback. Record coverage and changes in residual,
   motion and detail. Reject lost drawing detail or reduced acting even if the residual falls.
   The 30% reduction is a trial target. Keep visual and independent review pending.

## Annotated face-framing locks

Use the [required cut gate](../../../docs/JAPANIMATION-WORKFLOW.md#hair-lock-gate)
when review directs attention to specific hair. Use the markup to identify the
lock in approved art, never as a compositing input. Keep each silhouette, mask-side
lock and brow fringe individually traceable. Use the existing 3D groom for
occlusion, contact, twist or view-dependent highlights; retain a 2D comparison as
2D evidence only. Verify the revealed clean plate, partial-alpha boundary and
protected-face pixels separately. An unchanged face does not prove clean reveals.

## Repair the first failing stage

| Observation | Repair |
| --- | --- |
| Different shapes at keys | Reconcile the master design and approve the affected layers again. |
| Only in-betweens split or merge | Restore correspondence or draw a breakdown. Keep protected locks out of raster interpolation. |
| Root slips or length changes | Check the bone transform, bind position, segment spacing, stretch compliance and contacts. |
| Shape collapses, lags too far or jitters | Check rest bend, hierarchy, damping, load curve and timestep separately. |
| Face or clothing penetration | Inspect the moving exclusion geometry. Add guide stations or use 3D contact. |
| Ink crawls or highlights detach | Inspect source coverage, UVs, sampling and shading coordinates. |
| Only decoded edges break up | Check encoding against the clean frames. |

Change one cause per revision. Log the source hash, frame range, method, failing pair,
measured result and protected checks. Discard non-improving revisions. After two consecutive
misses on the same issue, retire that method and revisit the representation or interpolation.
Keep the project-wide three-miss escalation intact. Never hide a defect with blur, holds,
less motion or higher fps. A successful export is insufficient evidence.

For ribbons, tails, ears or feathers, first test whether a bent strip represents the motion.
Choose independent stiffness, damping, collision and motion limits. Use a surface solver
for cloth and a spatial rig where torsion, volume or self-contact matters.
