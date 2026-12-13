# Image-board-first Astrally production

Astra reads the user's request and authors visual panels before opening the 3D production pass. Astrally locks the brief and the exact stills, hands them back as explicit visual targets, and links the chosen panel to the actual authored Metal or Blender render. No image-model API, upload, or authentication is performed by this CLI.

Put the board, source images and shot recipes in one production directory. Each panel declares `id`, `role`, `image` (`file` and `sha256`), `direction` and a nonempty `preserve` list. The board declares `version: "astrally.image-board/1"`, `author: "Astra"`, the original `request`, and one or more `panels`. This author field is a declaration, not model attestation. At least one panel must be a `shot`. The other roles are optional and should answer the brief.

```sh
astrally board schema
astrally board lock board.json
astrally board handoff board.lock.json reveal
astrally board render board.lock.json reveal reveal.json take-01
astrally board verify board.lock.json reveal take-01
```

Set `reveal.json`'s `reference` to the exact image and digest returned for `reveal`. Use the existing [authored shot recipe](AuthoredShots.md) for editable 3D assets. The rendered take gets a separate `image-board.json` binding the board, panel and rendering receipt. A changed still or a recipe targeting another panel fails the board-backed route. The ordinary direct command remains available for already-supplied artwork and isolated diagnostics.

## Compare a transparent subject

Run this local diagnostic after each targeted edit to an editable character
or prop. Keep the original artwork fixed. When a panel interprets a supplied
original, run separate comparisons for the original and the locked direction.

1. Match the pose, lens, projection, image gate, frame and crop. Export upright
   pixels in the same display colour space, preferably sRGB. Preserve the
   original and record any registration transform. Never stretch the candidate
   to fit. Equal dimensions alone cannot establish registration.
2. In a Blender working copy, keep the shot camera, lighting and interacting
   subjects. Hide background geometry from the camera, enable Film → Transparent
   and save a PNG in RGBA at 100% resolution. Keep contact and shadow evidence
   in the finished shot. For a [Three.js capture](../.agents/skills/astrally-threejs/SKILL.md)
   check the actual drawing buffer and alpha. The regular authored and world
   movie frames use opaque output. Leave those takes untouched.
3. Use a fresh review directory for each comparison. The first two commands
   compare against an original still. The third uses a checked board lock and
   works for both shots and supporting panels.

```sh
astrally board overlay original.png r01/subject.png review/r01
astrally board overlay original.png r02/subject.png review/r02 --previous review/r01
astrally board overlay board.lock.json r02/subject.png review/panel-r02 --panel reveal
```

Open `index.html` locally. Sweep the top layer from 0 to 100%, switch
revisions at the same opacity and inspect the result at 1:1. At 100% the
art remains visible through holes. Use **CG only** to check for missing
geometry and **Side by side** to compare the art, previous and current CG.
Inspect `overlay-50.png` and the individual PNGs directly when reviewing
without a browser. The half blend is a display diagnostic. Check colour and
lighting separately in the final render.

Inputs are single PNG, JPEG or WebP stills up to 24 megapixels. The subject
must be an RGBA PNG with clear background pixels and visible content. The
command records source digests in `review.json` and checks the previous
render against its recorded digest and target. Keep the source scene, camera
settings and frame with the [revision notes](CharacterFidelity.md#each-revision).
The tool cannot verify 3D provenance, alignment, motion or artistic quality.

The lock does not certify authorship, artistic quality, or user approval. Send the same locked panel to review for subsequent takes. Treat changes to art direction as a new board revision, preserve original references separately, and do not use a candidate render as its own target.
