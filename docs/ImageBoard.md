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

The lock does not certify authorship, artistic quality, or user approval. Send the same locked panel to review for subsequent takes. Treat changes to art direction as a new board revision, preserve original references separately, and do not use a candidate render as its own target.
