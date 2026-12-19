import hashlib
import json
from types import SimpleNamespace

import pytest
from astrally.docs.studio import show
from astrally.docs.character_gate import assess, ROLES, PARTS


@pytest.fixture
def case(tmp_path,monkeypatch):
    monkeypatch.setattr("astrally.docs.character_gate.inspect_clip",lambda *a,**k: {"unique_frames":2})
    def file(name, payload):
        (tmp_path/name).write_bytes(payload)
        return dict(path=name,sha256=hashlib.sha256(payload).hexdigest())
    art=file("ref.png",b"fixture reference")
    cand=file("art.blend",b"fixture candidate")
    checks={}
    for role,name in zip(ROLES,("front.png","other.png","motion.mp4"),strict=True):
        checks[role]=dict(evidence=file(name,role.encode()),candidate_sha256=cand['sha256'],
                          approved_art_sha256=art['sha256'],reviewed_by="fixture",
                          camera_id=role,clock=dict(frames=2,fps=24,width=960,height=540),parts={k:"pass" for k in PARTS["full_character"]})
    return dict(version="astrally.character-review/1",scope="full_character",
                approved_artwork=art,candidate=cand,reviews=checks)


def test_only_review_ready_never_art_approval(case,tmp_path):
    result=assess(tmp_path,case)
    assert result==dict(ready_for_director=True,director_approval="pending",blockers=[])


def test_hands_and_held_out_block_independently(case,tmp_path,capsys):
    del case['reviews']['action']['parts']['hands']
    case['reviews']['held_out']['parts']['neck_shoulders']='regression'
    p=tmp_path/'qa.json';p.write_text(json.dumps(case))
    assert show(SimpleNamespace(check=None,character_gate=p))==2
    assert json.loads(capsys.readouterr().out)['blockers']==[
        'held_out/neck_shoulders: regression','action/hands: unreviewed']


def test_stale_candidate_and_pretty_still_are_not_video(case,tmp_path):
    row=case['reviews']['action']
    original=row['candidate_sha256']
    row['candidate_sha256']='0'*64
    with pytest.raises(ValueError,match="not bound"): assess(tmp_path,case)
    row['candidate_sha256']=original
    row['evidence']=case['reviews']['approved_front']['evidence']
    with pytest.raises(ValueError,match="reuse"): assess(tmp_path,case)
    (tmp_path/'fake.png').write_bytes(b'another')
    row['evidence']=dict(path='fake.png',sha256=hashlib.sha256(b'another').hexdigest())
    with pytest.raises(ValueError,match="video"): assess(tmp_path,case)

def test_repeat_frames_cannot_pass(case,tmp_path,monkeypatch):
    monkeypatch.setattr("astrally.docs.character_gate.inspect_clip",lambda *a,**k: {"unique_frames":1})
    with pytest.raises(ValueError, match="distinct decoded"): assess(tmp_path,case)
