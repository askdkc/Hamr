# Astrally CG Production

Astra uses Astrally to build editable 3D scenes and compare renders with approved artwork.

**Start with Python 3.10 or newer.** The base CLI can validate specifications,
inspect assets and prepare an agent handoff without Blender, a GPU, model
downloads or a manual build. Install the tools for the work you plan to do.

| What you want to do | What to add |
| --- | --- |
| Build an avatar or render a Blender scene | [Blender](#blender-scenes-and-avatars) |
| Read reference video or export a movie | [FFmpeg and ffprobe](#video-and-audio) |
| Render directly on an Apple GPU | [Apple Clang and the macOS SDK](#apple-silicon-and-metal) |
| Apply motion blur or run MLX kernels | [Python extras for OpenCV and MLX](#motion-and-mlx) |
| Generate intermediate frames or upscale stills | [RIFE or SR-LUT weights](#model-downloads) |
| Use Metal-accelerated OpenCV operations | [OpenCV 5 fork and Astrally bridge](#metal-ready-opencv-on-apple-silicon) |
| Preview skeletal motion, export a web preview or calibrate silk | [Workflow-specific tools and data](#other-optional-tools-and-builds) |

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
PyYAML, Click, Pydantic and Rich from [pyproject.toml](pyproject.toml).
Use `source .venv/bin/activate` again in each new terminal. The commands
below assume that environment is active and you are in the checkout root.

If your system Python is too old, [uv](https://docs.astral.sh/uv/) can
create the environment with `uv venv --python 3.12 --seed` in place of
`python3 -m venv .venv`. For development, install with
`python -m pip install -e '.[dev]'`.

To start with Astra, ask it in this checkout to “Run `astrally agent context`,
then create a moonlit harbor artboard for my approval.”

## Blender scenes and avatars

Install [Blender](https://www.blender.org/download/) 4.2 or newer. The
[macOS walkthrough](docs/macOS.md) was tested with Blender 5.3.1. Astrally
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

At the first interactive Blender prompt, choose `s` to run local jobs without
MCP. For interactive scene control, [Blender MCP](docs/WorldHarness.md#blender-mcp-setup)
is a third-party integration. With uv, run `uvx mcp-for-blender setup`,
select your client, restart it and open Blender.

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

For [native rendering](docs/DirectRendering.md), install Xcode Command Line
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
[Apple MLX](docs/Metal.md#optional-apple-mlx) alone, run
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

For the default `astrally direct inbetween` backend, install
[RIFE-Metal](https://github.com/cinemore/rife-metal) on macOS. The tested
Homebrew version 0.1.8 includes `rife-v4.25.rmw`.

```sh
brew install cinemore/tap/rife-metal
rife-metal --help
```

The default backend runs `rife-metal` from `PATH`. Use `--rife-metal PATH`
to select another executable. The MLX backend runs inference in Python
and needs only the [MLX extra](#motion-and-mlx) and the local weights.
It finds the Homebrew model automatically or accepts
`--backend mlx --model /path/to/rife-v4.25.rmw` without the executable.
Use the default `hq` tier with MLX. See the [keyframe guide](.agents/skills/japanimation-workflow/references/rife.md)
for PNG naming, holds and cuts.

### SR-LUT still-image upscaling

With a C++20 compiler available as `c++`, run `astrally upscale setup` once.
It downloads the [SR-LUT weights](https://github.com/yhjo09/SR-LUT/tree/master/3_Test_using_LUT)
if uncached, verifies their SHA-256 and compiles the bundled CPU kernel.
For offline setup, run `astrally upscale setup --model /path/to/Model_S_x4_4bit_int8.npy`.
The [upscaler](docs/Upscale.md) stores both files in `~/.cache/astrally/upscale`.

## Metal-ready OpenCV on Apple silicon

For GPU-accelerated image orientation and contour matching, build the
[`metal-accel` branch of askdkc/opencv](https://github.com/askdkc/opencv/tree/metal-accel)
with Apple Clang, Git and CMake 3.18+ (`brew install cmake`). Install the
C++ library first, then build the Astrally bridge against the same prefix.
If you already installed this fork with `-DWITH_METAL=ON`, run just the
last command with your prefix.

```sh
git clone --depth 1 --branch metal-accel https://github.com/askdkc/opencv.git build/opencv-src
cmake -S build/opencv-src -B build/opencv-build \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$HOME/.local/opencv-metal" \
  -DWITH_METAL=ON -DWITH_KLEIDICV=OFF -DBUILD_SHARED_LIBS=ON -DBUILD_LIST=core \
  -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF
cmake --build build/opencv-build --parallel 4
cmake --install build/opencv-build
python -m astrally.production.opencv_accel --prefix "$HOME/.local/opencv-metal"
```

This builds only the OpenCV core module and skips the optional KleidiCV
download. The last command verifies a GPU transpose and flip before caching the
[bridge](docs/Metal.md#optional-opencv-metal). Rerun it after replacing OpenCV.

## Other optional tools and builds

### Skeletal motion and Metal skinning

For the [ozz template](docs/DirectRendering.md#c-skeletal-animation-and-metal-skinning),
install Git, Apple Clang and CMake 3.30+. The helper fetches and verifies
ozz-animation 0.17.0, then builds and installs the static libraries locally.

```sh
tools/build-ozz.sh
export OZZ_ROOT="$PWD/build/ozz/sdk"
```

### Offline Three.js previews

Install Node.js and npm. The [preview exporter](docs/AuthoredShots.md#interactive-camera-preview)
checks the exact Three.js runtime and embeds it in the HTML. Open the
result in a WebGL 2 browser.

```sh
npm install --prefix build/preview --ignore-scripts --no-audit --no-fund three@0.187.0
```

### Standalone CPU lake renderer

Build the [lake renderer](docs/NativeShot.md) with Make and a C++17 compiler.

```sh
make -C native/hamr-shot
native/hamr-shot/build/hamr-shot --help
```

### Measured silk calibration

On Python 3.12, install the tested Mitsuba and SciPy versions, then download
the [EPFL RGL two-color sari silk sample](https://d38rqfq1h7iukm.cloudfront.net/media/materials/aniso_sari_silk_2color/aniso_sari_silk_2color_rgb.bsdf).
The [fiber guide](docs/FiberProduction.md) shows how to pass the local
`.bsdf` file to `astrally surface fiber calibrate-silk`.

```sh
python -m pip install '.[motion]' mitsuba==3.9.1 scipy==1.18.1
```
