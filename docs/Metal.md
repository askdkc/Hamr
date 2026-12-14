# Metal support in Astrally

Run `astrally --json check-env --metal` on Apple silicon. A successful check
requires a Cycles Metal device and a native GPU command that returns correct RGB
statistics. `astrally direct probe` separately tests Metal Performance Shaders.
Neither probe verifies an entire production.

## Device selection

The shared Cycles selector defaults to Metal when available. Set
`ASTRALLY_CYCLES_DEVICE=cpu` for CPU comparisons or `metal` to require the GPU
on auto-selected jobs. Explicit project choices and Metal-only renderers keep
their own policies. New Nocturne briefs use auto selection. Legacy CPU briefs
keep their original setting. Start a fresh comparison if the renderer source
pin changes. Check the recorded device when comparing revisions.

The new native compute paths need Apple silicon, Metal access and the system
Clang compiler. The first use builds a local host in `~/.cache/astrally/metal`
(override with a private `ASTRALLY_METAL_HOME` directory). Pipelines are reused
within one process. Automatic selection falls back to CPU if unavailable.
Small jobs can stay on CPU to avoid startup and dispatch costs.

## Character quality

Use `--device metal` on `astrally board quality` or `astrally board fit` for
strict GPU pixel scoring, `--device cpu` for the reference path or `auto`
for GPU selection at 65,536 pixels per region with CPU fallback. An explicit
Metal request fails if initialization or dispatch fails.

The `quality_masks` kernel counts foreground and shared pixels using the high
bit of each 8-bit sample. Lanes process independent 32-bit words and the
remaining bytes. Only partial counts return to the host. The `fit_moments`
kernel accumulates exact RGB statistics on 8×8 blocks after compositing
RGBA on black. CPU float64 reduction retains the reference tile order.
Image decoding, hashes, projected landmark distances and decisions stay
on the CPU. The standalone report counts pixel checks by backend. The fit
receipt stays portable across devices.

To check parity on Apple silicon, run
`python -m pytest tests/test_character_quality.py tests/test_metal_compute.py -q -rs`
and check that the live GPU tests ran. Compare wall time over the same
fixed captures, including decode and verification. Separate cold startup
from repeated reviews.

## Optional Apple MLX

Install the MLX extra in the Python environment used to launch Astrally on an
Apple silicon Mac. The motion extra supplies OpenCV for shutter preparation.
The existing CLI defaults and CPU reference paths remain available. Requesting
MLX explicitly requires GPU access whenever inference or a kernel runs.

```sh
uv pip install --python .venv/bin/python -e '.[mlx,motion]'
.venv/bin/astrally direct inbetween keys takes/mlx --character lead --fps 24 --backend mlx
# Review the character cels and composite them with the CG passes into composites/.
.venv/bin/astrally direct smooth composites takes/exposed --fps 24 --shutter-backend mlx
```

Prepare transparent character keys and [approved ideal cels](../.agents/skills/japanimation-workflow/references/rife.md)
in `keys/character.json`. Use an opaque, even-sized composite sequence for the second command. Carry the same cuts
or pinned edit into both commands. The MLX interpolator reads the local
`rife-v4.25.rmw` from the `rife-metal` installation on `PATH` or `--model PATH`.
Run `source .venv/bin/activate` to select the fork installed by
`tools/setup-macos.sh` when the Homebrew CLI is also present.
It runs the five refinement scales in process, retains weights for the take
and reuses encoded keys across timesteps. Only the full `hq` tier is supported.
Holds and cuts bypass inference. Transparent keys use separate premultiplied
RGB and alpha predictions. Check the generated frames against the key drawings,
particularly at occlusions and translucent edges. The two engines can place
a sharp edge differently. Use a fresh output folder for each review.

The MLX shutter uses the same Metal functions as the native path. Its report
records synchronized host times in `flow_wall_ms` and `exposure_wall_ms` and
counts dispatches in `flow_gpu_pairs` and `gpu_frames`. The native GPU timestamps
exclude host transfers. Compare wall times when comparing backends.

For Python calls, pass `device="mlx"` to `core.textures.shift_hsv`,
`core.textures.tint_texture`, `core.portrait_qa.trace_distance`,
`production.volume.fuse` or `production.volume.View.project`. Projection returns
float32 preview coordinates. Fit and rasterization retain their float64
projection by default. Silhouette fusion resolves uncertain samples on CPU.
Trace search seeds its distance bound from the closest coarse box on both
GPU paths. It still searches every box that can improve the result and
rechecks possible ties in float64.

The existing `surface hair-cloth --backend metal` solver now uses a C++ sweep
over the fixed batch before projecting contacts on Metal. It counts grid
overlaps for the receipt and rejects disjoint swept boxes before running
the existing triangle tests. The sequential CPU solver retains its original
order because an impulse can change the next candidate.

### MLX measurements on Apple M6

Run `.venv/bin/python tools/benchmark_mlx.py` and, with the local model and
rife-metal installed, `.venv/bin/python tools/benchmark_mlx.py rife`.
The script reports the first call separately, then seven alternating trials
per implementation. The table gives median milliseconds and observed ranges
on Python 3.12.14, NumPy 2.5.5 and MLX 0.32.5. All eight comparisons per case
completed. Timing includes allocation, synchronization and readback. It
excludes input creation, Python startup, persistent context setup and output
checks. RIFE times include loading weights, subprocesses for the native CLI,
PNG I/O and report creation. The first call can include shader compilation.

| Work | Baseline ms | Candidate ms | Median ratio |
| --- | ---: | ---: | ---: |
| One-way search, 32,768 points per curve | CPU 1597.29 (1521–1697) | MLX 0.991 (0.90–1.12) | 1612× |
| Same search against revision a425865, separate run | Prior Metal 1.508 (1.47–1.71) | MLX 0.955 (0.93–1.08) | 1.58× |
| HSV shift, 1080p | CPU 102.03 (92.52–103.21) | MLX 2.19 (2.07–2.28) | 46.6× |
| Texture tint, 1080p | CPU 97.35 (86.07–103.02) | MLX 2.27 (2.21–2.49) | 42.8× |
| Masked exposure, 1080p | CPU 144.62 (132.70–147.32) | MLX 5.50 (2.64–6.75) | 26.3× |
| Projection of one million vertices | CPU 15.80 (15.41–15.90) | MLX 1.24 (1.02–1.45) | 12.7× |
| RIFE, 320×180, 4 pairs, 12 predictions | rife-metal 1368.40 (1237–1423) | MLX 126.61 (83–135) | 10.8× |
| Hair and cloth contact search, 992 anchors and 70 faces | Python 31.32 (30.54–33.92) | C++ 4.78 (4.39–5.74) | 6.56× |
| Eight-view fusion and mesh, 80³ | CPU 106.25 (97–120) | MLX 17.96 (14.77–20.64) | 5.92× |
| Bidirectional flow, 1024×576 | Metal 3.13 (2.96–3.81) | MLX 2.98 (2.78–6.27) | 1.05× |

The timings describe these fixtures only. For example, the revised native
Metal search also took 0.97 ms. The ranges for the two GPU implementations
overlap. Startup can dominate small jobs. The first MLX tracking call took
169 ms in this run. RIFE's subprocess savings depend on shot size and spacing.

Distances, mesh, HSV outputs, contact counts and selected contacts matched
exactly in these trials. Maximum differences were 0.00031 px for projection,
0.000003 px for tracking and one byte level for exposure. On a translating
rectangle, worst-frame mean absolute errors against the known motion were
0.55 levels for rife-metal and 0.14 for MLX. Individual channel differences
between engines reached 225 levels. The test covers translation only.

## Optional OpenCV Metal

The local 5.2.0-dev build exposes Metal through the C++ accelerator API.
`tools/setup-macos.sh` builds the adapter automatically. For an existing
manual installation, set `OPENCV_PREFIX` to its root, such as `$HOME/.local/opencv-metal`.
Run the following in the checkout to build the adapter once or rebuild it
after replacing OpenCV. The command runs CMake with the specified prefix,
verifies a transpose and flip on a Metal device and caches the library.

```sh
prefix=${OPENCV_PREFIX:-"$HOME/.local/astrally/opencv-metal"}
"$prefix/bin/opencv_version" --verbose
.venv/bin/python -m astrally.production.opencv_accel --prefix "$prefix"
.venv/bin/astrally --json check-env --metal
.venv/bin/python tools/benchmark_metal.py opencv
```

Check `opencv_metal` separately from `metal_compute` and `metal_devices`.
A missing adapter leaves the existing CPU paths available. The installed
C++ backend supports flips, transposes and memory copies. Python OpenCV
still handles CPU DIS optical flow, remapping, filters and video diagnostics.

Japanimation uses its own Metal kernels independently of the OpenCV adapter.
For nonzero shutters, `--shutter-backend metal` runs bidirectional patch matching
on a luminance pyramid, subpixel refinement, consistency checks and exposure.
Tracking uses up to 1024 pixels on the long side. The shutter integrates at
output resolution. OpenCV prepares grayscale inputs and checks for flashes.
Explicit cuts, holds and flashes skip the flow dispatch. Compare `flow_gpu_pairs`
with `flow_pairs` in the execution record to verify coverage.

The full distance search computes row distances in parallel, transposes
them with OpenCV Metal, and scans contiguous columns with exact integer
bounds. Across seven warm pairs on a 1920×1080 mask the median fell from
18.51 ms (18.32–18.67) to 1.43 ms (1.26–1.56), a 13× gain from the combined
C++ and Metal path. All squared distances matched.

For 3840×2160 EXIF rotation, Pillow to OpenCV Metal medians were 5.54 to
4.53 ms for RGB and 2.71 to 1.53 ms for grey. At 1920×1080 RGB the same
conversion took 1.15 to 1.47 ms. Automatic upscaling therefore reserves the
adapter for transposed orientations of opaque RGB and grey images of at least
4,194,304 pixels. Explicit Metal selection also allows smaller transforms
above 32,768 pixels. The JSON `orientation` field records the selected path.

## Command coverage

This inventory describes code paths. Only the workloads listed under
verification below were exercised on a GPU for this audit.

| CLI group | GPU work and remaining host work |
| --- | --- |
| build | Cycles studio and portrait rendering, compositor and large texture tints can use Metal. Rig construction, Blender editing and export run on CPU. Explicit groom settings take priority. |
| variants | GLB and VRM material record edits and file writes run on CPU. |
| validate, inspect, list-presets, verify-rig, version | CPU parsing, structural checks and reporting. |
| check-env | Device discovery and optional native compute test. |
| agent, docs, catalog | CPU lookup, documentation and orchestration. Invoked renderers select their own device. |
| blender | See the bundled tool inventory below. |
| world | Cycles Metal scene rendering, GPU compositing and native RGB comparison. Planning, source checks, media extraction and review stay on the host. |
| surface | Native Metal curves, swatches, reflection evaluation, contact projection and XPBD guide motion. Cycles Metal handles renderable materials, garment and fiber studies. Mesh editing, fitting, hair-cloth integration, collision searches, records and video QA still have CPU stages. |
| board | Silhouette fusion, visible RGBA fit statistics, ID decoding, contour measurements, overlays and Cycles captures can use Metal. The CPU resolves uncertain volume samples, extracts surfaces, runs the independent rasterizer and verifies evidence. |
| upscale | Integer SR-LUT inference on Metal or C++ with NEON on arm64. PNG processing runs on CPU. |
| eyes, eye-catalog | Build Metal render recipes on CPU. Rendering those recipes runs through direct. |
| costume | Cycles diagnostic captures, region statistics, edge extraction, nearest-edge search and overlay coloring can use Metal. Pose, topology and clearance checks run on CPU. |
| master, detail | Scene binding, mesh fitting, UV work, verification and trace measurements use Blender or NumPy on CPU. |
| direct | Metal rendering, MPS effects, skinning, exposure and Cycles Metal. Tracking, pose sampling, media assembly and evidence checks have CPU stages. |

The movie and prop render adapters and the production capture worker now use
the shared Cycles selector. The separate standalone `native/hamr-shot` reference
renderer remains CPU-only. The direct lake renderer has its own Metal path.

### Python entry points under `tools/`

| Scripts | Device choice |
| --- | --- |
| `portrait_orbit.py`, `portrait_views.py` | Cycles, denoising and compositing prefer Metal. Use `ASTRALLY_CYCLES_DEVICE=cpu` for a CPU reference. Orbit records the selected device in `cameras.json`. An explicit device argument to the views script takes precedence. |
| `benchmark_metal.py`, `benchmark_portrait.py`, `benchmark_tint.py`, `benchmark_upscale.py` | Exercise native compute, Cycles, tint and upscaling respectively. The CPU comparisons and verification stay independent. |
| `benchmark_variants.py` | Measures full CLI launches, VRM record changes and file comparisons on CPU. |
| `costume_fixture.py`, `costume_structure_fixture.py`, `gym_fitness_master.py` | Construct fixtures and editable Blender data on CPU. The separate costume assessment uses the accelerated mask operations. |
| `japanimation/exposures.py`, `japanimation/inbetween.py` | Audit files and hashes on CPU and run the C++ control sampler. The sampler source is pinned in motion receipts. |

### How the comparisons preserve scores

* The portrait trace search bounds groups of 512 and 32 target points. Metal rejects
  distant groups and identifies possible nearest neighbors. NumPy recomputes
  distances in float64 and checks all possible targets when three or more points may
  tie within the float32 error bound. Ordered strokes and raster contours benefit
  most. Small comparisons stay on CPU. Use `trace_distance(..., device="cpu")`
  for the reference or `device="metal"` to require the GPU search.
* Board fit combines alpha overlap, compositing onto black and 8×8 RGB statistics
  in one dispatch per stripe. Replicated border samples contribute only to SSIM.
  The original tile order, float64 reduction and independent check of every RGBA
  channel remain in place.
* Costume and mechanism checks reuse decoded ID masks across labels. Metal
  computes area, intersection, coordinate sums and both inner edges together.
  The CPU reduces integer sums and retains the existing distance reduction order.

### All 45 bundled Blender tools

| Execution | Tools |
| --- | --- |
| Cycles GPU selection with CPU fallback | render_batch, bake_maps, groom (card atlas) |
| Blender graphics or sequencer, no explicit Metal compute selection | review_shots, vse_edit |
| Scene, node and render setup | camera_frame, composite, gn_builder, turntable, build_pbr_material, toon_setup, decal, smart_material, scene_mood, lightning, precipitation, surface_weather |
| Geometry, rigging and simulation setup | bind_mesh, rigify_build, garment, scatter, terrain, shapekeys, make_lods, splat, apply_stack, auto_retopo, texel_density, uv_pack, sculpt_ops, sim_setup |
| Animation, validation, automation and file operations | check_addon, bake_action, loop_check, retarget, qa_check, rig_check, stress_poses, env_report, kit_check, export_asset, mesh_stats, check_export, batch_process, scene_audit |

Use `astrally blender --list` to check the installed inventory. Scene setup
can affect later GPU rendering without running a Metal kernel itself.

## Verification on Apple M6

Blender 5.3.1 detected the 12-core GPU. Native compute and the MPS impulse
probe passed. A one-frame Cycles lake render completed and its camera and
output checks passed. The movie render and saved guide-cache tests passed.

Run `.venv/bin/python tools/benchmark_metal.py` from the checkout after
`astrally upscale setup`. To omit the model dependency, pass
`ssim contour motion fusion` as arguments. Times below are milliseconds,
shown as median (minimum–maximum) over seven alternating runs per backend
after one warm-up each, with Python 3.12, NumPy 2.5.5 and Pillow 13.0.0.
All timed pairs completed and passed the output checks. Timers include
allocation, transfers, synchronization and host reduction. They exclude
fixture creation, process startup, first compilation, file I/O and validation.

| Timed operation | CPU ms | Metal path ms | Ratio of medians |
| --- | ---: | ---: | ---: |
| One-way contour distance, 2960×4188, 3 px offset | 4403.09 (4329.81–5123.10) | 8.06 (6.47–9.91) | 546× |
| 1024 guides, 16 points, 8 frames | 751.09 (345.30–2109.23) | 6.77 (3.66–14.11) | 111× |
| RGB SSIM, 1920×1080 | 115.54 (111.33–125.23) | 4.11 (3.74–4.76) | 28.1× |
| Eight-view silhouette fusion and mesh, 80³ | 318.48 (282.04–353.67) | 39.95 (24.52–48.31) | 7.97× |
| RGB 4× inference, 1920×1080 input | 45.95 (42.98–63.36) | 18.01 (11.21–23.89) | 2.55× |

The 546× result covers one direction of the edge-distance calculation on a
padded, thresholded copy of the eye atlas. It combines a bounded local search
with GPU parallelism. Distant matches use a full search. Before the optional OpenCV bridge, an exploratory
2160×3840 test with edges wrapped across the canvas reached 45×. The full
comparison also reads files, extracts edges and computes other metrics.
The ratios vary with data, machine load and cache state, especially for
motion. They do not predict a whole-render or whole-tool speedup.

RGB pixels, SSIM scores, edge distances and the benchmark mesh matched
exactly. Guide motion uses float32 on Metal and float64 on CPU. The largest
coordinate difference on the timed motion fixture was 0.52 micrometres.
Longer or more tightly curled guides can diverge more. Use `--device cpu`
for reference motion. Inference compares against the existing optimized
C++ code. The older [upscale measurements](Upscale.md) used a different
Python baseline.

### Portrait and mask benchmarks on Apple M6

Run `.venv/bin/python tools/benchmark_metal.py trace trace-report fit masks`
without other benchmarks running. The following medians use the same warm-up
and seven alternating trials described above. Each timed pair matched exactly.
The trace inputs are synthetic. The image tests use the eye atlas. All include
the host work inside the measured function and exclude image file I/O.

| Operation | CPU ms | Metal path ms | Speedup |
| --- | ---: | ---: | ---: |
| One-way nearest distance between two 32,768-point curves | 1733.29 | 1.65 | 1049× |
| Full trace report including sampling 512 segments, both directions and statistics | 3997.51 | 5.37 | 744× |
| 1920×1080 initial RGBA fit score | 110.92 | 4.58 | 24.2× |
| 1920×1080 emission ID decoding | 19.80 | 0.92 | 21.4× |
| 1920×1080 diagnostic overlay pixels | 61.71 | 1.31 | 47.0× |
| 1920×1080 silhouette IoU, centroid and symmetric Chamfer distance | 228.45 | 5.09 | 44.9× |

The full report compared 33,349 trace samples with 31,788 pixel centers.
The CPU took 3179–4836 ms and the Metal path took 4.60–6.07 ms. The speedup
combines spatial pruning with GPU parallelism. It depends on the number and
distribution of points. Neither trace test includes rendering a portrait.

The previous automatic path already accelerated parts of fit and contour
comparison. Using the same 1080p inputs and comparing against revision
`e78d3e7`, automatic initial fit went from 22.52 to 4.22 ms (5.34×).
The public `compare` call including decoding both PNGs went from 24.06 to
10.84 ms (2.22×).

In a separate Blender 5.3.1 check, one eight-view run of `portrait_orbit.py`
on a saved Camellia V2 portrait took 18.92 s with two CPU threads and 9.80 s
with Metal at 384×384 and five samples. The script timer includes the first
render and PNG writes. The cameras matched across all eight views. Cycles
pixels varied slightly (minimum RGB SSIM 0.99919). GPU startup can outweigh
the savings for a single small render.
