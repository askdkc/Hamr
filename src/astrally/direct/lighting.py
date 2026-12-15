"""Shot lighting shared by normal-pass cels and authored Metal shots."""

from typing import Annotated

import numpy as np
from PIL import Image
from pydantic import Field, FiniteFloat, model_validator

from astrally.movie.project import Record

Unit = Annotated[FiniteFloat, Field(ge=0, le=1)]
RGB = Annotated[list[Unit], Field(min_length=3, max_length=3)]


class InkLight(Record):
    direction: list[Annotated[FiniteFloat, Field(ge=-1, le=1)]] = Field(min_length=3, max_length=3)
    shadow: RGB
    rim: RGB
    ramp: list[Annotated[FiniteFloat, Field(ge=-1, le=1)]] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def valid_light(self):
        if np.linalg.norm(self.direction) < 1e-6 or self.ramp[1] - self.ramp[0] < 1e-5:
            raise ValueError("Expected nonzero key and increasing ramp")
        return self

    def uniforms(self):
        return [*self.direction, 1.0, *self.shadow, self.ramp[0], *self.rim, self.ramp[1]]

    def shade(self, color, normals):
        result = Image.new("RGB", color.size)
        key = np.array(self.direction, np.float32)
        key /= np.linalg.norm(key)
        lo, hi = self.ramp
        for y in range(0, color.height, 128):
            box = (0, y, color.width, min(y + 128, color.height))
            n = np.asarray(normals.crop(box), np.float32)[:, :, :3] / 127.5 - 1
            n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-6)
            t = np.clip(((n @ key) - lo) / (hi - lo), 0, 1)[:, :, None]
            sun = t * t * (3 - 2 * t)
            rgb = np.asarray(color.crop(box), np.float32)
            rgb *= sun + (1 - sun) * np.array(self.shadow, np.float32)
            edge = (1 - np.abs(n[:, :, 2:])) ** 3
            rgb += (255 * np.array(self.rim, np.float32) - rgb) * edge
            result.paste(Image.fromarray(np.rint(rgb).clip(0, 255).astype("uint8")), box)
        return result
