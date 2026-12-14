# Astrally: one editable world
After artwork approval, use the [artwork-to-3D surface pass](SurfaceProduction.md#artwork-to-3d)
during model generation. Inspect the generated Metal lighting study for
each character and object before accepting the shaded model.



Astrally gives Astra a creative toolset with shared coordinates, an absolute edit
clock and common artifacts. `astrally world services` distinguishes services
composed in a scene from standalone craft tools. This workflow does not submit
work to another AI or service.

Start with [Astrally's film direction principles](../SOUL.md). Give the audience
something to follow through the cut. Carry that decision from the board into
the shot's `intent` and `beat`.

For lighting studies on an existing world, see [Astrally Studio](AstrallyStudio.md).
Its local light table, score, film and editable project archive are technical
previews. Keep the production board and review process below for final work.

For production films, apply the [mandatory cinematic review](../.agents/skills/astrally-cinematic-review/SKILL.md)
from planning through playback. After board GO, use a cheap timed preview and
review representative stills before spending the full render budget. Keep the
review log outside the sealed world. The CLI does not attest to a blind review.

## Step comparison

When matching an original video, add `original_video` to the world JSON with
the local relative `file` and its `sha256`. Keep the pin across revisions.
World frame zero corresponds to the first displayed original frame. Use an
approved trimmed source for a different starting point. Original productions
without a source video retain their existing workflow.

After every visual step, capture a fresh PNG from the working camera or render
a preview clip. For example, check frame 36 at 24 fps or a clip starting there.

```sh
astrally world compare original.mov pose.png checks --step pose --offset 36/24
astrally world compare original.mov movement.mp4 checks --step motion --offset 36/24
```

The offset is in seconds and defaults to zero. Each displayed preview frame
uses the original frame on screen at that instant, including variable frame
rates. Video captures fit within 960 × 960 pixels. The comparison matches
raster sizes without cropping and computes RGB SSIM over 8 × 8 blocks.
Every frame must score at least 0.95 before rounding. This measures similarity
at preview resolution. Check faces, timing and fine detail visually as well.

Each attempt writes a new private directory with the worst pair, absolute
difference PNG and `report.json` containing hashes, original frame indices
and per-frame scores. Inspect these files and record the finding. The standalone
`compare` command only has rendered pixels. For an editable world use the
automatic repair loop from the start.

```sh
astrally world run world.json cache --technical
```

For production supply the actual `--go` file in place of `--technical`.
A score below 0.95 triggers automatic diagnosis and rerendering. The loop
estimates brightness and color error, the center of the difference and image
translation. It projects model origins into the failing camera and tries edits
to the corresponding model, material, light, sky, exposure or camera. It keeps
the revision that reached the latest shot, then favors the highest minimum
score there. Mean score only breaks ties. Failed probes return to the best
revision. If individual edits stall, it tries combined changes.

The source stays intact. Each attempted world is a new JSON beside it.
Inspect `repair.json` beside each failed comparison, and the final result's
`repair.revision` and `repair.journal`. Run again with the same source and
cache to resume. Verify and review recheck the selected revision without
making edits. The search has no retry cap or guarantee of convergence. Stop
with Ctrl-C to inspect a plateau or change the construction. Missing assets,
changed pins, rendering errors and invalid evidence require correction.
A new production revision with a cast needs fresh registered captures and
its own exact fit receipt before rendering. Never carry forward old evidence.

With the pin, `world run` checks each shot before rendering the next, then
checks the assembled master. Cached shots, verification and review go through
the same tests. Studio checks proof stills and keeps local copies of the source
in the table and take. The project ZIP omits the private original and comparison
images. Restore the pinned source as directed in the archive before rebuilding.
The 95% threshold never replaces exact character fit or creative approval.

## 0. Complete the mandatory artwork pass

Inventory and create the [required artwork](ImageBoard.md#required-artwork)
first. Inspect at least thirteen distinct studies per character before composing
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

```sh
astrally world cues my-world.json
```

For a cast, run [eight-view verification](ImageBoard.md#eight-view-verification), reach at least 90% on every artwork from one revision, then complete the [character reconstruction loop](ImageBoard.md#character-reconstruction-loop) on the saved world before production. Run `astrally board fit my-board.lock.json my-world.json` after every repair. A single differing pixel in any cast view blocks production. GO remains a separate requirement.

Use this cue sheet before rendering. It reads the world JSON alone, sorts shots
by edit time and gives each inspection frame, corresponding 48 kHz sample,
score notes starting on that frame and both sides of the next cut. An onset is
a written note. Listen to the mix to check its level and timing.

For new films, use a `beat` on every shot. Here is a first shot from a two-shot
edit. The `bridge` describes what should happen across frames 35 and 36.

```json
{
  "start": 0, "end": 36, "camera": "macro",
  "intent": "Make the viewer believe this tiny globe fills the sky.",
  "beat": {
    "frame": 26,
    "focus": "Read the veins of the sun as the globe softens.",
    "motion": "Watch the equator sweep left.",
    "sound": "Leave room for one high glass note.",
    "bridge": "Continue the orbit into the wide shot on the bell.",
    "region": [0.49, 0.2, 0.87, 0.64]
  }
}
```

Use an absolute zero-based frame within `[start, end)`. Include a bridge on
each outgoing shot and omit it on the last. A world without beats retains its
midpoint inspection frames. The text guides the artist. Set actual focus,
animation and sound in the camera, model and score controls. Changing a beat
changes the review target while preserving scene, shot, audio and cut keys.

The optional `region` gives left, top, right and bottom edges from 0 to 1,
measured from the top left. Box a detail that should move. On `run` and
`verify`, inspect `region_holds` for runs of identical decoded RGB crops in
the master. A hold of `[17,20]` covers frames 17 through 19. Each shot starts
a new comparison. A held pose can be intentional. Camera movement, noise or
lighting changes can hide stutter inside the box. Play the film at speed,
step through the suspect motion and inspect the source keys before deciding.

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

Include an observation for every shot. Cite the frame, the readable detail,
the motion and the audible cue. Check the bridge on both sides of each cut.
The second file has role `user` and the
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
