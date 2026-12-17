import math

import numpy as np
import pytest

from astrally.direct import reference_motion as motion


def test_reference_clips_are_bound_to_humanoid_and_start_end_are_sampled():
    mesh, bind, mapping = motion.mannequin()
    for name in motion.PROFILES:
        clip, stats = motion.retarget(bind, mapping, name)
        assert len(clip.weights) == len(mesh["vertices"])
        assert len(clip.joints) >= 17
        assert clip.joints[0].keys[0].time == 0
        assert clip.joints[0].keys[-1].time == clip.duration
        assert (
            clip.joints[0].keys[0].translation
            != clip.joints[0].keys[len(clip.joints[0].keys) // 2].translation
        )
        assert stats["max_planted_ankle_drift_m"] < 0.001
        assert all(
            math.isclose(np.linalg.norm(key.rotation), 1, abs_tol=1e-7)
            for joint in clip.joints
            for key in joint.keys
        )


def test_retarget_keeps_vertex_weights_and_bone_offsets():
    _, bind, mapping = motion.mannequin()
    larger = bind.model_copy(deep=True)
    for joint in larger.joints:
        joint.translation = [1.15 * x for x in joint.translation]
    clip, stats = motion.retarget(larger, mapping, "lower-and-rise")
    assert clip.weights == larger.weights
    assert clip.joints[0].keys[0].translation == larger.joints[0].translation
    assert clip.joints[0].keys[0].translation[2] > bind.joints[0].translation[2]
    for i, joint in enumerate(clip.joints[1:], 1):
        assert all(key.translation == larger.joints[i].translation for key in joint.keys)
    assert stats["max_planted_ankle_drift_m"] < 0.001


def test_retarget_rejects_ambiguous_rig_and_unreachable_bind():
    _, bind, mapping = motion.mannequin()
    bad = dict(mapping, knee_l=mapping["knee_r"])
    with pytest.raises(ValueError, match="unique"):
        motion.retarget(bind, bad, "lower-and-rise")
    bad = {**mapping, "ankle_l": mapping["elbow_l"], "elbow_l": mapping["ankle_l"]}
    with pytest.raises(ValueError, match="hierarchy"):
        motion.retarget(bind, bad, "lower-and-rise")


def test_reference_motion_cli_creates_the_actual_sandbox_job(tmp_path):
    import argparse
    import json

    project = tmp_path / "human"
    report = motion.command(
        argparse.Namespace(
            project=project,
            profile="lower-and-rise",
            fps=60,
            mesh=None,
            rig=None,
            joint_map=None,
        )
    )
    assert json.loads((project / "job.json").read_text())["count"] == 126
    assert (project / "skin.mm").is_file()
    assert "std::clamp(seconds / clip->duration(), 0., 1.)" in (project / "scene.cpp").read_text()
    assert (project / "joint-map.json").is_file()
    assert report["max_planted_ankle_drift_m"] < 0.001


def test_ground_transition_has_one_timeline_and_changes_support():
    _, bind, mapping = motion.mannequin()
    clip, info = motion.retarget(bind, mapping, "ground-transition")
    assert info["max_support_wrist_drift_m"] < 0.001
    assert info["max_planted_ankle_drift_m"] < 0.001
    assert info["traveling_ankle_displacement_m"] > 0.4
    assert info["minimum_knee_z_m"] > 0.02
    assert 0 < info["support_wrist_contact_start_s"] < clip.duration
    pelvis = clip.joints[mapping["pelvis"]].keys
    # Do not force a deeper crouch than the planted rear leg can clear.
    assert min(k.translation[2] for k in pelvis) < 0.50 * pelvis[0].translation[2]
    assert pelvis[-1].translation[2] < 0.55 * pelvis[0].translation[2]
    assert any(abs(k.rotation[0]) > 0.3 for k in pelvis)


def test_ground_transition_finishes_in_single_hand_high_plank_not_crouch():
    _, bind, mapping = motion.mannequin()
    _, info = motion.retarget(bind, mapping, "ground-transition")
    assert min(info["end_leg_extension_fraction"]) > 0.97
    assert max(info["end_toe_height_m"]) < 0.02
    assert max(info["end_shoulder_hip_height_gap_m"], 0) < 0.08
    assert info["end_other_wrist_height_m"] > 0.22


def test_ground_transition_transfers_contact_without_a_double_foot_lift():
    mesh, bind, mapping = motion.mannequin()
    clip, _ = motion.retarget(bind, mapping, "ground-transition")
    names = ("knee_l", "knee_r", "toe_l", "toe_r", "wrist_l")
    times = np.array([key.time for key in clip.joints[0].keys])
    positions, palm_surface_z = [], []
    rest_pos, rest_rot = motion.globals_at(bind.joints)
    wrist = mapping["wrist_l"]
    palm_offsets = [
        np.asarray(point) - rest_pos[wrist]
        for point, weights in zip(mesh["vertices"], clip.weights, strict=True)
        if len(weights) == 1 and weights[0].joint == wrist
    ]
    assert len(palm_offsets) > 30
    for frame in range(len(times)):
        joints = [
            joint.model_copy(update={
                "translation": joint.keys[frame].translation,
                "rotation": joint.keys[frame].rotation,
            })
            for joint in clip.joints
        ]
        points, rotations = motion.globals_at(joints)
        positions.append(points[[mapping[name] for name in names]])
        if times[frame] >= 1.65:
            delta = motion.product(rotations[wrist], motion.inverse(rest_rot[wrist]))
            palm_surface_z.append(
                min(points[wrist, 2] + motion.rotate(delta, p)[2] for p in palm_offsets)
            )
    path = np.array(positions)
    supported = times >= 1.65
    assert np.max(np.min(path[supported, 2:4, 2], axis=1)) <= 0.011
    assert np.min(path[supported, 2:4, 2]) >= 0.009
    assert np.max(path[supported, 2:4, 2], axis=0).min() > 0.060
    assert np.max(np.linalg.norm(np.diff(path[supported, :2], axis=0), axis=2)) < 0.041
    for toe, touchdown in ((2, 2.29), (3, 2.91)):
        landed = path[times >= touchdown, toe]
        assert np.max(np.linalg.norm(landed - landed[0], axis=1)) < 0.001
    assert np.max(np.linalg.norm(path[supported, 4] - path[-1, 4], axis=1)) < 0.001
    assert min(palm_surface_z) >= -0.002
    assert max(palm_surface_z) <= 0.003
