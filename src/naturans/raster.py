"""Get linear-light images ready for sRGB files: resize, dither, encode, and add the profile."""

import struct
import zlib
from pathlib import Path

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
    """Convert to 8-bit sRGB, with a seeded dither to hide banding in dark gradients.

    A four-channel image is premultiplied RGBA; it becomes straight (unpremultiplied) RGBA,
    with the alpha stored linearly, as PNG expects.
    """
    random = np.random.default_rng(seed)
    encoded = _encoded_levels(linear_image) * 255.0
    dither = random.random(encoded.shape, dtype=np.float32) + random.random(
        encoded.shape, dtype=np.float32
    )
    quantized = np.floor(encoded + dither - 0.5)
    mode = "RGBA" if linear_image.shape[-1] == 4 else "RGB"
    return Image.fromarray(np.clip(quantized, 0.0, 255.0).astype(np.uint8), mode=mode)


def encode_srgb16(linear_image: np.ndarray) -> np.ndarray:
    """Convert to 16-bit sRGB (straight RGBA for four channels), rounded without dither."""
    encoded = np.round(_encoded_levels(linear_image) * 65535.0)
    return np.clip(encoded, 0.0, 65535.0).astype(np.uint16)


def _encoded_levels(linear_image: np.ndarray) -> np.ndarray:
    """sRGB values from 0 to 1, with color unpremultiplied and alpha kept linear."""
    if linear_image.shape[-1] == 3:
        return linear_to_srgb(linear_image)
    rgb, alpha = linear_image[..., :3], linear_image[..., 3:]
    straight = np.where(alpha > 0.0, rgb / np.maximum(alpha, 1e-12), 0.0)
    return np.concatenate([linear_to_srgb(straight), np.clip(alpha, 0.0, 1.0)], axis=-1)


def srgb_icc_profile() -> bytes:
    """sRGB ICC profile with a fixed creation date, so the same image always gives the same file."""
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    creation_date_field = slice(24, 36)
    profile[creation_date_field] = (2026).to_bytes(2, "big") + (1).to_bytes(2, "big") * 2 + bytes(6)
    return bytes(profile)


def write_png16(path: Path, pixels: np.ndarray, icc_profile: bytes, text: dict[str, str]) -> None:
    """Write 16-bit RGB or RGBA pixels as a PNG, with an ICC profile and compressed text entries.

    Pillow does not write 16-bit color PNGs, so the file is assembled here: each row is
    stored with the Sub filter (each byte minus the byte one pixel to its left), which lets
    zlib compress smooth images well.
    """
    height, width, channels = pixels.shape
    color_type = {3: 2, 4: 6}[channels]
    rows = np.ascontiguousarray(pixels, dtype=">u2").view(np.uint8).reshape(height, -1)
    bytes_per_pixel = 2 * channels
    filtered = rows.copy()
    filtered[:, bytes_per_pixel:] = rows[:, bytes_per_pixel:] - rows[:, :-bytes_per_pixel]
    scanlines = np.hstack([np.full((height, 1), 1, dtype=np.uint8), filtered])

    chunks = [
        _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, color_type, 0, 0, 0)),
        _png_chunk(b"iCCP", b"sRGB\0\0" + zlib.compress(icc_profile)),
    ]
    for keyword, value in text.items():
        body = keyword.encode("latin-1") + b"\0\1\0\0\0" + zlib.compress(value.encode("utf-8"))
        chunks.append(_png_chunk(b"iTXt", body))
    chunks.append(_png_chunk(b"IDAT", zlib.compress(scanlines.tobytes(), 6)))
    chunks.append(_png_chunk(b"IEND", b""))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(chunks))


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
