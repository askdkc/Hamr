# Project-local C++ and Metal scenes and effects

For new custom work on Apple silicon, create a small project for the shot
after the artwork and review prerequisites. The agent writes the specific
scene or effect directly in the project. The initial light is a diagnostic.
Use Apple clang with the macOS SDK. Multi-frame previews also need FFmpeg
with libx264rgb. No Blender process is needed for this step.

```sh
astrally direct sandbox init shots/rain
# Edit the generated sources and job.json, then review the code.
astrally direct sandbox run shots/rain takes/rain-01 --trust-source
# For a compositing pass over existing frames
astrally direct sandbox run shots/rain takes/rain-02 --plates plates --trust-source
```

The sandbox is a separate project and process. **Native code runs with your
account permissions.** Only run sources you have reviewed and trust.
World files cannot request native execution.

- Set width, height, integer fps, absolute start frame, count and Gaussian
  sigma in pixels in `job.json`. Defaults are 960 × 540, 24 fps, frame 0,
  one frame and 6 pixels. Inputs are matching `frame-000000.png` files
  numbered from start. Use the agreed frame rate and dimensions.
- `scene.cpp` sets 128 float4 uniforms per frame. `scene.metal` reads them
  at buffer 0. The sample uses the first vector for width, height, time in
  seconds and plate presence. The second sets light position and bloom.
- Edit `passes.mm` to add simulation, render or compute passes. The supplied
  graph runs two compute kernels around an MPS Gaussian blur, with private
  RGBA16F intermediates, shared input and output and up to three commands
  in flight. `host.mm` provides device, pipeline and dispatch helpers.
- Each run snapshots sources and settings in a new take, builds once for
  the sequence and writes RGBA PNGs. For multiple frames it also writes a
  lossless RGB H.264 preview without alpha or audio. `report.json` records
  hashes, device and GPU timings. Allow temporary disk space for raw RGBA
  output and any input plates at four bytes per pixel each.

Use the [step comparison](WorldHarness.md#step-comparison) at start / fps
for a pinned reference. Inspect the entire clip when there is motion.
These technical previews do not confer world or character approval.

For [Japanimation frame assembly](../.agents/skills/japanimation-workflow/references/shutter.md),
use `astrally direct smooth FRAMES NEW_TAKE --edit cut.json --shutter 90` after checking clean
artwork. Install the optional `motion` extra for OpenCV preprocessing. On macOS the default
`--shutter-backend auto` uses Apple Clang and Metal for bidirectional optical flow and
full-resolution exposure, recording a CPU fallback if initialization fails. Use
`--shutter-backend metal` to require both GPU passes or `--shutter-backend cpu` for
OpenCV DIS and CPU exposure. The estimators can produce different motion near edges.
In `report.json`, check `execution.tracking` for `metal-pyramid`, `flow_gpu_pairs` and
`flow_gpu_ms` for tracking, and `gpu_frames` and `gpu_ms` for exposure. These GPU
times exclude encoding. The pass also runs before
encoding with `direct sandbox run ... --shutter 90` or `direct finish RUN --shutter 90`.
Those commands default to 0° and keep the original frames. Sandbox previews reset at edit
boundaries and store the processed sequence in `exposed/`. Use the separate smooth command
for protection masks, extra cuts or side-by-side shutter trials.

## Night Shift and C++ 3D Styles templates

These original Metal studies adapt the shot selection and look comparison
workflows of [Night Shift](https://github.com/petergpt/cpp-3d-styles/blob/main/films/night-shift/README.md)
and [C++ 3D Styles](https://github.com/petergpt/cpp-3d-styles). They ship a
procedural mobile as test geometry. No upstream films, audio or style library
are bundled. Both projects default to 144 frames at 24 fps and 640 × 360.

```sh
.venv/bin/python -m astrally.cli direct sandbox init shots/mobile --template night-shift
.venv/bin/python -m astrally.cli direct sandbox init shots/looks --template cpp-3d-styles
# Review each project's native code before running.
.venv/bin/python -m astrally.cli direct sandbox run shots/mobile takes/rough --trust-source
.venv/bin/python -m astrally.cli direct sandbox run shots/mobile takes/detail --shot detail --trust-source
.venv/bin/python -m astrally.cli direct sandbox run shots/mobile takes/still --shot detail --frame 3 --trust-source
.venv/bin/python -m astrally.cli direct sandbox run shots/looks takes/compare --trust-source
```

- Edit the ordered shots in `edit.json`. Each has a unique name, a length
  in frames, a look, starting yaw, horizontal sweep, elevation, distance
  and vertical field of view. Angles use degrees. `scene.cpp` computes
  the camera and animation. Replace the distance field and shading in
  `scene.metal` with the approved subject and style.
- `night-shift` cuts from wide to detail and back. Its editable score uses
  absolute frame cues and the world score voices. The 48 kHz stereo WAV
  preserves earlier note tails when rendering a shot. The preview includes
  AAC audio. Supported score rates are 12, 24, 25, 30, 48, 50 and 60 fps.
- `cpp-3d-styles` repeats the same camera and two-second motion in enamel,
  ink and paper. At the default rate compare frames 8, 56 and 104.
- The initializer lists each shot's zero-based start and frame count.
  By default the job renders its start and count within the edit of up to
  600 frames. Update the job range when changing the edit length.
  `--shot` selects a complete shot. `--frame` selects a zero-based offset
  in that shot or an absolute edit frame when used alone. Both override
  the job range. PNG numbering remains absolute. A single frame produces
  no audio or movie. The report records ranges and the actual selection.

## C++ skeletal animation and Metal skinning

Use this standalone preview after the approved model has a skeleton and
weights. Build [ozz-animation 0.17.0](https://github.com/guillaumeblanc/ozz-animation/tree/0.17.0)
once from the checkout root with Git, Apple clang and CMake 3.30 or newer.
The helper checks the release commit. It installs static libraries under
`build/ozz/sdk`. For a separate SDK set `OZZ_ROOT` to the trusted prefix
containing `include/ozz` and `lib`. Other templates need no ozz installation.

```sh
tools/build-ozz.sh
export OZZ_ROOT="$PWD/build/ozz/sdk"
.venv/bin/python -m astrally.cli direct sandbox init shots/hinge --template ozz
# Inspect the generated native sources before running.
.venv/bin/python -m astrally.cli direct sandbox run shots/hinge takes/hinge-01 --trust-source
```

The diagnostic is a two-joint strip with a weighted bend. For a production
asset, use the approved bind mesh from the [surface pass](SurfaceProduction.md#artwork-to-3d)
and author the rig for that exact vertex order. Start a fresh project.

```sh
.venv/bin/python -m astrally.cli direct sandbox init shots/pose --template ozz \
  --mesh model/surface.mesh.json --rig model/rig.json
```

The project copies both data files. Edit the copies and keep each take.
The example `rig.json` illustrates the `astrally.ozz/1` input.

- Use metres and Z up. Provide one root with parent −1, then its descendants
  in depth-first order. Parent indices are zero based. At most 1024 joints.
- Each joint has a local rest `translation` and optional unit XYZW
  `rotation`. Its optional `keys` use the same absolute local transform
  fields with increasing `time` in seconds between zero and `duration`.
  Unkeyed joints hold their rest pose. Omitted rotations use identity.
- Provide a `weights` row per mesh vertex. Each row contains one to four
  objects such as `{"joint": 0, "weight": 1.0}` with a total weight of one.
  No automatic binding, retargeting, scale tracks or direct FBX import.
- `scene.cpp` builds a single looping clip and skeleton with ozz. It samples
  the absolute frame divided by fps, computes model transforms and multiplies
  by inverse bind matrices. Edit the framing and light uniforms here.
- `skin.mm` queues the joint palette for each frame. The Metal compute pass
  skins positions and normals before the depth-tested geometry pass. The
  shader retains pigment and optical attributes. The camera faces +Y.
  Inspect joint volume, root motion and clipping at maximum displacement.
- Review RGBA PNGs and the RGB preview. The report includes device, joint
  count, skinning path, native library hashes and input hashes. GPU timings
  exclude CPU pose sampling, compilation and export. Follow the shot clock,
  comparison and independent review rules before advancing.

## VFX

Start each CG Movie or JAPANIMATION shot with the
[VFX checklist](../.agents/skills/astrally-cg-production/references/vfx.md).
`astrally docs scene --task "雲間から差す光と水面の飛沫"` suggests passes.
The same per-shot suggestions travel in `scene_skills.vfx` with agent, board,
world and movie handoffs. Confirm them against the art even when no cue matched.
Keep approved projects and delivery fps unchanged.

### Shallow water and atmosphere on Metal

After reviewing the generated sources, run a matched pair on Apple silicon.
The default project covers one second at 640 × 360. Use new directories.

```sh
astrally direct sandbox init shots/coast --template vfx
# Review scene.cpp, scene.metal, passes.mm, host.mm and job.json before running.
astrally direct sandbox run shots/coast takes/coast60 --trust-source
# In shots/coast/job.json double fps, start and count to 120, 0 and 120.
astrally direct sandbox run shots/coast takes/coast120 --trust-source
astrally direct check-vfx takes/coast60 takes/coast120
```

Use the constants in `scene.cpp` to compare individual effects at the same time.
Set gains to zero to isolate a layer. Keep the sun above the horizon and in
front of the camera. The C++ clock evaluates waves, wind and droplets from
absolute time so a seek can reproduce the same frame. The Metal passes use

- **Light and air** — an analytic sky, a moving 3D noise field, cloud ray
  marching, fog with shafts and cloud shadows. `smoke` defaults to zero.
- **Water and particles** — filtered wave normals, Fresnel reflection, sun
  glints, refraction to a shallow bed and an estimate of caustic intensity
  from the area of a refracted beam. Ballistic droplets generate expanding
  rings at their computed impact points. Water uses four samples per pixel.
- **Camera** — source visibility for glare, a lens ghost, a linear RGBA16F
  bright pass, MPS bloom, exposure and tone mapping to an 8-bit preview.

This fixed-camera background study has no plate input or scene depth from
other assets. Match the production camera, geometry and light before use.
Use the shared world for interacting surfaces, fluid simulation, GI and
material scattering. Keep linear EXRs for HDR finishing. For existing
renders and cels, use [finish render](Finishing.md#編集と撮影) with depth,
light and protection masks. Check `bloom`, `rays`, `flare`, `fog`, `focus`,
`motion` and `grade` separately and avoid applying the same effect twice.

### Inspect temporal consistency

Compare a single cut before shutter processing. Use at least three frames
at 60 fps. For sandbox pairs the job limit allows five seconds at 120 fps.
For longer cuts use continuous PNG exports. Keep the seed, camera, sources,
size, sigma and interval fixed. The checker validates the sandbox source and
frame hashes. For Blender or finished shots use the following command.

```sh
astrally direct check-vfx frames60 frames120 --png
```

Supply contiguous 8-bit RGB or RGBA `frame-NNNNNN.png` sequences, with
twice the start and count at 120 fps. PNG mode records sequence fingerprints.
Verify source identity and native rates separately. Compare opaque images
for the luma check. Do not interpolate or duplicate frames to create a pair.

The command compares RGBA at every common timestamp and reports the 60 fps
indices of mismatches. For each rate, it also measures the absolute difference
between each interior frame's luma and the midpoint of its two neighbors.
It reports the highest 16 × 16 tile mean in 8-bit codes, its top-left pixel
and absolute frame, and any repeated luma frames. This includes odd 120 fps
frames. Motion and intentional flashes can raise this value. Inspect the
indicated patch and both neighbors, then play the complete cut at each rate.
Use `--max-pulse N` with a limit chosen for the shot to flag all frames
over that limit. Common-time mismatches or exceeded limits return exit code 1.
Without a limit the luma readings are diagnostic. Review remains pending.

## Ocean wave template

Use the ocean template for a procedural open sea on Apple silicon.
It takes inspiration from [ocean-waves-cpp](https://github.com/nanameru-dev/ocean-waves-cpp)
and uses Astrally's own compute shaders. No external assets or source checkout are required.

```sh
astrally direct sandbox init shots/sea --template ocean
# Review the generated sources before executing them.
astrally direct sandbox run shots/sea takes/sea-01 --trust-source
```

The default study lasts two seconds at 960 × 540 and 24 fps. In `scene.cpp`,
adjust wind (0–1), waveScale (0–1.7), propagation heading, sun azimuth
and elevation, camera height, depression and vertical field of view.
Keep the eye above wave crests. Angles use degrees and distances use metres.
Set the absolute start frame, count, fps, resolution and bloom sigma in
`job.json`. This template generates sea and sky together and rejects plates.

The shader intersects the camera rays with 15 swell components and uses
48 components for surface normals, with distance filtering for short ripples.
It combines Fresnel reflection, crest foam, sun glints and MPS bloom.
Foam trails use an earlier wave phase, so seeking needs no warm-up.
This approximates whitecaps and does not simulate shoreline breaking or spray.

## Interactive preview for authored meshes

Use [Three.js camera preview](AuthoredShots.md#interactive-camera-preview)
and the same pinned Metal recipe for an authored `.astrmesh` sequence.
Custom C++ and Metal sandboxes run their own code and use native previews.

## Matched Metal and Cycles shots

For independently authored characters and local objects, see [authored shots](AuthoredShots.md). Select `astrally direct render` with `--backend metal` for a native triangle sequence or `--backend blender` for a trusted scene.

For a local rig or an animated portrait follow [the character comparison](CharacterComparison.md). It uses `astrally direct character` with a separate input contract and reads evaluated geometry. The environment commands below do not import actors.

Use `astrally direct` for local look development on rocky lake environments.
Astra writes one art brief, examines both renders at the same time and size,
and records an explicit visual decision. Only the chosen renderer receives
the full job. Existing Blender character commands and the
[CPU native lake worker](NativeShot.md) keep their original behaviour.

This route uses the installed Astrally package, Apple clang with C++20 and
Objective-C++, macOS Metal and Metal Performance Shaders (MPS), Blender
with Cycles and compositor nodes, Python with NumPy and Pillow, FFmpeg
with libx264/AAC and ffprobe. The tested combination used Apple M6, clang
21, Blender 5.3.1 and FFmpeg 9.1. No online assets, credentials or generation
services are needed. Local rendering work remains inside a fresh take folder.

## Make and inspect a pair

Run in the project environment. Use a different path for each new brief and take.

```sh
project=output/astrally-direct/dawn-study
astrally direct probe
astrally direct init "$project"
astrally direct schema > "$project/schema.json"
# Edit scene.json before rendering.
take="$project/take-01"
astrally direct mock "$project/scene.json" "$take"
```

The probe runs a real Gaussian impulse test and records the Metal device,
command completion and centre/adjacent values. If Metal access is unavailable,
the native command fails. Run `mock ... --only metal` to inspect the GPU renderer
without launching Blender or `--only cycles` for a Blender-only diagnostic.
A single render has status `isolated`. A failed renderer produces `failed` and
a nonzero exit code. Both cases are ineligible for selection.

Read the locked reference observations in `$take/scene.json`. Inspect
`comparison.png` at native size, Metal on the left, Cycles on the right.
Look through **all** consecutive frames in `metal/` and `cycles/` for shimmer,
changes in silhouette and continuity. The contact sheet contains only the
first, middle and last pairs. To loop the complete mock interval locally,
set the start and fps to the brief values. The example uses 32 and 24.

```sh
ffmpeg -nostdin -v error -n -framerate 24 -start_number 32 \
  -i "$take/metal/frame-%06d.ppm" -framerate 24 -start_number 32 \
  -i "$take/cycles/frame-%06d.png" -filter_complex hstack \
  -an -c:v libx264 -crf 14 -pix_fmt yuv420p "$take/pair.mp4"
```

Read `comparison.json` for the differences in shading, device, frame hashes,
luma range, near-black/white fractions, repeats and sudden frame deltas.
Wall time includes startup and compilation. GPU milliseconds in
`metal/proof.json` cover command execution. Keep timing separate from the
visual decision. A smooth difference curve can also describe a low-detail
blurred image. It gives no automatic approval.

## Record the decision and finish

Astra or the reviewing artist fills a copy of `review-template.json`
after inspecting the actual images. Preserve its comparison hash. Name the
reviewer and give a concrete rationale. For **each** backend, record
`quality`, `reference` and `motion` with a nonempty `observation` and verdict
`pass`, `repair` or `unassessed`. For example, one reference observation
could mention whether the bright path beneath the sun stays visible between
both banks. Do not carry observations across revised frames.

| Decision | Winner | Consequence |
| --- | --- | --- |
| `select` | `metal` or `cycles` | Both fully assessed, every winning axis passes. Locks the review and backend. |
| `hold` | `null` | More evidence is needed. No final render. |
| `abstain` | `null` | No preference claimed. No final render. |
| `revise` | `null` | Diagnose the mismatch, change the brief or renderer, render a fresh pair. |

```sh
cp -n "$take/review-template.json" "$project/assessment-01.json"
# Fill the assessment from the images, including the comparison digest.
astrally direct decide "$take" "$project/assessment-01.json"
# Only after select
astrally direct finish "$take"
astrally direct verify "$take"
```

The command checks the snapshot of the scene, shared packet, source files
under `astrally.direct`, both sets of frames and proof files, editable blend and
sheet against the reviewed manifest. Changes to the source or frozen artifacts
require a new pair. The initial authoring file outside the take stays editable.
`review.json` and `selection.json` lock the visual choice. A deferral is
saved separately. Final output is create-only. A failed take is retained for
diagnosis, so use a fresh run for a retry. There is no fallback to the other
engine. Preserve the independent digest of `receipt.json` in the production
log if auditability matters. Local hashes detect stale files and accidental
mixups. Anyone who can rewrite all records could also recompute those hashes.

`final/` contains the selected source frames, packet, device proof and
`delivery.json`. A Cycles take includes an editable `scene.blend`. Edit the
JSON and produce a new pair to include artistic changes in the comparison.
Blank or corrupt frames, duplicate frames or unusually abrupt jumps stop this
continuous-shot workflow before mux. A motion cut or intentional still
needs a different review policy.

The existing Astrally movie utilities verify a picture-only H.264 MOV,
stereo 48 kHz PCM16 `ambience.wav` and `master.mov` against decoded frame
hashes, samples and timestamps. `preview.mp4` is H.264/AAC for playback.
Its decoded timestamps and counts are checked independently. The RGB source
frames retain the rendering detail before 4:2:0 conversion. Keep those
frames for work requiring RGB precision. A verified output remains a
**candidate** until the decoded result has had an artistic review.

### FFmpeg performance and Apple hardware previews

Direct delivery encodes the lossless intra picture once and copies that
track into the PCM master. Verification still decodes both files and checks
every video frame, audio sample and timestamp. Movie assembly with arbitrary
input shots still rebuilds the timeline and encodes a lossless intra master.

The default playback encoder is multithreaded libx264. On a Mac with a
working VideoToolbox H.264 encoder, select hardware for one invocation with

```sh
ASTRALLY_PREVIEW_ENCODER=h264_videotoolbox .venv/bin/astrally direct finish "$take"
```

The same setting applies to the MP4 from `direct render`, world studio
screenings and prop previews. It leaves lossless masters and RGB sandbox
previews unchanged. Hardware mode uses `-allow_sw 0 -q:v 80` and fails if
the encoder cannot start. Omit the variable to use libx264. Quality values
use different scales across encoders. Check playback and file size on your
own shot before choosing a default.

## Edit the common scene

The versioned `astrally.shore/1` JSON is the supported authoring interface.
`astrally direct schema` prints the allowed fields and bounds. The example
is an original procedural design. The reference is a locked list of textual
art observations. This version performs no image registration, photographic
likeness scoring, mesh import, character animation or external simulation.

* Coordinates use metres, Z up, positive Y toward the horizon, water at Z=0.
  Set camera `eye`, `aim`, `end_eye`, `end_aim` and horizontal FOV in degrees.
  The path uses cubic smoothstep over the full timeline. Camera and aim
  positions are sampled at the absolute frame, even inside a short mock.
* The normalized vector toward the sun, its energy and linear RGB colour,
  sky, fog density per metre, EV exposure and bloom are shared. Both display
  transforms target Standard sRGB. Materials expose rock colour, wetness,
  water colour, roughness, wave amplitude and wind.
* Each of four ridges stores Y, X minimum, X maximum and 41 equally spaced
  nonnegative elevations. Check the outermost camera rays at both ends of
  the dolly. If a strip edge is visible, extend its authored span and
  resample its elevations. Up to 12 rotated boulder envelopes, 8 anchored
  reed clusters and 40 pines define major features. Boulder yaw is in radians.
  The two implementations use different microgeometry inside those bounds.
* Frames are numbered from zero. A slice covers `[mock_start, mock_start +
  mock_count)`. Scene time is `time_origin + frame / fps`. Use 24, 25, 30,
  48, 50 or 60 fps, 3–600 frames, an even raster up to 2,073,600 pixels,
  and a mock raster with identical aspect ratio. Audio starts at sample zero
  of the cut and spans exactly `48000 * frames / fps` samples per channel.
  Seeded stereo ambience uses the wind and water controls. Individual wave
  crests have no synthesized contact events.

## Implementation and fidelity

[scene.py](../src/astrally/direct/scene.py) emits one internal numeric packet
per render interval. Its 128 float4 slots contain camera/time (0–1), light
and look (2–9), ridge spans and elevations (10–54), boulders (55–78),
reeds (79–86), and pines (87–126). Slot 127 is reserved. Between mock and
full render the frame clock, framing, material inputs and anchors stay fixed.
The raster size, bloom radius in pixels and sample count change. Four and
twelve samples per pixel have different meanings for the two integrators.

[host.mm](../src/astrally/direct/host.mm) compiles the bundled
[shore.metal](../src/astrally/direct/shore.metal) at runtime and executes it
directly on the local device. The first kernel computes camera rays, one
reflected ray, directional waves with a Schlick Fresnel term, weathered
stone intersections, layered mist and cutout vegetation. At both four and
twelve rays per pixel, each row and column of the subpixel grid gets one
sample. The pattern stays centred and fixed across frames to reduce shimmer
in reflections. Rendering a frame in isolation uses the same rays.

Waterline shading evaluates the same eroded rock field at Z=0 as the
camera and reflection rays. Contact fades near the vertical limits of
each slab. A deeply submerged rock leaves the opaque water unchanged.
Rocks above the surface can still appear in reflections.

Linear RGBA16Float highlights go through MPSImageGaussianBlur.
The final kernel composites
bloom, converts to sRGB and writes to a shared RGBA8 texture for PPM readback.
The executable takes no scene-supplied shader through the public CLI.

[cycles.py](../src/astrally/direct/cycles.py) builds independent mesh geometry,
material nodes, animated water normals, reed shape keys and Cycles (explicit Metal by default on macOS)
lighting. The compositor uses denoising and glare. The sky has a warm
dawn gradient, and a separate restrained specular light limits the sun path.
In very cool scenes that tint can conflict with the requested palette.
Both routes use approximations for atmospheric scattering, shoreline
contact and water. Neither performs a fluid or botanical simulation.
The editable geometry and view-dependent silhouettes warrant inspection
on each camera change.

For a visual test of rock contact at different depths and guidance on
planning reflected views, see the [Watershed study](https://github.com/askdkc/astrally/blob/master/docs/Watershed.md).

## Recheck locally

```sh
PYTHONPATH="$PWD/src" .venv/bin/python -B -m pytest -q tests/test_direct_*.py
RUN_DIRECT_PAIR=1 RUN_DIRECT_METAL=1 PYTHONPATH="$PWD/src" \
  .venv/bin/python -B -m pytest -q tests/test_direct_host.py tests/test_direct_pair.py
```

The second command requires real Metal/MPS access. It exercises the
installed CLI, actual Cycles and MSL renders, and a native-only seek with
Blender deliberately unavailable. Automated tests leave the visual choice
to an explicit review of rendered evidence.

See [event review](EventReview.md) for retimed cel changes, coverage gaps and independent playback checks at two frame rates.

## Multi-view artwork alignment

For pinned Blender scene, camera, pose and opaque-part comparisons without
screen-space fitting, see [原画と3Dの複数視点照合](CutAlignment.md).

### Reusable unarmed reference motion

`direct reference-motion` stages editable humanoid tracks from authored still-pose references.
The stock clips are `weight-shift` (transfer weight with both feet down),
`lower-and-rise` (lower the body, pause, and rise), and `low-settle`
(ease into a low stance and hold the end pose in the authored take).
They are neutral animation blocking, not reconstructed motion capture or a prop action.
Each profile solves the legs to the bind stance at 120 key samples per second.
The 60 fps default affects output only, not key time or contact positions.

```sh
astrally direct reference-motion shots/lower --profile lower-and-rise
# Inspect the generated native sources before running.
astrally direct sandbox run shots/lower takes/lower --trust-source
```

With no target flags the project includes an 18-joint diagnostic mannequin.
For your own humanoid, supply all three of the existing bind mesh, a fresh
unanimated ozz rig with weights matching its vertices, and a JSON object mapping
semantic roles to target joint indices:

```sh
astrally direct reference-motion shots/human --profile low-settle --fps 60 \
  --mesh model/mesh.json --rig model/bind-rig.json --joint-map model/joint-map.json
```

Use the generated mannequin's `joint-map.json` as the schema example.
The target must be upright, Z-up, facing −Y, in metres, and have the specified
direct parent chains and an ankle above the sole. An incompatible map or
unreachable stance fails rather than stretching the limb. Extra unmapped
joints keep their bind locals. This does not skin an unweighted model or
replace existing animation. The result stores the original target mesh and
validated editable `rig.json` plus `reference-motion.json` with their SHA-256
and contact-check data. Use a fresh output directory for every take.

C++ ozz samples the tracks; Metal skins and renders the target mesh.
The contact check is skeletal ankle position, not boot-mesh contact, balance,
hand support, collision against clothing or props, or live motion fidelity.
Reference-motion projects hold the endpoint when their timeline is extended; other ozz templates keep their original looping behavior.

`ground-transition` is a single empty-handed floorwork take rather than a
collection of separate actions: weight transfer, lowering, hand support,
and extension of both legs into a one-hand plank. A rear step establishes
a split stance before the hand lowers. After the palm is placed the front
foot can move back while the rear toe remains fixed, then the rear foot can
adjust after the other foot lands. The side-biased
review view shows the contact change. Wrist support is a skeletal constraint,
not full hand-mesh collision or cloth contact. Timing is authored between the
still references, not measured.
