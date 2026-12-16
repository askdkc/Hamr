# Offline Three.js viewer

From the repository root, package one local, self-contained static GLB.

```sh
npm install --prefix build/preview --no-save three@0.187.0 esbuild@0.28.2
node tools/japanimation/viewer/pack.cjs model.glb index.html "Model study"
```

Open the resulting file in a browser with WebGL 2 and DecompressionStream.
Drag to orbit, scroll or pinch to zoom, press Space to rotate, and R to reset.
The controls also toggle lighting and a clay material. The viewer fits the model
to the frame and approximates materials under studio lighting. Use uncompressed
triangle meshes with standard glTF materials. Pose rigs and apply modifiers
before export. The optional float attributes `_PAINT` and `_THROAT` control
paint coverage and neck shading on textured portrait meshes.

The output includes the input GLB and every embedded texture in recoverable
form. Review publication rights before sharing it. The packer refuses to
overwrite an existing HTML file.
