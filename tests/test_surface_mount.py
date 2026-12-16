import json

import pytest

from astrally.movie.project import sha256
from astrally.surface import hair_cloth, mount


def write(p, value, indent=None):
    p.write_text(json.dumps(value, indent=indent))
    return p


def test_cloth_identity_survives_serialization_but_not_moved_sites(tmp_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    rest = {"vertices_m": [[0, 0, 0], [1, 0, 0], [0, 1, 0]], "triangles": [[0, 1, 2]]}
    raw = write(tmp_path / "cape.json", rest)
    snapshot = write(run / "cloth.json", rest, indent=2)
    assert sha256(raw) != sha256(snapshot)
    mapping = write(
        tmp_path / "cape.mapping.json",
        {
            "version": "astrally.contact-cloth-mapping/1",
            "patch_sha256": sha256(raw),
            "blender_object": "Costume.cape",
            "vertex_ordinals_to_mesh": [1, 2, 4],
        },
    )
    write(run / "cloth-001.json", {"vertices_m": [[0, 0, 0], [1, 0.2, 0], [0, 1, 0]]})
    (run / "hair-001.astrgroom").write_bytes(b"test rig identity")
    (run / "result.json").write_bytes(b"test manifest")
    monkeypatch.setattr(
        hair_cloth, "verify", lambda p: {"source_sha256": "initial", "frames": [{}, {}]}
    )
    assert mount.frame_inputs(run, mapping, 1, "initial")["mesh_indices"] == [1, 2, 4]
    rest["triangles"][0][0] = 2
    write(snapshot, rest, indent=2)
    with pytest.raises(ValueError, match="exact cloth topology"):
        mount.frame_inputs(run, mapping, 1, "initial")


def test_contact_mode_requires_all_paths():
    with pytest.raises(ValueError, match="together"):
        mount.frame_inputs(None, None, 4, "irrelevant")
