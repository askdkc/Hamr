---
name: astrally-upscale
description: Use Astra's local AI super-resolution for undersized generated stills, 4K or 8K zoom plates, transparent artwork and batches of images. Check actual detail before using a derivative.
---

# Local super-resolution

Measure the oriented original. For camera moves, include every exposed edge and compute the largest output pixel footprint divided by the visible fraction of the source, separately per axis and layer across the whole shot. A 2× full-frame push into UHD 4K needs 7680×4320 before margins. Keep sufficient originals unchanged.

When the original falls short and enlargement is permitted, run the local SR-LUT tool on that original. Keep references, approved boards and locked comparisons intact. Use a new filename. An explicit native-only requirement still needs new source detail.

```sh
astrally upscale run plate.png plate-sr.png --size 7680x4320
astrally upscale batch work/enlarged plate-a.png plate-b.png
```

Use one 8-bit still per input. Omit `--size` for 4× on both axes. For other targets, preserve aspect ratio. For a different delivery shape, plan an intentional crop with adequate margins before choosing dimensions. Above 4× the tool uses two passes, up to 16×. Inspect repeated passes closely. The batch reuses a loaded model and writes one JSON record per image. Keep completed files if interrupted and resume with the remaining inputs.

Run `astrally upscale setup` once if needed. It compiles the bundled C++20 code and fetches checksum-pinned [Model S](https://github.com/yhjo09/SR-LUT/tree/master/3_Test_using_LUT) data. For offline setup use `--model /path/to/Model_S_x4_4bit_int8.npy`. Inference stays on the machine. See [implementation and benchmarks](../../../docs/Upscale.md).

Reopen the PNG. Compare the original and enlarged image at delivery scale, including fine lines, faces, lettering and transparency on light and dark backgrounds. Replay the full zoom for softness, shimmer and edge exposure. Regenerate deficient regions or obtain better originals if defects remain. Report source size, measured output size, model, passes and any unresolved limits. Label all results as AI-upscaled. No dimensions or benchmark grant visual approval.
