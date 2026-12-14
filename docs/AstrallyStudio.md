# Astrally Studio

Use Studio to decide how a scene should feel in motion. Compare the same instant
under different lights, listen to the cut, then spend the full render on one
direction. The light table and screening room open as local HTML files. No local
server, CDN, account or network connection is needed.

## A first film

**Solstice** follows a clockmaker's miniature solar system. The opening lens
starts on the blue globe. Focus crosses to the luminous mineral as the moon
passes, and a glass bell introduces the whole instrument. The 31 original mesh
packets, three lights, two cameras and 34 notes are editable. No downloaded
model, texture, soundtrack or reference image is required for this scene.

From the installed Astrally CLI, choose fresh output paths. Rendering requires
Blender with Cycles Metal, FFmpeg and ffprobe. The tested setup uses Blender 5.3
on Apple silicon. The compositor requests GPU bloom and the demo uses denoising.

```sh
astrally world studio new my-study
astrally world cues my-study/world.json
astrally world studio proof my-study/world.json my-study/directions.json light-table
open light-table/index.html
```

Start on the blue enamel. Use **Compare** and drag the dividing line across the
brass rim. Switch to the last frame to check the silhouette of the moving rings
against the floor. Use **Play mix** to hear the cut, or drag on the waveform to
scrub the stereo master. Each copper tick marks a cut. The viewer holds the nearest
sampled frame inside the active shot. The waveform follows the audio clock, while
the image timecode identifies the actual proof frame.

| Control | Action |
| --- | --- |
| Arrow keys or a thumbnail | Jump to a sampled frame and pause the mix |
| Number keys 1 through 5 | Switch lighting at the same time |
| C | Compare with another direction |
| G | Toggle thirds and a 5% inset |
| Direction notes | Keep separate notes for each look until the page closes |
| Insert shot and frame | Append the current proof image's shot ID and frame to the notes |
| Beat | Jump to the chosen moment in the light table or pause there in the screening room |
| Save direction | Export the active look and notes as a small JSON file |

For the default lamp settings, select **Vesper**. Use the file saved by the
browser, or substitute `--look vesper` for the entire `--choice` argument.

```sh
astrally world studio take light-table screening --choice "$HOME/Downloads/direction-vesper.json"
astrally world studio verify screening
open screening/index.html
astrally world studio pack light-table screening Solstice.zip
```

The take writes an H.264/AAC MP4, a poster, a contact sheet, a screening page
and the chosen recipe. It prints the exact paths of the editable Blender scene
and the MOV master. Work on a copy of the scene so the cache stays verifiable.
For a larger study, change `width`, `height` and `samples` in the **source**
world to `1280`, `720` and `24` before making the table. The starter uses
960 × 540 and 16 samples to keep iteration inexpensive.

Unzip the archive before opening **Screening/index.html** or **Light table/index.html**.
The ZIP also holds **World.blend**, the directions, pinned assets, soundtrack WAV,
screening recipe and selection notes. Review the rights and notes before sharing.
The workstation retains the full cache, original MOV and verification evidence.
Keep it to run `verify`. The ZIP is a working copy for editing and viewing.
Blender edits are independent of the JSON recipe. There is no reverse importer.

## Direct an existing world

Use an existing `astrally.world/1` source in place of the starter. The following
directions work with `examples/world/terrace.json`. Save them as `tide.json`.

```json
{
  "version": "astrally.directions/1",
  "title": "The still hour",
  "subtitle": "A last breath of wind crosses the terrace.",
  "cover": "wide",
  "samples": 12,
  "looks": {
    "twilight": {
      "name": "Twilight",
      "intention": "Leave a line of warmth along the deck."
    },
    "sea": {
      "name": "Sea glass",
      "intention": "An icy key skims the banner.",
      "sky": [0.1, 0.25, 0.5],
      "exposure": 0.32,
      "lights": {"sunset": {"color": [0.1, 0.69, 1.0], "gain": 1.2}}
    }
  }
}
```

```sh
astrally world studio proof examples/world/terrace.json tide.json tide-table
astrally world studio take tide-table sea-glass --look sea
astrally world studio verify sea-glass
astrally world studio schema
astrally world schema
```

- Use two to five named looks. `cover` selects a shot for the opening still.
  An empty set of lighting overrides preserves the scene's original appearance.
  A lamp gain multiplies power. Lamp and sky colors are linear RGB from 0 to 1.
  `sky_gain`, `exposure`, `bloom` and `contrast` vary the environment or finish.
  Geometry, camera, framing, score, shot membership and clock stay shared.
- The table renders the first, middle and last frames of each half-open shot
  plus its [story beat](WorldHarness.md) if distinct. Gold labels mark beats.
  Solstice adds frame 26 to the macro shot. The wide shot's beat at 36
  coincides with the first frame and the glass strike at sample 72,000.
  A two-frame shot yields two images. Optional `divisor` values 1 through 4
  must preserve exact aspect and even dimensions of at least 64 pixels per side.
  For example, 480 × 270 supports 3 and rejects 2. The proof has a 160 million
  pixel budget across all samples in time and looks. The chosen take restores
  source dimensions and sampling quality. A sparse proof cannot establish
  temporal stability. Inspect the decoded take before making a judgment.
  With a beat region, `take` and `verify` report exact repeated crops in
  the MOV master under `region_holds`.
- A fresh table snapshots the declared mesh and texture assets by digest. If
  supplied, a locked board is checked and its digest retained. The board itself
  stays in the source project. A selection pins the table, render inputs and
  images. A changed source recipe must be proofed again to affect an existing
  selection. The table checks the renderer, tool versions and effective shot
  keys. Local checksums detect changes and provide no identity authentication.

## Work in metres, frames and notes

- On simple materials use `coat`, `transmission` and `emission`. A `mineral`
  field with linear RGB `shade` and `vein`, optional `scale` and `turbulence`
  drives an object-relative noise ramp for color and glow. Use it with a base
  color and without an image albedo or catalog recipe. It approximates patterned
  enamel or stone. It does not simulate internal crystal optics.
- `bevel_mm` and `smooth` shape highlights. `spin_degrees_s` is a three-axis
  angular rate evaluated from the absolute frame. The orrery uses authored
  rotations around shared pivots. Gear contact and gravitational physics are
  outside this model.
- A camera with a positive `f_stop` accepts `focus_m` and `end_focus_m`.
  For [pans and optical zooms](WorldHarness.md#camera-motion-and-depth),
  set `target_end` and `end_lens_mm` as needed. The lens readout follows the
  edit frame. `ease: true` uses quintic interpolation on position, aim,
  focal length and focus. Shot
  endpoints land on the first and last visible frames. A shot starting at 36
  begins at Blender frame 37 because the world clock starts at zero.
- The optional `score` contains up to 96 notes on that same clock. A note like
  `{"frame":36,"voice":"glass","midi":74,"level":0.5,"pan":0.1,"seconds":1.2}`
  begins at sample 72,000 at 24 fps. Synthesized voices are `glass`, `velvet`
  and `tick`. Wind, when authored alongside music, is mixed under the score.
  Each proof uses the same 48 kHz stereo PCM as the selected take. The MP4
  encodes that master as lossy AAC. Score changes leave picture cache keys alone.

## Review and repeat

Use [the world production workflow](WorldHarness.md) for a commissioned film.
Studio outputs always carry `technical_only`. A lighting choice records an
artistic preference. The board GO and the two reviews remain separate.
Record a concrete issue at a frame, edit a fresh source copy, make a new
table and inspect the repair at that time and the neighboring cut.

Run the focused regression suite from the project environment. Enable the
two Blender checks only on a machine with GPU access.

```sh
python -m pytest -q tests/test_world*.py tests/test_orrery.py
RUN_BLENDER=1 RUN_WORLD_METAL=1 python -m pytest -q tests/test_world_optics.py
```
