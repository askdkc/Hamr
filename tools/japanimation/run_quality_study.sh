#!/bin/bash
# Run in a trusted Astrally checkout on Apple silicon. No existing take is replaced.
set -euo pipefail
if [[ $# != 5 ]]; then
  echo 'Usage: bash tools/japanimation/run_quality_study.sh NEW_DIR ENDROLL STAGE WEIGHTS TRUSTED_FIELD_LIBRARY' >&2
  exit 2
fi
py="$PWD/.venv/bin/python"
client="$PWD/.venv/bin/astrally"
tools="$PWD/tools/japanimation"
blender="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
mkdir "$1"
root="$(cd "$1" && pwd)"
art="$(cd "$2" && pwd)"
stage="$(cd "$3" && pwd)"
model="$4"
bridge="$5"
old=build/sakuga-fields-review
rigs=build/sakuga-multiview-review/rigs
export PYTHONPATH="$tools:$PWD/src"
"$py" "$tools/lock_study.py" . "$art" "$stage" "$root/baseline.json"
"$py" "$tools/validate_fields.py" "$old" "$stage/review-clips/original24.mp4" \
  build/sakuga-v4-review build/sakuga-multiview-review "$root/baseline-check.json"
"$py" "$tools/study_keys.py" "$art" "$root"
cp -R "$stage/studio" "$root/"
clang++ -std=c++20 -O3 -fobjc-arc -I/opt/homebrew/opt/libpng/include -L/opt/homebrew/opt/libpng/lib \
  -lpng -framework Foundation -framework Metal -framework CoreText "$root/studio/trial.mm" -o "$root/trial"
"$py" -c 'from study_material import build;from pathlib import Path;import sys;build(Path(sys.argv[1]))' "$root/study.dylib"
for kind in full hold; do
  for input in "$root/inputs/$kind/"*; do
    shot="$(basename "$input")"
    "$client" direct inbetween "$input" "$root/standalone/$kind-$shot" --fps 24 --output-fps 120 --batch --model "$model"
  done
done
"$py" - "$root" <<'PY'
from pathlib import Path
import sys,os
base=Path(sys.argv[1])/'standalone'
for shot,sec in [('action',10),('line',20),('run',24)]:
    for rate in (120,60):
        folder=base/f'v4{rate}-{shot}'/'frames'
        folder.mkdir(parents=True)
        for n in range(rate*sec,rate*sec+rate//2):
            os.link(base/f'full-{shot}/frames/frame-{n*(120//rate):06d}.png',folder/f'frame-{n:06d}.png')
PY
for entry in joint_bake:rigs joint_challenge:novel; do
  "$blender" -b --factory-startup --disable-autoexec --python-exit-code 1 \
    -P "$tools/${entry%:*}.py" -- "$PWD/build/sakuga-v3-review/geometry" "$root/${entry#*:}" "$tools/joint_catalog.json"
done
"$py" "$tools/pose_review.py" "$root/novel"
"$py" "$tools/motion_study.py" geometry "$rigs" "$stage" "$root" "$tools"
"$py" "$tools/motion_study.py" mixed "$rigs" "$stage" "$root" "$tools" --trusted-library "$bridge" --model "$model"
for mode in standalone geometry mixed; do
  cp -R "$root/studio" "$root/$mode/"
  (
    cd "$root/$mode"
    for rate in 60 120; do
      for s in 10 20 24; do
        ../trial "shot-$rate-$s" "$rate" "$((rate*s))" "$((rate/2))" "v4$rate"
      done
    done
  )
  "$py" "$tools/compare_coherent.py" "$stage/review-clips/original24.mp4" build/sakuga-multiview-review "$root/$mode"
done
"$py" "$tools/independent_motion.py" "$root" "$rigs" "$stage" "$art" "$old" "$root/verified-motion.json"
"$py" "$tools/hair_probe.py" "$root" "$stage" "$rigs" "$tools" "$bridge" "$model"
"$py" "$tools/inspection_reels.py" "$root" "$old"
"$py" "$tools/build_sink.py" "$root/studio" "$root/stream"
"$py" "$tools/stream_study.py" "$root" "$stage" "$rigs" "$model" "$bridge"
"$py" "$tools/encode_probe.py" "$root"
"$py" "$tools/lock_study.py" . "$art" "$stage" "$root/baseline.json"
"$py" "$tools/check_study.py" "$root" "$stage/review-clips/original24.mp4" "$old" "$root/rechecked.json"
"$py" "$tools/visibility_study.py" "$root" "$stage" "$rigs" "$old" "$model" "$bridge"
"$py" "$tools/visibility_study.py" "$root" "$stage" "$rigs" "$old" "$model" "$bridge" --connected
