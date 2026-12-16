# Installing Astrally

Astra uses Astrally to build editable 3D scenes and compare renders with approved artwork.

**Start with Python 3.10 or newer.** The base CLI can validate specifications,
inspect assets and prepare an agent handoff without Blender, a GPU, model
downloads or a manual build. Install the tools for the work you plan to do.

| What you want to do | What to add |
| --- | --- |
| Set up the Apple silicon production tools | [Blender, FFmpeg, MLX and both Metal forks](#setup-on-apple-silicon) |
| Build an avatar or render a Blender scene | [Blender](#blender-scenes-and-avatars) |
| Read reference video or export a movie | [FFmpeg and ffprobe](#video-and-audio) |
| Render directly on an Apple GPU | [Apple Clang and the macOS SDK](#apple-silicon-and-metal) |
| Apply motion blur or run MLX kernels | [Python extras for OpenCV and MLX](#motion-and-mlx) |
| Generate intermediate frames or upscale stills | [RIFE or SR-LUT weights](#model-downloads) |
| Use Metal-accelerated OpenCV operations | [OpenCV 5 fork and Astrally bridge](#metal-ready-opencv-on-apple-silicon) |
| Preview skeletal motion, export a web preview or calibrate silk | [Workflow-specific tools and data](#other-optional-tools-and-builds) |

## Setup on Apple silicon

For Blender, video and both Metal forks, start in a native arm64 terminal
on macOS 13+ with [Homebrew](https://brew.sh/) and Xcode 15.3+ installed.
Open Xcode once and install its Metal Toolchain. The RIFE build needs
Swift 5.10+, `metal` and `metallib`. For the CLI alone on macOS or Linux, [skip to the Python install](#install-the-cli).

```sh
git clone https://github.com/askdkc/astrally.git
cd astrally
./tools/setup-macos.sh
source .venv/bin/activate
```

Already cloned Astrally? Run the last two commands from the checkout root.
Use `./tools/setup-macos.sh --extras` to include skeletal animation, offline
web previews and still-image upscaling. In a new terminal, just activate
`.venv` again. Use `uv pip install` for further Python packages in this environment.

| Component | What the setup script installs or builds |
| --- | --- |
| [Homebrew packages](../Brewfile) | Git, uv, Rust, the Codex CLI, CMake, FFmpeg with ffprobe, and [Blender](https://www.blender.org/download/) 4.2+ if missing. Set `BLENDER_PATH` first for a custom installation. |
| [Astrally](../pyproject.toml) | Editable install with `mcp`, `mlx` and `motion` in `.venv`. New environments use Python 3.12. |
| [Sculta](Sculta.md) | Compiles the [pinned Rust CLI](https://github.com/askdkc/sculta/commit/5c9532661bc06e1f3b8e408913842601b3bd743a) into `.venv/bin` for models and assemblies. |
| [askdkc/opencv](https://github.com/askdkc/opencv/tree/metal-accel) · `metal-accel` · [7de5a69](https://github.com/askdkc/opencv/commit/7de5a69b0bd27b8b76d42f7582691cb972973a05) | OpenCV 5 core with Metal flip and transpose, plus the Astrally bridge for orientation and contour matching. The Python `cv2` wheel handles preprocessing. |
| [askdkc/rife-metal](https://github.com/askdkc/rife-metal) · `main` · [5b57f56](https://github.com/askdkc/rife-metal/commit/5b57f56b36377d048f13ea1b4ed724a90c03feac) | Swift CLI and Metal shaders for frame interpolation. The fork also supports batch and ProRes output. Both the CLI and MLX use the bundled RIFE v4.25 weights. |
| `--extras` | [ozz-animation 0.17.0](https://github.com/guillaumeblanc/ozz-animation/tree/0.17.0) for the C++ pose sampler, Node.js and [Three.js 0.187.0](https://github.com/mrdoob/three.js) for previews, and [SR-LUT weights](#sr-lut-still-image-upscaling) for the CPU upscaler. |

[The script](../tools/setup-macos.sh) uses Xcode from `/Applications/Xcode.app`
when available. Set `DEVELOPER_DIR` to select another Xcode. At the first
Blender prompt, choose `i` for an existing bridge or `s` for local jobs.
[Interactive MCP and add-ons](#blender-scenes-and-avatars) are optional.

Setup links `~/.local/bin/astrally` to the checkout if that name is free.
Keep the checkout in place and add `~/.local/bin` to your PATH.
Run `astrally` in any project to open Codex with that folder as the MCP root.
Use `astrally --help` for the command list.

### Verify the installation

```sh
command -v rife-metal
astrally --json check-env --metal
astrally direct probe
```

Look for `.venv/bin/rife-metal`, a Cycles GPU in `metal_devices`, device names
in `metal_compute` and `opencv_metal`, and `"mps": true`. Setup also generates
one intermediate frame with each backend from the fork's test images.
Inspect the binary and model paths in `build/rife-check.*/{metal,mlx}/report.json`.
See [Metal measurements](Metal.md) for results by workload.

### Install dependencies separately

To manage packages and source checkouts yourself, the following commands
prepare the same three revisions for the script. Run them once from a fresh
Astrally checkout with Homebrew Git on `PATH`. Skip the cask if Blender is
already installed.

```sh
brew install git uv cmake ffmpeg rust
command -v codex || brew install --cask codex
brew install --cask blender
git clone --depth 1 --revision=5c9532661bc06e1f3b8e408913842601b3bd743a \
  https://github.com/askdkc/sculta.git build/sculta
git clone --depth 1 --revision=7de5a69b0bd27b8b76d42f7582691cb972973a05 \
  https://github.com/askdkc/opencv.git build/opencv-src
git clone --depth 1 --revision=5b57f56b36377d048f13ea1b4ed724a90c03feac \
  https://github.com/askdkc/rife-metal.git build/rife-metal
./tools/setup-macos.sh --skip-brew
source .venv/bin/activate
```

`--skip-brew` still clones missing forks and builds all three. Add `brew install node`
before combining it with `--extras`. Reruns reuse clean, matching checkouts.
If a checkout has edits or a different commit, move it aside before retrying.
The OpenCV install prefix defaults to `~/.local/astrally/opencv-metal` and
can be changed with `OPENCV_PREFIX`. Keep the library there for the cached bridge.

## Install the CLI

Use a terminal on macOS or Linux with Python 3.10+, `venv` and pip.
Use Git to download the repository. If you already have the checkout,
start in its root directory and skip the first two commands.

```sh
git clone https://github.com/askdkc/astrally.git
cd astrally
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
astrally version
astrally validate examples/minimal.yaml
```

The last command should print `Spec is valid`. Pip installs NumPy, Pillow,
PyYAML, Click, Pydantic and Rich from [pyproject.toml](../pyproject.toml).
Use `source .venv/bin/activate` again in each new terminal. The commands
below assume that environment is active and you are in the checkout root.

If your system Python is too old, [uv](https://docs.astral.sh/uv/) can
create the environment with `uv venv --python 3.12 --seed` in place of
`python3 -m venv .venv`. For development, install with
`python -m pip install -e '.[dev]'`.

For [Astra MCP](../.agents/skills/astra-workflows/references/mcp.md), run
`python -m pip install -e '.[mcp]'` and run `astrally` in your project folder with
the Codex CLI on PATH. For CLI use alone, ask Astra to “Run `astrally agent context`,
then create a moonlit harbor artboard for my approval.”

To use a checkout alongside a packaged release, launch Codex from the project
with `/path/to/astrally/.venv/bin/astrally`. Other MCP clients can start that
same executable with `mcp --root /absolute/project/path` over stdio. Restart
the server after updating the checkout. Call `astrally_plan` with `{}` to
check the workflow catalog. For the eight-view anime character worksheet,
modeling steps and full production prompt, call `astrally_japanimation` with
`{"plan":["character-modeling"]}`. Give the production AI the complete
`character_prompt` for each character. Clients without resource support can use
`astrally_context` to read the complete briefing in pages.

## Blender scenes and avatars

Install [Blender](https://www.blender.org/download/) 4.2 or newer. The
[macOS walkthrough](macOS.md) was tested with Blender 5.3.1. Astrally
looks for `blender` on `PATH` and in the standard macOS Applications folders.
For another location, set `BLENDER_PATH` to the executable or macOS app bundle.

```sh
astrally check-env
astrally build examples/minimal.yaml --format blend
```

The example writes `output/quick_avatar.blend`. Blender supplies its own
`bpy`. The built-in avatar needs no external base mesh or add-on. Install
the [VRM add-on](https://vrm-addon-for-blender.info/en-us/) for VRM import
or custom-base VRM export, and MB-Lab only for `--base mblab`.

Astrally bundles [blender-skills](../.agents/skills/blender-core/UPSTREAM.md)
and the [character workflow](../.agents/skills/blender-character-workflow/UPSTREAM.md).
For interactive control, choose one bridge per scene. Prefer
[Rust Blender MCP](https://github.com/EL4CTEO/rust-blender-mcp#install)
when available. For [Blender MCP](https://github.com/ahujasid/mcp-for-blender#quickstart),
run `uvx mcp-for-blender setup`, select your client, restart it and open Blender.
See [first-use options](WorldHarness.md#blender-mcp-setup) for local jobs.

## Video and audio

Install [FFmpeg](https://ffmpeg.org/download.html) with both `ffmpeg` and
`ffprobe` on `PATH`. On macOS with Homebrew, run `brew install ffmpeg`.
Check for H.264 (`libx264`), RGB sandbox previews (`libx264rgb`) and audio
(`aac` and `pcm_s16le`) in your build.

```sh
ffprobe -version
ffmpeg -hide_banner -encoders | grep -E 'libx264| aac |pcm_s16le'
```

## Apple silicon and Metal

For [native rendering](DirectRendering.md), install Xcode Command Line
Tools with `xcode-select --install` if needed. Astrally uses Apple Clang,
C++20 and the macOS SDK to build its bundled native helpers on demand.
Metal and Metal Performance Shaders come with macOS.

```sh
xcrun --find clang++
xcrun --show-sdk-path
astrally direct probe
```

The probe runs a GPU check without Blender. If you also use Cycles, run
`astrally --json check-env --metal` to check Blender, Cycles Metal devices
and native compute. The separate `opencv_metal` result is optional.

### Motion and MLX

Run `python -m pip install '.[motion]'` for OpenCV preprocessing in
`astrally direct smooth`, including when using GPU exposure. For
[Apple MLX](Metal.md#optional-apple-mlx) alone, run
`python -m pip install '.[mlx]'` with native arm64 Python on an Apple
silicon Mac with GPU access. To install and check both extras together, run

```sh
python -m pip install '.[mlx,motion]'
python -c 'import cv2, mlx.core as mx; print(cv2.__version__, mx.default_device(), mx.device_info()["device_name"])'
```

Use `--shutter-backend mlx` for MLX optical flow and exposure. The Python
OpenCV wheel is sufficient for preprocessing. The C++ bridge below is optional.

## Model downloads

### RIFE frame interpolation

The [Apple silicon setup](#setup-on-apple-silicon) installs the optimized
[askdkc fork](https://github.com/askdkc/rife-metal) in `.venv/bin` alongside
its shader bundle. Astrally passes `.venv/share/rife-metal/rife-v4.25.rmw`
automatically. When invoking the compiled CLI directly, pass `--model` with
that path.

For a prebuilt upstream CLI, [cinemore/rife-metal](https://github.com/cinemore/rife-metal)
offers a separate Homebrew package. Version 0.1.8 includes the weights.

```sh
brew install cinemore/tap/rife-metal
rife-metal --help
```

By default, `astrally direct inbetween` runs `rife-metal` from `PATH`. Use `--rife-metal PATH`
to select another executable. The MLX backend runs inference in Python
and needs only the [MLX extra](#motion-and-mlx) and the local weights.
It finds either installation's model automatically or accepts
`--backend mlx --model /path/to/rife-v4.25.rmw` without the executable.
Use the default `hq` tier with MLX. See the [keyframe guide](../.agents/skills/japanimation-workflow/references/rife.md)
for PNG naming, holds and cuts.

### SR-LUT still-image upscaling

With a C++20 compiler available as `c++`, run `astrally upscale setup` once.
It downloads the [SR-LUT weights](https://github.com/yhjo09/SR-LUT/tree/master/3_Test_using_LUT)
if uncached, verifies their SHA-256 and compiles the bundled CPU kernel.
For offline setup, run `astrally upscale setup --model /path/to/Model_S_x4_4bit_int8.npy`.
The [upscaler](Upscale.md) stores both files in `~/.cache/astrally/upscale`.

## Metal-ready OpenCV on Apple silicon

Skip this manual build if you ran [the setup script](#setup-on-apple-silicon).
For GPU-accelerated image orientation and contour matching, build the
[`metal-accel` branch of askdkc/opencv](https://github.com/askdkc/opencv/tree/metal-accel)
with Apple Clang, Homebrew Git and CMake 3.18+ (`brew install git cmake`). Install the
C++ library first, then build the Astrally bridge against the same prefix.
If you already installed this fork with `-DWITH_METAL=ON`, run just the
last command with your prefix.

```sh
git clone --depth 1 --revision=7de5a69b0bd27b8b76d42f7582691cb972973a05 \
  https://github.com/askdkc/opencv.git build/opencv-src
cmake -S build/opencv-src -B build/opencv-build \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$HOME/.local/astrally/opencv-metal" \
  -DWITH_METAL=ON -DWITH_KLEIDICV=OFF -DBUILD_SHARED_LIBS=ON -DBUILD_LIST=core \
  -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build build/opencv-build --parallel 4
cmake --install build/opencv-build
python -m astrally.production.opencv_accel --prefix "$HOME/.local/astrally/opencv-metal"
```

This builds only the OpenCV core module and skips the optional KleidiCV
download. The last command verifies a GPU transpose and flip before caching the
[bridge](Metal.md#optional-opencv-metal). Rerun it after replacing OpenCV.

## Other optional tools and builds

### Skeletal motion and Metal skinning

For the [ozz template](DirectRendering.md#c-skeletal-animation-and-metal-skinning),
install Git, Apple Clang and CMake 3.30+. The helper fetches and verifies
ozz-animation 0.17.0, then builds and installs the static libraries locally.

```sh
tools/build-ozz.sh
export OZZ_ROOT="$PWD/build/ozz/sdk"
```

### Offline Three.js previews

Install Node.js and npm. The [preview exporter](AuthoredShots.md#interactive-camera-preview)
checks the exact Three.js runtime and embeds it in the HTML. Open the
result in a WebGL 2 browser.

```sh
npm install --prefix build/preview --ignore-scripts --no-audit --no-fund three@0.187.0
```

### Standalone CPU lake renderer

Build the [lake renderer](NativeShot.md) with Make and a C++17 compiler.

```sh
make -C native/hamr-shot
native/hamr-shot/build/hamr-shot --help
```

### Measured silk calibration

On Python 3.12, install the tested Mitsuba and SciPy versions, then download
the [EPFL RGL two-color sari silk sample](https://d38rqfq1h7iukm.cloudfront.net/media/materials/aniso_sari_silk_2color/aniso_sari_silk_2color_rgb.bsdf).
The [fiber guide](FiberProduction.md) shows how to pass the local
`.bsdf` file to `astrally surface fiber calibrate-silk`.

```sh
python -m pip install '.[motion]' mitsuba==3.9.1 scipy==1.18.1
```
