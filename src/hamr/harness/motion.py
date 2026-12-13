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
