# Review a source change in the final edit

Start with [the SkyChime example](../examples/skychime-events.json). It contains the
28 cut spans and the detailed C10 time map. The source plates and final film
are separate inputs.

```sh
astrally direct review-events examples/skychime-events.json review/plan
astrally direct review-events examples/skychime-events.json review/take-01 \
  --frames final60 --compare final120 --sources source-plates --stills references
```

Open the new directory's `index.html`. The first command plans windows without
counting them as inspected. The second reads only the union of those windows.
Each media option is independent except that comparison and source playback
require `--frames`. All ranges are zero-based and end-exclusive.

* Use `frame-NNNNNN.png` with six absolute digits, 8-bit RGB or RGBA. For
  `--sources`, put each sequence under its source ID. The viewer pairs the
  exposed original with the final picture. It offers nominal 1× and ¼× playback,
  a scrubber and consecutive frames. Browser cadence depends on decoding and
  display speed. The preview has no audio.
* The optional `--stills` folder contains `frame-NNNNNN.jpg` reference sheets
  named for the event's primary frame. These contribute zero inspected frames.
* Supply an independent sequence for `--compare`. The command returns 1 on a
  shared-time RGBA mismatch and keeps the evidence. It also measures adjacent
  changes, luma pulses and repeats at **each** rate, including intermediate
  frames. Pulse history resets at intentional edits and sampling gaps.
  Holds and identical shared samples are observations. Review motion and
  appearance separately. For a fixed pulse limit on uncut footage, use
  `direct check-vfx`.
* `report.json` records the midpoint baseline, merged plan, gaps, inspected
  intervals, exact sample times, SHA-256 pins and pending reviews. A missing
  or changed required input stops publication. Unmapped shots can still be
  inspected on the edit clock. The report identifies them when reading frames.

## Record the exposure and edit clocks

Use integer edit ticks, an integer or rational-string `fps`, and optionally
`compare_fps` at an integer multiple of that rate. Shots in order must
cover one contiguous edit. Each segment runs from the previous boundary
through the tick before `until`. The default join is an intentional edit.
Use `"join":"continuous"` at a speed change on the same camera and source.
For a hold, set `stop` equal to `first`. For forward playback the displayed
source index is the floor of the linear interpolation from `first` to `stop`.
Split a nonlinear retime at each slope change. Reverse playback is unsupported.

```json
{
  "ticks_per_second": 240, "fps": 60, "compare_fps": 120,
  "shots": [{
    "id": "orbit", "start": 6640, "end": 6800,
    "segments": [
      {"source": "turn", "camera": "arc", "first": 65, "stop": 100, "until": 6800}
    ]
  }],
  "exposures": [
    {"source": "turn", "frame": 65, "character": "lead", "part": "head", "cel": "rear"},
    {"source": "turn", "frame": 76, "character": "lead", "part": "head", "cel": "profile"}
  ],
  "cues": [
    {"tick": 6796, "kind": "flash", "effect": "scene", "note": "Inspect the face"}
  ]
}
```

For an existing `direct motion` or `direct sakuga` take, replace that
source's manual exposures with a pinned report, for example
`"takes":{"turn":{"report":"turn/report.json","sha256":"…"}}`.
Use the full 64-digit digest. The take's frame numbers are the source indices.
The tool extracts per-bone cel or drawing IDs into `exposures.json` and verifies
sampled source PNGs against the native report when `--sources` is supplied.

For a custom renderer, record increasing source-frame keys for each
character and part. Use a null cel for disappearance, followed by the
returning cel on reentry. Edit cues accept `contact`, `reentry`, `speed`,
`flash`, `title`, `subtitle`, `hold`, `edit`, `costume`, `motion`, `sound`,
`takeoff` or `landing`. Add `character`, `part`, `until` and an effect origin
of `scene`, `lens` or `transition` as needed.

The primary event sample is the first display time on or after the event.
The planner keeps each shot midpoint and adds the event plus 0.2 seconds on
either side, rounded up to whole samples. The second clock uses the same
time interval, clipped at the edit bounds. Its first event sample can precede
the first shared sample. Check `displayed` for skipped exposures.

In C10, source 76 lands at tick 46832/7 and first appears at frame 1673.
Both characters receive review entries. The red and blue inserts start at
1538 and 1615. The 60 fps plan covers 1,469 of 3,600 frames, including the
672 original midpoint samples. The other 2,131 frames remain outside the plan.

## Check projected movement and protected areas

A separate `direct cut-report --checks checks.json --out review/blocking`
can inspect a pinned `direct world` report before rendering. Provide the same
clock and replace the digest below. Remove optional sections when those
inputs are unavailable.

```json
{
  "cut": "flight", "fps": 60, "start": 0, "endExclusive": 100,
  "blocking": {
    "report": "world/report.json", "sha256": "…",
    "tracks": {
      "head": {"direction": "right", "min_scale": 1.1,
        "views": {"front": {"yaw": 0, "pitch": 0, "radius": 25},
                  "profile": {"yaw": 90, "pitch": 0, "radius": 25}}},
      "bell": {"direction": "left", "tolerance_px": 1}
    },
    "near_to_far": ["head", "bell"],
    "most_to_least_travel": ["head", "bell"],
    "pairs": {
      "shoulders": {"root": "left", "tip": "right", "reference_m": 0.4, "tolerance_m": 0.01},
      "hair": {"root": "root", "tip": "tip", "min_motion_m": 0.003}
    }
  },
  "occlusion": {
    "eyes": {"protected": "eyes", "foreground": "glare", "kind": "lens", "threshold": 12}
  }
}
```

Track and pair endpoints are world node IDs. Specify available art as
angular cones in the node's local coordinates, with forward +Z, positive
yaw toward +X and pitch toward +Y, in degrees. Missing angles, offscreen
origins and depth order are measured per frame. Direction and travel use
net horizontal displacement. Magnification uses focal length divided by
depth at the endpoints. Pair lengths in metres, projected pixel lengths
and total tip travel in the root's local space are separate measurements.
These checks use the supplied view inventory and node transforms. They
cannot verify drawn silhouettes or infer newly exposed details.

For occlusion, supply two registered 8-bit grayscale PNG directories for
every frame in the cut. Both masks use values above the threshold.
Choose `scene`, `lens`, `transition`, `costume` or `character`. The report
lists intersections with pixels, fraction of protected area and bounding
box. Empty protected masks are listed separately. Confirm visibility and
artistic intent in the composite.
