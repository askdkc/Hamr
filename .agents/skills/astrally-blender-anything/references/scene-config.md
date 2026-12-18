# scene.json

What `solve_scene.py` reads. Metres and degrees throughout. x and y are the plan, z is up, the ground is z = 0. Yaw 0 looks along +x and 90 along +y; pitch is positive looking up.

- [A complete small example](#a-complete-small-example)
- [Surfaces](#surfaces)
- [Points](#points)
- [Grids: tiles, bricks, paving](#grids-tiles-bricks-paving)
- [Relations](#relations)
- [Cameras](#cameras)
- [What makes a good mark](#what-makes-a-good-mark)
- [When it goes wrong](#when-it-goes-wrong)
- [What comes out](#what-comes-out)

## A complete small example

```json
{
  "image_size": [720, 1280],
  "extract_fps": 4,
  "focal_guess": 900,
  "room": {
    "corners": [[0, 0], [-5, 0], [-5, -3], [0, -4]],
    "names": ["north", "west", "south", "east"],
    "height": 2.8
  },
  "points": {
    "socket":       {"on": "north", "obs": {"1": [273, 665], "4": [45, 665]}, "init": [-0.6, 0, 1.0]},
    "corner NE top":{"on": "east+north+ceiling", "obs": {"1": [338, 68], "4": [112, 45]}},
    "desk corner":  {"obs": {"1": [118, 955], "9": [402, 870], "14": [77, 790]}},
    "curtain rod":  {"on": "east", "offset": 0.1, "obs": {"1": [612, 347], "7": [100, 349]}}
  },
  "grids": [{"surface": "floor", "pitch": 0.6, "origin": [-0.2, -0.1],
             "obs": [{"frame": 13, "i": 0, "j": 0, "px": [204, 820]}, {"frame": 13, "i": 1, "j": 0, "px": [315, 822]}]}],
  "relations": [{"type": "distance", "points": ["door top", "door foot"], "value": 2.04, "sigma": 0.02}],
  "cameras": {"1": [-3.3, -1.6, 1.5, 20, 0], "13": [-3.3, -1.6, 1.5, -48, 0]}
}
```

`image_size` is the size of the extracted frames. `focal_guess` in pixels can be off by a quarter; about 0.72 times the long side suits a phone's main camera, less for ultra-wide. Add `"scale_hint": 3` for a courtyard or `10` for a street: it loosens how far things may move from your guesses.

## Surfaces

`ground` (or `floor`) always exists. For a closed room use `room`: corners **counter-clockwise seen from above**, where wall *k* runs from corner *k* to the next one. It also creates `ceiling`.

Anywhere else, list surfaces yourself. Both forms can be combined.

```json
"surfaces": {
  "shop front": {"type": "vertical", "from": [0, 6], "to": [8, 6]},
  "awning":     {"type": "level", "z": 2.6},
  "roof":       {"type": "plane", "points": [[0, 6, 3.5], [8, 6, 3.5], [8, 9, 5]]}
}
```

The first vertical surface is held still, so the world cannot drift; everything else may turn (`angle_sigma_deg`, default 4) and shift (`offset_sigma`). Walls are allowed not to be square because real ones often are not. A vertical surface's normal points to the left of `from` → `to`; run it so that left is towards the camera.

No surfaces at all is fine for a single object. Then give `init` to more points.

## Points

| field | meaning |
|---|---|
| `obs` | frame number → pixel `[x, y]`. Two frames or more, unless the point is on a surface |
| `on` | surfaces it sits on, joined with `+`, up to three. Leave out for free points |
| `offset` | metres in front of the surface, for things like curtain rods |
| `init` | rough position. Needed for a handful of points seen together in one sharp frame; half a metre off is fine |

Putting a point on its surface is worth more than extra marks. It is what keeps a solve stable when the person stood nearly still and panned.

## Grids: tiles, bricks, paving

The best source of scale. Number the joints: `i` along x, `j` along y (for a wall: along it, then up). Use one numbering for the whole scene. `pitch` is joint to joint, one number or `[along, across]`, including the joint itself.

If the far side of a room uses the same tiles but the run between is hidden, its numbering is a guess that can be a whole tile out. Leave those joints out of the first solve, see which number fits, then add them.

## Relations

| type | fields |
|---|---|
| `distance` | two `points`, `value` |
| `z` | `points`, `value`: known height, such as a desk top at 0.75 |
| `same_z` | `points` at one height |
| `same_xy` | `points` directly above each other, such as a lamp and its ceiling rose |
| `from_surface` | `points`, `surface`, `value` |

`sigma` says how sure you are, in metres. Be honest: 0.02 for a measured door, 0.1 for "desks are about this high".

## Cameras

`frame: [x, y, z, yaw, pitch]`, optionally roll. Guess the first sharp frame and every fourth or fifth after it. Someone standing and filming holds the phone at about 1.5 m.

## What makes a good mark

- Small and unmistakable: a corner, a screw, where two edges cross. Not "the middle of the lamp".
- **A real point, not an outline.** The edge of a round vase is a different part of the vase in every frame. Mark where it touches the table.
- Not a reflection, a shadow or anything that moved.
- From sharp frames. Motion blur costs more than a skipped frame.
- Spread over the picture, near and far, not bunched in the middle.
- The same name always means the same physical spot. Two identical sockets swapped between frames is the classic mistake.

## When it goes wrong

| symptom | usual cause |
|---|---|
| one mark misses by 30 px or more, the rest by 2 | it names something else in that frame |
| everything in one frame is off | blurred frame, or marks shifted by reading the wrong grid panel |
| "not solved" frames | too few marks shared with neighbours |
| large stated errors for free points | all views came from one spot; put the point on a surface or give its height |
| focal length far from the guess, curved walls | too few marks near the edges, or an ultra-wide lens |
| sizes all off by the same factor | wrong grid pitch or a miscounted joint |

## What comes out

`solution.json` holds `surfaces` (origin, `u` along, `v` up, normal), `points`, `stderr` (one standard error per axis, in metres), `cameras` (position and rotation), `grids`, `room`, and the focal length `f` with distortion `k1`.

The errors assume your marks are right and the pitch is true. They do not know about a tile you miscounted.
