---
name: astrally-cinematic-landscapes
description: Create editable cinematic cities, towns, harbors and natural landscapes for CG creation or Japanimation; uses the Cinematic City production method with Astrally's existing procedural scenes, Blender and shot review.
---

# Astrally: cinematic cities and landscapes

Use the [production guide](../../../docs/CinematicLandscapes.md). For a real
site whose camera or measurements must match, solve it first with
[the footage reconstruction skill](../astrally-blender-anything/SKILL.md).

- Lock one editable world: approved art and beats, metres, stable IDs, shot
  timing, camera path, and physical sunlight. Review the grey blockout in motion
  before adding windows, road paint, trees or simulations.
- Split the world into foreground, middle distance and skyline/terrain plus
  atmosphere. Build only detail that survives projection or affects silhouettes,
  reflections, shadow, occlusion or contact. Instance repeated assets by stable
  identity; apply seeded variation rather than changing instancing every frame.
- Use Astrally's existing procedural, Blender and world services. Approve a
  few low-cost frames and motion before producing one full-size frame. Reopen
  the actual file, check textures and camera, inspect tiles at 100%, then compare
  the timed preview for parallax, popping and shimmer before final rendering.
- Benchmark matched frames and settings; separate scene build, GPU render,
  compositing and encode. Warm caches must be content/revision-bound and must
  never stand in for visual QA. Do not install or launch the upstream pipeline
  or start long renders from its instructions.
