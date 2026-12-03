"""Get linear-light images ready for 8-bit sRGB files: resize, dither, and add the profile."""

import numpy as np
from PIL import Image, ImageCms

from naturans.color import linear_to_srgb


def downsample(linear_image: np.ndarray, size: int) -> np.ndarray:
    """Shrink a linear-light image with a Lanczos filter, averaging in linear light."""
    if linear_image.shape[0] == size:
        return linear_image
    channels = [
        np.asarray(
            Image.fromarray(linear_image[..., channel], mode="F").resize(
                (size, size), Image.Resampling.LANCZOS
            )
        )
        for channel in range(3)
    ]
    return np.clip(np.stack(channels, axis=-1), 0.0, 1.0)


def encode_srgb8(linear_image: np.ndarray, seed: int) -> Image.Image:
    """Convert to 8-bit sRGB, with a seeded dither to hide banding in dark gradients."""
    random = np.random.default_rng(seed)
    encoded = linear_to_srgb(linear_image) * 255.0
    dither = random.random(encoded.shape, dtype=np.float32) + random.random(
        encoded.shape, dtype=np.float32
    )
    quantized = np.floor(encoded + dither - 0.5)
    return Image.fromarray(np.clip(quantized, 0.0, 255.0).astype(np.uint8), mode="RGB")


def srgb_icc_profile() -> bytes:
    """sRGB ICC profile with a fixed creation date, so the same image always gives the same file."""
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    creation_date_field = slice(24, 36)
    profile[creation_date_field] = (2026).to_bytes(2, "big") + (1).to_bytes(2, "big") * 2 + bytes(6)
    return bytes(profile)
