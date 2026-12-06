from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from naturans.typography import FONT_DIR, TextStyle, _shape, set_text

DISPLAY = TextStyle(font_file="CormorantGaramond-wght.ttf", size=80.0, weight=400)
ITALIC = TextStyle(font_file="EBGaramond-Italic-wght.ttf", size=40.0, weight=400)


def _glyphs(text: str, style: TextStyle) -> list[int]:
    return [placement.glyph for placement in _shape(text, FONT_DIR / style.font_file, style)]


def test_mask_is_antialiased_coverage_with_ink_on_the_baseline():
    mask = set_text("Growing patterns", DISPLAY)
    assert mask.coverage.dtype == np.float32
    assert mask.coverage.min() == 0.0 and 0.99 < mask.coverage.max() <= 1.0
    assert ((mask.coverage > 0.05) & (mask.coverage < 0.95)).any()
    assert 0 < mask.ink_left < mask.ink_right < mask.coverage.shape[1]
    inked_rows = np.flatnonzero(mask.coverage.max(axis=1) > 0.5)
    # ascenders go above the baseline and the descenders of g and p go below it
    assert inked_rows[0] < mask.baseline_row - 0.5 * DISPLAY.size
    assert inked_rows[-1] > mask.baseline_row + 0.1 * DISPLAY.size


def test_ink_width_scales_with_size():
    small = set_text("LATTICE", DISPLAY)
    large = set_text("LATTICE", replace(DISPLAY, size=160.0))
    assert large.ink_width == pytest.approx(2 * small.ink_width, abs=3)


def test_tracking_adds_space_after_every_glyph_but_the_last():
    text, tracking = "LATTICE", 0.3
    plain = set_text(text, DISPLAY)
    tracked = set_text(text, replace(DISPLAY, tracking=tracking))
    # tracking is per glyph, and ligatures like TT here make fewer glyphs than letters
    added = (len(_glyphs(text, DISPLAY)) - 1) * tracking * DISPLAY.size
    assert tracked.ink_width - plain.ink_width == pytest.approx(added, abs=2)


def test_kerning_pulls_a_diagonal_pair_together():
    font_path = FONT_DIR / DISPLAY.font_file
    kerned_pair = _shape("AV", font_path, DISPLAY)[1].pen_x
    plain_pair = _shape("AH", font_path, DISPLAY)[1].pen_x
    assert kerned_pair < plain_pair - 0.02 * DISPLAY.size


def test_weight_axis_changes_the_amount_of_ink():
    light = set_text("patterns", replace(DISPLAY, weight=300))
    bold = set_text("patterns", replace(DISPLAY, weight=700))
    assert bold.coverage.sum() > 1.15 * light.coverage.sum()


def test_lining_figures_feature_replaces_the_default_oldstyle_figures():
    oldstyle = _glyphs("2050", DISPLAY)
    lining = _glyphs("2050", replace(DISPLAY, features=("lnum",)))
    assert all(a != b for a, b in zip(oldstyle, lining, strict=True))
    # oldstyle 2 and 0 are x-height, and lining figures are cap height
    lining_top = _ink_top(set_text("20", replace(DISPLAY, features=("lnum",))))
    oldstyle_top = _ink_top(set_text("20", DISPLAY))
    assert lining_top < oldstyle_top - 0.1 * DISPLAY.size


def _ink_top(mask) -> int:
    """Row of the highest ink relative to the baseline (negative is above)."""
    return int(np.flatnonzero(mask.coverage.max(axis=1) > 0.5)[0]) - mask.baseline_row


def test_subpixel_positions_differ_from_whole_pixel_positions():
    whole = set_text("l", DISPLAY)
    shifted = set_text("l", replace(DISPLAY, size=DISPLAY.size + 0.37))
    assert whole.coverage.shape != shifted.coverage.shape or not np.array_equal(
        whole.coverage, shifted.coverage
    )


def test_greek_symbols_and_thin_space_are_covered_by_the_annotation_font():
    mask = set_text("ρ = 0.64, β = 1.6, κ = 0.07, μ = 0.015 · 12 345 steps", ITALIC)
    assert mask.ink_width > 10 * ITALIC.size


def test_missing_glyph_is_reported_instead_of_drawn_as_a_box():
    with pytest.raises(ValueError, match="no glyph"):
        set_text("ρ", DISPLAY)


def test_fonts_and_their_licenses_ship_inside_the_package():
    import naturans

    assert FONT_DIR.parent == Path(naturans.__file__).parent
    for family in ("CormorantGaramond", "EBGaramond"):
        for suffix in ("-wght.ttf", "-Italic-wght.ttf", "-OFL.txt"):
            assert (FONT_DIR / f"{family}{suffix}").is_file()


def test_missing_font_file_is_reported():
    with pytest.raises(FileNotFoundError, match="NoSuchFont"):
        set_text("x", replace(DISPLAY, font_file="NoSuchFont.ttf"))


def test_empty_text_gives_an_empty_mask():
    mask = set_text("", DISPLAY)
    assert mask.ink_width == 0
    assert mask.coverage.max() == 0.0
