# What Watershed teaches us about filming water

Explore [Stillwater Pass](../examples/stillwater-alpine/README.md) for an
editable Blender example. The [matched comparison](../examples/stillwater-alpine/Comparison.mp4)
shows the same camera move before and after the terrain, forest and lake revisions.

In [Watershed’s eight stills][frames], the turquoise lake starts as a small
landmark below the peaks. In the next view it fills the foreground, and the
clouds in its reflection become readable. At the coast, the pale band of
breaking water still traces the beach when the camera turns almost straight
down. For an Astrally sequence, pick a shape the viewer can follow across
the cut. Then check that the landscape, reflection and water agree about
where that shape is.

## A rock that leaves a mark after it sinks

Watershed surveys the seabed **including the placed rocks**. Its [ocean
code][ocean] stores height and signed distance to the shore. The [spray
pass][spray] uses that contour and the type of shore to place emitters.
In the [winter river][river], obstructions steer the current that carries
foam downstream. For a quiet lake, the useful starting point is simpler.
Move a rock vertically and check where its contact with the water ends.

![Two rows of Astrally renders. A dark patch remains above the deeply submerged rock in the top row and disappears in the bottom row.](assets/shore-contact.png)

**Top** shows Astrally’s original Metal shader at `2cfcd2d`. **Bottom**
shows an experimental shader. From left to right the rock centre is at
water level, 0.38 m below, 20 m below, then the rock is removed. Compare the
last two columns. These are crops of local Astrally renders.

The original lake shader darkened the surface
using the rock’s rotated horizontal footprint. That calculation ignored
height. The experiment evaluated the existing 3D rock shape at the water
surface instead. Inside the `lake` loop, after computing `v`, it replaced
the single update to `contact` with this calculation.

```metal
float3 q = float3(v, (p.z - b.z) / size.z);
if (all(abs(q) < float3(1.8, 1.8, 1.4))) {
    float edge = stoneField(q, size.w);
    contact = min(contact, smoothstep(-.14, .46, edge));
}
```

| Camera eye in metres | Pixels changed by a rock 20 m below the surface, relative to empty water | With experimental shader |
| --- | ---: | ---: |
| (0, −4, 2.5) | 14,551 | 0 |
| (1, −3, 0.84) | 16,229 | 0 |

To repeat the check, use [First Light](../src/astrally/direct/scene.py) at
frame zero, 512 × 288, with grasses removed. Aim at the origin. Retain only
the first rock, centre it at (0, 0, z) and keep its size, yaw and seed.
Test z = 0, −0.38, −2, −20 and +2 m alongside an empty control for each
view and shader. Count full-frame pixels where any RGB byte differs from
the corresponding control. Both submerged cases at −2 and −20 m gave
identical results within each view and shader on Apple M6.

The [production shader](../src/astrally/direct/shore.metal) now evaluates
`stoneField` at water level in each rock’s rotated local coordinates.
`shoreContact` fades the effect near the top and bottom of the slab and
limits the width of the dark band for large rocks. The darkest contact
wins where rocks overlap. The lake remains opaque. Seeing submerged stone
in clear water would require refraction and absorption.

On a Mac with Metal, run the two-camera regression at both sample counts.
The test holds time fixed and checks every RGB byte against empty water
at −2 and −20 m. It also checks a rock above the camera’s field of view
and keeps the partly exposed tip distinct from a rock centred at Z=0.

```sh
RUN_DIRECT_METAL=1 .venv/bin/python -m pytest -q tests/test_direct_host.py -k shore_waterline
```

For motion review, compare the wet edge and reflections with
[Cycles](DirectRendering.md). Keep the same camera, seed and frame times.
To isolate sampling error, compare each frame against a dense grid of
rays before measuring frame-to-frame changes in that error. Measuring the
raw movie alone would count genuine wave movement as flicker.

## Three decisions to make before the next flight

1. **Where will the viewer look at the cut?** In the [dusk camera
   path][camera], a separate timing curve controls progress along the
   route. The camera descends while looking up from the shore toward
   the sky. [Exposure][lens] falls as the bright sky comes into view.
   Sketch the outgoing shoreline, incoming shoreline and moment of reveal.
   In [Studio](AstrallyStudio.md), check the frames on either side of
   the cut with the score. Review the reveal at playback speed too.
2. **Which geometry must stay detailed throughout the move?** The
   [alpine terrain builder][terrain] samples 15 positions along and just
   beyond the route, including mirrored views. It chooses detail for the
   shot and joins adjacent tile edges. For an expanding Astrally terrain,
   include a ridge visible only in reflection in the test. Track its
   silhouette as the camera banks. A sampled route can still miss a fast
   turn, so inspect between the planning samples.
3. **What moves during one exposure?** Astrally’s Metal shore kernel
   varies ray position within a pixel at one instant. Watershed samples
   both pixel position and time, then sums linear light before bloom.
   For a future test, hold the ray count fixed, advance camera and waves
   together within the shutter interval and compare a moving glint and a
   stationary rock edge. Check for shimmer, blur and lost detail.

## What the render budget tells us

I checked the [shot plan][plan] against all 59 entries in the [timing
log][timings]. The plan excludes each end frame and the log includes it.
After converting those endpoints, the spans cover 2,400 frames without
gaps and total 54,443 full-frame samples. The seven cut positions agree
with rounding each [absolute beat][score] to a frame at 60 fps.

The [production notes][notes] explain two mid-shot sample reductions to
save time. In a similar schedule, mark both sides of each quality change
for review, especially on bright water. Keep those frames separate from
intentional cuts when checking the decoded movie for sudden changes.

This study used the published stills, code and logs at
[Leonxlnx/watershed, revision f1afc12][source]. It did not reproduce the
film or measure its performance locally.

[source]: https://github.com/Leonxlnx/watershed/tree/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb
[frames]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/docs/frames.md
[ocean]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/src/ocean.py
[spray]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/src/spray.py
[river]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/src/hydrology.py
[camera]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/takes/dusk/src/shots.py
[lens]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/takes/dusk/src/lens.py
[terrain]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/takes/alps/src/world.py
[plan]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/takes.json
[timings]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/docs/render-times.csv
[score]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/src/score.py
[notes]: https://github.com/Leonxlnx/watershed/blob/f1afc12a1aacd85200a0aad4ea0c6aa70ed668bb/docs/production.md
