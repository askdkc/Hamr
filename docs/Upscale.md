# Local AI super-resolution

Astra can read `astrally docs skills astrally-upscale` or use the skill in
`astrally agent context`. In an editable checkout use `.venv/bin/astrally`.

## Setup and use

Run once with a C++20 compiler installed. The only network operation is an
explicit setup without a local or cached model. No images are uploaded.

```sh
astrally upscale setup
astrally upscale run input-960x540.png work/plate-4k.png --size 3840x2160
astrally upscale run input-1920x1080.png work/plate-8k.png --size 7680x4320
astrally upscale batch work/enlarged a.png b.png
```

For offline setup, pass `--model /path/to/Model_S_x4_4bit_int8.npy` to setup.
The [upstream weights](https://github.com/yhjo09/SR-LUT/tree/master/3_Test_using_LUT)
are separate from the Astrally distribution. Verify their terms for your use.
The SHA-256 is `ad3fe9046bb664afade06c703cd3398273723c19af30400de4c241680085cba9`.
The model and compiled code live in `~/.cache/astrally/upscale`. Set
`ASTRALLY_SR_HOME` to a private writable directory to relocate both.
Run setup again after a change to the CPU kernel.

Both `run` and `batch` accept `--device auto|metal|cpu`. Automatic inference tries
Metal on Apple silicon for at least 262,144 input channel samples per pass.
The CPU kernel covers smaller jobs and unavailable GPUs. A forced Metal run
fails if dispatch fails. Check `pass_devices` in the JSON result. The first
GPU use builds the local host and compiles the shader. Decode, alpha handling,
resizing and PNG compression still use the CPU.

Each command writes a new PNG and emits one JSON record per image. The original
is preserved. Batches use one model instance and stop at the first failure.
Completed files remain available. Use a local filesystem supporting hard links.
The tool accepts single 8-bit greyscale, palette and RGB stills with optional
transparency. Prepare HDR, high-bit-depth and colour-managed render passes in
their source workflow before using this tool. It applies EXIF orientation and
keeps ICC profiles. With transparency it processes premultiplied colour,
resizes opacity with bicubic interpolation and restores straight alpha.

The default is 4× per axis. `--size` preserves the aspect ratio and accepts
enlargements up to 16×. One model pass produces 4×. Larger sizes use a second
pass with an intermediate image sized for the requested output. Other sizes
use Lanczos reduction as needed. Source area is limited to 4096² pixels and
output area to 16384×9216 pixels. Allow memory for the full 4× intermediate.
For a 4K zoom, calculate the required plate before choosing output dimensions.
Retain the original, label the result AI-upscaled and review for ringing,
colour shifts, text damage, matte edges and shimmer. Repeated enlargement can
magnify defects. Recover missing composition by obtaining new artwork.

## Implementation choice

The [Real-ESRGAN project](https://github.com/xinntao/Real-ESRGAN) provides
general and anime restoration models. [waifu2x-ncnn-vulkan](https://github.com/nihui/waifu2x-ncnn-vulkan)
offers denoising and scaling on Apple silicon with Vulkan. For a small offline
CPU implementation we selected [SR-LUT by Jo and Kim](https://github.com/yhjo09/SR-LUT).
It tabulates the responses of a trained super-resolution network. Astrally
uses the published Model S weights with an independent C++20 implementation.
It samples five vertices per orientation, fuses four rotations and processes
row groups concurrently. On arm64, NEON performs signed multiply-accumulates
on 16 samples at a time. Full-size 4× RGB results without ICC profiles use
parallel deflate blocks in one PNG stream. Other outputs use Pillow.

## Measured performance

Apple M6, 32 GB, Python 3.12, NumPy 2.5.5, Pillow 13.0.0. All times below
are milliseconds. The comparison is against the authors' [Python Model S test](https://github.com/yhjo09/SR-LUT/blob/master/3_Test_using_LUT/Test_Model_S.py).
The 500× target applies here to warm file processing on these two inputs.
The other surveyed tools were not timed.

| RGB input → output | Python inference | C++ inference | Python file | Astrally file | File speedup | Astrally fresh CLI |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 960×540 → 3840×2160 | 16334.48 | 6.71 | 16431.62 | 20.90 | 786× | 186.48 |
| 1920×1080 → 7680×4320 | 73803.26 | 24.70 | 74184.52 | 68.96 | 1076× | 237.43 |

The input is the top-left 1472×828 crop of `docs/assets/eyes-v1.png`, resized
with Pillow bicubic. For the reference, load the same weights once, run the
published 4-bit, 4× interpolation and rotation ensemble through rounding on
the RGB PNG, and save with Pillow PNG compression level 1. Exclude dataset
iteration, ground truth and PSNR. Medians of three reference runs include
decode, inference and file write in the file column. Astrally file times use
11 runs after one warm-up. The fresh CLI column includes process launch and
model loading over three runs. All output RGB bytes matched. The ratios vary
with hardware, image content, format, resampling and pass count.

From the checkout after setup, run `.venv/bin/python tools/benchmark_upscale.py`
to check the decoded RGB hashes and compare local times with the recorded M6
reference. It does not fetch or execute the upstream script.
