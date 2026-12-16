import numpy as np
import pytest

from astrally.direct import patches, world
from astrally.direct.timeline import Timeline
from astrally.surface import hair_cloth as hc


def test_grasp_rotates_and_moves_with_fingers_on_native_clock():
    nodes = {
        "hand": dict(
            position=[0.1, 0.2, 0.0], yaw=[dict(frame=0, value=0), dict(frame=2, value=90)]
        ),
        "object": dict(position=[0.0, 0.0, 0.0]),
    }
    tri = np.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 0.1, 0.0]])
    pads = []
    for i, xyz in enumerate(tri):
        name = f"finger{i}"
        nodes[name] = dict(position=(xyz + [0.0, 0.0, 0.01]).tolist(), parent="hand")
        pads.append(dict(joint=name, face=0, bary=np.eye(3)[i].tolist(), radius_m=0.01))
    scene = world.World.model_validate(
        dict(
            intent="grip test",
            fps=24,
            start=0,
            endExclusive=3,
            size=[128, 96],
            nodes=nodes,
            characters={"lead": dict(anchor="hand", joints=list(nodes))},
            patches=[
                dict(
                    node="object",
                    faces_m=[tri.tolist()],
                    grip=dict(start=0, endExclusive=3, pads=pads, tolerance_m=0.0001),
                )
            ],
            camera=dict(name="cam", position=[0, 0, 1], target=[0, 0, 0], lens_mm=30),
        )
    )
    world._validate(scene)
    world.compile_scene(scene, Timeline(24, 120, 0, 3))
    rows = world._stage(scene)
    assert len(rows) == 15
    for row in rows:
        assert max(row["grips"]["object"]) < 1e-8
        np.testing.assert_allclose(row["nodes"]["hand"], row["nodes"]["object"], atol=1e-9)
    scene.nodes["finger0"].position[0] += 0.01
    with pytest.raises(ValueError, match="residual"):
        world._stage(scene)


def test_ccd_catches_grazing_edge_and_moving_surface():
    tri = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    p0, p = np.array([0.4, -0.005, 0.1]), np.array([0.4, -0.005, -0.1])
    for detect in (hc.continuous_contact, hc._feature_roots):
        b, n, depth = detect(p, p0, tri, tri, 0.01)
        assert depth > 0 and b[2] == pytest.approx(0) and n[2] > 0
        assert detect(p, p0, tri, tri, 0.004) is None
    patch = patches.Patch(node="floor", faces_m=[tri.tolist()], thickness_m=0.002)
    x = np.array([[0.2, 0.2, 0.03]])
    old = x.copy()
    end = tri + [0.01, 0, 0.05]
    hits, peak = patches.project_patches([patch], [[tri]], [[end]], x, old, [1], 0.01, 0.5)
    assert hits == 1 and peak == pytest.approx(0.032)
    np.testing.assert_allclose(x, [[0.21, 0.2, 0.062]], atol=1e-8)
    with pytest.raises(ValueError, match="Pinned"):
        patches.project_patches([patch], [[tri]], [[end]], old.copy(), old, [0], 0.01, 0.5)
