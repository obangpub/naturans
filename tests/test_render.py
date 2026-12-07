from dataclasses import replace

import numpy as np
import pytest

from naturans.color import linear_rgb, linear_to_srgb, smoothstep, srgb_to_linear
from naturans.look import (
    ColorBy,
    ContoursLayer,
    GlowLayer,
    MaterialLayer,
    Post,
    RenderSettings,
    View,
)
from naturans.render import render_image, render_quicklook
from naturans.results import MissingRoleError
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


def _settings(size: int, layers=None, bloom: bool = True, **view) -> RenderSettings:
    settings = RenderSettings(size=size, view=View(**view))
    if layers is not None:
        settings = replace(settings, layers=layers)
    if not bloom:
        settings = replace(settings, post=Post(bloom_strength=0.0))
    return settings


def test_render_is_a_finite_linear_rgb_image_in_range(crystal):
    image = render_image(crystal, _settings(240))
    assert image.shape == (240, 240, 3) and image.dtype == np.float32
    assert np.isfinite(image).all()
    assert image.min() >= 0.0 and image.max() <= 1.0


def test_rendering_is_deterministic(crystal):
    settings = _settings(200)
    assert np.array_equal(render_image(crystal, settings), render_image(crystal, settings))


def test_crystal_is_brighter_than_its_surroundings_and_follows_the_view(crystal):
    size = 240
    for center in ((0.5, 0.5), (0.35, 0.6)):
        luminance = render_image(crystal, _settings(size, diameter=0.5, center=center)).mean(axis=2)
        on_crystal = _disk(size, *center, 0.08)
        far_away = ~_disk(size, *center, 0.34)
        assert luminance[on_crystal].mean() > 5.0 * luminance[far_away].mean()


def test_view_diameter_sets_the_tip_to_tip_extent(crystal):
    size, diameter = 400, 0.5
    settings = _settings(size, layers=(MaterialLayer(),), bloom=False, diameter=diameter)
    luminance = render_image(crystal, settings).mean(axis=2)
    background = luminance[0, size // 2]
    lit_rows = np.flatnonzero(
        luminance[:, size // 2 - 2 : size // 2 + 3].max(axis=1) > 4.0 * background
    )
    assert lit_rows[-1] - lit_rows[0] == pytest.approx(diameter * size, abs=0.03 * size)


def test_environment_layers_before_the_material_only_touch_the_background(crystal):
    with_environment = _settings(300, bloom=False, diameter=0.4)
    without_environment = replace(with_environment, layers=(MaterialLayer(),))
    difference = np.abs(
        render_image(crystal, with_environment) - render_image(crystal, without_environment)
    ).max(axis=2)
    assert difference.max() > 0.01
    # the contours and glow surround the crystal, and the far corners are past the faded field
    assert difference[:8, :8].max() < 1e-4
    ring = _disk(300, 0.5, 0.5, 0.33) & ~_disk(300, 0.5, 0.5, 0.21)
    assert difference[ring].max() > 0.01
    # hidden under the middle of the crystal
    assert difference[_disk(300, 0.5, 0.5, 0.02)].max() < 1e-6


def test_glow_after_the_material_shows_over_the_crystal(crystal):
    behind = _settings(240, layers=(GlowLayer(strength=0.3), MaterialLayer()), bloom=False)
    in_front = replace(behind, layers=(MaterialLayer(), GlowLayer(strength=0.3)))
    material_only = replace(behind, layers=(MaterialLayer(),))
    middle = _disk(240, 0.5, 0.5, 0.02)
    reference = render_image(crystal, material_only)
    assert np.abs(render_image(crystal, behind) - reference)[middle].max() < 1e-6
    assert (render_image(crystal, in_front) - reference)[middle].max() > 1e-3


def test_a_look_without_layers_is_the_background_alone(crystal):
    image = render_image(crystal, _settings(64, layers=(), bloom=False))
    assert (image[32, 32] > image[0, 0]).all()
    # a radial gradient centered on the canvas, with nothing drawn over it
    assert np.allclose(image, image[::-1, ::-1], atol=1e-6)
    assert np.allclose(image, image.transpose(1, 0, 2), atol=1e-6)


def test_layers_need_only_the_roles_they_use(crystal):
    no_environment = replace(
        crystal, roles={role: name for role, name in crystal.roles.items() if role != "environment"}
    )
    material_only = _settings(96, layers=(MaterialLayer(),))
    assert np.array_equal(
        render_image(no_environment, material_only), render_image(crystal, material_only)
    )
    with pytest.raises(MissingRoleError, match="environment"):
        render_image(no_environment, _settings(96, layers=(ContoursLayer(), MaterialLayer())))


def test_warm_rim_light_adds_red_more_than_blue(crystal):
    lit = render_image(crystal, _settings(240, layers=(MaterialLayer(),), bloom=False))
    unlit = render_image(
        crystal, _settings(240, layers=(MaterialLayer(rim_strength=0.0),), bloom=False)
    )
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
    tinted = _settings(size, layers=(MaterialLayer(),), bloom=False, diameter=0.8)
    neutral_layer = MaterialLayer(color_by=ColorBy(colors=()))
    image = render_image(crystal, tinted)
    neutral = render_image(crystal, replace(tinted, layers=(neutral_layer,)))
    center = _disk(size, 0.5, 0.5, 0.08)
    outer = _disk(size, 0.5, 0.5, 0.40) & ~_disk(size, 0.5, 0.5, 0.30)
    warmth = lambda picture, region: picture[region][:, 0].sum() / picture[region][:, 2].sum()  # noqa: E731
    assert warmth(image, center) > warmth(image, outer)
    assert warmth(image, center) > warmth(neutral, center)
    assert warmth(image, outer) < warmth(neutral, outer)


def test_reduced_bloom_blur_is_close_to_the_full_blur(crystal):
    from scipy import ndimage

    from naturans.render import _reduced_blur

    plane = render_image(crystal, _settings(512, bloom=False))[..., 1]
    sigma = 12.0
    exact = ndimage.gaussian_filter(plane, sigma)
    # factor 6 is what the renderer uses for this sigma; the bloom adds 6 % of the blur, so
    # the image moves by under 0.001 in linear light. The 1024-pixel reference render checks
    # the effect in 8-bit levels
    for factor, largest in ((2, 0.002), (3, 0.005), (6, 0.02)):
        error = np.abs(_reduced_blur(plane, sigma, factor) - exact)
        assert error.shape == plane.shape
        assert error.max() < largest and error.mean() < 0.001


def test_material_leaves_empty_canvas_untouched_when_sites_are_smaller_than_pixels(crystal):
    # crystal radius 50 sites in about 15 pixels: under one pixel per site
    small = _settings(48, layers=(MaterialLayer(),), bloom=False)
    background_only = replace(small, layers=())
    corner = (slice(0, 4), slice(0, 4))
    assert np.array_equal(
        render_image(crystal, small)[corner], render_image(crystal, background_only)[corner]
    )
