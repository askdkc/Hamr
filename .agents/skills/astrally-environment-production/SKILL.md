---
name: astrally-environment-production
description: Build or improve an editable, cinematic 3D environment, walkable scene, or multiple states of the same location in Astrally. Use for coherent architecture, lighting, material aging, reflections, atmosphere, or shot continuity. Includes Japanese prompts for photoreal Blender Cycles and AgX walkthroughs and for refining an existing cut (実写風ウォークスルー、初版の改善).
---

# Astrally: environment production

Astra is responsible for the scene's form, style, editing and visual judgment. Author scene geometry and motion via Blender Python, Hamr or a renderer-native scene graph. Keep scene creation and rendering local. For photoreal environments, follow the [photoreal CG creation workflow](../astrally-cg-production/SKILL.md#photoreal-cg-creation-workflow). Use ChatGPT image generation only for the comparison image derived from the first screenshot. Prefer explicit, inspectable sources over a one-view approximation. A benchmark is evidence, not the deliverable.

For every walkthrough or filmed environment, use the mandatory [cinematic review](../astrally-cinematic-review/SKILL.md). Its still budget covers the detail and stress checks below. For live-action realism choose 新規制作 or 初版の改善 from the [Japanese walkthrough prompts](../../../docs/PhotorealWalkthrough.md).

Choose the workflow by source before blocking: for rebuilding a filmed location,
use [measured footage reconstruction](../astrally-blender-anything/SKILL.md).
For an original city, town, harbor or landscape, use
[cinematic landscape production](../astrally-cinematic-landscapes/SKILL.md).

1. **Lock the intent before dressing.** Write three observable visual targets and pick a hero viewpoint, a moving route and a stress angle. Separate observed cues from designed/inferred geometry. Record camera pose/projection, timing, display transform, references and asset provenance. Reserve any unused source views before tuning. When a photo is the target, solve framing and vanishing lines before fitting shapes; do not compensate for camera error with geometry.
2. **Build reusable scene structure.** Separate metric/blockout geometry, protected circulation and landmarks, state-specific dressing, lights, and post. Name assemblies by role. Establish cross-section, human scale, silhouette, foreground/midground/background and contact before high-frequency detail. Toggle the variants from one scene source rather than generating unrelated scenes; preserve agreed boundaries and camera path through the variants. Purposeful changes such as a collapsed roof get an explicit exception, not a looser global tolerance.
3. **Develop the picture in layers.** First inspect a neutral clay pass and silhouettes. Then set physically motivated key direction, sky/bounce, exposure and surface roughness separately. Use zone-specific wear with an explanation (water appears where it drains, not everywhere), independently review reflection/refraction, contact and volume, then add controlled bloom or lens effects. No post effect should be used to hide bad geometry. Sweep the camera, including outside the hero frame; check screen-space reflections against actual off-screen geometry where it matters.
4. **Close the loop.** Capture matched states or baseline/candidate at the same frames under a locked comparison camera and display transform. Inspect crops for intentional differences and protected landmarks. Record one hypothesis per revision and rerender both the detail crop and a held-out/stress view. Separate geometric/temporal gates from reference fidelity and artistic judgment. An aggregate improvement must not excuse a local error or a visible regression. If unchanged failures repeat, diagnose the shared assumption and try a different construction, not more parameters. Never mark release-ready from a numerical pass or from an unreviewed image.

For static set coverage, use [Atlas background reconstruction](../../../docs/ProceduralWorld.md#atlas-background-reconstruction). Run `astrally direct atlas PLATES REVIEW --holdout FRAME` on the calibrated camera move. With Astrally MCP, call `astrally_atlas` with `{"layout":"build/plates","holdout":[4],"out":"build/review-01"}`. Omit `out` for in-memory diagnostics. Inspect the point cloud, gaps and depth conflicts against the source geometry and reserved camera.

For a Three.js runtime use [browser shot development](../astrally-threejs/SKILL.md) to check imported framing, parallax, transparency and frame pacing on the actual camera path.

For matched Blender camera and protected geometry checks, use [the executable protocol](references/matched-scene.md). It proves only those invariants, not look or interactive collision. The broader Astrally production/review gate remains responsible for approving complete work.
