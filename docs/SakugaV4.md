# JAPANIMATION interval preview

[インストール後の準備と作品に依存しない試作](SakugaTools.md)を先に確認する。Endroll の原画、モデル、検証済みテイクは別途必要。

Run `astrally direct continuous` without new options to reproduce V3. Keep the three
[Endroll inputs](SakugaV3.md) and the 0.95 review criterion. Each command requires a
fresh destination. The preview remains experimental.

| Option | Work performed |
|---|---|
| `--fast-export` | C++ registration, native material selection for V3 and lossless ISA-L compression for diagnostic NPZ files. Install `astrally[fast-export]` for the full export. Archive bytes can differ. |
| `--frames-only` | Save PNGs, strokes and reports. Skip the geometry, motion, visibility and appearance archives. Uses CPU drawing even when Metal is available. |
| `--coherent` | Solve intervals on the 120 Hz clock, register projected paint and guard the camera crop. Changes the in-betweens. |

```sh
py=python
v2=build/sakuga-multiview-review
v3=build/sakuga-v3-review
stage="${ENDROLL_REVIEW:?set ENDROLL_REVIEW}"
root=build/new-interval-preview
mkdir "$root"
for shot in action line run
do
  for rate in 60 120
  do
    astrally direct continuous "$v2/rigs/$shot.json" "$root/v4$rate-$shot" \
      --geometry "$v3/geometry/$shot" --world "$stage/bound120-$shot" \
      --native "$rate" --coherent --fast-export --frames-only
  done
done
"$py" tools/japanimation/review_coherent.py "$v3" "$root" "$root/quality.json"
"$py" tools/japanimation/isolate_signal.py "$v2/rigs/action.json" "$v3/geometry/action" \
  "$stage/bound120-action" > "$root/isolation.json"
"$py" tools/japanimation/benchmark_export.py "$v2/rigs/run.json" "$v3/geometry/run" \
  "$stage/bound120-run" "$root/bench.json"
"$py" tools/japanimation/benchmark_export.py "$v2/rigs/run.json" "$v3/geometry/run" \
  "$stage/bound120-run" "$root/coherent-bench.json" --coherent
```

The timing tool interleaves one warm-up and five measured trials per mode.
The wall clock includes CLI startup, validating existing inputs, rendering and
writing files. It excludes the independent reread, initial Blender evaluation,
physics, photography and encoding. Each full run must reproduce the graph, PNGs
and decoded arrays. Frames-only has fewer outputs. Benchmark it separately.

## Drawing and checks

The solver uses V3's projected triangle anchors. For ink and drawing guides it
interpolates rotation and scale in log space, then solves for the motion remaining
after removing linear endpoint drift. First and second differences of that residual
carry weights 0.35 and 2.5. The original keys stay fixed. Use explicit exposure
events to protect accents and breakdowns. Pose corrections apply after the solve.

The two projected charts retain their original raster details. Short-range
bidirectional flow estimates the residual paint offset. Confidence declines where
the estimates disagree. Incompatible colors and silhouettes use discrete exposure.
The preview skips V3's extra traced dark centerlines, which could cross the original
hairpins and eyelids. The reported control positions describe the material mesh
before the residual paint pass. They cannot establish final visible landmark accuracy.

The signal diagnostic omits the middle key and uses its pinned guides and visible
masks for controlled substitutions. The cyclic match is inferred. It does not
establish approved correspondences, hidden pigment or continuous ground truth.
The old 24 fps comparison contains generated frames and remains a regression check.

For legacy comparison use the existing Endroll studio to composite the PNGs in
`$root` with variant `v4$rate` into `shot-$rate-$second` for seconds 10, 20 and 24,
each for half a second. Run the comparison from the repository root.

```sh
"$py" tools/japanimation/compare_coherent.py "$stage/review-clips/original24.mp4" "$v2" "$root"
```

For the stress audit, place matching copies of animation.blend and the two sleeve
MDD files in a subfolder per actor under COPIES. Use absolute paths.

```sh
blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  -P tools/japanimation/deformation_audit.py -- "$PWD/$v3/geometry" "$COPIES" "$PWD/$root/audit.json"
```

The audit estimates rigid rotation per face from the polar factor of the camera
and skin-weighted pose transforms. It preserves raw reversals, reports residual
angles, stretch and area ratios, and counts nonadjacent BVH overlap candidates.
Overlaps include contacts between separate parts. The numbers need inspection
before authoring corrective shapes. No asset is modified or approved by this test.
