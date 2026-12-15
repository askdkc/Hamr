"""Local-space joint examples. No time, pixel or shot coordinates."""

import numpy as np

CHANNELS = ("upper", "elbow", "inner", "forearm", "wrist", "twist", "palm", "knuckles", "cuff")


class Catalog:
    def __init__(self, data):
        self.samples = np.array([entry[0] for entry in data["examples"]], float)
        self.values = np.array([entry[1] for entry in data["examples"]], float)
        self.sigma = np.asarray(data["bandwidth_degrees"], float)
        if (
            data["version"] != 1
            or tuple(data["channels"]) != CHANNELS
            or data["axes"] != ["flexion", "twist", "view_yaw", "view_pitch"]
            or self.values.shape != (len(self.samples), len(CHANNELS))
            or self.samples.shape != (len(self.values), 4)
            or self.sigma.shape != (4,)
            or not np.all(self.sigma > 0)
            or not np.isfinite(self.sigma).all()
            or not len(self.samples)
            or not np.isfinite(self.samples).all()
            or not (np.abs(self.values) < 0.45).all()
        ):
            raise ValueError("Invalid joint examples")
        self.coefficients = np.linalg.solve(
            self.kernel(self.samples) + np.eye(len(self.samples)) * 1e-7, self.values
        )

    def kernel(self, poses):
        delta = poses[:, None, :] - self.samples
        delta[:, :, 1:3] = 2 * np.rad2deg(np.sin(np.deg2rad(delta[:, :, 1:3]) / 2))
        return np.exp(-0.5 * np.sum((delta / self.sigma) ** 2, axis=2))

    def evaluate(self, pose):
        pose = np.asarray(pose, float)
        if pose.shape != (4,) or not np.isfinite(pose).all() or not 0 <= pose[0] <= 180:
            raise ValueError("Expected flexion, twist, yaw and pitch in degrees")
        # Use normalized local examples outside densely sampled views.
        w = self.kernel(pose[None])[0]
        gain = np.clip(w.sum(), 0, 1)
        nearby = (w @ self.values) / max(1e-12, w.sum())
        values = gain * (w @ self.coefficients) + (1 - gain) * nearby
        return dict(zip(CHANNELS, values.clip(-0.24, 0.24).tolist(), strict=True))


def basis(points, part, elbow, wrist):
    """Return dimensionless shape modes on paired anatomical cross sections."""
    if (
        points.ndim != 2
        or points.shape[1] != 3
        or len(points) < 20
        or len(points) % 20
        or not np.isfinite(points).all()
    ):
        raise ValueError("Expected 20 vertices per loft ring")
    rings = points.reshape(-1, 20, 3)
    centers = rings.mean(axis=1, keepdims=True)
    radial = rings - centers
    length = np.linalg.norm(wrist - elbow)
    if length < 1.0e-6:
        raise ValueError("Collapsed forearm")
    axis = (wrist - elbow) / length
    along = ((centers - elbow) @ axis)[:, :, None] / length
    center = np.exp(-((along / 0.24) ** 2))
    end = np.exp(-(((along - 1) / 0.35) ** 2))
    mode = {}
    if part == "arm":
        front = np.clip(
            -radial[:, :, 1:2] / np.maximum(np.linalg.norm(radial, axis=2, keepdims=True), 1.0e-8),
            0,
            1,
        )
        mode = dict(
            upper=radial * np.exp(-(((along + 0.47) / 0.32) ** 2)),
            elbow=radial * center * (1 - front),
            inner=-radial * front * center,
            forearm=radial * np.exp(-(((along - 0.53) / 0.31) ** 2)),
            wrist=radial * end,
            twist=np.cross(axis, radial) * np.clip(along, 0, 1),
        )
    elif part == "palm":
        phase = np.linspace(0, 1, len(rings))[:, None, None]
        mode = dict(
            wrist=radial * (1 - phase) ** 2,
            palm=radial * np.sin(np.pi * phase),
            knuckles=radial * phase**2,
            twist=np.cross(axis, radial),
        )
    elif part == "sleeve":
        if len(rings) % 2:
            raise ValueError("Sleeve requires matching lining")
        n = len(rings) // 2
        phase = np.linspace(0, 1, n)[:, None, None] ** 3
        mode["cuff"] = np.concatenate([radial[:n] * phase, radial[n:] * phase[::-1] * 0.55])
    else:
        phase = np.linspace(0, 1, len(rings))[:, None, None]
        mode["knuckles"] = radial * np.exp(-(((phase - 0.24) / 0.18) ** 2))
    return {k: v.reshape(points.shape) for k, v in mode.items()}
