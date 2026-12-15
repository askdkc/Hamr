---
name: astrally-cinematic-review
description: Required for Astrally film, animation and walkthrough production, including new scenes and revisions of existing cuts. Plan the camera, limit preview renders, obtain one independent blind review per round and reserve full-quality output for the approved stills. Includes 実写映画, ウォークスルー and 初版の改善.
---

# Astrally cinematic review

Use this skill before planning a new film or revising a cut. Apply it across
Blender, Metal and Three.js. A request to maintain tools, prepare prompts or
inspect existing evidence alone does not start a production or render.

For requests to match footage or direct a Blender camera from artwork, use the
[Japanese camera request](../../../docs/CameraRequest.md) and its
[worked examples](../../../docs/MovieWorkflow.md). Treat `agent_context.camera_request`
as a blank form. Apply only the user's chosen mode and deliverables. Keep each
artwork ID with its timed action, camera move, reveal, sound and landing.
Pin the original before matching footage. For an original move, use approved
art and timed direction without requiring a video.
After approvals, use [board motion](../../../docs/MovieWorkflow.md#blender-motion)
for explicit shot keys on a saved rest rig. Keep the shot's edit offset,
original video pin, cues and depth anchors. Review the reopened measurements
and the complete decoded cut. Sampled controls do not count as drawings.

On the production side, apply [shot-specific cinematography](../astrally-cinematography/SKILL.md) to each shot when planning and revising. Keep `scene_skills` out of the blind brief.

## Decide what must survive

Read the project's `SOUL.md` first when present. Record the intended look,
the detail the viewer follows, delivery dimensions, cadence, duration and
a cap of two or three substantive blind still review repairs. Use the smaller
budget if specified. This cap leaves early direction trials and the mandatory
original and character matching loops independent. A failed comparison stays
open until repaired. Never use a new draft to reset the blind review budget.

- **New film.** Follow the [image board](../astrally-image-board/SKILL.md).
  After board GO and required asset checks, run a complete low-cost preview
  with rough sound, effects and every frame at delivery cadence. Set the route, framing and tempo before detailing.
- **Existing cut.** Start from the actual first cut and an editable copy.
  Preserve the theme, composition, lens, camera path, cut points and tempo
  unless the director requests changes. Reuse the existing timed preview.
  [Check registered views](../astrally-environment-production/references/matched-scene.md)
  at matching frames after each edit.

For photoreal work read the [two Japanese production prompts](../../../docs/PhotorealWalkthrough.md).
Use 新規制作 or 初版の改善 as appropriate. In Blender use Cycles and AgX.
Build at physical scale, check the reverse angle, motivate wear and recent
activity, and test natural light, contact, atmospheric depth, reflection,
refraction, focus and shutter blur. Keep the approved style for anime and
other stylized films. Use [the original art](../../../docs/CharacterFidelity.md)
to judge their shapes, depth and material response.

## Review incoming direction

Play the decoded draft with sound. Use [timed notes](../../../docs/WorldHarness.md#review-a-timed-draft)
to locate each issue and what must survive. Test transitions across the cut.
Step through moving details separately from the background to catch mismatched
animation rates. Reconcile notes before the next costly pass and compare
alternates against the same cut. Keep all such notes out of the blind brief.

## Review the camera move in the timed preview

Follow the [camera and depth review](../../../docs/WorldHarness.md#camera-motion-and-depth)
for pans, zooms and camera travel. Track a foreground edge, the subject and
a background landmark. Check the reveal, parallax, focus, light and contact
at speed and through each crossing. Record the exact frames of any slipping
layer, clipped edge or unintended overlap. Repair the cause and replay the
whole move. Keep this motion check separate from the blind still review.

## Before the full render

1. Pick **two or three** representative frames for the work under review.
   Include a view that exposes scale or parallax and a close contact or
   difficult lighting change. Record frame numbers and use the same times
   and display transform each round. Render only these 720p or 1080p stills
   during refinement. Take crops from them. No full sequence per revision.
2. Give the entire set to **one independent blind-review subagent per round**.
   Start with no production conversation history. Use neutral filenames and
   keep the mapping to frames and scene revision with the producer. Withhold
   renderer, version, author, intended fixes and previous verdicts. Send
   only the images and the applicable review brief below. Astra retains
   responsibility for editing and rendering.
3. For a revision, fix the **three to five highest-impact visible defects**
   or fewer if fewer exist. Save a fresh editable revision, check protected
   camera and timing, then obtain a new blind review of the matched stills.
   Keep each round's frame IDs, verdict, observations, edits and recheck.
   Count each substantive revision once. Do not reset the cap after a failure.
4. A pass ends still refinement for that revision. If review is unavailable, evidence
   is inconclusive or the last allowed repair still fails, hold the final
   render. Preserve the best scene, preview, open issues and next correction.
   Never invent an independent verdict or use a technical check as one.

## Blind review brief

Send the common instruction and only the relevant visual criterion.

> Inspect these stills together. Return pass, revise or insufficient evidence.
> Cite an image ID, location and visible reason for each finding. Rank only
> the most consequential problems, up to five. Do not infer motion from stills.

- **Live action.** Could this be photographed on location? Inspect proportions,
  physical material response, natural lighting, traces of use and conspicuous
  rendering artifacts. Point out exactly what makes the image feel synthetic.
- **Stylized.** Compare against the supplied approved art. Inspect silhouette,
  joints and grip, layer separation, light consistency and spatial contact.
  Preserve intentional stylization. Include the relevant art as a labeled
  target without revealing the candidate's history.

## Render and hand off

After a pass on the selected revision, render the complete final-quality
sequence **once**. Decode and play it at delivery cadence with sound. Inspect
the protected detail, motion, transitions, flicker and contacts. If playback
reveals a defect, report it and hold release. Keep the editable scene with
dependencies, finished film and per-round change log together.

The still review controls render expenditure. Follow [production approval](../../../docs/WorldHarness.md)
for the actual film. Board GO, technical verification, independent still
review, Astra's judgment and the user's final decision remain distinct.
