# Astrally production

## Highest priority — artwork comes first

For every new production or design revision, first inventory the cast and all
required artwork. Create and inspect the actual images before shot boards,
modeling, rigging, animation or rendering. For **every character**, require at
least ten distinct images. Show the whole figure from head to toe in front,
front three-quarter, profile, rear three-quarter and back views. Add one
neutral unclothed body design study and detailed close-ups of hair texture,
eye shape, nose shape and mouth shape. Use a non-explicit stylized mannequin
for the body study, with a fitted opaque base layer for minors or realistic
human designs. Add views until every required detail is visible. Missing
artwork blocks production. Follow the [image board contract](docs/ImageBoard.md).

## Mandatory character reconstruction loop

After artwork approval, lock the art as the bottom comparison layer. Place
the registered CG above it. For every character, render all required views
from one saved editable revision. Run `astrally board fit` and inspect each
overlay, difference mask and CG alone. If even one pixel differs in any
RGBA channel, repair the responsible 3D layer, reopen a fresh revision,
rerender **every** view and repeat without a retry limit. Never average
errors, relax the target, trace over the render or use art to fill holes.
Change the construction method if progress stalls. A blocker or interrupted
run leaves the character unfinished. Preserve evidence and resume the loop.
Do not advance to animation, final rendering or delivery until all views
match and independent visual and geometry checks pass.

At the start of an Astrally production, read the complete `agent_context`
from the handoff or run `astrally agent context` once. Apply the skills that
fit the brief. Keep the production context out of the blind reviewer's input.

The [cinematic review skill](.agents/skills/astrally-cinematic-review/SKILL.md)
is mandatory for every new or revised film, animation and walkthrough. Apply
it before planning and require a blind pass on the selected stills before
the one full-quality render. Preserve the director's chosen visual style.
