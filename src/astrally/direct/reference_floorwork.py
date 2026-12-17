"""Single-performer, empty-handed studio floorwork blocking."""

from __future__ import annotations

import numpy as np

# Time, pelvis X/Y, height fraction, torso pitch, hand approach.
KEYS = (
    (0.00, 0.000, 0.000, 1.00, 0, 0.00),
    (0.35, 0.089, 0.014, 0.96, 10, 0.00),
    (0.80, 0.072, 0.055, 0.65, 32, 0.06),
    (1.16, 0.024, 0.072, 0.44, 58, 0.47),
    (1.65, -0.023, 0.067, 0.351, 97, 1.00),
    (1.95, -0.005, 0.127, 0.34, 94, 1.00),
    (2.28, 0.042, 0.185, 0.35, 94, 1.00),
    (2.60, 0.085, 0.19, 0.35, 97, 1.00),
    (2.95, 0.049, 0.207, 0.36, 97, 1.00),
    (3.33, 0.049, 0.207, 0.36, 97, 1.00),
)


def progress(time, start, end):
    return float(np.clip((time - start) / (end - start), 0.0, 1.0))


def eased(u):
    return u * u * (3.0 - 2.0 * u)


def toe_arc(start, end, u, lift):
    blend = eased(u)
    point = start * (1.0 - blend) + end * blend
    point[2] += lift * 16.0 * u**2 * (1.0 - u)**2
    return point


def landing_toe(hip, toe_offset, width, leg_length, height, reach):
    ankle_z = height - toe_offset[2]
    y = np.sqrt(max(0.0, (reach * leg_length)**2 - width**2 - (ankle_z - hip[2])**2))
    return hip + np.array([width, y, ankle_z - hip[2]]) + toe_offset


def solve_chain(root, end, a, b, pole, allow_clamp=False):
    from .reference_motion import unit

    diff = end - root
    distance = float(np.linalg.norm(diff))
    line = unit(diff)
    lower, upper = abs(a - b) + 0.00001, a + b - 0.00001
    if not lower <= distance <= upper:
        if not allow_clamp:
            raise ValueError("floor transition contact is unreachable for this bind rig")
        distance = float(np.clip(distance, lower, upper))
        end = root + distance * line
    axis = unit(np.asarray(pole) - line * np.dot(line, pole))
    x = (a * a - b * b + distance * distance) / (2 * distance)
    return root + x * line + np.sqrt(max(0.0, a * a - x * x)) * axis, end


def motion_frames(bind, mapping, points, rest, body_height, legs):
    from .reference_motion import (
        bend_about_x,
        globals_at,
        product,
        rotate,
        sampled_profile,
        swing,
        unit,
    )

    m = mapping
    origin = points[m["pelvis"]]
    shoulder, elbow, wrist = (m[n] for n in ("shoulder_l", "elbow_l", "wrist_l"))
    arm1 = float(np.linalg.norm(points[elbow] - points[shoulder]))
    arm2 = float(np.linalg.norm(points[wrist] - points[elbow]))
    target_palm = np.array(
        [
            points[shoulder, 0] - 0.071 * body_height,
            origin[1] - 0.365 * body_height,
            0.034 * body_height,
        ]
    )

    _, end_x, end_y, end_low, end_tilt, _ = KEYS[-1]
    final_root = origin + body_height * np.array([end_x, end_y, end_low - 1.0])
    final_pelvis = product(bend_about_x(end_tilt * 0.915), rest[m["pelvis"]])
    final_points, _ = globals_at(bind.joints, final_root, {m["pelvis"]: final_pelvis})
    # Establish a split stance before the palm takes load. The rear
    # toe supports the front-foot step, then the planted front toe
    # supports the shorter rear-foot adjustment.
    rear_approach = body_height * np.array([-0.068, 1.01, 0.0])
    foot_specs = ((1.72, 2.29, 0.071, 0.973), (2.36, 2.91, 0.083, 0.976))
    for t, x, y, low, tilt, contact in sampled_profile(KEYS):
        support = eased(progress(t, 1.65, 2.13))
        root = origin + body_height * np.array([x, y, low - 1.0])
        # Roll the pelvis gradually underneath the torso, while the end
        # effectors follow their own floor trajectories.
        targets = {}
        for name, degrees in (
            ("pelvis", tilt * (0.84 + 0.075 * support)),
            ("chest", tilt),
            ("neck", tilt * (0.66 + 0.25 * contact)),
            ("head", tilt * (0.26 + 0.61 * contact)),
            ("shoulder_r", -tilt * 0.18 + 114 * contact),
            ("elbow_r", -tilt * 0.13 - 11 * contact),
        ):
            i = m[name]
            targets[i] = product(bend_about_x(degrees), rest[i])
        posed, _ = globals_at(bind.joints, root, targets)
        for side, (h, k, a, upper, lower) in enumerate(legs):
            hip = posed[h]
            takeoff, touchdown, lift, reach = foot_specs[side]
            u = progress(t, takeoff, touchdown)
            toe = m["toe_l" if not side else "toe_r"]
            start_toe = points[toe] - points[a]
            prep = progress(t, 0.21, 1.08)
            pitch_start = 49.0 * eased(prep) if side else 0.0
            bend = bend_about_x(pitch_start + (66.0 - pitch_start) * eased(u))
            rotated_toe = rotate(bend, start_toe)
            ankle_rotation = product(bend, rest[a])
            launch = points[toe] + side * rear_approach
            if side:
                launch[2] = 0.010
            if side and t < takeoff:
                target_toe = toe_arc(
                    points[toe], launch, prep, 0.105 * body_height,
                )
            else:
                end = landing_toe(
                    final_points[h], rotate(bend_about_x(66.0), start_toe),
                    points[a, 0] - origin[0], upper + lower, 0.010, reach,
                )
                target_toe = toe_arc(launch, end, u, lift * body_height)
            goal = target_toe - rotated_toe
            if t == 0:
                knee = points[k]
            else:
                # Pick the forward/down perpendicular to the hip–ankle
                # axis, not a fixed world vector it can become parallel to.
                pole = np.cross((1.0, 0.0, 0.0), goal - hip)
                # Open the knee slightly as each foot passes underneath the
                # pelvis; the two excursions are timed independently.
                outward_time = 1.92 if not side else 2.17
                outward = (1.0 if not side else -1.0) * np.exp(-((t - outward_time) / 0.25)**2)
                forward = -unit(pole) + np.array([0.95 * outward, 0.0, 0.0])
                try:
                    knee, _ = solve_chain(hip, goal, upper, lower, forward)
                except ValueError as e:
                    raise ValueError(f"unreachable {'right' if side else 'left'} foot at {t:.3f}s") from e
            targets[h] = product(swing(points[k] - points[h], knee - hip), rest[h])
            targets[k] = product(swing(points[a] - points[k], goal - knee), rest[k])
            targets[a] = ankle_rotation
        posed, _ = globals_at(bind.joints, root, targets)
        if contact > 1e-6:
            # Incoming hand is free to approach. Once planted, the wrist
            # keeps one target in the fixed world while the hips still move.
            hand = posed[wrist] * (1 - contact) + target_palm * contact
            e, hand = solve_chain(
                posed[shoulder],
                hand,
                arm1,
                arm2,
                (1.0, 0.21, 0.24),
                allow_clamp=contact < 1.0 - 1e-7,
            )
            targets[shoulder] = product(
                swing(points[elbow] - points[shoulder], e - posed[shoulder]), rest[shoulder]
            )
            targets[elbow] = product(swing(points[wrist] - points[elbow], hand - e), rest[elbow])
            wrist_goal = unit(np.array([0.24 * contact, -contact, -(1 - contact)]))
            targets[wrist] = product(swing((0.0, 0.0, -1.0), wrist_goal), rest[wrist])
        yield t, root, targets, target_palm if contact >= 1.0 - 1e-7 else None, t <= foot_specs[0][0]
