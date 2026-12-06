"""Set text as antialiased coverage masks.

HarfBuzz shapes the text (kerning, ligatures, other OpenType features, and the weight of a
variable font), and FreeType draws the glyphs at subpixel positions.
"""

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import freetype
import numpy as np
import uharfbuzz as hb


def _package_font_dir() -> Path:
    """The fonts shipped in the package, as a directory on disk.

    FreeType and HarfBuzz open fonts by path, so the package has to be installed as files,
    which is what pip and uv do with a wheel.
    """
    font_dir = resources.files("naturans") / "fonts"
    if not isinstance(font_dir, Path):
        raise RuntimeError("naturans must be installed as files on disk to load its fonts")
    return font_dir


FONT_DIR = _package_font_dir()


@dataclass(frozen=True)
class TextStyle:
    """How to set a line of text.

    size: em size in pixels
    weight: value on the font's weight axis
    tracking: extra space after every glyph, in em
    features: OpenType features to turn on, such as "lnum" (lining figures) or "smcp"
    """

    font_file: str
    size: float
    weight: float
    tracking: float = 0.0
    features: tuple[str, ...] = ()


@dataclass(frozen=True)
class TextMask:
    """A rasterized line of text.

    coverage is ink coverage from 0 to 1. The baseline is row baseline_row, and the ink runs
    from column ink_left up to, but not including, ink_right.
    """

    coverage: np.ndarray
    baseline_row: int
    ink_left: int
    ink_right: int

    @property
    def ink_width(self) -> int:
        return self.ink_right - self.ink_left


def set_text(text: str, style: TextStyle) -> TextMask:
    """Shape and rasterize one line of left-to-right text."""
    font_path = FONT_DIR / style.font_file
    if not font_path.is_file():
        raise FileNotFoundError(f"font file not found: {font_path}")
    placements = _shape(text, font_path, style)

    face = freetype.Face(str(font_path))
    face.set_var_design_coords([style.weight])
    face.set_char_size(round(style.size * 64))
    padding = int(np.ceil(style.size))
    ascent = int(np.ceil(face.size.ascender / 64)) + padding
    descent = int(np.ceil(-face.size.descender / 64)) + padding
    width = int(np.ceil(placements[-1].pen_x + style.size)) + 2 * padding if placements else 1
    coverage = np.zeros((ascent + descent, width), dtype=np.float32)
    identity = freetype.Matrix(0x10000, 0, 0, 0x10000)

    for placement in placements:
        x = padding + placement.pen_x
        whole_x = int(np.floor(x))
        # shift the outline by the fractional part of the pen position (FreeType uses 1/64 pixel)
        subpixel_shift = freetype.Vector(round((x - whole_x) * 64), round(placement.pen_y * 64))
        face.set_transform(identity, subpixel_shift)
        face.load_glyph(placement.glyph, freetype.FT_LOAD_NO_HINTING | freetype.FT_LOAD_NO_BITMAP)
        face.glyph.render(freetype.FT_RENDER_MODE_NORMAL)
        bitmap = face.glyph.bitmap
        if bitmap.rows == 0 or bitmap.width == 0:
            continue
        glyph = np.array(bitmap.buffer, dtype=np.float32).reshape(bitmap.rows, bitmap.pitch)
        glyph = glyph[:, : bitmap.width] / 255.0
        top = ascent - face.glyph.bitmap_top
        left = whole_x + face.glyph.bitmap_left
        target = coverage[top : top + bitmap.rows, left : left + bitmap.width]
        if target.shape != glyph.shape:
            raise ValueError(f"glyph {placement.glyph} of {text!r} falls outside the text canvas")
        # combine as a union so overlapping glyphs never go past full ink
        target[:] = 1.0 - (1.0 - target) * (1.0 - glyph)

    inked_columns = np.flatnonzero(coverage.max(axis=0) > 0.0)
    if inked_columns.size == 0:
        return TextMask(coverage, ascent, 0, 0)
    return TextMask(coverage, ascent, int(inked_columns[0]), int(inked_columns[-1]) + 1)


@dataclass(frozen=True)
class _GlyphPlacement:
    glyph: int
    pen_x: float
    pen_y: float


def _shape(text: str, font_path: Path, style: TextStyle) -> list[_GlyphPlacement]:
    """Glyph indices and pen positions in pixels, x to the right and y up from the baseline."""
    face = hb.Face(hb.Blob.from_file_path(str(font_path)))
    font = hb.Font(face)
    font.set_variations({"wght": style.weight})
    buffer = hb.Buffer()
    buffer.add_str(text)
    buffer.guess_segment_properties()
    hb.shape(font, buffer, {"kern": True, "liga": True} | dict.fromkeys(style.features, True))
    glyph_infos, glyph_positions = buffer.glyph_infos or [], buffer.glyph_positions or []
    missing = sorted({text[info.cluster] for info in glyph_infos if info.codepoint == 0})
    if missing:
        raise ValueError(f"{font_path.name} has no glyph for {missing} in {text!r}")

    pixels_per_unit = style.size / face.upem
    tracking = style.tracking * style.size
    placements = []
    pen_x = 0.0
    for info, position in zip(glyph_infos, glyph_positions, strict=True):
        placements.append(
            _GlyphPlacement(
                glyph=info.codepoint,
                pen_x=pen_x + position.x_offset * pixels_per_unit,
                pen_y=position.y_offset * pixels_per_unit,
            )
        )
        pen_x += position.x_advance * pixels_per_unit + tracking
    return placements
