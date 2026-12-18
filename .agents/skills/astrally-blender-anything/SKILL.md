---
name: astrally-blender-anything
description: Reconstruct a static real-world location or prop from overlapping photos or filmed reference, restore source camera perspective, and report metric scale only when measured. Use before styling a filmed CG background, not for character motion or as a physics solver.
---

# Astrally: measured footage reconstruction

Use [Footage Reconstruction](../../../docs/FootageReconstruction.md) and the
bundled [scene schema](references/scene-config.md). The pinned local
Blender Anything helpers are available next to this file; no installer or
MCP registration is needed. Obtain approval before extra software setup or
sending private plates to any external service. Use a new working directory.

1. Lock the source clip, original time/rotation, masks and comparison views
   before fitting. Use shared static landmarks from translated camera positions.
   Keep independently measured scale and validation views separate from fit marks.
2. Fit cameras and surfaces before building. Record residuals per view, missing
   cameras, weak depth and the scale witness. No verified ruler means relative
   units; repeating a measurement from the same fit is not independent evidence.
3. Build editable geometry with a fitted camera and a separate lighting/exposure
   pass. Mark every surface as measured, estimated or guessed; do not invent
   geometry behind occluders and claim it was observed.
4. On a copy of the shared world, use only reviewed floor/wall meshes for
   collision proxies. Verify orientation, scale, contact and motion separately.
   The capture camera is a reference, not a replacement for approved shot cameras.
   Do not opt guessed or weak surfaces into contact.
5. Check held-out plates, exposed edges and a continuous matched preview. Preserve
   the original edit/audio for repairs. Reuse Astrally's Atlas and world review
   rather than a second production scene or a second review policy.
