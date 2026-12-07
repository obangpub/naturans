from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

import naturans as nat
from naturans.color import linear_rgb
from naturans.look import (
    Background,
    ColorBy,
    FrostedLayer,
    GlowLayer,
    IsochronesLayer,
    MaterialLayer,
    OutlineLayer,
    Post,
    RenderSettings,
    SilhouetteLayer,
    get_look,
    looks,
    palettes,
    render_settings_from_dict,
    render_settings_to_dict,
)
from naturans.render import render_image

SIZE = 160


@pytest.fixture(scope="module")
def crystal():
    return nat.grow("fig02-stellar-dendrite", stop_radius=50).result


def _plain(*layers) -> RenderSettings:
    return RenderSettings(size=SIZE, layers=layers, post=Post(bloom_strength=0.0))


def _on_white(*layers) -> RenderSettings:
    """Plain settings on a white background, where dark ink and shadows show clearly."""
    return RenderSettings(
        size=SIZE,
        background=Background(inner="#ffffff", outer="#ffffff"),
        layers=layers,
        post=Post(bloom_strength=0.0, highlight_knee=1.0),
    )


def _disk(radius: float) -> np.ndarray:
    cols = np.arange(SIZE)[None, :] / (SIZE - 1) - 0.5
    rows = np.arange(SIZE)[:, None] / (SIZE - 1) - 0.5
    return np.hypot(cols, rows) < radius


def test_named_looks_ship_with_the_package_and_the_default_is_dark_field_ice():
    assert list(looks()) == ["dark-field-ice", "frosted-glass", "ink-line", "paper-cut"]
    assert get_look("dark-field-ice") == RenderSettings()
    for settings in looks().values():
        assert render_settings_from_dict(render_settings_to_dict(settings)) == settings
    with pytest.raises(KeyError, match="known looks: dark-field-ice"):
        get_look("watercolor")


def test_palettes_resolve_by_name_and_unknown_names_are_rejected():
    assert ColorBy(colors="ember").resolved_colors() == palettes()["ember"]
    assert ColorBy().resolved_colors() == palettes()["gold-to-ice"]
    document = render_settings_to_dict(_plain(MaterialLayer(color_by=ColorBy(colors="aurora"))))
    assert document["layers"][0]["color_by"]["colors"] == "aurora"
    assert render_settings_from_dict(document).layers[0].color_by.colors == "aurora"
    with pytest.raises(ValidationError, match="unknown palette 'neon'"):
        ColorBy(colors="neon")


def test_color_by_height_reads_height_and_not_growth_time(crystal):
    by_height = _plain(MaterialLayer(color_by=ColorBy(role="height", colors="ember")))
    by_time = _plain(MaterialLayer(color_by=ColorBy(colors="ember")))
    image = render_image(crystal, by_height)
    assert not np.array_equal(image, render_image(crystal, by_time))
    # scrambling the growth time leaves a tint by height unchanged
    shuffled = dict(crystal.fields)
    shuffled["attach_step"] = np.where(crystal.fields["attached"], 7, -1).astype(np.int32)
    assert np.array_equal(render_image(replace(crystal, fields=shuffled), by_height), image)


def test_highlight_knee_of_one_keeps_true_whites(crystal):
    white = SilhouetteLayer(color="#ffffff", shadow_strength=0.0)
    clipped = render_image(
        crystal, replace(_plain(white), post=Post(bloom_strength=0.0, highlight_knee=1.0))
    )
    compressed = render_image(crystal, _plain(white))
    center = (SIZE // 2, SIZE // 2)
    assert np.allclose(clipped[center], 1.0)
    assert (compressed[center] < 0.99).all()


def test_silhouette_is_flat_and_casts_a_shadow_down_and_right(crystal):
    paper = "#f7f3ea"
    lit = _on_white(SilhouetteLayer(color=paper))
    image = render_image(crystal, lit)
    assert np.allclose(image[SIZE // 2, SIZE // 2], linear_rgb(paper), atol=1e-6)
    no_shadow = render_image(
        crystal, replace(lit, layers=(SilhouetteLayer(color=paper, shadow_strength=0.0),))
    )
    darkening = (no_shadow - image).mean(axis=2)
    assert darkening.min() > -1e-6 and darkening.max() > 0.01
    lower_right = darkening[SIZE // 2 :, SIZE // 2 :].sum()
    upper_left = darkening[: SIZE // 2, : SIZE // 2].sum()
    assert lower_right > 2 * upper_left


@pytest.mark.parametrize("layer", [OutlineLayer(), IsochronesLayer()])
def test_line_layers_draw_only_on_or_inside_the_structure(crystal, layer):
    background_only = render_image(crystal, _on_white())
    drawn = np.abs(render_image(crystal, _on_white(layer)) - background_only).max(axis=2)
    assert drawn.max() > 0.05
    assert drawn[~_disk(0.4)].max() < 1e-6
    if isinstance(layer, OutlineLayer):
        # the middle of the crystal is solid ice, away from any edge
        assert drawn[_disk(0.01)].max() < 1e-6


def test_one_isochrone_interval_draws_no_lines(crystal):
    background_only = render_image(crystal, _plain())
    assert np.array_equal(render_image(crystal, _plain(IsochronesLayer(count=1))), background_only)


def test_frosted_ice_hides_an_environment_layer_listed_before_it(crystal):
    frosted_only = render_image(crystal, _plain(FrostedLayer()))
    behind = render_image(crystal, _plain(GlowLayer(strength=0.3), FrostedLayer()))
    middle = _disk(0.01)
    assert np.abs(behind - frosted_only)[middle].max() < 1e-6
    assert np.abs(behind - frosted_only)[_disk(0.4) & ~_disk(0.3)].max() > 1e-3


def test_shadow_counts_toward_the_alpha_of_a_transparent_image(crystal):
    clear = replace(_plain(SilhouetteLayer()), background=Background(kind="transparent"))
    no_shadow = replace(clear, layers=(SilhouetteLayer(shadow_strength=0.0),))
    alpha = render_image(crystal, clear)[..., 3]
    alpha_without = render_image(crystal, no_shadow)[..., 3]
    assert (alpha >= alpha_without - 1e-6).all() and (alpha - alpha_without).max() > 0.05


def test_specimens_render_with_a_look_name(crystal):
    specimen = nat.grow("fig02-stellar-dendrite", stop_radius=50)
    by_name = specimen.render("paper-cut", size=64)
    assert by_name.settings == replace(get_look("paper-cut"), size=64)
