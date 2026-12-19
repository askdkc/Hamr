"""Blender headless: render saved production copies and emit actual-stated captures."""
from __future__ import annotations

import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def _camera(scene,bpy):
    cam=scene.camera
    if cam is None:
        raise ValueError("Scene has no active camera")
    evaluated=cam.evaluated_get(bpy.context.evaluated_depsgraph_get())
    lens=evaluated.data
    state=dict(matrix_world=[list(row) for row in evaluated.matrix_world],kind=lens.type,
               lens=lens.lens, ortho=lens.ortho_scale,sensor=(lens.sensor_fit,lens.sensor_width,lens.sensor_height),
               shift=(lens.shift_x,lens.shift_y),clip=(lens.clip_start,lens.clip_end),
               separation=(scene.render.pixel_aspect_x,scene.render.pixel_aspect_y),
               size=(scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage))
    return cam.name,state


def _material(bpy,name,wire):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    nodes=m.node_tree.nodes
    shader=nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value=(.42,.42,.42,1)
    shader.inputs["Roughness"].default_value=.75
    if wire:
        w=nodes.new("ShaderNodeWireframe"); w.use_pixel_size=True;w.inputs["Size"].default_value=.65
        mix=nodes.new("ShaderNodeMixRGB");mix.inputs[1].default_value=(.07,.07,.08,1)
        mix.inputs[2].default_value=(.7,.83,1,1)
        m.node_tree.links.new(w.outputs[0],mix.inputs[0])
        m.node_tree.links.new(mix.outputs[0],shader.inputs["Base Color"])
    return m


def capture(source, out, frames, size):
    import bpy
    from mathutils import Matrix
    out.mkdir(parents=False, exist_ok=False)
    source_digest=_digest(source.read_bytes())
    bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    pref=bpy.context.preferences.addons["cycles"].preferences
    pref.compute_device_type="METAL";pref.refresh_devices()
    for device in pref.devices: device.use=device.type=="METAL"
    gpu=[d.name for d in pref.devices if d.use]
    if not gpu: raise RuntimeError("Metal GPU was not available")
    scene.cycles.device="GPU";scene.cycles.samples=10
    scene.render.resolution_x=size[0];scene.render.resolution_y=size[1]
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format="PNG"
    original=[(layer,layer.material_override) for layer in scene.view_layers]
    override={role:_material(bpy,role,role=="wire") for role in ("wire","clay")}
    ledger=dict(version="astrally.blender-captures/1",captures=[],source=source_digest,
                blender=bpy.app.version_string,gpu=gpu,script_sha256=_digest(Path(__file__).read_bytes()))
    bundle=_digest(_canonical({"scene":source_digest,"script":ledger["script_sha256"],"gpu":gpu,
                               "render":{"size":size,"samples":scene.cycles.samples}}))
    proof=dict(version="astrally.studio-proof/1",shots={})
    for index,(frame,angle) in enumerate(frames):
        scene.frame_set(frame)
        # Apply a recorded local camera motion only for controlled holdout/negative views.
        camera=scene.camera
        if camera is None: raise ValueError("Scene has no active camera")
        initial=camera.matrix_world.copy()
        unique=scene.camera.name
        if angle:
            camera.matrix_world=initial @ Matrix.Rotation(angle,4,"Y")
        bpy.context.view_layer.update()
        key=f"{unique}-blender{frame}-{index}"
        proof["shots"][key]={}
        for role in ("wire","clay","beauty"):
            for layer,old in original: layer.material_override=override.get(role,old)
            ident,optics=_camera(scene,bpy)
            path=out/f"{index:02}-{role}.png"
            scene.render.filepath=str(path)
            bpy.ops.render.render(write_still=True)
            after_name,after_camera=_camera(scene,bpy)
            if (ident,optics)!=(after_name,after_camera) or scene.frame_current!=frame:
                raise RuntimeError("Actual render clock or camera changed")
            fps=Fraction(scene.render.fps)/Fraction(str(scene.render.fps_base))
            entry=dict(camera=ident,frame=frame-1,fps=str(fps),seed=scene.cycles.seed,
                       exposure_ev=scene.view_settings.exposure,input_sha256=bundle,
                       sha256=_digest(path.read_bytes()),path=path.name)
            proof["shots"][key][role]=entry
            ledger["captures"].append(dict(entry,**{"pass":role},camera_state_sha256=_digest(_canonical(optics))))
        camera.matrix_world=initial
    if source_digest!=_digest(source.read_bytes()):
        raise RuntimeError("Saved Blender source changed during capture")
    (out/"proof.json").write_text(json.dumps(proof,indent=2)+"\n")
    (out/"captures.json").write_text(json.dumps(ledger,indent=2)+"\n")


if __name__=="__main__":
    source,out=sys.argv[sys.argv.index("--")+1:]
    capture(Path(source).resolve(),Path(out).resolve(),((1,0),(2,.045)),(480,270))
