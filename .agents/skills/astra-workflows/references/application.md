# Applying a workflow

These examples are proposed tests. They describe no completed render.

## A station concourse that flickers in a browser export

Start with [route](workflows.md#route) for the repeated panels. Add [clock](workflows.md#clock) if the issue depends on capture order. Preserve the approved lens, path, sign text and lighting. The reported station defect motivates inspection. It gives no evidence for the cause in this scene.

- Reproduce the first bad sign at the same pose in the live view and a clean export. Capture its object ID and the intended approach vector. Inspect unlit lettering, front faces and every ancestor transform.
- Hide just one of two suspected faces in a diagnostic copy. If shimmer disappears, inspect the shared generator for duplicate geometry. If the fault persists with a single surface, test depth precision and texture minification separately. If only a sequential capture fails, compare temporal history with a clean seek.
- Repair the common cause. Inspect every instance, including the opposite platform, rear faces and previously good signs. Reopen the new revision, repeat both directions and watch the complete decoded move through the landing. Keep the earlier take for comparison.

A useful instruction for this brief is “Preserve the original camera. Find the first failing frame and distinguish mirrored lettering, surface overlap and capture history. Correct the shared source. Show which signs and time ranges you checked and what remains uncertain.”

## A cue shared by a 24 fps edit and 48 kHz sound

Combine [clock](workflows.md#clock) and [sync](workflows.md#sync). For an eight-second loop the deliverable has 192 frames numbered 0 through 191 and 384,000 samples per channel. A contact on zero-based frame 72 starts at sample 144,000. A second shot starting at frame 72 owns that frame. On the preceding shot, end the range just before 72.

Render frame 72 in order and from a restored checkpoint. Compare the gesture and the cue after decoding. For fractional rates, round each absolute sample boundary once and subtract successive boundaries for lengths. Summing a rounded step can drift. Compare the wraparound with a repeated playback, including the audio tail.

## A polished switch with no implementation notes

Use [control](workflows.md#control). The example supports a visual transition. A claim that the author used a specific shader or framework would be speculation. Fit the control to the existing UI toolkit. Test an interrupted keyboard toggle, an immediate pointer reversal and reduced motion. Verify that the active theme, semantic state and settled icon agree. Leave the implementation attribution unknown.

## Carry a decision into the next revision

Use only the fields that help the next person reproduce the result.

| Record | What to include |
| --- | --- |
| Target | User's deliverable, named detail to protect, device or edit interval |
| Evidence | Original link, what was reported, unknowns, local hypothesis |
| Change | Editable layer, old and new revisions, inputs held constant |
| Test | Action or time, expected behavior, counterexample and coverage |
| Result | Observed output, regression check, evidence path, remaining uncertainty |
