"""Convert between sRGB colors and the linear light the renderer works in."""

import numpy as np


def srgb_to_linear(encoded: np.ndarray) -> np.ndarray:
    encoded = np.asarray(encoded, dtype=np.float32)
    return np.where(encoded <= 0.04045, encoded / 12.92, ((encoded + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    linear = np.clip(linear, 0.0, 1.0)
    return np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1.0 / 2.4) - 0.055)


def linear_rgb(hex_color: str) -> np.ndarray:
    """Convert an sRGB hex color like "#0b1530" to linear-light RGB."""
    digits = hex_color.lstrip("#")
    if len(digits) != 6:
        raise ValueError(f"expected a six-digit hex color, got {hex_color!r}")
    encoded = np.array([int(digits[k : k + 2], 16) for k in (0, 2, 4)], dtype=np.float32) / 255.0
    return srgb_to_linear(encoded).astype(np.float32)


def smoothstep(low: float, high: float, value: np.ndarray) -> np.ndarray:
    """Cubic ramp from 0 at ``low`` to 1 at ``high``."""
    ramp = np.clip((value - low) / (high - low), 0.0, 1.0)
    return ramp * ramp * (3.0 - 2.0 * ramp)
