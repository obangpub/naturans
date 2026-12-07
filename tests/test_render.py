from dataclasses import replace

import numpy as np
import pytest

from naturans.color import linear_rgb, linear_to_srgb, smoothstep, srgb_to_linear
from naturans.render import RenderStyle, Scene, render_quicklook, render_scene
from naturans.simulation import crystal_result, grow_crystal


@pytest.fixture(scope="module")
def crystal():
    from naturans.config import GrowthConfig, Kinetics

    config = GrowthConfig(
        name="render-test",
        rho=0.64,
        kinetics=Kinetics(beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005),
        domain_radius=90,
        stop_radius=50,
        max_steps=5000,
    )
    return crystal_result(grow_crystal(config))


def _disk(size: int, center_x: float, center_y: float, radius: float) -> np.ndarray:
    cols = np.arange(size)[None, :] / (size - 1) - center_x
    rows = np.arange(size)[:, None] / (size - 1) - center_y
    return np.hypot(cols, rows) < radius


def test_color_conversions_round_trip_and_hex_parsing():
    encoded = np.linspace(0.0, 1.0, 11, dtype=np.float32)
    assert np.allclose(linear_to_srgb(srgb_to_linear(encoded)), encoded, atol=1e-6)
    assert np.allclose(linear_rgb("#ffffff"), 1.0)
    assert np.allclose(linear_rgb("#000000"), 0.0)
    red, green, blue = linear_rgb("#ff8000")
    assert red == pytest.approx(1.0) and blue == 0.0
    assert green == pytest.approx(srgb_to_linear(np.float32(128 / 255)))
    with pytest.raises(ValueError, match="hex"):
        linear_rgb("#fff")
    assert smoothstep(0.0, 1.0, np.array([-1.0, 0.5, 2.0])).tolist() == [0.0, 0.5, 1.0]


def test_scene_is_a_finite_linear_rgb_image_in_range(crystal):
    image = render_scene(crystal, Scene(canvas_size=240), RenderStyle())
    assert image.shape == (240, 240, 3) and image.dtype == np.float32
    assert np.isfinite(image).all()
    assert image.min() >= 0.0 and image.max() <= 1.0


def test_rendering_is_deterministic(crystal):
    scene, style = Scene(canvas_size=200), RenderStyle()
    assert np.array_equal(render_scene(crystal, scene, style), render_scene(crystal, scene, style))


def test_crystal_is_brighter_than_its_surroundings_and_follows_the_scene_placement(crystal):
    size = 240
    for center_x, center_y in ((0.5, 0.5), (0.35, 0.6)):
        scene = Scene(canvas_size=size, crystal_diameter=0.5, center_x=center_x, center_y=center_y)
        luminance = render_scene(crystal, scene, RenderStyle()).mean(axis=2)
        on_crystal = _disk(size, center_x, center_y, 0.08)
        far_away = ~_disk(size, center_x, center_y, 0.34)
        assert luminance[on_crystal].mean() > 5.0 * luminance[far_away].mean()


def test_crystal_diameter_sets_the_tip_to_tip_extent(crystal):
    size, diameter = 400, 0.5
    scene = Scene(canvas_size=size, crystal_diameter=diameter)
    plain = replace(RenderStyle(), isoline_opacity=0.0, halo_strength=0.0, bloom_strength=0.0)
    luminance = render_scene(crystal, scene, plain).mean(axis=2)
    background = luminance[0, size // 2]
    lit_rows = np.flatnonzero(
        luminance[:, size // 2 - 2 : size // 2 + 3].max(axis=1) > 4.0 * background
    )
    assert lit_rows[-1] - lit_rows[0] == pytest.approx(diameter * size, abs=0.03 * size)


def test_vapor_layers_only_touch_the_background(crystal):
    scene = Scene(canvas_size=300, crystal_diameter=0.4)
    with_vapor = replace(RenderStyle(), bloom_strength=0.0)
    without_vapor = replace(with_vapor, isoline_opacity=0.0, halo_strength=0.0)
    difference = np.abs(
        render_scene(crystal, scene, with_vapor) - render_scene(crystal, scene, without_vapor)
    ).max(axis=2)
    assert difference.max() > 0.01
    # the contours and halo surround the crystal, and the far corners are past the faded field
    assert difference[:8, :8].max() < 1e-4
    ring = _disk(300, 0.5, 0.5, 0.33) & ~_disk(300, 0.5, 0.5, 0.21)
    assert difference[ring].max() > 0.01


def test_warm_rim_light_adds_red_more_than_blue(crystal):
    scene = Scene(canvas_size=240)
    base = replace(RenderStyle(), isoline_opacity=0.0, bloom_strength=0.0)
    lit = render_scene(crystal, scene, base)
    unlit = render_scene(crystal, scene, replace(base, rim_strength=0.0))
    added = (lit - unlit).sum(axis=(0, 1))
    assert added[0] > added[2] > 0.0


def test_quicklook_is_an_rgb_byte_image_with_a_bright_crystal(crystal):
    picture = render_quicklook(crystal, 160)
    assert picture.shape == (160, 160, 3) and picture.dtype == np.uint8
    assert picture[80, 80].mean() > 100
    assert picture[2, 80].mean() < 80


@pytest.mark.parametrize("scale", ["steps", "fraction_grown"])
def test_growth_time_follows_the_attachment_order(crystal, scale):
    from naturans.render import growth_time

    time = growth_time(crystal, scale)
    attached = crystal.role("occupancy")
    assert (time[~attached] == -1.0).all()
    assert time[attached].min() >= 0.0 and time[attached].max() == pytest.approx(1.0)
    order = np.argsort(crystal.role("growth_time")[attached], kind="stable")
    assert (np.diff(time[attached][order]) >= 0.0).all()
    center = attached.shape[0] // 2
    assert time[center, center] == time[attached].min()


def test_fraction_grown_scale_is_spread_evenly_over_the_sites(crystal):
    from naturans.render import growth_time

    fraction = growth_time(crystal, "fraction_grown")[crystal.role("occupancy")]
    assert np.median(fraction) == pytest.approx(0.5, abs=0.02)
    with pytest.raises(ValueError, match="scale"):
        growth_time(crystal, "seconds")


def test_first_ice_is_warmer_than_the_last(crystal):
    size = 300
    scene = Scene(canvas_size=size, crystal_diameter=0.8)
    plain = replace(RenderStyle(), isoline_opacity=0.0, halo_strength=0.0, bloom_strength=0.0)
    image = render_scene(crystal, scene, plain)
    neutral = render_scene(crystal, scene, replace(plain, age_colors=()))
    center = _disk(size, 0.5, 0.5, 0.08)
    outer = _disk(size, 0.5, 0.5, 0.40) & ~_disk(size, 0.5, 0.5, 0.30)
    warmth = lambda picture, region: picture[region][:, 0].sum() / picture[region][:, 2].sum()  # noqa: E731
    assert warmth(image, center) > warmth(image, outer)
    assert warmth(image, center) > warmth(neutral, center)
    assert warmth(image, outer) < warmth(neutral, outer)
