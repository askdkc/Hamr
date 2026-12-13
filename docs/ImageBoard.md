# Image-board-first Astrally production

## Required artwork

First list the cast and count the images needed for the brief. Create and
inspect at least ten separate images per character before composing shots.
Use a consistent neutral pose, scale and hairstyle. Include the feet and
crown in all five views. Study the unclothed silhouette using a non-explicit
stylized mannequin, with an opaque fitted layer for minors or realistic
human designs. Show strand texture and growth, lid contours, nose bridge
and tip, and lip contours and corners in separate close-ups. Add images
for obscured features, asymmetry, costume changes and other design needs.

Declare every character in `cast`. Each value below names a panel ID.
The five views and body study use role `character`. The last four use
`detail`. Use an empty object only for a production without characters.

```json
{
  "cast": {
    "lead": {
      "front": "lead-front",
      "front_three_quarter": "lead-front-45",
      "side": "lead-profile",
      "back_three_quarter": "lead-back-45",
      "back": "lead-back",
      "body_base": "lead-body",
      "hair_texture": "lead-hair",
      "eye_shape": "lead-eyes",
      "nose_shape": "lead-nose",
      "mouth_shape": "lead-mouth"
    }
  }
}
```

Locking checks panel references, roles and image hashes. Each required
image must differ from every other required image and shot. Astra must
visually check the cast list, angles, content and consistency. Stop and
complete any gaps before proceeding. Existing version 1 locks remain
readable. For a new revision, copy the source board, update its version,
add the cast and missing artwork, then obtain fresh approval.

## Shot board

Astra reads the user's request and authors visual panels before opening the 3D production pass. Astrally locks the brief and the exact stills, hands them back as explicit visual targets, and links the chosen panel to the actual authored Metal or Blender render. No image-model API, upload, or authentication is performed by this CLI.

Put the board, source images and shot recipes in one production directory. Each panel declares `id`, `role`, `image` (`file` and `sha256`), `direction` and a nonempty `preserve` list. The board declares `version: "astrally.image-board/2"`, `author: "Astra"`, the original `request`, `cast`, and one or more `panels`. This author field is a declaration, not model attestation. At least one panel must be a `shot`. Include all required cast panels and any additional artwork the brief needs.

```sh
astrally board schema
astrally board lock board.json
astrally board handoff board.lock.json reveal
astrally board render board.lock.json reveal reveal.json take-01
astrally board verify board.lock.json reveal take-01
```

Set `reveal.json`'s `reference` to the exact image and digest returned for `reveal`. Use the existing [authored shot recipe](AuthoredShots.md) for editable 3D assets. The rendered take gets a separate `image-board.json` binding the board, panel and rendering receipt. A changed still or a recipe targeting another panel fails the board-backed route. The ordinary direct command remains available for already-supplied artwork and isolated diagnostics.

## Character reconstruction loop

After GO and handoff, fix the approved artwork as the bottom layer. In the
editable scene register the camera, pose, expression, lighting, crop and
display transform for each panel. Keep reference layers out of the render.
Use a common color space and a reproducible render seed. For each revision:

1. Save and reopen the edited model. Update its hashes in the shot recipe
   or world. Render every cast panel from that revision, including the body
   study and close-ups. Keep the subject pass for the opacity sweep below.
   Export independent 8-bit RGBA PNG captures at the artwork's dimensions.
   Match opaque backgrounds in 3D where required. Never composite the
   reference into a capture, warp the image or reuse a previous view.
2. For a source named `shot.json`, put the captures in
   `shot.json.fit/<panel-id>.png` beside the source. Use panel IDs from
   `cast`, for example `shot.json.fit/lead-front.png`. Use the actual
   production input for each route. For a standalone editable model use
   its file as the source. Run the corresponding command.

   ```sh
   astrally board fit board.lock.json r01/shot.json
   astrally board fit board.lock.json r01/world.json
   ```

3. Read `<source>.fit/review/fit.json`. Exit 1 means repair. Each panel's
   `difference.png` marks every differing pixel in white. Bounds are
   left, top, right and bottom with exclusive right and bottom edges.
   Inspect `overlay-50.png`, sweep opacity and inspect CG alone. Exit 2
   means invalid or missing evidence. Resolve the error before continuing.
4. Repair the [underlying 3D cause](CharacterFidelity.md#each-revision).
   Save r02 in a fresh directory, recapture all views and repeat from step 1.
   No tolerance, averaging, retry limit or fallback to the closest take.
   If projections contradict each other, record the conflict and keep
   production blocked pending resolution. Never change the locked target.
5. Exit 0 requires identical decoded RGBA pixels in every cast slot before
   blending. Check additional views, original references, geometry and
   motion separately. Any defect reopens the loop. The CLI measures files.
   Astra must perform the edits, verify capture provenance and inspect the
   actual model. Matching pixels alone cannot establish a correct 3D volume.

Board-backed renders and production worlds with a declared cast recompute
the comparison and check the board, source and capture hashes. A changed
revision needs new evidence. Preserve old revisions. Technical previews
remain available for repairs. Legacy boards lack a cast manifest and must
be upgraded for new character work.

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
