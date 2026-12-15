# Astrally surface production

The submitted Character Surface & Costume Atlas is available locally as **69 design seeds** (20 groom, 26 material and 23 garment). The separate attachment's Pixar research addition has eight profiles and 12 sources. Their canonical JSON is packaged unchanged, with checksum checks. Artist seeds are not measured properties. The packaged previews are the attachment's checked static diagrams and swatches; no imported scripts, external models, or Pixar proprietary assets are executed or bundled.

## From an image board to a production handoff

```sh
astrally surface validate
astrally surface list --category garment
astrally surface profile hierarchical_groom
astrally surface report output/surface-atlas
astrally surface brief-example > brief.json
astrally surface plan brief.json -o output/surface-plan.json
astrally surface prepare brief.json output/surface-production --blender-materials
```

For an actual brief, replace the example request, add source files, SHA-256 pins and views, and choose per-layer template values. Pass each authored groom input as `--guide LAYER=guides.json`, containing `{"positions_m": [[[x,y,z], ...], ...]}`. Values in millimetres and per-square-centimetre are retained in the source and normalized to SI in the plan. An sRGB override is linearized once. A material may become an editable .blend; a garment seed becomes a named construction plan and awaits fitted meshes. No pipeline pass grants visual approval.

For a character, [check the four hair layers](CharacterFidelity.md#hair) on
the actual scalp through a turn. Follow the [cloth and ribbon tests](CharacterFidelity.md#fabric-and-ribbon)
on the fitted garment. Keep a matching [transparent subject pass](ImageBoard.md#compare-a-transparent-subject)
for each revision alongside the finished shot.

## Physical material masters

Use the [physical world skill](../.agents/skills/astrally-physical-world/SKILL.md)
for shot scale, construction, optics, mechanics and look development.
Keep a [versioned material record](../.agents/skills/astrally-physical-world/references/master.md)
beside its local sources and observations. For example, in a fresh directory run

```sh
astrally surface master init silk_satin satin.json
astrally surface master check satin.json
astrally surface material silk_satin satin-blend --master satin.json
astrally surface master mtlx satin.json satin.mtlx
```

Edit the JSON before building. Atlas values retain their artist origin.
Use `--custom` on `init` for a material outside the atlas. These start with
unknown values and need a separately authored Blender graph. The MaterialX
export approximates constant OpenPBR inputs. Inspect its mapping and the
Blender manifest for omissions. Model thickness, weave direction, dynamics
and any missing optical layers on the actual asset. A successful check
validates the record and file hashes only. Keep unobserved conditions open.

## Shared curve grooming

```sh
astrally surface groom generate output/ringlet --template ringlet
astrally surface groom verify output/ringlet
astrally surface groom blender output/ringlet output/ringlet-blend --model HUANG
astrally direct render output/ringlet-blend/blender.json output/ringlet-cycles --backend blender
astrally surface metal-curves output/ringlet/groom.astrgroom output/ringlet-native --lod near \
  --match-blender output/ringlet-blend/worker.json --samples 16
astrally surface compare-groom output/ringlet-cycles output/ringlet-native output/ringlet-review
astrally surface motion simulate output/ringlet output/ringlet-motion --frames 30 --fps 30
```

The packet stores metres/point radii and stable style, guide and render IDs. Nested LOD uses a subset of those strands. Blender creates editable Curves and uses Cycles Principled Hair (Chiang or Huang); Apple's ray tracing path sends **curve geometry**, not triangulated ribbons, to its acceleration structure. GPU availability is checked and unsupported hardware errors without a silent fallback. Native shading is a preview approximation, not equivalent to Chiang/Huang or Pixar RenderMan. Blender/Cycles and native output cover the same geometry contract, not identical scattering or time budgets. Use `surface motion simulate --device auto` to run Metal for 32 or more guides when available. Use `--device cpu` for the double-precision reference or `--device metal` to require single-precision GPU simulation. Check the device field in motion.json. Floating-point drift can build over long runs. The XPBD guide solver has stretch and approximate bend constraints, fixed roots, wind and optional sphere contact. It does not provide exact torsion, cloth coupling, child-hair collisions, self-contact, or a Pixar-grade solver.

## Material and garment consumers

```sh
astrally surface swatches output/surface-swatches --ids silk_satin latex_polished lycra_shiny velvet
astrally surface material silk_satin output/satin-material
astrally surface garment kimono
astrally surface garment kimono --fit fitting.json -o costume.json
astrally costume plan costume.json
```

Materials are editable Blender groups, with family-specific weave, bump and directional controls, coating, fuzz and/or thin-cloth approximations where applicable. The default swatch backend is Cycles Metal, with no CPU fallback. The native Metal swatch path has independent approximate layers, not measured fabric BSDFs or Cycles optical equivalence. Garment masters record anatomy-side slots, layer, seed materials and needed fit tests; they don't contain ready-to-cut patterns or final costume geometry. The fit adapter uses user/artist-supplied masks, anchors and geometry with the existing costume QA. Do not advertise automatic kimono or armor reconstruction from one image.

## Sources and boundaries

- [Apple: rendering a curve primitive](https://developer.apple.com/documentation/metal/rendering-a-curve-primitive-in-a-ray-tracing-scene)
- [Blender: Principled Hair BSDF](https://docs.blender.org/manual/en/5.0/render/shader_nodes/shader/hair_principled.html)
- Pixar citations are indexed by `astrally surface profile`. Verify an external asset's license before obtaining or redistributing it. No proprietary sources were needed for this implementation.

## GPU texture diagnostics

```sh
astrally surface metal-swatches output/native-atlas --ids all
astrally surface metal-swatches output/cloth-control --ids silk_satin silk_crepe velvet \
  --same-color '#756790' --warp-deg 0
astrally surface metal-swatches output/cloth-turned --ids silk_satin silk_crepe velvet \
  --same-color '#756790' --warp-deg 90
astrally surface metal-swatches output/native-texture-check --ids silk_satin velvet \
  --albedo-map color.png --roughness-map rough.png --normal-map normal.png
```

Place the two cloth `swatches.png` files side by side. Follow the long axis
of the satin highlight as the warp turns. Compare the softer crepe reflection
and the bright edge of the velvet. If the highlight stays fixed on the actual
bow, inspect the UV grain and tangent direction across the fold before changing
roughness.

Native swatches sample color as sRGB and roughness and tangent normal as linear data,
with GPU mipmaps. They are procedural sphere diagnostics, not the authored garment renderer.
Rotation checks distinguish directional satin from isotropic latex.

## Bind actual texture images on an authored surface

```sh
astrally surface texture garment.blend "Outer cloth" brocade maps.json output/textured \
  --uv FabricUV --uv-span 740 1130 --render
```

Map files live alongside the manifest and are pinned by SHA-256. For example:

```json
{
  "version": "astrally.surface-maps/1",
  "normal_y": "opengl",
  "normal_strength": 0.8,
  "height_mm": 0.12,
  "maps": {
    "base_color": {"file": "albedo.png", "sha256": "<64 lowercase hex digits>"},
    "roughness": {"file": "roughness.png", "sha256": "<64 lowercase hex digits>"},
    "normal": {"file": "normal.png", "sha256": "<64 lowercase hex digits>"}
  }
}
```

Optional `height` is shading relief, not geometric displacement, and `thread_mask` controls the metallic-thread blend in brocade, not the entire fabric's metallic value. `metallic` and `sheen` maps are also supported. Color images decode as sRGB; all numeric maps are Non-Color. A DirectX normal option flips only tangent Y. Normal and bump layers feed the substrate and threaded/coat normals. The command requires a nondegenerate named UV map and an assigned mesh slot, packs and reopens all maps, and leaves the authored scene untouched. Render mode uses the authored camera and the GPU; unsupported Metal configurations stop instead of falling back to CPU. This is not texture projection or UV unwrapping.

## Discover the catalog from Astrally

```sh
astrally catalog validate
astrally catalog list --category material --query サテン
astrally catalog show silk_satin
```

This indexes the packaged source catalogs without cloning the data. The attached
surface atlas, Pixar proposals, authored eye designs, and the two image-observation
collections retain their separate evidence labels. `show` returns the source record
with the entry point for the actual consumer.

## Generate geometry and test contact on the assembled asset

```sh
astrally surface garment-mesh fantasy_knight -o output/knight --fit size.json
astrally surface garment-contact output/knight/garment.json cape output/cape.json --side back
astrally surface hair-cloth simulate output/groom output/cape.json output/contact \
  --backend metal --mode two-way
astrally surface hair-cloth verify output/contact
astrally surface mount-groom output/knight/costume.blend output/groom output/mounted \
  --cloth-run output/contact --patch-map output/cape.mapping.json --frame 10
```

The garment generator builds separate, editable UV mesh panels, real gaps rather
than alpha holes, and rigid decorative attachments from explicit analytic sizing.
It does not infer an arbitrary person's body or reconstruct the source outfit.
Use `surface prepare --garment-fit LAYER=FILE` for named brief layers.

The contact path uses the generated garment patch and the exact rest groom.
The Metal kernel evaluates contact correction for both objects; candidate culling,
integration and the remaining constraints stay on CPU. Render paths use GPU only.
Run identical configurations with `--mode two-way`, `hair-only` and `off` and validate
reciprocal movement with `astrally surface compare-contact TWO HAIR_ONLY OFF`.
Mounting verifies the exact topology and the rest position of every mapped
vertex before updating the editable copy. It does not certify full-costume
self contact, garment fit or an animation-ready character.

See [native hair scattering](SurfaceHairBSDF.md) for the Chiang direct-light mode,
the limited Huang-inspired mode and the matched Cycles Metal comparison. Direction
and camera can be held fixed, but film lighting, multi-fibre transport and exact
Huang/Cycles equivalence are outside these implemented paths.

If a moving cape enters a fixed plate, generate a rear depth guard with
**surface garment-backing IR PATCH OUTPUT --parts cuirass**, then pass it to
**surface hair-cloth simulate --backstop OUTPUT**. The guard is a sampled,
rear-facing 2.5D constraint. It is not a general 3D collider. Compare the
same camera and frame with and without the guard; contact counts alone
do not prove visible clearance.

### Fit a shoulder shell to an existing anatomical master

The ordinary `surface garment-mesh` atlas preview intentionally still uses
its analytic mannequin; it cannot certify a character's shoulders. For the
master-derived shoulder path, use the exact Blender scene named by an Astrally
master descriptor and explicitly select the torso and upper-arm bones:

```sh
astrally surface shoulder-fit path/to/master.blend path/to/asset.json \
  --body Anatomy --arms Arm.L Arm.R --render -o path/to/new-output
```

The first declared pose supplies the fitting geometry. Each open plate follows
the sampled outer deltoid of that side; both plates use the same armature as
the body. The source mesh is not changed. The command reopens `shoulders.blend`
and confirms pose geometry hashes, bindings and sampled intersection counts.
Exit 1 retains the editable result and reports intersecting samples; zero
means no surface intersections in the listed frames, **not** continuous
collision safety or full inclusion/clearance. Supplied reference art must
still be evaluated separately. `--render` requires Metal and makes body-only
and fitted views at 0°, 45° and 90°; those inspection settings are not saved
into the output master. These are standalone shoulder plates, not automatic
fitting of the rest of a costume or merging with a previous atlas build.

## Fibre construction and inspection

See [Fiber production](FiberProduction.md) for the shared diagnostic script, mapped scalp guides, live cloth attachments, Cycles Metal comparisons and experimental angular reflection fit.

## Artwork to 3D

After board approval, annotate each subject during [model generation](ImageBoard.md#automatic-geometry-reconstruction).
Inspect a lit plane, a shadow plane and a grazing angle in the approved views.
Track which marks stay on the surface and which move with the light. Record
the key direction, fill, highlight width, shadow softness and material boundaries.
For anime work preserve the designed shadow masses, with highlights that follow
eye and hair geometry. For realistic people distinguish oily highlights from
freckles and blush. Use warmer scattering on skin and keep sclera, lips, teeth,
clothing and hair separate. For objects judge highlight width against the size
of the source and separate metallic reflections from colored paint. Keep weave,
pores and scratches at physical scale in the detailed UV or procedural layers.

Run automatic registration or supply an authored setup. For automatic cameras,
copy the returned cameras file before editing. Add this example under a
subject alongside its `views` in the editable setup.

```json
"appearance": {
  "profile": "skin",
  "lights": {"front": {"direction": [-0.6, -0.8, 0.7], "fill": 0.38}},
  "zones": [{"vertices": [12, 14, 18], "profile": "metal"}]
}
```

Use the actual view IDs and vertex indices. Profiles are matte (default),
anime, skin, metal and ceramic. They are artistic starting values. Light
directions point toward the key in model coordinates. Fill is the fraction of
diffuse illumination remaining on the unlit side. Omit unknown lights.
For fine control add `maps` inside `appearance`, keyed by view ID with
`{"file":"front-optics.png","sha256":"…"}` relative to the setup. Paint an
8-bit RGBA PNG registered to that panel. Store roughness, metallic weight,
subsurface weight and toon mix respectively, as linear data. Alpha is data,
so preserve RGB even at zero alpha. The solver projects visible samples,
averages overlapping optical maps and applies explicit nonoverlapping vertex
zones last. Check zone IDs after any change to topology.

```sh
astrally board reconstruct board.lock.json cameras.json work/geometry
# Use subjects.<id>.appearance.sandbox from the result. Inspect the local code first.
astrally direct sandbox run "$SANDBOX" work/light-test-01 --trust-source
```

The geometry journal stays independent of surface edits. After the initial
fit, the solver pools visible artwork per view in linear light, compensates
for declared diffuse illumination with a gain limit and takes the median
across observing cameras. Cast shadows and reflections may remain, especially
with fewer than three observations. Review single-view and unseen vertex counts
in `appearance.json`. Unseen vertices start at the subject median. The surface
color defaults to vertex resolution. For higher frequency detail, set
`appearance.atlas_size` (16 to 2048). Each triangle gets a separate UV tile
with a one-pixel gutter and at least five pixels per side. Register per-view
`shadows` (linear grayscale transmission) and `reflections` (sRGB additive
light) as pinned PNG assets alongside `maps`. The atlas subtracts reflections
in linear light before correcting for light and shadow. Unobserved texels
fall back to interpolated vertex color. Inspect the atlas and close-ups.

The generated C++20 sandbox rasterizes the fitted triangles from the first
full camera with a depth buffer. Three fixed-camera frames test left, right
and rear lighting. Compare the silhouette, movement of highlights and shadow
breaks. Metal uses a GGX highlight, soft skin wrap, cel ramp and MPS bloom.
Skin wrap is a preview approximation. Copy the sandbox before customizing it.
A run executes native code with your local permissions.

Use the report's `world.material` and `world.model` under the subject name
in the world's materials and models dictionaries. Make the mesh path relative
to the world file, preserving its hash. Blender binds the surface mesh's
sRGB color and four numeric vertex channels to Principled and Toon nodes.
For a baked surface also rebase the provided albedo path and preserve its
digest. Keep catalog and mineral inputs separate. Inspect in the shot's light, including actual Cycles skin transport.
The diagnostic lights do not replace the registered cameras, source comparison,
fresh fit evidence or independent artistic review.
