---
name: astrally-image-board
description: Start Astrally character, scene or film production from the user's request by having Astra author and review a visual image board before building 3D assets or rendering shots.
---

# Image-board-first CG production

For a film, animation or walkthrough, start the required [cinematic review](../astrally-cinematic-review/SKILL.md) before planning the board. Name the shots and details to inspect so the same frames can be reviewed after the camera preview.

1. Read the user's original request. Preserve supplied reference artwork as an independent, higher-priority check; do not silently replace it with a generated interpretation. Identify explicit requirements, open choices, and any output constraints.
2. **Astra authors the images first.** Make stills that visibly answer the brief: key shot compositions and, where applicable, a cast sheet, costume and hair/eye close-ups, an environment plate and a lighting key. Keep the character design consistent across views. Use locally authored image assets (for example Astra-authored vector artwork exported as PNG) if a native Astra image path is unavailable. Do not call a different generative model, substitute prompts for images, or present placeholders as a board. A generated board expresses art direction; it does not establish unseen features of supplied artwork.
3. Inspect the actual stills at delivery scale. Lock the framing, expression, silhouettes, costume and lighting decisions in per-panel `direction` and `preserve` fields. Use a fresh board revision if correcting it. Share or wait for sign-off when the brief calls for it; the lock itself is not approval.
4. Run `astrally board schema`, write the board JSON beside its images, then run `astrally board lock board.json`. Run `astrally board handoff board.lock.json SHOT_ID` before authoring editable 3D. For Blender or native Metal, set the authored shot recipe's `reference` to that shot's actual locked image (keep board and recipes in the same work directory). Apply supporting panels to modeling/look development rather than treating their images as geometry.
5. Render authored Blender or Metal shots through `astrally board render board.lock.json SHOT_ID shot.json take-01`. For [Three.js](../astrally-threejs/SKILL.md), keep the same handoff and capture the scene in its browser runtime. Inspect the decoded frames against both the board and any original user reference, including protected regions and temporal consistency. If a take fails, fix the model, motion, or lighting and rerender; do not replace the target with a render. Pick a backend based on this comparison, not an assumption. Use the normal review/assembly workflow after the shot passes. No technical receipt grants artistic approval.

For character panels, choose a pose that can be matched, name the landmarks and specify what must stay readable in motion. Use supporting detail panels for a hair tie, bow return or grip where needed. Record the original separately from inferred angles. At each repair [overlay the transparent subject](../../../docs/ImageBoard.md#compare-a-transparent-subject) against the matching artwork, then inspect CG alone and the revised shot in playback.

See [the data and command contract](../../../docs/ImageBoard.md).
