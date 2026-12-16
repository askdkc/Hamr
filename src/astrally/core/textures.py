"""
Texture Forge — Procedural texture generation via Pillow + NumPy.

The Texture Forge is independent. It needs no Blender, no GPU,
no Cycles. It runs on Pi 5 ARM64 with just Pillow and NumPy.

HSV shifts, procedural patterns, gradient maps — all here.
"""

from __future__ import annotations

import colorsys
import logging
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from PIL import Image

from astrally.core.constants import TEXTURE_BLEND_FACTOR, TEXTURE_SIZE
from astrally.core.models import HairColorSpec, SkinSpec

logger = logging.getLogger("astrally.textures")


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert hex color (#RRGGBB) to RGB tuple (0-255)."""
    hex_color = hex_color.lstrip("#")
    return (
        int(hex_color[0:2], 16),
        int(hex_color[2:4], 16),
        int(hex_color[4:6], 16),
    )


def hex_to_hsv(hex_color: str) -> tuple[float, float, float]:
    """Convert hex color (#RRGGBB) to HSV tuple (0-1 range)."""
    r, g, b = hex_to_rgb(hex_color)
    r_f, g_f, b_f = r / 255.0, g / 255.0, b / 255.0
    return colorsys.rgb_to_hsv(r_f, g_f, b_f)


def hsv_to_hex(h: float, s: float, v: float) -> str:
    """Convert HSV (0-1 range) to hex color (#RRGGBB)."""
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def _hsv(
    rgb: np.ndarray, *, colorsys_order: bool = False
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert channel-last RGB with defined hue and saturation for black."""
    r, g, b = np.moveaxis(rgb, -1, 0)
    v = np.maximum(np.maximum(r, g), b)
    d = v - np.minimum(np.minimum(r, g), b)
    denom = np.where(d > 0, d, 1.0)
    if colorsys_order:
        # Hue is discontinuous at red. Subtract before dividing exactly as
        # colorsys does, or near-zero blue can switch the tint by a whole turn.
        rc, gc, bc = ((v - channel) / denom for channel in (r, g, b))
        sector = np.where(v == r, bc - gc, np.where(v == g, 2 + rc - bc, 4 + gc - rc))
        hue = (sector / 6.0) % 1.0
    else:
        sector = np.where(
            v == r,
            ((g - b) / denom) % 6,
            np.where(v == g, (b - r) / denom + 2, (r - g) / denom + 4),
        )
        hue = sector / 6.0
    return hue, np.divide(d, v, out=np.zeros_like(v), where=v > 0), v


def _rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    sector = h * 6.0
    i = sector.astype(np.int32) % 6
    f = sector - np.floor(sector)
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    return np.stack(
        [
            np.choose(i, values)
            for values in (
                (v, q, p, p, t, v),
                (t, v, v, q, p, p),
                (p, p, t, v, v, q),
            )
        ],
        axis=-1,
    )


def _image(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> Image.Image:
    from PIL import Image

    return Image.fromarray(np.clip(_rgb(h % 1.0, s, v) * 255, 0, 255).astype(np.uint8))


def shift_hsv(
    image: Image.Image,
    hue_shift: float = 0.0,
    sat_shift: float = 0.0,
    val_shift: float = 0.0,
    blend: float = TEXTURE_BLEND_FACTOR,
    *,
    device: str = "cpu",
) -> Image.Image:
    """
    Shift the HSV values of an image.

    Args:
        image: PIL Image to shift (will be converted to RGB).
        hue_shift: Hue rotation in degrees (0-360, wraps around).
        sat_shift: Saturation multiplier (1.0 = no change, >1 = more saturated).
        val_shift: Value/brightness multiplier (1.0 = no change, >1 = brighter).
        blend: Blend factor between original and shifted (0.0 = original, 1.0 = shifted).

    Returns:
        New PIL Image with shifted colors.
    """
    if device == "mlx":
        from .mlx_backend import adjust

        return adjust(image, ((hue_shift / 360.0) % 1.0, sat_shift, val_shift), blend, tint=False)
    if device != "cpu":
        raise ValueError("Expected cpu or mlx")
    img = image.convert("RGB")
    arr = np.array(img, dtype=np.float32) / 255.0

    h, s, v = _hsv(arr)
    # Apply shifts (additive for hue since it's circular)
    h_shift_norm = (hue_shift / 360.0) % 1.0
    h_new = (h + h_shift_norm) % 1.0
    s_new = np.clip(s * sat_shift, 0.0, 1.0)
    v_new = np.clip(v * val_shift, 0.0, 1.0)

    # Blend original and shifted
    h_out = h + (h_new - h) * blend
    s_out = s + (s_new - s) * blend
    v_out = v + (v_new - v) * blend

    return _image(h_out, s_out, v_out)


def tint_texture(
    base_image: Image.Image,
    target_hex: str,
    blend: float = TEXTURE_BLEND_FACTOR,
    *,
    device: str = "cpu",
) -> Image.Image:
    """
    Tint a texture image toward a target color using HSV blending.

    This preserves the tonal variation of the original while shifting
    the overall color toward the target. A blend of 0.75 means 75%
    target color, 25% original variation.

    Args:
        base_image: Original texture (e.g., skin, hair base).
        target_hex: Target hex color (#RRGGBB).
        blend: Blend factor (0.0 = original, 1.0 = full tint).

    Returns:
        Tinted PIL Image.
    """
    target_h, target_s, target_v = hex_to_hsv(target_hex)
    if device == "mlx":
        from .mlx_backend import adjust

        return adjust(base_image, (target_h, target_s, target_v), blend, tint=True)
    if device != "cpu":
        raise ValueError("Expected cpu or mlx")

    h, s, v = _hsv(np.array(base_image.convert("RGB"), dtype=np.float32) / 255.0)

    # Blend toward target
    h_out = h + (target_h - h) * blend
    s_out = s + (target_s - s) * blend * 1.2  # Boost saturation slightly
    v_out = v + (target_v - v) * blend * 0.3  # Gentle value shift

    s_out = np.clip(s_out, 0.0, 1.0)
    v_out = np.clip(v_out, 0.0, 1.0)

    return _image(h_out, s_out, v_out)


def generate_gradient_texture(
    width: int = TEXTURE_SIZE,
    height: int = TEXTURE_SIZE,
    color_top: str = "#FFFFFF",
    color_bottom: str = "#000000",
    direction: str = "vertical",
) -> Image.Image:
    """
    Generate a gradient texture from two hex colors.

    Args:
        width: Texture width in pixels.
        height: Texture height in pixels.
        color_top: Top (or left) color.
        color_bottom: Bottom (or right) color.
        direction: "vertical" or "horizontal".

    Returns:
        PIL Image with gradient.
    """
    top_rgb = hex_to_rgb(color_top)
    bot_rgb = hex_to_rgb(color_bottom)

    vertical = direction == "vertical"
    length = height if vertical else width
    t = np.arange(length)[:, None] / max(length - 1, 1)
    ramp = (top_rgb + (np.subtract(bot_rgb, top_rgb) * t)).astype(np.uint8)
    arr = np.broadcast_to(ramp[:, None] if vertical else ramp, (height, width, 3))

    from PIL import Image

    return Image.fromarray(arr)


def generate_skin_texture(spec: SkinSpec, size: int = TEXTURE_SIZE) -> Image.Image:
    """
    Generate a procedural skin base texture from a SkinSpec.

    Creates a base skin tone with undertone variation.
    """
    base_rgb = hex_to_rgb(spec.base_hex)
    arr = np.full((size, size, 3), base_rgb, dtype=np.uint8)

    # Add subtle random variation for natural skin
    noise = np.random.randint(-8, 9, (size, size, 3), dtype=np.int16)
    arr = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    from PIL import Image

    return Image.fromarray(arr)


def generate_hair_texture(spec: HairColorSpec, size: int = TEXTURE_SIZE) -> Image.Image:
    """
    Generate a procedural hair strand texture from root to tip.

    Creates a vertical gradient following the hair's color spec.
    """
    return generate_gradient_texture(
        width=size,
        height=size,
        color_top=spec.tips,  # Tips at top
        color_bottom=spec.roots,  # Roots at bottom
        direction="vertical",
    )
