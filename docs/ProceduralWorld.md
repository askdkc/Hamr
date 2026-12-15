# Procedural worlds

World v2 turns an editable JSON recipe into a reproducible scene. Edit the recipe,
recompile into the same build directory and give each new take a fresh path.
The browser, Python queries, native trajectory checks and Cycles use the compiled
meshes and instance records. The saved Blender file is an editable snapshot at
the first requested time. Changes in Blender do not update the recipe.

These commands produce **technical previews**. Keep reviewed art, rigs, material
masters and pinned original video in their existing production workflows.
World v2 cannot grant GO, create an approval receipt or replace a World v1
review. See [World Harness](WorldHarness.md) and [component routing](3D-CREATION-WORKFLOW.md).

## First pass

Use the installed CLI or activate the checkout's virtual environment. The viewer
uses the same pinned Three.js release as [direct preview](AuthoredShots.md).
Install it once or supply the package folder with `--three`.

```sh
npm install --prefix build/preview --ignore-scripts --no-audit --no-fund three@0.187.0
astrally world generate examples/procedural/station.json --plan
astrally world generate examples/procedural/station.json --coarse --out build/station
astrally world explore build/station --backend webgpu --out build/blockout.html
astrally world simulate build/station --hz 240
astrally world query build/station --time 0.75 --id train/coach/0
astrally world inspect build/station --all-views --times 0 1.725 --out build/blockout
```

Open the HTML locally. Drag to look around, walk with WASD, use Q/E for height,
hold Shift to move faster and use the wheel for lens changes. Click geometry to
read its ID. Space toggles playback, R returns to the shot camera and H hides
controls. Try `--backend webgl` for CPU transform evaluation with WebGL drawing.
The file embeds runtime and cell bytes for offline use. The viewer decodes cells
near the camera, evicts distant instances and switches available meshes to lower
detail beyond 45 m. This limits active GPU data. The HTML still holds the full
prototype collection and base64 buffers.

Review the blockout before rebuilding. Check the approach, reverse, occluded
edges and close contacts. Try a time and position outside the shot plan. Save
the explorer's **Copy view** JSON as `view.json` to recapture that observation.
A copied view can be used without altering the authored cameras.

```sh
astrally world generate examples/procedural/station.json --out build/station
astrally world explore build/station --out build/station.html
astrally world inspect build/station --view view.json --out build/alternate
astrally world inspect build/station --all-views --out build/check-01
astrally world render build/station --backend cycles-metal --camera main \
  --width 1280 --height 720 --fps 24 --samples 16 --shutter 0.5 --subsamples 4 \
  --out build/take-01
```

Use Blender with Cycles and FFmpeg with ffprobe. Select `--backend cycles-cpu`
explicitly on other hosts. Metal jobs verify GPU path tracing in the worker log.
The render saves the scene, captured PNGs, camera matrices, sample times, master
WAV and verified `film.mov`. The default single sample freezes motion. Multiple
samples integrate scene-linear values across a shutter specified in frames.
Exposure times clamp to the world interval. Frame i samples i / fps for 24, 30,
60 or 120 fps. The timeline starts at zero. The final partial frame gets silence
after the world ends. Use `--frames` for a shorter prefix. Stereo cues use
distance attenuation and camera-relative pan at 48 kHz. Only the original station recipe
includes sound cues. All four cinema studies have a spatial mix.

## Atlas background reconstruction

Use a static copy of the set to check what a camera move reveals. Freeze the
actors, particles, moving lights and reflections or isolate them in other passes.
Choose a difficult frame in advance, such as the first view past a pillar.
For a compiled set with at least nine frames, run

```sh
astrally world render build/set --plates --camera main --fps 24 --out build/plates
astrally world check-take build/set build/plates
astrally direct atlas build/plates build/review --views 4 --holdout 4
```

After checking the plates, you can run the same reconstruction through
[Astrally MCP](../.agents/skills/astra-workflows/references/mcp.md).
Call `astrally_atlas` with the following arguments, using a fresh output directory.

```json
{"layout":"build/plates","views":4,"holdout":[4],"out":"build/review-01"}
```

Omit `out` to evaluate the same frames in memory without writing files.
The summary includes the reserved frames, the frame with the lowest measured
coverage and the number of unmeasured frames. Check extra points separately.

`--plates` works without a character proxy. Existing `--hybrid` jobs and the
[Blender exporter](JAPANIMATION-WORKFLOW.md#1カットを試写する) also write the
calibration. Re-export legacy plates for this check. Each projection maps a
world point to top-down pixel coordinates and camera-axis depth in scene units.
Divide the first two components by depth only for perspective cameras.
For fog, re-export any plates whose depth pass contains holes on opaque surfaces.
With volume-only mesh objects or volume objects the exporter keeps the foggy
beauty PNG and multilayer EXR, then hides those objects for a single-sample
surface pass at the same camera pose. The NPY used for reconstruction comes
from that pass. Look for `calibration.depth_source` set to `surface`. This
does not separate volumes in the world shader or mixed surface/volume materials.
The command checks the recorded PNG and NPY hashes. Use `check-take` to verify
the procedural scene, camera, EXR and movie independently.

The selector implements [Atlas, Appendix E.1, equations E1–E3](https://arxiv.org/pdf/2612.12474).
It substitutes rendered depth for predicted depth and confidence. A surface
sample must project inside the other camera and agree in inverse depth within
5%. The first source maximizes average two-way overlap. Later sources improve
coverage while sharing at least 20% in both directions with a selected view.
Selection stops at the requested count or when no connected view remains.
Repeat `--holdout` for additional absolute frame numbers. Reserved frames never
participate in selection or reconstruction. On long shots the tool samples up
to 128 evenly spaced candidates. Every frame still gets a review.

Astrally then checks the outer two rows and columns of the selection grid.
If any connected candidate has less than half of those surface samples in
the field of view of its best independent source, Atlas tries up to four
single-camera swaps. It balances mean directed overlap with the worst border
coverage and keeps the connected set only if that worst coverage improves.
The source count stays fixed. The MCP response and report list the greedy
choice in `initial_selection` and the cameras actually used in `selected`.
The reserved frames stay excluded throughout.

Astrally uses local point projection for the preview. It runs without Atlas
weights or network access and cannot infer unseen surfaces. Selection and review
sample grids up to 96 and 640 pixels on the long edge respectively.

- Import `world.ply` as a colored point cloud in the source coordinate system.
  Each vertex retains its source frame. Use it to inspect surfaces alongside
  the editable scene. Sky and clipped depths contribute no points.
- Compare `projection/` to the rendered plates. Each camera excludes its own
  points and sky rays. Subpixel footprints preserve fractional movement.
  Nearby views carry more weight and a source fades down as the camera
  approaches its own excluded frame. A weighted median selects an observed
  depth. At uncertain silhouettes, Atlas projects that depth back into the
  source cameras to sample antialiased color. Surface support is required
  before a neighboring sky sample can contribute. The color filter limits
  isolated outliers while preserving connected leaf and branch edges.
  Perspective sky
  samples at the Cycles no-hit value rotate with the camera without translating.
  They contribute no vertices or depth matches. The projection keeps
  unsupported pixels transparent. A sole source has no independent view of itself.
- Use `preview/` for playback. It fills small gaps within 1/32 of the long
  edge using a widening neighborhood of original projections. A filled pixel
  never seeds another fill. Nearby sky helps reconstruct a newly exposed
  opening. This can still soften an edge where no camera saw the surface.
  The report counts `sky_pixels`, `extended_pixels` and remaining
  `transparent_pixels`. Neither extension nor sky supplies missing geometry.
  The raw projection drives all depth tests and RGB error measurements.
- In `difference/`, magenta marks missing samples, orange marks depth conflicts,
  and cyan marks points where the target has no surface. Gray shows the largest
  absolute RGB channel error on matching surfaces. Check edges, sampling,
  glass and view-dependent highlights before changing geometry.
- Inspect `report.json` for source IDs, directional overlap, per-frame counts,
  hashes and coverage. Coverage divides depth matches by observed surface
  samples. It excludes sky and is null without a comparison. Review extra
  points separately. Add a connecting camera or repair the shared scene,
  then recapture and compare the same reserved views. Keep the original
  full-rate CG plates for compositing and review the complete camera move.

## Build your own objects

[sections.json](../examples/procedural/sections.json) uses one hollow profile at
three scales and a concave section swept around two corners. The same geometry
is available to the explorer, the renderer, point queries and camera tracking.

```sh
astrally world generate examples/procedural/sections.json --plan
astrally world generate examples/procedural/sections.json -o build/forms
astrally world query build/forms --id ceramic/shape/1
astrally world explore build/forms
astrally world inspect build/forms --all-views --times 0 0.75
astrally world check-take build/forms build/forms/inspect --track ceramic/shape/1@263
```

The new generators accept these fields.

| Type | Geometry |
| --- | --- |
| `geometry.lathe` | Revolve a closed `profile_m` of [radius, height] pairs around local Z. Keep the radius positive for a through-hole or put one closing edge on the axis. `segments` sets angular resolution. Optional `rounding` cuts corners up to three times. It changes the profile dimensions. |
| `geometry.sweep` | Transport a closed XY section `profile_m` along the 3D polyline `points`. The projected `up` vector is the initial section Y direction. Joints follow each bend's bisector. Give a different `up` when the first leg is vertical. |
| `geometry.mesh` | Use a SHA-256 pinned local `source` containing an `astrally.world-mesh/1` packet with planar faces and optional vertex sRGB bytes. Convert vertex pigments to linear RGB. Keep packets needing UV or optical maps in their existing authored workflow. |

Profiles close automatically. Omit a repeated endpoint and redundant collinear
corners. The generator rejects crossed profiles and locally folded bends.
Review distant path segments for intersections. These generators make visual
meshes. Use Sculta for tolerance-controlled solids.

The shared `sites` list has local `position`, positive uniform `scale` and
`yaw_degrees`. Each site becomes `generator/shape/index`, where index starts
at zero. Reordering sites changes that association. The origin and velocity
come from the generator and its parent. The material controls are `color`,
`metal`, `roughness`, `transmission`, `emission` and `smooth`. A packet with
vertex pigments supplies its own colour and cannot also set an emission level.

## Recover a recipe and edit a new revision

```sh
astrally world checkout build/forms -o work/forms-02
# Edit work/forms-02/world.json, then reuse the original geometry cache.
astrally world generate work/forms-02/world.json -o build/forms
```

Add `--revision` and the full SHA-256 printed by an earlier build to recover
that particular source. Checkout writes a fresh directory and leaves the
active build unchanged. It keeps relative asset paths and validates archived
Sculta sources, mesh packets, boards, GO files and their dependencies.
The command returns the recipe path. It picks another name when an asset
already uses `world.json`. Older builds without archived external inputs
need those original files. Recompiling with a different engine may yield
a different revision. Preserve each take beside its matching build if you
need to recheck the earlier render.

For new builds, CLI and MCP object queries use `query.json`, a derived view
of the manifest without mesh arrays. The reader checks its digest and streams
the manifest hash. A missing or stale view falls back to the full manifest.
An ID lookup reads a page of up to 4,096 slot references and the matching
spatial cell. Proximity searches include time-dependent bounds for wind,
rain, schools and rigid bodies. The distance filter measures instance pivots.
Queries verify every block they read. Rendering and `check-take` verify
all cells. Old manifests without a slot index remain readable.

## Resume an interrupted render

Both `world render` and `world inspect` save a receipt for each completed
frame. If the worker stops, repeat the original command with `--resume`.

```sh
astrally world render build/forms -o build/take-01 --fps 24 --samples 16
# Only after interruption
astrally world render build/forms -o build/take-01 --fps 24 --samples 16 --resume
astrally world check-take build/forms build/take-01
```

Keep the original compiled directory and request parameters, Blender version,
device and rendering code. Resume reopens the saved scene, verifies the
completed prefix, and starts at the first unfinished frame. For hybrid
plates it also checks EXR and depth hashes and keeps the original frame
numbers. Unfinished images are moved under `unfinished-*`. An interruption
during exposure restarts that frame. If encoding failed after all images were
saved, resume assembles the movie again. Previously completed takes, changed
inputs and damaged receipts are rejected. Older takes produced without
receipts cannot be resumed. The returned `reused_frames` counts recovered
frames. Timing and peak memory describe the current invocation.

The clock, scheduled poses, exposure times and seeds are deterministic.
Independent Metal renders can still differ numerically. The default
`--denoise auto` uses the selected backend with four or more samples.
`--denoise cpu` keeps path tracing on the selected backend and runs the
denoiser on the CPU. `--denoise off` disables denoising. Resume requires the
same mode. For pixel-level comparisons across separate runs, use
`--backend cycles-cpu` on the same host and compare decoded pixels rather
than file bytes. Blender can include timestamps and output paths in PNGs.

## Cinematic environment studies

The [cinema recipes](../examples/procedural/cinema/) are editable, unapproved
benchmarks. Keep the source images, character designs and GO records in the
local production folder. Do not distribute a user's attestations with examples.

| Recipe | What to inspect |
| --- | --- |
| [Forest cathedral](../examples/procedural/cinema/cathedral.json) | Individual leaded windows, fractured panes, leaf blades, root mounds, thin ivy, changing sun and paved nave |
| [Rain station](../examples/procedural/cinema/station.json) | Continuous car connections, passenger fittings through glass, platform lighting, tactile paving, exterior rain and runoff |
| [School](../examples/procedural/cinema/school.json) | Five shared fish forms with countershading, thin fins, different roll and tail phase, a continuous distribution of 100,000 centres and a moving refractive surface |
| [Animation background](../examples/procedural/cinema/japanimation.json) | Afternoon platform, train, measured Sculta benches and an invisible actor guide under the same camera |

Run a review from the checkout. Use new destinations for each export.

```sh
astrally world generate examples/procedural/cinema/station.json --out build/rain
astrally world explore build/rain
astrally world inspect build/rain --all-views --times 0.25 1 1.5 \
    --width 1280 --height 720 --samples 8 --subsamples 4
astrally world render build/rain --fps 24 --width 640 --height 360 --samples 6
astrally world check-take build/rain build/rain/render --track train/coach/0@0
```

For a production study, pin both `board` and `go` as local `{file, sha256}`
assets in the recipe. A board shot needs a camera of the same name. Compilation
checks GO against the exact digest, validates character reviews, and archives
the board with its pinned images and dependencies. Reload and render verify
the archive. HTML previews exclude the recipe and GO records. Keep the
[artwork review](ImageBoard.md) and [production review](WorldHarness.md) in force.
A technical take never grants release.

`check-take` opens a compiled world and a still or movie directory. It checks
the revision, frame hashes, camera poses, projected aim, shutter samples and
Metal trace count. It verifies decoded movie timing, PCM and frame order against
the saved master and picture. With hybrid plates it rechecks every depth, EXR,
beauty hash and the Blender pin, and recomputes actor projections from
the saved camera matrices. Repeat `--track ID` or `--track ID@VERTEX` to record
a selected pivot or prototype vertex through every saved frame. Pixel positions
use a top-left origin. `in_frustum` is a projection test. A foreground object
can still obscure the point. `scene_pin_checked` is false on older non-hybrid
takes without a Blender digest. The report calls out flat captures and repeated
luminance frames. Inspect intentional holds and playback separately.

## Automatic visual revisions

```sh
astrally world revise scene.json --out build/diagnosis --times 0 1 2
astrally world revise scene.json --out build/reposition --move-occluder branches
```

The first command measures rendered luminance, contrast, clipped pixels and
camera-to-subject visibility. It can change exposure, sky, key power, contrast
or fog. The second also allows one named leaf generator to move sideways if it
obstructs the centre ray. The remaining generators stay pinned. A visibility
warning checks opaque geometry before 80% of the aim distance. An intentional
foreground crossing may trigger it. It cannot judge framing, anatomy, lighting
motivation, material realism or secondary subjects.

The diagnosis frames guide edits. Intermediate times and an extra angle for
single-camera worlds can veto an edit. They do not guide parameter selection.
The journal preserves attempted changes and evidence. The selected revision
cannot acquire a new failure or worsen a previous failure. Repeating the same
command with unchanged inputs resumes a run. Inspect `report.json` even on a
successful exit. `needs_review` leaves unresolved observations open. Three
misses require independent redesign using `reconstruction.json`. Matching the
technical limits cannot grant a blind visual pass.

## Dynamics, contact audio and material controls

Use `physics.body` with `mode` set to `dynamic` or `static` to exchange impulses.
The default `proxy` retains the earlier audit-only semantics. Set `hidden` to
false to display a body. Positions are box centres. The dynamic solver uses
240 Hz steps, swept contacts, tangential friction, restitution, mass and
gravity. The compiler bakes sparse keys. Queries, WebGPU, Cycles and the audio
listener sample these same trajectories. The `simulate --hz` option sets the
audit sampling rate. `solver_hz` identifies the baked step rate. Rotation,
deforming mesh contacts, arbitrary concave colliders and cloth are outside
this box solver. Initial overlaps are reported even when the solver separates
the bodies. The existing guide and garment solvers remain separate.

```json
{
  "version": "astrally.world/2",
  "seed": 19,
  "duration": 2,
  "generators": {
    "block": {
      "type": "physics.body", "mode": "dynamic", "hidden": false,
      "origin": [0, 0, 2], "size_m": [0.4, 0.4, 0.4],
      "mass_kg": 1.2, "restitution": 0.36, "friction": 0.3, "floor_m": 0
    }
  },
  "sounds": [{"kind": "impact", "source": "block", "seconds": 0.14, "frequency": 185}]
}
```

An impact cue starts at each measured collision after its configured start
time. Impulse strength controls gain. The renderer also supports seeded
`breeze` and `current` ambience. Only the offline mix includes sound.
Set `environment.sun_color`, `horizon`, `exposure` in stops and `contrast`
for lighting studies. The primary renderer evaluates procedural microrelief,
local finish and atmosphere with Cycles. Three.js uses the same geometry,
linear colour attributes, clock and sun direction, with approximate lighting
and simpler material response.

## Separate body and clothing diagnostics

When the locked front and the neutral body study share a camera, the two
silhouettes can differ because the coat has thickness. An opt-in diagnostic
uses a shared volume and a removable costume component. Keep the quality plan,
registration, approved artwork and user GO together. Use the plan's exact
camera document. The tool only supports one upright actor with registered
alpha silhouettes. It reports contradictory landmarks and compares all 13
images, including opaque facial close-ups. Native captures come from the
reopened mesh. Diagnostic masks do not substitute for production observations.

```sh
.venv/bin/python tools/fit_layers.py boards/lead/board.lock.json \
    boards/lead/cameras.json work/fit-01
```

The tool returns a nonzero status on a failed fit. Review the eight-view
comparison, mask differences and quality report in that revision. Preserve
the original inputs, including on legacy locks. Follow the independent
[character art gate](ImageBoard.md) before creating any production revision.
Use a new board lock and GO for changed art. Neither a silhouette score nor
a diagnostic model authorizes animation.

## Authoring rules

`astrally world schema` returns `world_v2` beside the World v1 contract. All
authoring keys are validated. The examples give editable dimensions and cameras.

| Input | Meaning |
| --- | --- |
| `seed`, `duration`, `chunk_m` | Per-generator random streams, seconds and rest cell width in metres |
| `origin`, `velocity_m_s`, `parent` | Z-up metric placement and inherited translation. Gravity bodies cannot be parents |
| `environment` | Linear sky RGB, direction toward sun, power, angular speed around Z, fog density and wind |
| `cameras` | World harness lens, target, eased endpoints, f-stop and focus controls |
| `sounds` | Scene node source, onset, duration, tone, rail or rain signal, gain and frequency |
| `architecture.gothic`, `architecture.district` | Pier sections, pointed ribs, traceries, partial glazing, masonry and floor loss, or apartment bays and balconies |
| `transport.station`, `mechanical.train` | Y-axis railway with shared railhead at Z=0. Parent the train to the station for wheel gauge and route checks |
| `solid.sculta` | Pinned local static source, measured XYZ extent, tolerance, linear material and repeated positions. Sculta must pass solid checks |
| `terrain.heightfield`, `ecology.temperate` | Terrain with an optional level footprint, root clearance, rectangular planting exclusion and age-based growth |
| `path.road`, `path.waterway` | Cross-sections swept along editable point lists with mitered bends |
| `surface.weathering` | Targeted material response to moisture and age. No erosion or runoff solver |
| `water.surface`, `particles.rain`, `particles.dust` | Animated vertex waves, wind-drift drops and suspended particles |
| `fauna.school` | Shared fish mesh, swept spacing constraints and coordinated phase motion. No predator response or neighbour steering |
| `physics.body` | Axis-aligned metric proxy with optional gravity and an inelastic floor. Hidden by default |

The compiler keeps a normalized scene graph, versioned recipe snapshots and
content-addressed binary cells. Each instance uses eight little-endian floats
for XYZ, scale, yaw, phase, stable prototype-local index and a reserved value.
An ID like `shoal/fish/42` survives camera changes and spatial repartitioning.
Changing population rules can change which point occupies a numbered slot.
Generator caches include the implementation, seed, inputs and inherited state.
Material weathering is applied after cache lookup. Edited or missing cells fail
verification and can be regenerated. Do not edit the compiled manifest directly.

`world query` reports sampled transforms, velocities, finishes, light and active
cues. `--near X Y Z --radius R` filters instance origins. The read-only MCP tools
`astrally_check` and `astrally_world_query` accept relative project paths. For
example, query with `{"directory":"build/station","seconds":0.75,"object_id":"train/coach/0"}`.
Pass `"seconds":[0,0.25,0.75]` to sample one compiled revision in request order.
The response returns `samples` with a shared revision, wind and `materials`
keyed by object ID. Use up to 16 times. Without an object ID, keep the number
of times multiplied by the per-sample `limit` at or below 160.

## Inspection and revision

`world simulate` checks declared box proxies, their swept motion between ticks,
floor contact and railway registration. Dynamic boxes also exchange impulses. Arbitrary mesh intersections and flow around obstacles remain outside this solver. Run `world simulate build/school --school-sweep metal`
or `--school-sweep cpu` to additionally sample every fish centre on the fixed
clock, including the endpoint. The native kernel reduces trajectories into bounds
without materializing a population per step. Selected GPU lanes are checked
against the render sampler. See [fixed-step timing](https://gafferongames.com/post/fix_your_timestep/).

`astrally world repair scene.json --out build/revision-01` writes a baseline,
then corrects supported floor, gauge and rail-axis errors in a new recipe.
A worse or new detected constraint rejects the candidate. Preserve open defects
such as overlapping proxies or tracks that are too short. Check the report's
`defects` field even when an audit command exits successfully. An empty result
only covers the tested constraints. `flat_frames` flags captured images with
less than five levels of luminance range. Inspect actual captures separately.
Rebuild the affected generator after repeated misses using the independent
review process in [AGENTS.md](../AGENTS.md). The CLI does not launch agents,
score artistic quality or automatically redesign arbitrary geometry.

For character registration use `world render build/japanimation --hybrid`.
This sends hidden body meshes to the existing [JAPANIMATION](JAPANIMATION-WORKFLOW.md)
plate exporter with camera visibility disabled. The layout, EXRs, depth arrays
and projections are inputs for `astrally direct hybrid` with separately approved
transparent character takes. Hybrid depth needs one sample per frame. Check
the proxy shape and contact shadow before using the composite.

## Benchmark record

Run `.venv/bin/python tools/benchmark_procedural.py build/new-worlds` in a
checkout with Three.js, Sculta, Blender, FFmpeg and Apple Metal. Open the resulting
`index.html` for the four viewers, stills, Blender snapshots and playback copies.
The script rechecks decoded frames, audio samples and plate hashes. The browser
uses approximate lighting. Compare it to the saved Cycles frames separately.

On a 32 GiB Apple M6 with Blender 5.3.1, each measured run captured three
cameras at 0 and 1.725 seconds, 576 × 324 at six samples, then 48 frames of
384 × 216 at four samples and 24 fps. Movie times include assembly and verification.
The last column is the larger of the two Blender process peaks from Darwin
`time -l`. It excludes other processes and does not isolate GPU allocations.
The first cathedral job includes a cold start. These measurements describe
one run, with no extrapolation to final resolution.

| Editable recipe | Saved revision prefix | Instances | Build | Six stills | Movie | Peak footprint |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Cathedral](../examples/procedural/cathedral.json) | bdb3f2cacf86 | 2,021 | 0.095 s | 54.62 s | 74.28 s | 8.08 GiB |
| [Station](../examples/procedural/station.json) | 9b2ea09b61d2 | 27,347 | 0.093 s | 9.97 s | 60.79 s | 8.13 GiB |
| [School](../examples/procedural/school.json) | 6c1b3c42128b | 102,502 | 0.497 s | 13.50 s | 73.61 s | 8.12 GiB |
| [Animation background](../examples/procedural/japanimation.json) | 53fb3917925c | 1,360 | 0.086 s | 9.29 s | 14.94 s | 8.89 GiB |

All four movies decoded to 48 unique frames and 96,000 stereo sample pairs.
The 100,000-fish sweep at 240 Hz took 2.294 s on CPU, 0.915 s with a cold native
build and 0.028 s with the native host cached. Maximum difference across all
per-instance centre bounds was 0.000000954 m. Browser GPU transforms also
agreed within 0.000001 on an earlier detailed revision at 0.837 s. Rebuilding
after a compiler or runtime change gives a new revision hash.

### Original technical pass findings

- The cathedral reverse camera now clears the trees. Foliage still looks faceted,
  and missing rectangular panes need fractured edges, richer carving and weathering.
- The station gained longer approaches, a framed cab, nearby buildings and wet
  reflections. Rain reads weakly and the train windows have no interior.
- Side views separate individual fish. Close views need eyes, tail deformation
  and more varied schooling. Water shadow transmission is an approximation.
- The animation layout has 48 sets of depth and proxy data. The background,
  proxy reflections and shadows need review against approved character cels.
  No approved character drawings were supplied for this benchmark.

### Construction references

The rules use [Gothic architectural features](https://www.vam.ac.uk/articles/the-gothic-style-an-introduction),
[railway bogie structure](http://www.railway-technical.com/trains/rolling-stock-index-l/bogies.html),
[road crown and cross slope](https://dirtandgravel.psu.edu/wp-content/uploads/2022/06/TB_Crown_and_Cross_Slope.pdf),
[channel sections](https://eros.usgs.gov/doi-remote-sensing-activities/2014/usgs/stream-channel-geomorphologic-characteristics),
[wave synthesis](https://developer.nvidia.com/gpugems/gpugems/part-i-natural-effects/chapter-1-effective-water-simulation-physical-models)
and [school observations](https://academic.oup.com/icesjms/article/64/5/963/642736)
as references for simplified construction. Use the recipes as artistic controls. They have no engineering certification.
