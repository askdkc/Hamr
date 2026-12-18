# 3D scans: phone LiDAR and RealityScan

A scan is optional. The video still gives the camera path, small details, colours and light. A scan adds three things:

| | LiDAR | Photogrammetry (RealityScan) |
|---|---|---|
| Real size with nothing of known size in the video | yes | no, it needs one measured distance |
| Walls, ceiling and corners with nothing to mark on them | yes | patchy on plain or shiny surfaces |
| Cameras without marking points by hand | no | yes, when it places enough frames |

- [Getting the scan in](#getting-the-scan-in)
- [Running RealityScan](#running-realityscan)
- [Check a solve against it](#check-a-solve-against-it)
- [Let it give the video its size](#let-it-give-the-video-its-size)
- [Use RealityScan's cameras](#use-realityscans-cameras)
- [Building with a scan](#building-with-a-scan)
- [How much to trust it](#how-much-to-trust-it)
- [When it goes wrong](#when-it-goes-wrong)

## Getting the scan in

The commands use the project's own Python, from "Set up Python" in `SKILL.md`. On Windows it is `.venv/Scripts/python`.

```
.venv/bin/python scripts/scan.py prepare scan.ply work/scan
```

Ask for **PLY** first. `prepare` also reads OBJ and LAS. Turn GLB, FBX, USDZ or STL into PLY with Blender:

```
blender -b -P scripts/blender/convert_scan.py -- scan.glb work/scan.ply
```

It cleans the scan, levels it, stands the floor at z = 0, turns the biggest wall square to the axes and names the flat surfaces (`floor`, `ceiling`, `wall-1` the biggest, and so on). It prints their sizes and the distances a tape could measure between them.

**Then look at `plan.png`.** The names mean nothing until you have seen which wall is which. A wardrobe front can be a "wall". Check the printed size against what you know: an OBJ or FBX can be 100 times too large (`--scale 0.01`), and an OBJ is read as y-up unless it came from RealityScan (`--up` overrides).

RealityScan's own PLY and OBJ are recognised as photogrammetry. For a LAS, or a model from another photogrammetry tool, say so with `--kind photo`, or it is taken as LiDAR in metres.

A photogrammetry scan has no size until you give one:

```
.venv/bin/python scripts/scan.py prepare mesh.ply work/scan --known wall-1:wall-3=4.20
.venv/bin/python scripts/scan.py prepare mesh.ply work/scan --known floor:ceiling=2.60
.venv/bin/python scripts/scan.py prepare mesh.ply work/scan --known 0.2,1.4,0:2.1,1.4,0=1.90     # two points read off plan.png
```

Use the longest distance you can measure well. If the RealityScan project already had a distance defined, pass `--scale 1` instead. Do not apply the `.rsInfo` file beside the export: it maps back to RealityScan's internal frame and can undo the scale.

## Running RealityScan

On Windows with RealityScan installed, from frames to a mesh and cameras in a minute or a few:

```
.venv/bin/python scripts/frames.py extract clip.mp4 work/frames --fps 8
.venv/bin/python scripts/realityscan.py work/frames work/rs
```

Open RealityScan by hand once first. Signing in and accepting Epic's terms are the person's to do. The script runs it without a window, treats all frames as one lens, meshes the largest piece and exports `mesh.ply` and `cameras.csv`.

By hand, or from another tool: set one calibration group for all frames, align, and export the model as PLY and the registration as **Internal/External Camera Parameters**. Not `.xmp` files: their camera positions were 17 cm off the mesh in our test.

Use more frames than for marking (6 to 8 a second). Read how many frames it says it placed. The rest are left out of both the mesh and the cameras.

## Check a solve against it

Solve from marks as usual, then:

```
.venv/bin/python scripts/scan.py align work/scan work/solution.json
```

It lines the scan up by its walls and prints, per surface and per distance, where the two disagree, with `<-- check` where the gap is bigger than the scan's own error. `aligned.ply` is the scan on top of the solve.

When it cannot tell which way round the room is (it says `AMBIGUOUS`), or the two share too few walls:

```
.venv/bin/python scripts/scan.py align work/scan work/solution.json --match north=wall-2 east=wall-1
.venv/bin/python scripts/scan.py align work/scan work/solution.json --pick "door foot=1.20,0.40,0" "desk corner=-0.6,2.1,0.75" "0,0,0=3.1,-1.2,0"
```

`--match` names walls by what they are in `scene.json` and in `plan.png`. `--pick` takes three or more spots as `solve=scan`, where the solve side is a point name or `x,y,z`. Picks are used as given, so click carefully and spread them out. If the scan was built from these same frames, `--cameras cameras.csv` lines them up exactly.

A disagreement is a question, not a verdict. Look at the frame and at the plan before deciding which of the two is wrong.

## Let it give the video its size

For a video with no tile, brick or door to measure. Solve once (the sizes will be off), align, then:

```
.venv/bin/python scripts/scan.py feed work/scan work/scene.json work/solution.json work/scene_scan.json
.venv/bin/python scripts/solve_scene.py work/scene_scan.json work/solution.json
```

`feed` starts the surfaces where the scan has them and adds wall-to-wall distances with an honest `sigma`. It needs points marked `"on"` two facing surfaces that the scan also found. A tape measure beats a scan: if `scene.json` already has a grid or a known distance, `feed` adds no scan distances unless you pass `--size`.

You can also start from the scan: `scene_surfaces.json` holds its walls in the form `scene.json` takes under `"surfaces"`.

## Use RealityScan's cameras

No marking at all:

```
.venv/bin/python scripts/scan.py prepare work/rs/mesh.ply work/scan --known floor:ceiling=2.60
.venv/bin/python scripts/scan.py cameras work/scan work/rs/cameras.csv work/solution.json --frames work/frames --fps 8
```

`--fps` must be what the frames were extracted at. The result is a `solution.json` that `kit.add_cameras`, `measure.py`, `fit_look.py` and `compare.py` take as they are. It has the scan's surfaces and no `room`, so build walls with `Surface(sol, 'wall-1')` rather than `shell`.

Check it before building: put the scan in the Blender scene, render from a few solved cameras and lay the renders over the frames. Edges should sit on edges. If many frames are missing, or the mesh is mush, mark points and solve the ordinary way.

## Building with a scan

```python
scan_reference('work/scan')                     # kit.py: the aligned scan in Blender, never rendered
```

```python
s = Scene('work/solution.json'); s.use_scan('work/scan')
s.scan('wall foot', 12, (300, 900))             # measure.py: what the scan has behind that pixel
```

Model flat things as flat things. Take walls from the fitted planes and corners from where they meet, not from raw scan points, which round every edge off. Label what came from the scan and say so:

```python
evidence(obj, 'measured', 'from the LiDAR scan', 0.03)
```

The scan's furniture, mirrors and glass are where it is worst. A mirror shows up as a room that is not there.

## How much to trust it

Against a survey laser scanner, on public data:

| | error in distances |
|---|---|
| iPad LiDAR, wall to wall (3 rooms, 102 distances) | 2.2 cm typical, 95% within 5 cm, worst 6.3 cm. Reads about 1% small |
| RealityScan from 44 good stills, one known distance | 1.3 cm typical, worst 9 cm (one scene) |

The same photographed room, scanned three times with the iPad, gave distances that differed by 2.7 cm (median).

Phone video is harder than stills. One 30 second clip of a bathroom with mirrors and glossy tiles: RealityScan placed about a third of the frames (79 of 237). For those, camera positions were 2 cm from the iPad's own tracking, and after fitting the size the mesh was 2 cm from the LiDAR mesh. Runs on the same frames did not give the same count twice.

**Not tested:** iPhone, exports from Polycam, Scaniverse or other apps, outdoor scenes, and `feed` on real footage (only on the made-up room).

## When it goes wrong

| symptom | usual cause |
|---|---|
| sizes 100x out | the file's units: `--scale 0.01` |
| walls come out as slopes, or no floor | the up axis: `--up y` or `--up z`. Sideways frames do this to RealityScan |
| `AMBIGUOUS`, or walls matched to furniture | name them with `--match`, or use `--pick` |
| few surfaces found | a small or cluttered place, or a patchy photo scan. Try `--tol 0.04` |
| RealityScan places few frames | fast motion, plain walls, mirrors, gloss. Film slower, extract more frames |
| the script's RealityScan run stops at the time limit | a sign-in or licence window is waiting: open RealityScan once by hand |
