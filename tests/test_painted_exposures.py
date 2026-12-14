"""Check the exposure audit without depending on a local production or GPU."""

import hashlib
import json
from pathlib import Path
from runpy import run_path

import pytest
from PIL import Image

tool = run_path(str(Path(__file__).resolve().parents[1] / "tools/japanimation/exposures.py"))
drawing_key, coverage, exposures = tool["drawing_key"], tool["coverage"], tool["exposures"]


@pytest.fixture
def cut(tmp_path):
    pin = {"file": "clip", "sha256": hashlib.sha256(b"pin").hexdigest()}
    (tmp_path / "clip").write_bytes(b"pin")
    frame = dict(shot=4, scale=1.5, roll=0, x=0, y=0)
    cam = {"original_video": pin, "frames": [dict(frame, frame=i) for i in range(4)]}
    (tmp_path / "camera.json").write_text(json.dumps(cam))
    take = tmp_path / "take"
    take.mkdir()
    Image.new("RGBA", (12, 8), (120, 40, 80, 255)).save(tmp_path / "a.png")
    for n in (1, 2):
        Image.new("RGB", (64, 36)).save(take / f"frame-{n:06}.png")
    cel = {"layers": ["lead"], "cels": ["a.png"], "scale": 1, "take": "take"}
    doc = {
        "original_video": pin,
        "fps": 24,
        "camera": "camera.json",
        "start": 1,
        "endExclusive": 4,
        "castByShot": {"4": ["lead"]},
        "frames": {"1": cel, "2": cel},
    }
    path = tmp_path / "cut.json"
    path.write_text(json.dumps(doc))
    return path


def read(cut: Path):
    return list(exposures(cut, cut.parent, (32, 18)))


def test_frame_ids_do_not_hide_repeats_or_gaps(cut):
    rows = read(cut)
    assert [r["source_frame"] for r in rows] == [1, 2, 3]
    assert [r["issues"] for r in rows] == ["", "repeat:lead@1", "missing:lead missing-composite"]
    assert rows[0]["time_s"] == "0.041667"
    assert coverage(cut.parent / "take/frame-000001.png", (32, 18), 2.01) == "undersized"


def test_padding_hidden_color_and_encoding_do_not_count_as_art(cut):
    path = cut.parent / "copy.png"
    im = Image.new("RGBA", (20, 10), (255, 255, 255, 0))
    im.save(path)
    with pytest.raises(ValueError, match="empty cel"):
        drawing_key(path)
    im.paste((120, 40, 80, 255), (1, 1, 13, 9))
    im.save(path, compress_level=0)
    assert drawing_key(path) == drawing_key(cut.parent / "a.png")


def test_reject_changed_source(cut):
    (cut.parent / "clip").write_bytes(b"changed")
    with pytest.raises(ValueError, match="pin changed"):
        read(cut)


def test_reject_out_of_order_camera(cut):
    path = cut.parent / "camera.json"
    data = json.loads(path.read_text())
    data["frames"][2]["frame"] = 3
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="out of sync"):
        read(cut)


def test_missing_performer_and_enlargement(cut):
    doc = json.loads(cut.read_text())
    doc["castByShot"]["4"].append("partner")
    doc["frames"]["1"]["scale"] = 1.5
    cut.write_text(json.dumps(doc))
    assert read(cut)[0]["issues"] == "check-placement-scale missing:partner"
