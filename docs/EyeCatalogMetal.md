# Supplied eye atlas → Metal templates

Catalog v1.0.0 supplied as `eye-geometry-atlas-report(1).zip`. Astrally packages its unchanged `catalog.json` (SHA-256 `0b555b8e43de60b91c2079322001e38f6a16224850a7f6481a60fe9fdd71ff4b`) but does not execute the archive's Python or redistribute third-party images. The A01–A16 and G01–G10 values are the catalog's original design approximations, not measured character eyes or exported game geometry. Existing measured observations are a separate dataset.

```sh
astrally eye-catalog list
astrally eye-catalog build output/eye-g09 --id G09 --blink 0 .5 1
astrally direct render output/eye-g09/metal.json output/eye-g09/take
astrally direct check-render output/eye-g09/take
```

Omit `--id` for a 26-template sheet (five columns, A01 first, G10 last). Each numbered mesh contains separate upper and lower Bézier eyelid profiles, thicker outer lash geometry, a thin nasal transition, a lower stroke, and iris/pupil/highlights clipped by the aperture. The source specifies the lower stroke width but not a lower lash count; `--lower-lashes 2` adds authored lower lash geometry without changing the source data. These are frontal mesh relief assets, not rigged eyeballs, reconstructed character heads or exact artwork matches. Special iris motifs and radial marks are authored geometry clipped by the lids; they are schematic, not corneal optics. Angle-dependent refraction is not implemented.

## Image-traced eyes

The `image_trace` family is a separate dataset of pixel landmarks recovered from the cited character illustrations. Select one as you would an A/G preset:

```sh
astrally eye-catalog show-trace GI-KEQING-L
astrally eye-catalog build output/keqing-left --id GI-KEQING-L
astrally eye-catalog build output/observed-iris-sheet --image-traces
```

The aperture is a fill and iris clip boundary, **not an ink outline**. Upper/lower visible ink has its own width profile in pixels, including zero-width intervals. A lash triangle marks only an identifiable root-to-tip silhouette or a fused tuft, never a count of microscopic hairs. `unresolved` is not evidence of no lashes. Measurements retain source SHA-256, crop coordinates, eye side and visibility notes. Shape is projected from one image angle; iris sheen and blink motion are authored starting values. No official 3D geometry was obtained. Source pixels are not read by the packaged renderer.

## Mask insert diagnostic

```sh
astrally eye-catalog build output/keqing-mask-study --id GI-KEQING-L --mask-insert \
  --blink 0 0 0 --yaw -32 0 32
astrally direct render output/keqing-mask-study/metal.json output/keqing-mask-study/take
astrally direct check-render output/keqing-mask-study/take
```

This opt-in study puts a larger illustrated plate behind an actual hole in the face shell. It does not pre-clip the plate to the front view: parallax and rim occlusion come from mesh depth. Visible lash/liner geometry remains on the front skin. The demonstration uses one eye and an open shell section, not an entire head, watertight mask or rig. The hidden paint area is a design continuation, not recovered from the reference.
