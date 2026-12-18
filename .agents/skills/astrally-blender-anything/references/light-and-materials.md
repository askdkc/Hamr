# Light, materials and soft things

What worked and what did not, so you do not have to find out again.

- [Light](#light)
- [Colour](#colour)
- [Textures](#textures)
- [Cloth, cushions, fur](#cloth-cushions-fur)
- [Blender notes](#blender-notes)

## Light

**Find the real sources, then add nothing else.** An invented fill light fixes one frame and breaks the next. If the shadows look wrong, a source is in the wrong place or missing.

**LED strips and tubes** need `strip_light()`. A plain glowing tube next to a wall burns a wide white band onto it, because half its light goes straight backwards. A real strip sits on a backing and hardly lights what is behind it.

**Daylight:** find an object and the tip of its shadow, and `measure.sun()` gives the direction. Then `daylight(elevation, azimuth)`. Soft shadow edges mean haze or cloud: raise `size_deg`.

**Lamps in shot glow** because of the phone's lens, not the room. `fit_look.py` measures that and `add_haze()` reproduces it. Do not imitate it with a brighter lamp. Haze from a lamp just outside the frame is not modelled, so a pale wash near an edge in the video can stay missing.

**Screens and keyboards** are small emitters: image textures with `emit='tex'` at strength 1 to 3.

## Colour

Use the Standard view transform. It is closest to what a phone saves, and clips highlights in a similar way.

Work in this order, rendering between steps:

1. Exposure, from `fit_look.py`.
2. Light colour, from the ceiling or something white. Phones correct white balance, so a lamp you know is warm can be nearly neutral in the footage. Match the footage.
3. Big surfaces, with `compare.py colour`. Walls light each other, so apply about two thirds of the suggested change and measure again.
4. Small objects.

Take patches from matt, evenly lit areas. Near a lamp you are measuring haze.

## Textures

Drawing a clean texture that resembles the original usually beats projecting video frames, which bakes in blur, shadow and compression. `flatten.py --surface wall --colour` gives a straight-on reference to draw from. Projecting directly is fine for something flat, evenly lit and filmed close up.

Match the size of a pattern before its detail. A curtain with the right spacing and a simpler motif reads as right; the reverse does not.

## Cloth, cushions, fur

| want | use | avoid |
|---|---|---|
| towel, blanket, dropped clothes | `drape()`: flat cloth over two to four small hidden lumps | mounds made from noise (reads as rock), starting very crumpled (reads as coral), heavy smoothing afterwards (reads as toffee) |
| cushion, pillow | `inflate()` with pressure about 1.2 | pressure above 3, which pulls the corners into points |
| curtain | `curtain()` with the real number of folds | evenly repeated waves |
| fleece, bath mat, plush | `fur()` with 4 to 12 mm strands | long strands, unless it is a long-haired rug |
| soft bags | rounded lump, flattened at the base | cushions, which keep their horned corners |

Simulated cloth slides as it lands. `drape()` moves each piece back to the position you measured.

## Blender notes

- Everything here was tested on Blender 5.3 only. `add_haze()` relies on `scene.compositing_node_group`, which Blender 4 does not have.
- Cycles with denoising at 96 to 128 samples is enough to compare. Render comparisons at half size and only the final set at full size.
- Compositor blur is set in pixels, so `render_views.py` rescales the haze for each render size. If you render some other way, call `scale_haze(height)`.
- Fur shows only a few percent of its strands in the viewport, to keep Blender responsive.
- Cloth simulation steps the timeline. Run it before adding camera keyframes.
- Blender's bundled Python has numpy but not scipy, which is why fitting runs outside Blender.
