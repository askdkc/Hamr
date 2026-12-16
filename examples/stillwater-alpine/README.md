# Stillwater Pass · Alpine light

The sunrise draws a bright path across the lake. As the camera clears the near rocks, the cabin doorway and its broken reflection take over.

![Stillwater at sunrise](view0.png)

After [building the scene](#editing-and-rebuilding), open **Stillwater Alpine.blend** in Blender 5.3 and use Cycles rendered view. All geometry, materials, lights and animation live in this file. The scene is designed for the four cameras in collection 00. The landscape has boundaries outside these views.

[Crossing](Crossing.mp4) follows the camera for two seconds at 24 fps. [Comparison](Comparison.mp4) shows the original above the revision, synchronized to the same 48 frames. The films are silent. Open [the local gallery](review-board.html) to compare four full-resolution stills. Select a picture to inspect the original PNG.

| View | What to check |
| --- | --- |
| 01 · Crossing | Watch the near rocks slip left. Check the summit against the moving treetops and the door against its reflection. |
| 02 · Waterline | At grazing angles the surface reflects the sky. Follow the small ripples around the jetty. |
| 03 · Lantern | Look through the front glass at the cedar lining, lamp, books and linen. |
| 04 · Approach | Look down through the water at the stones and the sloping shelf. This angle was used to check post depth. |

## Changes to the scene

- **Mountains.** Three ranges overlap along the valley. Their offset ridges, ravines and joints carry snow according to elevation, slope and local concavity. The generator calculates an approximation of self-shadow and haze for the distant terrain. These colours live in the Geology mesh attribute. To move the sun substantially, revise the terrain lighting in the generator as well as the scene lights and sky.
- **Forest.** The detailed fir and larch meshes have tapered trunks, branches and small sprays of foliage. Trees share mesh data. Edit a shared mesh to change its entire family, or make a single-user copy for an individual tree. Far-bank trees use simplified crowns and a shaded layer of mist.
- **Water.** Three moving noise scales perturb the surface normals. A Fresnel term controls the balance of reflection and refraction. The colour of the lakebed changes with depth. The ripples are a shading effect on a flat surface. There is no fluid solver, splash system or simulated sediment transport.
- **Light.** The sky carries the solar disc and the lake reflects it. Warm directional light grazes the trees, cooler fill opens the shadows and local lights illuminate the cabin. The distant mist and clouds are procedural shading effects.
- **Structure.** The scene retains the cabin location and camera move. The depth check casts a ray down through each pier or mooring centre. Eight supports needed lengthening when the revised shelf became visible. All four packaged stills and the movie use the corrected footings.

The visual reference was [Watershed](https://github.com/Leonxlnx/watershed), particularly the alpine and evening stills. The composition sketch from the first Stillwater study is included for context. The scene contains original procedural assets.

## Editing and rebuilding

The editable file has a keyed camera. To change the move, adjust the camera location keys at frames 1 and 48. The three other cameras are static. For the original appearance use frame 1 in each still view. The reference renders use AgX with Medium High Contrast.

Run these commands in a shell from this example directory. Blender writes both scenes into a fresh working folder. The builder first creates a camera-relative scene for the Astrally review workflow. The edit script transfers that translation to the camera and fits submerged footings to the bed. The last line reopens the result to check camera motion and the supports.

```sh
work=$(mktemp -d)
cp ./*.py export.sh "$work/"
cd "$work"
blender -b --factory-startup --python-exit-code 1 -P stillwater.py
blender -b Stillwater.blend --disable-autoexec --python-exit-code 1 -P edit.py
blender -b "Stillwater Alpine.blend" --disable-autoexec --python-exit-code 1 -P inspect_scene.py -P pilings.py
```

To re-render the movie with the same settings, use Blender with Cycles Metal, FFmpeg, ffprobe, and Python with NumPy and Pillow. Use a fresh folder for every change to avoid reusing older frames. The master script skips existing frame names to permit a restart.

```sh
blender -b "Stillwater Alpine.blend" --disable-autoexec --python-exit-code 1 -P master.py
sh export.sh
python3 verify_movie.py
```

The master uses 64 samples per frame at 1440 × 720. The technical checks cover timing, camera registration, file integrity and the decoded picture. They do not grant artistic approval.
