# Astrally: one editable world

Astrally gives Astra a creative toolset with shared coordinates, an absolute edit
clock and common artifacts. `astrally world services` distinguishes services
composed in a scene from standalone craft tools. This workflow does not submit
work to another AI or service.

For lighting studies on an existing world, see [Astrally Studio](AstrallyStudio.md).
Its local light table, score, film and editable project archive are technical
previews. Keep the production board and review process below for final work.

For production films, apply the [mandatory cinematic review](../.agents/skills/astrally-cinematic-review/SKILL.md)
from planning through playback. After board GO, use a cheap timed preview and
review representative stills before spending the full render budget. Keep the
review log outside the sealed world. The CLI does not attest to a blind review.

## 0. Complete the mandatory artwork pass

Inventory and create the [required artwork](ImageBoard.md#required-artwork)
first. Inspect at least ten distinct studies per character before composing
shots. Stop for missing views or details. Include the whole set in the board
submitted for GO.

## 1. Astra makes the artboard and the user gives GO

Astra reads the request and creates artwork for character, environment, lights,
and each shot; examples and diagnostics are not substitutes for approved art.
Use [image-board](ImageBoard.md) to create and lock the real board. Shot IDs in
the board must match the world exactly.

```sh
astrally board lock my-board.json
astrally world go my-board.lock.json my-go.json --user 'User name' --note 'Reviewed these exact panels; proceed'
```

Only issue the GO after the user has actually given it. Pin the lock file as
`board: {file, sha256}` in the world. The board and artwork bytes are rechecked
after production. A local GO is a recorded attestation, not authentication;
never manufacture one for an unreviewed board.

## 2. Create one world, not a separate setup for each shot

For a cast, complete the [character reconstruction loop](ImageBoard.md#character-reconstruction-loop) on the saved world before production. Run `astrally board fit my-board.lock.json my-world.json` after every repair. A single differing pixel in any cast view blocks production. GO remains a separate requirement.

```sh
astrally world services
astrally world schema
astrally world plan my-world.json --go my-go.json
astrally world run my-world.json output/my-world --go my-go.json
astrally world verify my-world.json output/my-world --go my-go.json
```

The JSON is the rebuild source. `world.blend` is one editable scene, in metres,
with models, packed image textures, lights, editable motion curves and
shot-camera markers on a shared timeline. Use a copy for hand edits: the sealed
world is deliberately immutable. Convert approved hand edits back into a new
authored input (or inspect them in Blender separately); there is no Blender to
world JSON importer. The harness uses data-only local mesh assets and does not
open arbitrary user-supplied Blender scripts or run commands from JSON.

- **Geometry and background:** boxes, spheres, sheet meshes, pinned JSON mesh
  packets. Custom textured meshes carry explicit UVs; atlas recipe nodes and
  image textures compile to actual Blender materials.
- **Light and camera:** sun, area lights, sky; per-shot visibility, perspective
  lenses, focus targets and keyed camera motion. Every shot uses the shared
  objects and absolute frame range. Nothing implicitly resets at a cut.
- **Motion and sound:** edit one gust and selected objects and pinned cloth
  sheets react using the same clock as the procedural PCM ambience. Flutter is
  editable shape-key motion, not an interpenetration-safe cloth solver. It does
  not drive all atmosphere, hair, fluids or reflections beyond normal rendering.
- **Render/cache:** Cycles Metal without CPU fallback; validated frames and
  lossless decoded picture/PCM. Only shots with changed effective inputs need
  re-rendering. Metadata-only changes still invalidate artistic acceptance.
  A surviving output directory with bad/missing checksums fails instead of
  silently being reused. Keep artifacts local; a checksum is not a signature.

For a disposable benchmark only:

```sh
astrally world run examples/world/terrace.json output/world-demo --technical
```

The technical sample is deliberately not an artboard-approved film. The two
shots exercise the shared scene; only the wide camera uses the fluttering
banner. The second shot deliberately excludes it so the wind revision can
demonstrate shot reuse. Blender/Cycles Metal requires GPU access on the Mac.

## 3. Astra and the user review the actual CG against step 1

For character shots, bring the chosen frame and protected detail into the
[character review](CharacterFidelity.md). Inspect an [artwork overlay](ImageBoard.md#compare-a-transparent-subject)
from the editable asset alongside the finished shot. Recheck the same contact
or silhouette through the move and the cut. Keep diagnostic captures outside
the sealed world and cite any unresolved discrepancy in the shot observation.

Compare the reconstructed art, lighting, texture, performance and motion with
the locked artwork in still crops and playback. `verify` only proves technical
integrity. Use the returned `board_sha256` (under `art`), `cut_sha256` and
`review_target_sha256` in both attested review files:

```json
{
  "version": "astrally.world-review/1",
  "board_sha256": "<approved board digest>",
  "cut_sha256": "<rendered film digest>",
  "review_target_sha256": "<review target digest>",
  "role": "astra",
  "reviewer": "Astra",
  "verdict": "revise",
  "observations": {"wide": "The bright water distracts from the face in the approved panel."}
}
```

Include an observation for every shot. The second file has role `user` and the
same reviewer name as the GO's user. Run:

```sh
astrally world review my-world.json output/my-world --go my-go.json \
  --astra-review astra.json --user-review user.json --out decision.json
```

A technical preview cannot be promoted by review. Both actual reviews must
accept the exact board/cut/direction for an accepted decision. Changes and
requests to revise are not overridden by render success. The command does not
publish or deliver a film automatically.

Character rigs, face fitting, detailed grooms, coupled cloth and native Metal
shaders are currently separate services, visible in the capability map. They
are not claimed as connected to this world yet. Their integration should
preserve the same editable source and use the same review protocol.
