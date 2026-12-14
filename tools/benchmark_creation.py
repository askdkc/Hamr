"""Compare repeated GLB imports and create-3d on the same static panel placements."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from astrally.blender_bridge.runner import run_blender_script
from astrally.creation import Creation, assemble
from astrally.model import compile_model


def run(code):
    with TemporaryDirectory() as tmp:
        script = Path(tmp) / "benchmark.py"
        script.write_text(code)
        result = run_blender_script(
            script, blender_args=["--factory-startup", "--disable-autoexec"]
        )
    if not result.success:
        raise RuntimeError((result.stdout + result.stderr)[-2000:])


def benchmark(folder, count):
    positions = [[i % 25, i // 25, 0] for i in range(count)]
    source = folder / "panel.sculta"
    source.write_text('units("mm")\npanel=box(100,60,6) | mat("enamel",color=(0.1,0.3,0.8))')
    part = dict(
        kind="architecture", source=source.name, positions_m=positions, size_m=[0.1, 0.06, 0.006]
    )
    recipe = Creation(version="astrally.creation/1", parts={"panel": part})
    baseline, linked = folder / "imports.blend", folder / "linked.blend"
    glb = folder / "panel.glb"
    start = time.perf_counter()
    original = compile_model(source, glb)
    run(f"""
import bpy
from astrally.harness.blender_world import scene_object
bpy.ops.wm.read_factory_settings(use_empty=True)
for i, pos in enumerate({positions!r}):
    root = scene_object(dict(mesh={str(glb)!r}, scale=[1,1,1]), str(i), bpy.context.scene)
    root.location = pos
bpy.ops.wm.save_as_mainfile(filepath={str(baseline)!r})
bpy.ops.wm.open_mainfile(filepath={str(baseline)!r}, use_scripts=False)
""")
    elapsed = time.perf_counter() - start
    report = assemble(recipe, folder, linked, None, 600)
    assert original["sha256"] == report["solids"][source.name]["sha256"]
    # Verify both saved results separately from the timed processes.
    run(f"""
import bpy
for path in {[str(baseline), str(linked)]!r}:
    bpy.ops.wm.open_mainfile(filepath=path, use_scripts=False)
    places = []
    for item in bpy.context.evaluated_depsgraph_get().object_instances:
        obj = item.object
        if obj.type == "MESH":
            assert len(obj.data.polygons) == 12 and obj.data.materials[0]
            places.append(list(item.matrix_world.translation))
            points = [item.matrix_world @ v.co for v in obj.data.vertices]
            for i, want in enumerate([0.1,0.06,0.006]):
                extent = max(p[i] for p in points) - min(p[i] for p in points)
                assert abs(extent - want) < 0.00001, (extent, want)
    assert sorted(places) == sorted({positions!r}), (path, len(places))
""")
    return dict(
        blender=report["reopened"]["blender"],
        placements=count,
        imports_s=elapsed,
        linked_s=report["elapsed_s"],
        speedup=elapsed / report["elapsed_s"],
        imports_bytes=baseline.stat().st_size,
        linked_bytes=linked.stat().st_size,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=500)
    args = parser.parse_args()
    if not 1 <= args.count <= 1000:
        parser.error("Choose 1 to 1000 placements")
    with TemporaryDirectory() as directory:
        print(json.dumps(benchmark(Path(directory).resolve(), args.count), indent=2))
