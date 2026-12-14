# Modeling and scene transfer

For mixed assemblies and repeated placements, use the [3D creation workflow](3D-CREATION-WORKFLOW.md).

Astrally discovers the native `sculta` executable on PATH, then in
`~/.local/bin`. Set `ASTRALLY_SCULTA` to select a particular executable.
An invalid override or a failed build is an error. Existing world projects
can still use Blender primitives on hosts without Sculta.

## Model an assembly

```sh
printf '%s\n' 'panel=box(1,2,3) | mat("enamel",color=(1,1,1)) | unwrap()' > panel.sculta
astrally --json build panel.sculta -o revision-01
astrally --json model panel.sculta -o panel.blend
astrally --json model panel.blend -o exported.glb
```

The first command after creating the script writes `revision-01/panel.glb`.
Use fresh paths for each output. For a custom avatar base use
`astrally build spec.yaml --base panel.sculta --format glb`. Avatar processing
can modify a base to fit the spec. Use `model` for scene exchange.

Sculta runs in strict mode on the complete scene with file imports disabled.
Use `units("mm")` for millimetre source geometry. GLB positions are metres.
Use private helpers beginning with an underscore to exclude temporary solids.
Blender is only needed for Blender files and the avatar or world workers.

## PBR texture maps

Next to `panel.sculta`, create `panel.pbr.json`, or pass `--materials FILE`
to `astrally model`. Keys identify unique material names. Each value updates
glTF 2.0 material properties. Use linear factors and existing UV sets.
For each texture slot, replace the glTF texture index with a local `file`
inside the JSON directory. PNG and JPEG bytes are embedded in the GLB.
Reuse the same file for a packed occlusion, roughness and metallic map.

```json
{
  "enamel": {
    "pbrMetallicRoughness": {
      "baseColorTexture": {"file": "paint.png"},
      "metallicRoughnessTexture": {"file": "orm.png"},
      "metallicFactor": 1.0,
      "roughnessFactor": 0.8
    },
    "normalTexture": {"file": "normal.png", "scale": 0.9},
    "occlusionTexture": {"file": "orm.png", "strength": 0.8},
    "emissiveTexture": {"file": "glow.png"},
    "emissiveFactor": [0.2, 0.1, 0.05],
    "extensions": {
      "KHR_materials_clearcoat": {"clearcoatFactor": 0.5}
    }
  }
}
```

Use sRGB for base color and emission, a +Y tangent-space normal map, and
linear data for the ORM channels in R, G, B order. The patch can include
alpha mode, double-sided rendering, IOR, transmission, volume and other
glTF extensions. The receiving renderer determines which extensions it shades.
Keep procedural shader graphs in the original Blender file. Bake them to
portable maps for glTF exchange.

## Transfer an authored rig and animation

1. Build an unrigged GLB from your Sculta assembly. Keep stable node names,
   pivots, primitive order, tessellation and vertex order.
2. Rig, paint weights and animate that model. Save the editable Blender
   master. Export a self-contained GLB with `astrally model rig.blend -o panel.transfer.glb`.
3. Revise local geometry in `panel.sculta`. Run
   `astrally --json model panel.sculta -o revision-02.glb`. Astrally discovers
   the adjacent `panel.transfer.glb` or uses an explicit `--transfer rig.glb`.
   The material patch, if present, is applied last.
4. Inspect the returned mesh, texture, skin and clip counts. Open the result
   in Blender with `astrally model revision-02.glb -o check.blend`. Check
   the bind pose, joint bends, morph extremes and clip timing.

The donor owns the node transforms, animation channels, skeleton, inverse
bind matrices, skin weights, morph deltas, material assignments, UVs and images.
Only local bind positions and normals are refreshed. Matching uses unique node
names, falling back to mesh data names for Blender's renamed skinned objects.
Each primitive must have the same vertex count and triangle index sequence.
Matching indices cannot detect every semantic reorder. Rebind after topology
changes. Geometry updates require dense, uncompressed triangles. Tangents can
be regenerated against retained UVs. Repeated edits should start from the
authored donor, since new geometry buffers are appended.

For a complete self-contained GLB, `astrally model in.glb -o out.glb` retains
the original bytes when no material patch applies. Blender conversions use
its glTF importer and ACTIONS exporter. Constraints, drivers, arbitrary node
graphs and Blender-specific control rigs may require baking. Keep the master.
The single-pose Metal format `.astrmesh` cannot store this scene graph.

## Use a model in a world

Untextured boxes and spheres automatically use Sculta when available. Sheets,
existing mesh packets and primitives with image or catalog UV layouts retain
their existing construction. To bring in a full rigged model, use a model
entry like the following. Replace the hash with the actual GLB SHA-256.

```json
{
  "geometry": "scene",
  "mesh": {"file": "panel.glb", "sha256": "REPLACE_WITH_SHA256"},
  "position": [0, 0, 0],
  "scale": [1, 1, 1]
}
```

A pinned `.sculta` file also works. World builds read only the pinned asset,
so compile the GLB first for transfers or companion maps. Scene models own
their shading. Omit the world material, smoothing and bevel controls.
Translation, rotation, scale and shot visibility apply to the imported
hierarchy. Use one GLB scene without cameras or lights, up to 128 MiB.
The world supplies cameras, lighting, frame rate and timeline. Blender's active
imported action plays on that timeline. Check the selected action for multi-clip
assets. The world cache includes the source pin and compiled geometry digest.
