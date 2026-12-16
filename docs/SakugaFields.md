# Registered character previews on Apple silicon

[インストール後の準備と作品に依存しない試作](SakugaTools.md)を先に確認する。Endroll の原画、モデル、検証済みテイクは別途必要。

The optional Metal route uses the existing V4 keys, 120 Hz stage and Blender
projection. V3 and the original coherent solver remain available by omitting
the three registration arguments. See [the V4 preview](SakugaV4.md) for setup.

## Reproduce the Endroll tests

Use a trusted local checkout of RifeMetalCore at 5b57f56 and its RIFE v4.25 RMW
model. The build helper compiles temporary copies of Swift sources and embeds
the Metal shader. It replaces the final image synthesis stage with field readback.
The original checkout stays intact. Keep the local RIFE license and model terms
with those dependencies. The library argument loads native code, so use a library
you built and trust. CPU drawing with this option still needs Metal.

Run from the Astrally repository root with a new output directory. The commands
below use the installed local model, the previous test assets and the optional
ISA-L encoder for full exports.

```sh
set -eu
py=python
tools=tools/japanimation
root="$PWD/build/new-fields"
v2=build/sakuga-multiview-review
v3=build/sakuga-v3-review
stage="${ENDROLL_REVIEW:?set ENDROLL_REVIEW}"
model="${RIFE_MODEL:?set RIFE_MODEL}"
mkdir "$root"
"$py" "$tools/build_fields.py" build/rife-metal "$root/fields.dylib"
for shot in action line run
do
  for fps in 120 60
  do
    astrally direct continuous "$v2/rigs/$shot.json" "$root/v4$fps-$shot" \
      --geometry "$v3/geometry/$shot" --world "$stage/bound120-$shot" --native "$fps" \
      --coherent --fast-export --frames-only --trusted-flow-library "$root/fields.dylib" \
      --flow-model "$model" --paint-profile "$tools/$shot-paint.json"
  done
done
cp -R "$stage/studio" "$root/"
(
  cd "$root"
  clang++ -std=c++20 -fobjc-arc -O3 -I/opt/homebrew/opt/libpng/include \
    -L/opt/homebrew/opt/libpng/lib -lpng -framework Foundation -framework Metal \
    -framework CoreText studio/trial.mm -o trial
  for fps in 60 120
  do
    for s in 10 20 24
    do
      ./trial "shot-$fps-$s" "$fps" "$((fps*s))" "$((fps/2))" "v4$fps"
    done
  done
)
ref="$stage/review-clips/original24.mp4"
"$py" "$tools/compare_coherent.py" "$ref" "$v2" "$root"
"$py" "$tools/validate_fields.py" "$root" "$ref" build/sakuga-v4-review "$v2" "$root/verified.json"
"$py" "$tools/benchmark_motion.py" "$v2/rigs/run.json" "$v3/geometry/run" \
  "$stage/bound120-run" "$model" "$root/fields.dylib" "$tools/run-paint.json" "$root/bench.json"
```

For a faster paired preview render only 120 Hz and run the command below for each
shot before compositing. The command validates the timeline and hashes, then
copies the even ticks into a fresh independent 60 Hz folder. Only PNGs and reports
are supported. Motion diagnostics depend on the sample interval and require the
full native pass. The benchmark accepts an optional `--baseline-src` to run
a previous source revision as the baseline. Without that option both sides use
the same scheduler.

```sh
"$py" "$tools/preview_pair.py" "$root/v4120-$shot" "$root/v460-$shot"
```

## What controls the result

* Metal predicts two inverse maps and a visibility logit per pixel from each
  pair of original character keys. Separate evaluations use premultiplied color
  and silhouette. Material reconstruction limits disagreement on opaque parts,
  uses the registered pigment for fine strands and keeps exposed artwork on
  explicit visibility events. No comparison frames enter inference.
* Original drawings bypass inference. The projected cage and stroke solve
  remain diagnostic guides. The dense maps drive most visible pigment.
  `curves` and `errors_px` describe the guides before painting. In this mode the
  `material` schedule identifies the discrete fallback. Part exposure overrides
  remain available. Use the original solver for transient stroke corrections.
* The editable run profile pins the rig and contains two cubic segments per key
  with a common horizontal tangent through the elbow. The cuff has an independent
  trajectory. Coordinates are pixels on the 832 square, time is in 120 Hz ticks.
  The elbow follows the nonlinear part of the projected joint trajectory.
  A separate waist curve and a sleeve holdout protect the contact. Interior accents
  are tapered curves clipped by visible part IDs. This is a shot-specific
  corrective drawing. The skeleton still requires separate approval.
* The optional light profiles sample additional hair color at disocclusions.
  The running light profile did not clear 0.95. Use the paint profiles to reproduce
  the selected result. Never use the 24 fps RIFE-containing original as independent
  artwork approval.
