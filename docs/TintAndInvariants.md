# Blender texture tinting and regression checks

## What gets faster

When Hamr applies skin, eye or hair color to an imported material with a linked base
color image, it now reads and writes the RGBA buffer in bulk. Built-in geometry,
portraits, Cycles rendering and video encoding do not use this loop.

At 1,048,576 pixels and above, Hamr tries Metal on a unified-memory Apple GPU.
The first eligible call compiles the Objective-C bridge with the macOS command
line tools in a temporary directory. Blender keeps the library and shader pipeline
in memory for the process lifetime. A fresh Blender process pays that cost again.
The first call can be slower than NumPy. Smaller images, missing tools or devices,
and failed dispatches use NumPy in 65,536-pixel blocks. A failed dispatch or an
ambiguous color boundary causes a fresh read of the original before CPU processing.

### Reproduce

Run from the checkout with an installed development environment and Blender.
The benchmark executes a trusted copy of the previous build script from Git.

```sh
work=$(mktemp -d)
git show f74545d:src/hamr/scripts/build_avatar.py > "$work/baseline.py"
/Applications/Blender.app/Contents/MacOS/Blender --background --factory-startup \
  --python-exit-code 1 --python tools/benchmark_tint.py -- "$work/baseline.py"
```

Apple M6, Blender 5.3.1, one 1024 × 1024 RGBA float image, seed 42, target
`#E8B87A`, blend 0.6. Each of six rounds uses a different ordering of the
three implementations. Times include pixel reads, conversion, writeback and
image update. They exclude Blender startup, loading, input reset, verification
and scene export. All 18 timed calls and the initial Metal call completed.
The benchmark fails on CPU fallback in the Metal run.

| Implementation | Median ms | Range ms | Speedup over scalar |
| --- | ---: | ---: | ---: |
| Original Python loop | 566.57 | 563.66–571.68 | 1× |
| NumPy | 55.37 | 54.01–59.18 | 10.2× |
| Warm Metal | 2.47 | 2.10–3.07 | 229× |

One first Metal call took 462.14 ms including compilation. Six warm samples on
one machine describe local variation only. Alpha matched exactly. Maximum absolute
Metal channel error was 4.18 × 10⁻⁷ or less. The test permits 2 × 10⁻⁶ for Metal
and 10⁻⁷ for NumPy. A separate headless Blender check applied color through a
linked 1025 × 1024 skin material with CPU fallback disabled.

## Regression coverage

Run `python -m pytest tests/test_history_properties.py tests/test_tint_properties.py --hypothesis-show-statistics`
with the dev dependencies. The following mapping covers identifiable fixes in
the checked-out history. It cannot establish completeness for every past bug.
Add-on interfaces are simulated in the generated tests.

| History or issue | Property checked |
| --- | --- |
| 5ec1dc8, 7847d2f | Detect legacy and extension module names, retry cancelled initialization once, map 25 distinct joints, select expression look-at without eye bones |
| a58d0a1, 0ce50fc, 71e8aeb | Validate all six presets, round-trip plain data, isolate edits, merge nested dataclasses, reject invalid colors, missing sections and out-of-range values |
| b4c44f5, d47c048, 63c07f6 | CLI version follows the package across quiet, JSON, no-color and command-name combinations |
| 84f2b4b, e6c5ad9 | Accept direct and nested VRM groups, string and enum bone keys, bind both blink shape keys by name |
| 8fb6bec, 705df84, e064f82 | Load generated scripts and recover the exact overridden spec, including Unicode and quotes |
| 912d60a | Preserve existing output on failed builds, preserve alpha and binary geometry when recoloring, reject duplicate swatches |
| Texture conversion | Compare generated pixels with colorsys, exercise wraparound, transparent and dark pixels, singleton axes and recovery after partial GPU writes |

Static documentation counts are outside these runtime properties. For example,
the README test badge says 2,065 while the baseline suite here passed 3,088
and skipped 87. Counts depend on the checkout and available integrations.

## Counterexamples found

| Assumption | Witness and correction |
| --- | --- |
| A six-character string accepted by Python's base-16 parser is a swatch | `#1_2345` passed validation and failed when split into channels. Require exactly six ASCII hex digits after the hash. |
| Preset shell-layer limits agree with build limits | Counts 1, 11 and 12 passed the preset check and failed the build. Both now use 2 through 10. |
| Stub insertion leaves shared bone defaults intact | Creating only a jaw stub could overwrite both TurboSquid eye mappings for later builds. Merge only created bones into a private map. |
| A returned export operation succeeded | A returned `CANCELLED` status counted as success. Require `FINISHED`. |
| All positive image sizes admit two-axis differences | A width of one indexed a nonexistent neighbor. The derivative on a singleton axis is zero. |
| Skin veins produce an RGB image | Enabling veins made a one-channel rank-three array that Pillow rejected. Expand to RGB before tinting. |
| Algebraically equivalent hue formulas give the same tint in floating point | At RGB (1, 0, 10⁻³⁰), colorsys rounds two complements to the same value. Preserve its operation order on CPU and retry ambiguous GPU inputs there. |

## Proof scope

Run `z3 tests/tint.smt2` and `z3 tests/export.smt2`. The expected results are
five and two `unsat` answers respectively. Pytest runs these checks when the
Z3 executable is available.

* The tint model checks normalized hue and saturation bounds, equivalence of
  the three ramps to all six HSV sectors, coverage of the maximum channel,
  brightness preservation and 16-byte buffer bounds for an exact dispatch.
* The export model checks four-byte alignment and 32-bit length fields for a
  fitting GLB container, and the offset of every byte in its preserved tail.
* The models use exact real and integer arithmetic under their stated input
  bounds. Floating-point error, compiler behavior, Blender, filesystem operations
  and the correspondence of the models to implementation are tested separately
  or remain outside the proofs.

## Verification and size

```sh
python -m pytest -q
RUN_BLENDER=1 python -m pytest -q tests/test_native_build.py tests/test_phase9_10.py \
  tests/test_history_properties.py tests/test_tint_properties.py
```

The second command passed all 50 checks locally, including real stock Blender
exports. The optional MB-Lab and VRM add-ons were unavailable. Their interfaces
are covered by test doubles. A separate comparison against revision `f74545d`
matched 450 generated PNGs and 45 Pillow results byte for byte across multiple
sizes and seeds. This comparison excludes the cases that previously raised
exceptions.

Counting physical lines in Python, Objective-C, Objective-C++ and Metal files
under the source package gives 57,538 before and 57,230 after, including the new bridge
and kernel. That removes 308 runtime source lines (0.54%). The obsolete
`e2e.py.backup` removed separately was 735 lines. The metric excludes tests,
benchmarks, documentation, assets and unrelated workspace edits.
