"""Equipment-free body blocking for the C++ ozz / Metal renderer.

These are authored reference translations, not recovered camera-space motion.
Use a compatible bind rig and review collisions separately.
"""

from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from astrally.movie.project import read_json, sha256

from .backends import save
from .ozz import Rig

# Entries: seconds, lateral shift, depth shift, pelvis-height ratio, chest tilt,
# free arm pitch. Distances are in leg-length units. Forward is -Y; Z is up.
PROFILES = {
    "weight-shift": (
        (0, 0, 0, 1, 0, 0),
        (0.36, -0.085, 0.025, 0.92, 7, 6),
        (0.86, 0.10, 0.034, 0.89, 12, 16),
        (1.35, 0, 0, 1, 0, 0),
    ),
    "lower-and-rise": (
        (0, 0, 0, 1, 0, 0),
        (0.40, -0.046, 0.07, 0.84, 20, 19),
        (0.92, -0.083, 0.14, 0.52, 34, 28),
        (1.35, -0.055, 0.13, 0.55, 30, 26),
        (2.10, 0, 0, 1, 0, 0),
    ),
    "low-settle": (
        (0, 0, 0, 1, 0, 0),
        (0.52, 0.04, 0.055, 0.78, 21, 20),
        (1.18, 0.09, 0.09, 0.56, 42, 31),
        (1.55, 0.055, 0.13, 0.47, 47, 32),
        (2.0, 0.035, 0.14, 0.46, 44, 31),
    ),
}

PROFILE_NAMES = (*PROFILES, "ground-transition")

# Depth-first reference skeleton, direct semantic parents.
REST = (
    ("pelvis", None, (0.0, 0.0, 1.02)),
    ("chest", "pelvis", (0.0, 0.0, 0.28)),
    ("neck", "chest", (0.0, 0.0, 0.25)),
    ("head", "neck", (0.0, -0.013, 0.095)),
    ("shoulder_l", "chest", (0.175, 0.0, 0.16)),
    ("elbow_l", "shoulder_l", (0.065, -0.008, -0.249)),
    ("wrist_l", "elbow_l", (0.037, -0.028, -0.211)),
    ("shoulder_r", "chest", (-0.175, 0.0, 0.16)),
    ("elbow_r", "shoulder_r", (-0.065, -0.008, -0.249)),
    ("wrist_r", "elbow_r", (-0.037, -0.028, -0.211)),
    ("hip_l", "pelvis", (0.105, 0.0, -0.015)),
    ("knee_l", "hip_l", (0.0, -0.061, -0.445)),
    ("ankle_l", "knee_l", (0.0, 0.062, -0.433)),
    ("toe_l", "ankle_l", (0.0, -0.151, -0.086)),
    ("hip_r", "pelvis", (-0.105, 0.0, -0.015)),
    ("knee_r", "hip_r", (0.0, -0.061, -0.445)),
    ("ankle_r", "knee_r", (0.0, 0.062, -0.433)),
    ("toe_r", "ankle_r", (0.0, -0.151, -0.086)),
)


def unit(v):
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        raise ValueError("invalid degenerate direction")
    return np.asarray(v) / n


def product(p, q):
    a, b = np.asarray(p[:3]), np.asarray(q[:3])
    return np.r_[p[3] * b + q[3] * a + np.cross(a, b), p[3] * q[3] - np.dot(a, b)]


def inverse(q):
    return np.r_[-np.asarray(q[:3]), q[3]]


def rotate(q, v):
    v = np.asarray(v)
    n = np.asarray(q[:3])
    return v + 2 * np.cross(n, np.cross(n, v) + q[3] * v)


def bend_about_x(degrees):
    a = math.radians(degrees) * 0.5
    return np.array([math.sin(a), 0.0, 0.0, math.cos(a)])


def swing(a, b):
    a, b = unit(a), unit(b)
    dot = np.dot(a, b)
    if dot < -0.9999999:
        k = np.eye(3)[np.argmin(np.abs(a))]
        return np.r_[unit(np.cross(a, k)), 0.0]
    return unit(np.r_[np.cross(a, b), 1.0 + dot])


def globals_at(joints, roots=None, proposed=None):
    points = []
    rotations = []
    for i, joint in enumerate(joints):
        parent = joint.parent
        local = np.array(joint.translation)
        q = np.array(joint.rotation)
        if parent < 0:
            point = local if roots is None else roots
        else:
            point = points[parent] + rotate(rotations[parent], local)
            q = product(rotations[parent], q)
        if proposed and i in proposed:
            q = proposed[i]
        points.append(point)
        rotations.append(unit(q))
    return np.array(points), np.array(rotations)


def semantic_map(bind, mapping):
    expected = {name for name, _, _ in REST}
    if (
        type(mapping) is not dict
        or set(mapping) != expected
        or any(type(i) is not int or not 0 <= i < len(bind.joints) for i in mapping.values())
    ):
        raise ValueError("expected a semantic joint index for every humanoid role")
    if len(set(mapping.values())) != len(mapping):
        raise ValueError("expected unique joint indices")
    if any(bind.joints[mapping[name]].parent != (mapping[p] if p else -1) for name, p, _ in REST):
        raise ValueError("joint hierarchy does not match the reference roles")
    if any(j.keys for j in bind.joints):
        raise ValueError("provide an unanimated bind rig; existing tracks are not overwritten")
    return mapping


def solve_knee(hip, ankle, upper, lower):
    delta = ankle - hip
    d = float(np.linalg.norm(delta))
    if not abs(upper - lower) + 1e-7 < d < upper + lower - 1e-7:
        raise ValueError("authored pose is unreachable for this bind rig")
    line = delta / d
    pole = np.array([0.0, -1.0, 0.0])
    pole = unit(pole - line * np.dot(line, pole))
    a = (upper**2 - lower**2 + d * d) / (2 * d)
    return hip + a * line + math.sqrt(max(0.0, upper**2 - a * a)) * pole


def sampled_profile(keys):
    duration = keys[-1][0]
    ts = [*(k / 120 for k in range(math.ceil(duration * 120)) if k / 120 < duration), duration]
    values = []
    for time in ts:
        a, b = next(
            ((a, b) for a, b in zip(keys[:-1], keys[1:], strict=True) if a[0] <= time <= b[0]),
            (keys[-2], keys[-1]),
        )
        t = (time - a[0]) / (b[0] - a[0])
        u = t * t * (3 - 2 * t)
        values.append((float(time), *(np.array(a[1:]) * (1 - u) + np.array(b[1:]) * u)))
    return values


def retarget(bind, mapping, profile):
    m = semantic_map(bind, mapping)
    points, rest = globals_at(bind.joints)

    def dot(name):
        return points[m[name]]

    if min(dot("ankle_l")[2], dot("ankle_r")[2]) < 0.005:
        raise ValueError("expected metre-scale Z-up human, with ankles above the floor")
    if not (
        dot("head")[2] > dot("chest")[2] > dot("pelvis")[2]
        and dot("toe_l")[1] < dot("ankle_l")[1]
        and dot("toe_r")[1] < dot("ankle_r")[1]
    ):
        raise ValueError("expected an upright bind human facing negative Y")
    legs = []
    for side in ("l", "r"):
        h, k, a = (m[f"{n}_{side}"] for n in ("hip", "knee", "ankle"))
        legs.append(
            (
                h,
                k,
                a,
                float(np.linalg.norm(points[k] - points[h])),
                float(np.linalg.norm(points[a] - points[k])),
            )
        )
    body_height = float(np.mean([points[h, 2] - points[a, 2] for h, k, a, _, __ in legs]))
    if not 0.2 < body_height < 3.5:
        raise ValueError("expected a human-scale bind leg")
    if profile not in PROFILE_NAMES:
        raise ValueError("unknown reference motion")
    if profile == "ground-transition":
        from .reference_floorwork import motion_frames

        frames = motion_frames(bind, m, points, rest, body_height, legs)
    else:
        frames = stance_frames(bind, m, points, rest, body_height, legs, profile)
    return pack_motion(bind, m, points, legs, frames, profile)


def stance_frames(bind, m, points, rest, body_height, legs, profile):
    for time, x, y, height, tilt, arm in sampled_profile(PROFILES[profile]):
        origin = points[m["pelvis"]]
        root = origin + body_height * np.array([x, y, height - 1.0])
        # The planted soles keep the bind position and direction. Lengths are
        # solved in the target's proportions rather than copying source angles.
        targets = {}
        for h, k, a, upper, lower in legs:
            hip = points[h] + root - origin
            ankle = points[a]
            if abs(x) + abs(y) + abs(height - 1.0) < 1e-10:
                knee = points[k]
            else:
                knee = solve_knee(hip, ankle, upper, lower)
            targets[h] = product(swing(points[k] - points[h], knee - hip), rest[h])
            targets[k] = product(swing(points[a] - points[k], ankle - knee), rest[k])
            targets[a] = rest[a]
        for name, angle in (
            ("chest", tilt),
            ("neck", tilt * 0.40),
            ("head", tilt * 0.18),
            ("shoulder_l", -arm),
            ("elbow_l", -arm * 0.82),
            ("shoulder_r", -arm * 0.74),
            ("elbow_r", -arm * 0.62),
        ):
            i = m[name]
            targets[i] = product(bend_about_x(angle), rest[i])
        yield time, root, targets, None, True


def pack_motion(bind, m, points, legs, frames, profile):
    clips = [[] for _ in bind.joints]
    max_drift = wrist_drift = traveling = 0.0
    wrist_start = None
    knee_min = float("inf")
    ground = profile == "ground-transition"
    for time, root, targets, palm, front_pinned in frames:
        pos, rot = globals_at(bind.joints, root, targets)
        for side, (_, k, a, _, _) in enumerate(legs):
            difference = float(np.linalg.norm(pos[a] - points[a]))
            knee_min = min(knee_min, float(pos[k, 2]))
            if ground and (side or not front_pinned):
                traveling = max(traveling, difference)
            else:
                max_drift = max(max_drift, difference)
        if palm is not None:
            if wrist_start is None:
                wrist_start = time
            wrist_drift = max(wrist_drift, float(np.linalg.norm(pos[m["wrist_l"]] - palm)))
        for i in m.values():
            j = bind.joints[i]
            local = rot[i] if j.parent < 0 else product(inverse(rot[j.parent]), rot[i])
            if clips[i] and np.dot(local, clips[i][-1]["rotation"]) < 0:
                local = -local
            clips[i].append(
                dict(
                    time=time,
                    translation=root.tolist() if j.parent < 0 else j.translation,
                    rotation=np.clip(unit(local), -1, 1).tolist(),
                )
            )
    clip = bind.model_dump()
    clip["duration"] = time
    for j, keys in zip(clip["joints"], clips, strict=True):
        j["keys"] = keys
    return Rig.model_validate(clip), dict(
        key_rate_hz=120,
        keys=len(clips[m["pelvis"]]),
        max_planted_ankle_drift_m=max_drift,
        end_leg_extension_fraction=[
            float(np.linalg.norm(pos[a] - pos[h]) / (upper + lower))
            for h, k, a, upper, lower in legs
        ],
        end_toe_height_m=[float(pos[m[n], 2]) for n in ("toe_l", "toe_r")],
        end_shoulder_hip_height_gap_m=abs(float(pos[m["shoulder_l"], 2] - pos[m["pelvis"], 2])),
        end_other_wrist_height_m=float(pos[m["wrist_r"], 2]),
        contacts="front foot until transfer; then one wrist and both toes"
        if ground
        else "both ankles at their bind positions",
        support_wrist_contact_start_s=wrist_start,
        max_support_wrist_drift_m=wrist_drift,
        traveling_ankle_displacement_m=traveling,
        minimum_knee_z_m=knee_min,
    )


def mannequin():
    ids = {name: i for i, (name, _, _) in enumerate(REST)}
    joints = [dict(parent=ids[p] if p else -1, translation=list(t)) for name, p, t in REST]
    blank = Rig.model_validate(
        dict(version="astrally.ozz/1", duration=1, joints=joints, weights=[])
    )
    points, _ = globals_at(blank.joints)
    vs = []
    faces = []
    colors = []
    weights = []

    def segment(a, b, rx, ry, j, child=None):
        axis = unit(b - a)
        tangent = unit(np.cross(axis, np.eye(3)[np.argmin(abs(axis))]))
        across = np.cross(axis, tangent)
        start = len(vs)
        sides = 12
        palette = (
            ([77, 129, 191] if j >= 10 else [150, 170, 185])
            if j not in (3, 6, 9)
            else [211, 170, 135]
        )
        for t, scale in (
            (-0.06, 0.18),
            (0.06, 0.75),
            (0.25, 1.0),
            (0.68, 0.90),
            (0.93, 0.69),
            (1.04, 0.18),
        ):
            for k in range(sides):
                q = k * math.tau / sides
                vs.append(
                    (
                        a
                        + t * (b - a)
                        + scale * (rx * math.cos(q) * tangent + ry * math.sin(q) * across)
                    ).tolist()
                )
                sk = 0.27 if child is not None and t > 0.88 else 0.0
                weights.append(
                    [dict(joint=j, weight=1 - sk)] + ([dict(joint=child, weight=sk)] if sk else [])
                )
                colors.append(palette)
        for ring in range(5):
            for k in range(sides):
                a0 = start + ring * sides + k
                b0 = start + ring * sides + (k + 1) % sides
                faces.append([a0, b0, b0 + sides, a0 + sides])
        for k in range(1, sides - 1):
            faces.extend(
                [
                    [start, start + k + 1, start + k],
                    [start + 5 * sides, start + 5 * sides + k, start + 5 * sides + k + 1],
                ]
            )

    for name, child, rx, ry in (
        ("pelvis", "chest", 0.176, 0.123),
        ("chest", "neck", 0.199, 0.125),
        ("neck", "head", 0.060, 0.060),
        ("shoulder_l", "elbow_l", 0.068, 0.062),
        ("shoulder_r", "elbow_r", 0.068, 0.062),
        ("elbow_l", "wrist_l", 0.050, 0.047),
        ("elbow_r", "wrist_r", 0.050, 0.047),
        ("hip_l", "knee_l", 0.089, 0.088),
        ("hip_r", "knee_r", 0.089, 0.088),
        ("knee_l", "ankle_l", 0.062, 0.064),
        ("knee_r", "ankle_r", 0.062, 0.064),
        ("ankle_l", "toe_l", 0.051, 0.059),
        ("ankle_r", "toe_r", 0.051, 0.059),
    ):
        j, k = ids[name], ids[child]
        segment(points[j], points[k], rx, ry, j, k)
    for name, offset, rx, ry in (
        ("head", (0, -0.005, 0.21), 0.095, 0.101),
        ("wrist_l", (0.016, -0.02, -0.105), 0.036, 0.028),
        ("wrist_r", (-0.016, -0.02, -0.105), 0.036, 0.028),
    ):
        j = ids[name]
        segment(points[j], points[j] + offset, rx, ry, j)
    mesh = dict(version="astrally.world-mesh/1", vertices=vs, faces=faces, colors_srgb=colors)
    rig = Rig.model_validate(
        dict(version="astrally.ozz/1", duration=1, joints=joints, weights=weights)
    )
    return mesh, rig, ids


def command(args):
    from . import sandbox
    from .ozz import validate_pair

    sources = (args.mesh, args.rig, args.joint_map)
    if any(sources) and not all(sources):
        raise ValueError("provide --mesh, --rig and --joint-map together")
    if sources[0] is not None:
        mesh, bind = validate_pair(args.mesh, args.rig)
        mapping = read_json(args.joint_map)
    else:
        mesh, bind, mapping = mannequin()
    clip, stats = retarget(bind, mapping, args.profile)
    job = sandbox.Job(
        width=800, height=600, fps=args.fps, count=math.ceil(args.fps * clip.duration)
    )
    with TemporaryDirectory() as directory:
        root = Path(directory)
        save(root / "mesh.json", mesh)
        save(root / "rig.json", clip.model_dump())
        result = sandbox.init(
            args.project, "ozz", root / "mesh.json", root / "rig.json", job_override=job
        )
    # Leave the general ozz sandbox looping. A storyboard reference should
    # hold its last pose, not snap to its start when an edit extends the shot.
    cpp = args.project / "scene.cpp"
    line = "std::fmod(seconds,clip->duration())/clip->duration()"
    source = cpp.read_text()
    if source.count(line) != 1:
        raise RuntimeError("ozz template sampling contract changed")
    source = source.replace(line, "std::clamp(seconds / clip->duration(), 0., 1.)")
    if args.profile == "ground-transition":
        # Review from the side so the extending leg and support wrist are visible.
        mark = "u[13] = std::min(1.f,float(width)/height);"
        source = source.replace(mark, mark + "\n    u[14] = 1.22f;")
        shader = args.project / "scene.metal"
        start = "v.position = float4(p.x*u[3].x,p.z*u[3].y,.5+.2*p.y,1);"
        metal = shader.read_text()
        if source.count("u[14] = 1.22f;") != 1 or metal.count(start) != 1:
            raise RuntimeError("ozz reference camera contract changed")
        shader.write_text(
            metal.replace(
                start,
                """float c=cos(u[3].z),s=sin(u[3].z);
    p.xy = float2(c*p.x-s*p.y,s*p.x+c*p.y);
    n.xy = float2(c*n.x-s*n.y,s*n.x+c*n.y);
    """
                + start,
            )
        )
    cpp.write_text(source)
    record = dict(
        profile=args.profile,
        source="authored unarmed blocking, using still pose references",
        duration_seconds=clip.duration,
        **stats,
        model="mapped humanoid" if sources[0] else "diagnostic mannequin",
    )
    for name in ("mesh.json", "rig.json"):
        record[name + "_sha256"] = sha256(args.project / name)
    save(args.project / "joint-map.json", mapping)
    save(args.project / "reference-motion.json", record)
    return result | record
