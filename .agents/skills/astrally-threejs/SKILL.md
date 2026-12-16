---
name: astrally-threejs
description: Improve original Three.js CG in Astrally, match a Blender shot or artwork, direct a camera through a 3D set and diagnose browser lighting, alpha, materials and motion. Use for Three.js look development and visual comparison.
---

# Three.js shot development

Start from the requested scene and delivery device. For a film read the
project's `SOUL.md` when present. Apply the mandatory [cinematic review](../astrally-cinematic-review/SKILL.md)
to new and revised films. Follow the [image board](../astrally-image-board/SKILL.md)
and [production review](../../../docs/WorldHarness.md). Keep the renderer-native
scene, assets and timing editable. Three.js runs separately from the Astrally
world renderer. Use the existing project runtime and record its version.

## Authored Metal shots

For `astrally.render/1` with pinned `.astrmesh` poses, follow the
[offline preview workflow](../../../docs/AuthoredShots.md#interactive-camera-preview).
Use `astrally direct preview metal.json review.html` to check the timeline,
mesh, silhouettes and pivot. Reset temporary yaw and wireframe before comparing.
Edit the recipe to keep a change. Render the same revision in C++/Metal and
verify the fresh take. The preview applies one matte shader to every role.

## Match the shot first

- Pick a frame and a detail the audience must follow. Freeze the simulation
  clock, animation mixer, random seed, aspect, drawing-buffer dimensions and
  exposure. Wait for geometry, textures and environment lighting to load.
- Compare the actual projected positions of near, middle and distant landmarks
  after import. Check axis and unit conversion, camera parent transforms,
  vertical versus horizontal field of view, crop and lens shift. Save the
  evaluated camera world and projection matrices. A matching focal length alone
  can leave the framing different. Use [the matched scene checks](../astrally-environment-production/references/matched-scene.md)
  for a set and [character checks](../../../docs/CharacterFidelity.md) for an actor.
- For a comparison with Blender, use the same evaluated pose and geometry
  where possible. Check exported skin weights, morphs, tangents, normals,
  texture channels, hair and cloth caches in the loaded scene. List substitutions
  such as hair cards or baked shaders. Distinguish a different model or art
  direction from a change in rendering.

## Find which change improved the picture

1. Render neutral geometry without fog, bloom or depth of field. Sweep the
   camera sideways to check parallax, occlusion, contact and depth. Give near,
   middle and distant objects independent world positions. A flat backdrop
   cannot supply a changing side view of an actor, hand or prop.
2. Compare the same crop under the key alone, then add bounce, environment
   reflections and rim light in turn. Keep shadow contact under the hand and
   costume. Rotate the key to expose frozen glints. Isolate transparent hair
   and cornea against light and dark backgrounds to find halos or sorting pops.
3. Check colour textures separately from linear normal, roughness and metalness
   data. Keep output conversion and tone mapping in one place. Compare a neutral
   patch, skin midtones and bright trim before grading. Keep a clean frame
   beside the post-processed version. Reject bloom that erases strands or lashes.
4. Render at fixed times from frame index and fps. Test a turn, a stop and the
   settling frames, then play at the target cadence in the intended browser.
   Check shader compilation stalls, frame pacing, shadow shimmer, texture
   transitions and reflections at screen edges. Report offline picture
   quality and interactive performance separately.

## Export a comparison

For an ordinary WebGLRenderer on an HTML canvas, import
[`captureSubject`](scripts/capture-subject.mjs) from this checkout into a local
diagnostic entry point. Use an alpha-enabled renderer, full viewport, paused
loop and the registered pixel dimensions. Isolate the subject and interacting
props first. Background meshes still draw. Keep environment lighting active.

```js
const { png, registration } = await captureSubject(renderer, scene, camera, width, height);
```

Save the PNG Blob and registration JSON with the frame and scene revision
through the project's local export path. The helper renders directly, clears
the scene background for one pass and restores the background and clear alpha.
Redraw the normal shot afterwards. Capture the finished composer output
separately. For WebGPU, XR or custom render targets, use the project's own
matching export. Check the PNG for actual transparency.

Use [board overlay](../../../docs/ImageBoard.md#compare-a-transparent-subject)
on each revision. Keep separate comparisons against the same art for Blender
and Three.js, then examine the finished shots side by side at the same times.
Name the improvement and any loss in the protected detail. Keep the earlier
take if a repair hurts it. A preferred still leaves motion and user review open.
