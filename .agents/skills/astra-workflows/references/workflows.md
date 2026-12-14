# Workflows from Astra cases

The steps and tests below are local adaptations. Linked posts are credited via the [pinned collection](sources.md). Their claims are unverified. Each recipe link goes to the curator’s interpretation.

## archive

**Reconstruct a place from conflicting records**

Cues · historical historic archival archive archives reconstruction reconstruct plans blueprint blueprints landmark Blender Sutro Palace 建築 復元 図面 史料 古写真 復原

**Use** Choose a place and a date. Separate evidence for the footprint, height and finish. A postcard may establish a roof profile without establishing scale.

**Build** Index plans, elevations and photos by date and viewpoint. Use a known distance to set units. Build one structural bay, repeat it from shared dimensions and reserve a different photo to test the result. Mark inferred backs and missing ranges explicitly.

**Check** Project the roofline, column spacing and openings into the held-out photo. Compare near and far bays before adding weathering. Document the source for each contested feature.

**Repair** If spacing drifts, test lens and scale against several landmarks before moving a column. If dates conflict, separate the eras. Retest every instance after correcting the module.

- [@sharifshameem](https://x.com/sharifshameem/status/2131470229683548483) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/sutro-baths-blender-6-3.md) — Reports using archival plans and photos in Blender, then refining the result. OpenAI affiliation noted.
- [@Dimillian](https://x.com/Dimillian/status/2131468152685121921) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/crystal-palace-blender-6-3.md) — The post identifies Blender for the glass hall. Its measurement method is unknown. OpenAI affiliation noted.
- [Sharif Shameem](https://x.com/sharifshameem/status/2131472455046930477) — The resource index points to a follow-up about separating construction and refinement.

## phases

**Keep a plan, cutaway and construction sequence consistent**

Cues · timelapse phases construction floorplan cutaway walkthrough architecture time-lapse Sagrada 断面 平面図 タイムラプス 増築 建設

**Use** Choose this when the viewer must recognize the same structure across dates or projection changes.

**Build** Give each component a stable ID, a parent and a supported date range. Derive section visibility, plan outlines and full geometry from the same coordinates. Use the last supported phase when a date is uncertain and disclose inferred transitions.

**Check** Scrub one frame either side of each change. Track one corner, doorway and roof joint from plan to perspective and back. Compare the final stage with a separate record.

**Repair** Resolve floating additions in the parent schedule. If anchors jump, inspect the projection, origin and clipping plane. Keep the world fixed while debugging transitions.

- [@krishnerkar](https://x.com/krishnerkar/status/2131877531280347304) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/krishnerkar-347304.md) — Reports gathering plans and archival imagery to model construction history in Blender.
- [@adrianabelarde](https://x.com/adrianabelarde/status/2131606865507414464) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/adrianabelarde-414464.md) — A plan opens into a house. The post does not establish a toolchain.

## route

**Audit a dense environment along its entire route**

Cues · station signs sign signage flicker flickering shimmer z-fighting platform walkthrough parallax city map Three.js Koenji 駅 看板 ちらつき ちらつく チラつき チラつく 街並み 奥行き 高円寺

**Use** Choose this for repeated architectural details, wayfinding, map-based layouts or a walkthrough with surfaces that flicker.

**Build** Trace approach, crossing, turn, departure and landing through near, middle and distant landmarks. Give each readable face an intended approach direction. Inspect instance transforms, front faces and UVs in flat light before restoring materials.

**Check** Travel the actual path and a diagnostic return. Log the first faulty frame, object ID and distance. Look for reversed lettering, doubled panels, popping edges and drift between street and landmark coordinates. Also inspect the adjacent cuts.

**Repair** Distinguish a mirrored transform from a reversed UV by checking the back and the determinant of the parent chain. For shimmer, isolate duplicates, then test near and far clip precision. Fix the shared asset or placement rule and replay all uses at delivery size.

- [@norio](https://x.com/norio/status/2131707015533871262) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/norio-871262.md) — The Three.js platform recipe records a misoriented sign and depth flicker in the author's own result.
- [@foxnet2000](https://x.com/foxnet2000/status/2132075399136088569) — Describes a Three.js district based on a map with individually modeled landmarks.
- [@talkaboutdesign](https://x.com/talkaboutdesign/status/2131915898340421743) — Names OpenStreetMap and OpenFreeMap as inputs to an explorable route.

## painting

**Translate a painted composition into depth**

Cues · painting painted ink scroll illustration landscape world parallax panorama shanshui 水墨 山水 絵巻 絵画 遠景

**Use** Choose this when the style depends on graphic shapes and depth changes over a move. Identify which silhouettes must turn, occlude, cast shadows or reveal a reverse side.

**Build** Record the intended image-space overlaps and color steps at the reference view. Place landmarks by distance. Build true volume wherever the camera reveals side contours or contact. Reserve illustrated planes for deliberately flat, distant elements within a verified viewing cone.

**Check** Compare the original composition and a sideways move at the widest travel. Track two overlaps, the horizon and one ground contact. Inspect newly visible edges in the full playback.

**Repair** If planes swivel or separate, replace the exposed part with shaped geometry. Restore brushwork in surface color while keeping illumination editable. Preserve the approved move.

- [@Khazix0918](https://x.com/Khazix0918/status/2131535183144996911) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/khazix0918-996911.md) — The scroll-inspired world establishes an artistic goal. Its construction is unspecified.
- [@DerekNee](https://x.com/DerekNee/status/2131346725185175783) — This early-access post links a painted landscape project. The layout and view-dependent planes are described in its documentation.
- [OpenShanshui layout](https://github.com/flowith-ai/OpenShanshui/tree/a468ff02c67ef5e705d9072b2dd2dfb31346e6f4) — The project describes shared spatial and camera data and the limits of its painted planes.

## light

**Prove the lighting effect independently**

Cues · lighting bounce relight shadows shader reflections GI illumination WebGL Afterlight 光源 反射 間接光 照明 ライティング

**Use** Choose this when indirect light or surface response is the point of the scene. Choose a patch in shadow, a colored neighbor and a neutral control within the approved set.

**Build** Lock the camera, exposure, seed and material. Save direct light alone, then add indirect diffuse, specular and grading separately. Compare the same region with the colored neighbor visible to light and with a neutral material in its place.

**Check** Move the key or block the light path. Check that color transfer follows the geometry, dark contacts stay attached and highlights move with view. Measure interactive frame time separately from the image comparison.

**Repair** If the patch stays bright, isolate ambient terms, stale probes and baked pigment. If only the final image changes, inspect tone mapping and bloom. Recheck with the original key and a rear light.

- [@Dimillian](https://x.com/Dimillian/status/2131676819099361417) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/dimillian-361417.md) — The author describes starting with an isolated global illumination implementation before expanding the browser scene.
- [@petergostev](https://x.com/petergostev/status/2131720868820656458) — The author reports rendering site images offline in C++. A page displaying them does not demonstrate real-time lighting.

## volume

**Diagnose a moving cloud or fog bank**

Cues · volumetric volumetrics clouds cloud fog mist raymarch scattering atmosphere WebGL GLSL 雲 霧 散乱 ボリューム

**Use** Choose this when a volume loses shape under backlight, flickers during motion or leaves a ghost after a cut.

**Build** Freeze wind, time and seed. Inspect the coarse field, a density slice, light transmittance, direct scattering and the final composite in order. Hold the density field while rotating light. Restore motion and temporal filtering separately.

**Check** Use a thin backlit edge as a stress case. Compare a clean seek with the same time reached through playback. Track silhouette, shafts and disocclusion over the whole move.

**Repair** If the slice is stable but the rim disappears, test smaller integration steps before increasing density. A warped density field is unsafe as a distance bound. Invalidate history on cuts and recompute the affected light cache after edits.

- [@OdinLovis](https://x.com/OdinLovis/status/2131825651758125216) — Connects a cloud experiment to a public renderer.
- [Cloud Lab renderer](https://github.com/lovisdotio/cloud-lab/blob/main/engine/README.md) — The renderer documents separate inspection passes, explicit time and history handling.

## edit

**Direct a short film through revisions**

Cues · film cinematic teaser launch trailer video vertical story edit directing storyboard feedback pacing 短編 映画 演出 編集 縦動画 絵コンテ

**Use** Choose this for a launch, teaser or short where successive revisions could obscure the point. Identify what the viewer should understand by the last beat and the detail that proves it.

**Build** Once the required art is approved, give each beat a frame interval, a visible change, a sound cue and a link to the next beat. Separate recurring moves from shot-specific parameters. Keep the chosen take intact while testing a different rhythm or crop.

**Check** Play the complete inexpensive cut with sound at target cadence when the production gates permit it. Then inspect a muted pass for lost causality. Record the first ambiguous time, what the viewer sees and what must survive.

**Repair** If a reveal reads late, adjust staging, shot duration or sound lead one at a time. Compare the alternate at the same edit points. Update the editable source and replay through the next cut.

- [@OpenAI](https://x.com/OpenAI/status/2131466959531442389) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/gpt-6-3-astra-launch-film.md) — The launch post attributes the result to the model. Human input and production steps are unspecified.
- [@MatthewBerman](https://x.com/MatthewBerman/status/2131483662709592168) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/most-ai-slop-video-6-3.md) — A deliberately open-ended vertical brief. It offers no renderer evidence.
- [Dominik Kundel](https://x.com/dkundel/status/2131522632688291959) — The resource index describes a concept brief, a reusable motion library and feedback kept in one thread.
- [@Opi](https://x.com/Opi/status/2131805509443580335) — Reports coded previsualization, editing and upscaling with music produced separately.

## clock

**Render a reproducible sequence in code**

Cues · C++ Metal WebGL2 deterministic seed render sequence loop film export frame frames ffmpeg Lanternfall 動画 ループ 連番 カット 書き出し

**Use** Choose this for offline frames, a reproducible interactive tour or a sequence assembled from separate modules. Distinguish a live simulation from a frame-addressable render.

**Build** Define the rational frame rate p/q, half-open shot ranges [start, end), coordinate units, seed and cue IDs once. Frame i samples time i·q/p. Map audio boundaries to round(i·q·sampleRate/p). Wait for resources. For stateful motion, restore a checkpoint and replay fixed steps.

**Check** Render a boundary in order, then seek back from a later time. Compare poses, seeds and the clean image. Check frame count, first and last cues, decoded duration and the loop seam. Keep renderer timing separate from playback cadence.

**Repair** If seeking differs, isolate unseeded draws, wall time, simulation state or temporal history. If audio drifts, compute each boundary from the absolute index. For a loop render [0, N) and compare frame N with zero diagnostically.

- [@studio_yebisu](https://x.com/studio_yebisu/status/2131579293029597259) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/studio-yebisu-597259.md) — Reports a C++ film with 19 shots and no filmed plates. The renderer internals were not given.
- [@lemomo_ai](https://x.com/lemomo_ai/status/2131642526520238343) — Reports a Blender film with a custom C++ and Metal renderer and several revisions.
- [@RezAIT00](https://x.com/RezAIT00/status/2131537596882825381) — The post links a production brief with a shared timebase.
- [Lanternfall specification](https://github.com/RezAIT00/agent-demos/blob/c85157cae873a47ed1a49f9131f2d7d39fafdf2f/prompts/lanternfall/CONTRACT.md) — This published specification defines repeatable frame sampling and audio cues. Its targets remain unverified.

## transfer

**Move an editable asset between runtimes**

Cues · pipeline handoff interchange import export Blender Three.js WebGPU Unreal rig rigging skeleton cape GLB glTF 移植 連携 アセット 骨格 リグ

**Use** Choose this when a model, rig or world moves between authoring and playback tools. List which program owns geometry, deformation, lighting, sound and camera state.

**Build** Carry one representative asset through the entire path first. Save its source ID, units, axis convention, pivot, material channels, bind transforms and animation range. Capture the same pose and camera in each runtime, then restore secondary motion.

**Check** Compare projected landmarks and joint extremes, the underside, normal direction and contacts at a turn and stop. Test the actual delivered build after reload. Record substitutions for unsupported materials or motion.

**Repair** If rigid parts drift together, check unit conversion and parent transforms. If only flexible parts drift, inspect inverse bind matrices, weight normalization and cache sampling. Correct the exporter or shared asset and retest dependent instances.

- [@xikhar](https://x.com/xikhar/status/2131710174582960467) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/xikhar-960467.md) — Unreal, fal and Blender are named. Their respective jobs are unknown.
- [@TokenGremlin](https://x.com/TokenGremlin/status/2131539183445446770) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/tokengremlin-446770.md) — Reports procedural assets, a rig and cape, Blender and Three.js. The transfer format is unspecified.
- [@davis7](https://x.com/davis7/status/2131482130106773628) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/sci-fi-worlds-thread-6-3.md) — Reports custom assets and distributed renders during early access. The film and game are separate deliverables.

## play

**Prove the playable loop before adding content**

Cues · games game physics racing driving exploration underwater controls fixed-step gameplay Three.js WebGPU Aftershock Slopwater ゲーム 操作 レース 探索 物理

**Use** Choose this for an original interactive world. State the input, immediate response, consequence, recovery and reason to try again. Keep the fundamental action readable when the scenery changes.

**Build** Implement one complete route or interaction. Advance simulation on fixed steps, interpolate for display and drive sound from the same state. Record an input trace. Add environment variation or a guided tour only after testing control and reset.

**Check** Replay the trace at two display rates. Check checkpoints, collisions, pause and resume, focus loss, restart and return from the tour. Try a wrong turn, a fast contact and a second session. Inspect camera obstruction and dropped frames.

**Repair** If outcomes depend on refresh rate, inspect input sampling and integration. If the world reads poorly, recover landmarks, audio direction or clear space around the player. Repeat the original route after restyling.

- [@TokenGremlin](https://x.com/TokenGremlin/status/2132062028676112460) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/tokengremlin-112460.md) — Reports a driving prototype followed by a world redesign, with independent physics timing and synthesized audio.
- [@skirano](https://x.com/skirano/status/2131468244158726622) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/linea-gt-racing-game.md) — Early-access account of multiple race modes. The engine and test method are unspecified.
- [@theo](https://x.com/theo/status/2131472985521607127) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/slopwater-underwater-game.md) — Early-access exploration example. The post identifies the browser, without an engine.
- [@mattshumer_](https://x.com/mattshumer_/status/2131474253505573013) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/aftershock-destruction-game.md) — The interactive result illustrates a visible consequence. The collection notes the author’s investment in the host.
- [@akakuma0219](https://x.com/akakuma0219/status/2131561938668945746) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/akakuma0219-945746.md) — Reports browser gameplay built with Three.js alone.

## package

**Verify a self-contained build against its budget**

Cues · offline portable size single-file standalone bundle HTML kilobytes KiB ARM budget Metal Sunwind 容量 単一 オフライン

**Use** Choose this when delivery specifies one file, no outside assets, a byte ceiling or a target device. These are separate claims. Clarify whether the limit applies to source, archive, executable or the whole runnable payload.

**Build** Keep editable sources. Inventory code, shaders, fonts, textures, audio and runtime dependencies. Measure the actual artifact after packing. Prefer shared geometry and seeded variation for repeated details. Record which libraries the host supplies.

**Check** Cold-start in a clean profile with networking disabled and an empty cache. Exercise late-loading paths and audio after input. Count the bytes including embedded data and report dependencies, load time and frame pacing on the intended target.

**Repair** If startup fails, trace the first missing import, worker, font or texture. If oversized, reduce the largest contributor and check close-ups and transitions at equal resolution. A warm cache can hide missing files.

- [@TokenGremlin](https://x.com/TokenGremlin/status/2131553197080576035) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/tokengremlin-576035.md) — Reports a landscape in one HTML file without external assets. No engine is specified.
- [@0x00B1](https://x.com/0x00B1/status/2131492760255369600) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/arm-assembly-64k-demo.md) — Reports an ARM assembly size challenge on Apple silicon. The author lists an OpenAI affiliation. Build details are missing.
- [@ivanfioravanti](https://x.com/ivanfioravanti/status/2131621317094875325) — Reports a Swift and Metal demo with a combined executable and shader size.
- [@Jackson77li](https://x.com/Jackson77li/status/2131969865795674217) — Describes an offline web scene and a separate frame export.

## contact

**Make a physical cause visible**

Cues · contact fall push slide glass rigid body physics collision prop grasp paw 接触 落下 重心 小道具

**Use** Choose this when a small contact must explain a larger movement. Identify the driver, the supported object, support edge and downstream response.

**Build** Record approach, first contact, force transfer, release, support loss, impact and settle in one coordinate system. Inspect the collider and render mesh together. Preserve velocity when changing control from animation to simulation.

**Check** Step through contact from the shot and a side view. Check for a gap before motion, penetration, sliding, an implausible pivot and an early impact cue. Replay at speed for weight and follow-through.

**Repair** An early response suggests an oversized proxy or pre-keyed motion. A jump on release suggests lost velocity or a pivot change. Correct the shared setup, rebuild dependent caches and inspect all contacts.

- [@gabrielchua](https://x.com/gabrielchua/status/2131479019971555620) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/cat-glass-test-6-3.md) — The post describes a short contact-and-fall test. The author lists an OpenAI affiliation. No solver or rig is specified.
- [@0xDeliriumm](https://x.com/0xDeliriumm/status/2131901826706424164) — Reports tracked finger motion transferred into a simulated hand. The reported accuracy has not been reproduced.

## illusion

**Make a shape readable only through motion**

Cues · dash noise motion-only temporal perception optical pattern 錯視 残像 動き

**Use** Choose this when a figure should emerge during playback and disappear on pause. Treat the recipe's proposed construction as a hypothesis.

**Build** Match mark density, size, orientation and color distributions across the field. Change temporal correlation inside the intended figure while keeping each frame statistically similar. Seed the pattern so a single change can be compared.

**Check** Inspect shuffled stills at several times for leaked contours. Then play the ordered frames at delivery cadence. Compare the lossless sequence and decoded result for compression smears or unintended edges.

**Repair** If a still reveals the figure, equalize sampling near its boundary. If motion loses it, tune track lifetime and relative velocity independently. If encoding introduces a halo, inspect the encoded blocks before changing the art.

- [@Elizaveta_ai](https://x.com/Elizaveta_ai/status/2131841074440118479) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/elizaveta-ai-118479.md) — A post shared by this account describes a pause-dependent illusion. Creator and construction are unknown.

## sync

**Drive sound and movement from a shared event list**

Cues · audio sample samples music instrument guitar piano performance waveform rhythm Foley soundtrack 音楽 音声 演奏 同期 効果音

**Use** Choose this for an instrument, synchronized gesture, or edit built from original or authorized audio. Distinguish audible onsets from inferred physical actions.

**Build** Mark event ID, source sample range, onset, articulation, intensity and confidence. Use the audio clock for playback. Derive the visible preparation, contact and release from the same events. Keep dry sound, effects and mix separately auditionable.

**Check** Isolate a fast pair of attacks, a sustained change and a rest. Compare contact frames against the waveform at the start and end, then listen to the whole decoded cut. Check seeking and looping for duplicated attacks or clicks.

**Repair** A constant offset suggests latency or encoder delay. Growing drift suggests a rate mismatch. Repair the clock mapping before moving individual events. Where gestures are ambiguous, document the interpretation.

- [@_mnat_](https://x.com/_mnat_/status/2131961432640258138) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/mnat-258138.md) — The author describes approximating a playing gesture and timbre for a browser instrument. The synthesis algorithm is unknown.
- [@_mnat_](https://x.com/_mnat_/status/2131543256177750305) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/mnat-750305.md) — The post describes a sample-based edit. It does not establish a particular sampling pipeline or reuse rights.
- [Michael Wall](https://x.com/sound4movement/status/2131466762399162531) — The resource index links a musician's account of working from recordings.

## control

**Make an animated UI control reliable**

Cues · UI toggle switch theme interaction component microinteraction accessibility web keyboard glass ダークモード 切替 操作部品 スイッチ

**Use** Choose this when a transition represents real application state. Specify the semantic value, focus, accessible name and final appearance at each endpoint.

**Build** Use one state owner. Map progress to the changing silhouette, lighting and background. Start an interrupted transition from its current value. Give reduced-motion users clear endpoint feedback without relying on movement.

**Check** Toggle by keyboard and pointer, interrupt at mid-transition, reload if persistence is required and check focus, contrast, hit target and announced value in both states.

**Repair** If the screen and state disagree, remove independent timers and stale completion callbacks. If glare obscures the value, separate the highlight from the state indication and test both backgrounds.

- [@matteodotsui](https://x.com/matteodotsui/status/2131776178218561556) · [recipe](https://github.com/flowith-ai/awesome-gpt-6.3-astra/blob/52562efa62984ae97dfba7bb0278827cbffe75e1/skills/gpt-6-3-astra-cases/recipes/matteodotsui-561556.md) — A glass theme switch illustrates a transition between two states. Implementation and framework are unknown.

## explain

**Tie an explanation to its source and narration**

Cues · explainer visualization visualisation chart data dataviz diagram narration captions education patent labels typography 解説 図解 可視化 字幕 ナレーション

**Use** Choose this when a viewer must be able to connect a number, label or physical explanation to a source. Choose one testable claim per beat.

**Build** Map each claim to a figure, row, unit or observation. Derive plotted positions and labels from the same values. Time the reveal to the spoken phrase or reading interval. Project text bounds in the requested aspect ratios and reserve caption space.

**Check** Recalculate representative values and endpoints. Inspect labels at entry, maximum overlap, camera turns and exit at delivery size. Listen for statements made before the corresponding evidence appears. Identify any decorative transformation.

**Repair** Correct data or unit errors at the source. For collisions, reorder reveals or rearrange anchors per aspect. Recheck the complete sequence with captions instead of shrinking all type.

- [@cshapiro](https://x.com/cshapiro/status/2131853995526504647) — Reports a patent document as input to an explainer.
- [@okbinnie](https://x.com/okbinnie/status/2131504412111818797) — Describes visualizing intermediate computations of a locally trained model.
- [@AveryRunsAI](https://x.com/AveryRunsAI/status/2132042866725695689) — Links a code-driven explainer project.
- [Explainer Video guide](https://github.com/doorlessai/explainer-video/blob/785e6162f8dc9aaac1385fb7ce8cfcea9e7e36ee/skills/explainer-video/SKILL.md) — The implementation guide describes timing from narration and checking registered text in different aspect ratios.

## compare

**Compare two implementations against the same brief**

Cues · comparison A/B benchmark compare alternatives style reference evaluation parity matched 検証 比較 見比べ

**Use** Choose this when comparing two renderers, looks or implementations. Decide which question the comparison can answer. A shared prompt tests interpretation. A renderer comparison also requires matched inputs.

**Build** Freeze a source revision, assets, crop, lighting, time samples, exposure, hardware and quality budget wherever applicable. Record exceptions. Select ordinary and difficult examples before seeing the outputs. Keep editable versions and results separate.

**Check** Review matched outputs without identifying labels when appropriate. Compare target fidelity, local regressions, motion and cost separately. Check whether a difference survives disabling post effects and whether it persists on a held-out view.

**Repair** If an input differs, rerun with matched inputs or narrow the claim. When candidates fail different protected requirements, keep both findings open. Preserve the sources and record exactly what changed.

- [@manxlab](https://x.com/manxlab/status/2131690517624971515) — Reports giving two systems the same Three.js task. That alone cannot isolate a renderer.
- [RezAIT00](https://github.com/RezAIT00/agent-demos) — The resource index describes published prompts and saved generations for comparison.
- [Peter Gostev](https://github.com/petergpt/cpp-3d-styles) — The resource index points to a C++ style collection. An example can suggest a look without dictating the content.

## iterate

**Resume a multi-stage build without losing prior decisions**

Cues · iteration revision automation agents persistent resume handoff feedback repair audit 改善 差し戻し 引き継ぎ 再開

**Use** Choose this when a long job crosses tools or attempts. Identify the current artifact, the requested outcome, a protected result and one unresolved failure.

**Build** Keep a compact record of input versions, selected take, reproducible failing case, attempted change, actual result and next dependency. Give each stage a named output and verification step. Separate construction from refinement so later changes can be attributed.

**Check** Reopen the saved artifact in a fresh process. Reproduce the previous check, test a second case and identify every dependent output that must be rebuilt. Verify the actual files and current evidence before resuming.

**Repair** If successive attempts leave the symptom unchanged, test whether the edited layer drives the output. Check stale caches and coordinate conversions. Change the method if needed, retain prior takes and report any genuine blocker.

- [@LumenGameDev](https://x.com/LumenGameDev/status/2131753865142022325) — Describes exploring different construction methods against a target diorama.
- [@reach_vb](https://x.com/reach_vb/status/2131819093120471546) — Reports shot alignment with OpenCV and refinement by cut.
- [@tripoai](https://x.com/tripoai/status/2131692613615132984) — Describes checking a layout before transferring selected elements to other tools.
- [Dominik Kundel](https://x.com/dkundel/status/2131537806073684464) — The resource index links a long-run prompt scoped to a single rendering target.
