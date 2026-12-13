# Astrally native hair-scattering previews

The native ray-traced curve generator still uses the groom IR’s positions,
radii and strand IDs. Its existing `preview` shade remains the default.
The separate optical modes are explicit and do not fall back to CPU.
They use native Catmull–Rom curve primitives, including GPU-interpolated
analytic tangents for shading; endpoint controls are padded so the original
IR strand starts and ends are preserved. The legacy diagnostic still uses
linear primitives.

```sh
astrally surface metal-curves hair/groom.astrgroom native-chiang \
  --lod near --match-blender cycles-groom/worker.json --samples 16 \
  --hair-model chiang --light-direction -.49 .42 .67 --light-power 2 --hair-exposure 2
astrally surface hair-reference native-chiang cycles-groom compare-chiang --samples 48
```

For the experimental non-separable reflection path select
`--hair-model huang-inspired --cross-section-aspect .72`. The
`--cross-section-roll` control rotates its **shading** ellipse. It does not
change the round Metal intersection, and Cycles does not expose the same roll
control in its Principled Hair node. Do not describe that mode as Huang
equivalence. Use `--hair-lobes r|tt|trt|tail` to isolate the named optical path;
`all` sums them. `--absorption` is nonnegative, scene-linear RGB optical
density per unit-radius travel. Zero light is a black control; exposure
affects the PNG but not the recorded scene-linear output.

## What the shader evaluates

- **Chiang direct:** the near-field offset from the actual curve hit, Bravais
  projected refraction geometry, dielectric Fresnel, Beer–Lambert segment
  absorption, R/TT/TRT and the summed geometric tail. It uses the d’Eon
  longitudinal density and trimmed logistic azimuth with independent mapped
  roughness, cuticle-tilt shifts and isotropic tail azimuth. The sharpest
  intermediate variances and logistic scale have numerical floors. This is
  one-light direct evaluation, not a complete implementation of Cycles
  material controls, light importance sampling or multiple-fibre transport.
- **Huang-inspired direct:** an elliptical shading normal and approximate
  chord correction, with coupled anisotropic GGX/Smith reflection blended
  with the circular reference lobe. Internal lobes still use the factorized
  Chiang-style distributions and approximate attenuation; this omits Huang’s
  rough transmission integral, exact elliptical intersection and full cuticle
  treatments.
- Both use the same opaque first-curve intersection, area-coverage samples
  and guide deformation. The default direct mode skips strand visibility.
  See the optional transport modes below. The PNG uses a simple sRGB display transfer and
  highlight clipping; `radiance.rgba32le` stores four little-endian float32
  values per pixel (linear RGB and fractional curve coverage, rows top-down).
- The GPU also integrates the same scattering evaluator over 49,152
  equal-solid-angle directions at each of nine sampled outgoing view /
  cross-section pairs. The receipt reports the numerical estimate, not an
  all-configuration energy conservation proof. Dark, individual-lobe
  additivity, roughness independence, ellipse roll, and a clear-fibre control
  are separately covered by the Metal tests.

The Cycles comparison uses the same Groom IR, camera and nominal
directional light. Differences in self-shadowing, radius/end-cap handling,
color management, light normalization and shader semantics remain. The
comparison deliberately does not certify light-calibrated optical parity or a
speed advantage.

## Primary references

- [Chiang et al., A Practical and Controllable Hair and Fur Model for Production Path Tracing](https://www.disneyanimation.com/publications/a-practical-and-controllable-hair-and-fur-model-for-production-path-tracing/): §§3–4 and appendix A for lobes, attenuation and azimuth mapping.
- [Huang, Hullin and Hanika, A Microfacet-based Hair Scattering Model](https://publikationen.bibliothek.kit.edu/en/1000150034): comparison target; Astrally’s shading ellipse and reflection are a limited approximation.
- [Blender Principled Hair BSDF](https://docs.blender.org/manual/en/latest/render/shader_nodes/shader/hair_principled.html): built-in reference closure controls.
- [Apple Metal ray tracing](https://developer.apple.com/videos/play/wwdc2023/10128/): curve acceleration structures and near-field curve parameters.

## Strand-to-strand transport diagnostic

`surface metal-curves --hair-model chiang --hair-transport shadow` casts a
separate directional visibility ray against round native curves.
`--hair-transport one-bounce --hair-transport-rays 64` adds one contribution
from another illuminated strand using fixed equal-solid-angle sphere
quadrature. This is separate from the higher-order *inside one fibre* lobe.
`direct` remains the default for compatibility. Proof JSON records the executed
kernel mode and ray count. Match geometry, camera, light and display controls
before comparing modes. Use raw linear RGB for energy tests. For compatibility
the `hair_model` in proof.json names the single-fibre evaluator, including
its historical `-direct` suffix. Read `hair.configuration.transport` for
the actual transport mode.

The `path` mode adds up to four inter-strand bounces. It samples a mixture
of forward and reflected power-cosine proposals (40% each) and a uniform
sphere (20%). Each step divides the directional scattering density by the
full mixture PDF. A visibility ray at the new hit tests direct light.
The GPU budget counts maximum depth × primary rays × paths per hit and
rejects more than 134,217,728 continuation steps. For example, use 512 ×
512, 4 coverage samples and 32 paths. The seed is a function of pixel,
subpixel, strand ID and path number. The result can still be noisy.

These modes use opaque directional visibility. They omit refraction of
shadow rays and sampled environment lighting. The integrator has no
convergence or energy conservation guarantee. Dense fibres may make opaque visibility too dark. The
per-fibre energy audit is not a validation of subsequent bounces. Compare
isolated strand (no indirect) and blocked neighbouring-strand controls before
interpreting a dense groom; compare visibility-only against one-bounce to
isolate the added transport. The supplied research also identifies further
work: independent eval/sample/PDF reference and temporal convergence,
transmissive visibility, non-separable elliptical transmission, absorbance
calibration and fur medulla. Those are not implemented by this option.
