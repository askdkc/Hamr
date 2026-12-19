import hashlib, json, subprocess, sys
from pathlib import Path

import pytest

from astrally.docs.studio import audit

PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63606060000000040001f61738550000000049454e44ae426082")

def proof(tmp_path):
    common = dict(camera="cam-a", frame=9, fps="30000/1001", seed=1, exposure_ev=0, input_sha256="a"*64)
    passes = {}
    for name in ("wire", "clay", "beauty"):
        p = tmp_path / (name+".png")
        p.write_bytes(PNG)
        passes[name] = dict(common, path=p.name, sha256=hashlib.sha256(PNG).hexdigest())
    return {"version":"astrally.studio-proof/1","shots":{"contact":passes}}

def test_real_review_path(tmp_path):
    manifest = proof(tmp_path)
    p=tmp_path/"proof.json"
    p.write_text(json.dumps(manifest))
    cmd=[sys.executable,"-c","from astrally.cli import main; raise SystemExit(main())","docs","studio","--check",str(p)]
    r=subprocess.run(cmd,capture_output=True)
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)=={"matched_shots":1,"verified_images":3,"visual_approval":"pending"}
    (tmp_path/"beauty.png").write_bytes(b"not the reviewed frame")
    assert subprocess.run(cmd,capture_output=True).returncode==2

@pytest.mark.parametrize("field,bad",[("camera","cam-b"),("frame",10),("fps","30"),("seed",2),("exposure_ev",.25),("input_sha256","b"*64),("sha256","c"*64),("path","../wire.png")])
def test_mismatch_not_approved(tmp_path,field,bad):
    manifest=proof(tmp_path)
    manifest["shots"]["contact"]["beauty"][field]=bad
    with pytest.raises(ValueError):
        audit(tmp_path,manifest)

def test_duplicate_image_path_and_missing_pass(tmp_path):
    manifest=proof(tmp_path)
    manifest["shots"]["contact"]["beauty"]["path"]="clay.png"
    with pytest.raises(ValueError):
        audit(tmp_path,manifest)
    del manifest["shots"]["contact"]["beauty"]
    with pytest.raises(ValueError):
        audit(tmp_path,manifest)


def test_renderer_ledger_discriminates_relabelled_old_beauty(tmp_path):
    from PIL import Image

    manifest=proof(tmp_path)
    review=manifest["shots"]["contact"]
    captures=[]
    for value,(name,row) in enumerate(review.items()):
        path=tmp_path/row["path"]
        Image.new("RGB",(1,1),(value,value,value)).save(path)
        row["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
        captures.append(dict(row,**{"pass":name},camera_state_sha256="0"*64))
    past=tmp_path/"prior.png"
    Image.new("RGB",(1,1),(99,0,0)).save(past)
    changed=dict(path=past.name,sha256=hashlib.sha256(past.read_bytes()).hexdigest())
    captures.append(dict(review["beauty"],**{"pass":"beauty"},camera_state_sha256="0"*64))
    captures[-1].update(changed,frame=8)
    ledger=dict(version="astrally.blender-captures/1",captures=captures)
    assert audit(tmp_path,manifest,ledger)["renderer_capture_matches"]==3
    review["beauty"].update(changed)
    assert audit(tmp_path,manifest)["verified_images"]==3
    with pytest.raises(ValueError,match="renderer capture"): audit(tmp_path,manifest,ledger)
