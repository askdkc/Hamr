import pytest

from astrally.surface import garment_backing


def fixture():
    # Two actual rear-facing surfaces project onto the same coordinates.
    def plane(key, y, kind):
        return {
            "id": key,
            "binding": kind,
            "vertices": [[-0.2, y, 0.8], [0.2, y, 0.8], [0.2, y, 1.2], [-0.2, y, 1.2]],
            "faces": [[0, 1, 2, 3]],
        }

    ir = {
        "version": "astrally.garment-construction/1",
        "pieces": [
            plane("rear", 0.13, "rigid"),
            plane("near", 0.05, "rigid"),
            plane("soft", 0.2, "soft"),
        ],
    }
    return ir, {"vertices_m": [[-0.11, 0.9, -0.2], [0.11, 0.9, -0.2], [-0.11, 1.1, -0.2]]}


def test_backing_uses_rearmost_actual_rigid_surface():
    ir, cloth = fixture()
    out = garment_backing.grid(ir, cloth, ["near", "rear"], spacing=0.01, clearance=0.004)
    assert out["version"] == "astrally.cloth-backstop/1"
    assert out["nx"] * out["ny"] == len(out["values_z_m"])
    assert all(x == pytest.approx(-0.13) for x in out["values_z_m"] if x is not None)


def test_no_fake_backing_for_unknown_skin_or_gaps():
    ir, cloth = fixture()
    for p in ("soft", "missing"):
        with pytest.raises(ValueError, match="actual rigid"):
            garment_backing.grid(ir, cloth, [p])
    cloth["vertices_m"] = [[x + 5, y, z] for x, y, z in cloth["vertices_m"]]
    with pytest.raises(ValueError, match="no sampled overlap"):
        garment_backing.grid(ir, cloth, ["near"])
