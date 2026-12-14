"""Shared, deterministic environment control for picture and sound."""

import math


def envelope(wind, frame):
    if wind is None or frame <= wind["start"] or frame >= wind["end"]:
        return 0.0
    if frame < wind["peak"]:
        fraction = (frame - wind["start"]) / (wind["peak"] - wind["start"])
    else:
        fraction = (wind["end"] - frame) / (wind["end"] - wind["peak"])
    return wind["intensity"] * fraction * fraction * (3 - 2 * fraction)


def displacement(wind, frame, coupling):
    if wind is None or not coupling:
        return (0.0, 0.0, 0.0)
    direction = wind["direction"]
    level = coupling * envelope(wind, frame) / math.hypot(*direction)
    return tuple(level * v for v in direction)


def camera_sample(camera, start, end, frame):
    """Sample one shared perspective camera on the half-open edit interval."""
    if not start <= frame < end or end - start < 2:
        raise ValueError("camera sample outside shot")
    t = (frame - start) / (end - start - 1)
    if camera["ease"]:
        t = t**3 * (10 + t * (6 * t - 15))

    def mix(a, b):
        return a if b is None else a * (1 - t) + b * t

    def vector(key):
        a = camera[key]
        b = camera[key + "_end"] or a
        return [mix(x, y) for x, y in zip(a, b, strict=True)]

    position, target = vector("position"), vector("target")
    lens = mix(camera["lens_mm"], camera.get("end_lens_mm"))
    focus = camera["focus_m"]
    if camera["f_stop"]:
        if camera["end_focus_m"] is not None:
            focus = mix(
                focus or math.dist(camera["position"], camera["target"]), camera["end_focus_m"]
            )
        elif focus is None:
            focus = math.dist(position, target)
    return dict(position=position, target=target, lens_mm=lens, focus_m=focus)
