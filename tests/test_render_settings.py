import dataclasses
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from naturans.look import (
    Background,
    ColorBy,
    ContoursLayer,
    GlowLayer,
    MaterialLayer,
    Output,
    Post,
    RenderSettings,
    View,
    load_render_settings,
    render_settings_from_dict,
    render_settings_schema,
    render_settings_to_dict,
    save_render_settings,
)
from naturans.raster import encode_srgb8, srgb_icc_profile
from naturans.render import render_image, save_render
from naturans.simulation import crystal_result, grow_crystal


@pytest.fixture(scope="module")
def crystal():
    from naturans.config import GrowthConfig, Kinetics

    config = GrowthConfig(
        name="settings-test",
        rho=0.64,
        kinetics=Kinetics(beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005),
        domain_radius=45,
        stop_radius=30,
        max_steps=5000,
    )
    return crystal_result(grow_crystal(config))


def _field_names(cls) -> set[str]:
    return {field.name for field in dataclasses.fields(cls)}


def test_saved_settings_hold_every_entry_and_load_back_equal(tmp_path):
    settings = RenderSettings(
        size=640,
        view=View(center=(0.4, 0.5)),
        layers=(
            ContoursLayer(ratio=0.5),
            MaterialLayer(relief=2.0, color_by=ColorBy(colors=("#112233",))),
            GlowLayer(strength=0.2),
        ),
        output=Output(dither_seed=7),
    )
    path = tmp_path / "look" / "settings.toml"
    save_render_settings(settings, path)
    assert load_render_settings(path) == settings

    document = render_settings_to_dict(settings)
    assert set(document) == _field_names(RenderSettings)
    assert set(document["background"]) == _field_names(Background)
    assert set(document["view"]) == _field_names(View)
    assert set(document["post"]) == _field_names(Post)
    assert [layer["kind"] for layer in document["layers"]] == ["contours", "material", "glow"]
    for layer, cls in zip(
        document["layers"], (ContoursLayer, MaterialLayer, GlowLayer), strict=True
    ):
        assert set(layer) == _field_names(cls)
    assert set(document["layers"][1]["color_by"]) == _field_names(ColorBy)


def test_default_look_is_glow_and_contours_behind_a_dark_field_material():
    layers = RenderSettings().layers
    assert [layer.kind for layer in layers] == ["glow", "contours", "material"]
    assert layers[2].material == "dark-field-ice"


def test_entries_left_out_take_their_defaults(tmp_path):
    path = tmp_path / "partial.toml"
    path.write_text('size = 512\n\n[[layers]]\nkind = "material"\nrelief = 2\n', encoding="utf-8")
    settings = load_render_settings(path)
    assert settings.size == 512
    assert settings.layers == (MaterialLayer(relief=2.0),)
    assert settings.view == View() and settings.post == Post()
    assert render_settings_from_dict({}) == RenderSettings()


@pytest.mark.parametrize(
    ("document", "location"),
    [
        ({"colour": 1}, "colour"),
        ({"view": {"zoom": 2}}, "zoom"),
        ({"layers": [{"kind": "material", "releif": 2.0}]}, "releif"),
        ({"layers": [{"kind": "sparkle"}]}, "sparkle"),
    ],
)
def test_unknown_entries_are_rejected_by_name(document, location):
    with pytest.raises(ValidationError, match=location):
        render_settings_from_dict(document)


@pytest.mark.parametrize(
    "document",
    [
        {"size": "512"},
        {"size": 512.5},
        {"size": 1},
        {"output": {"dither_seed": -1}},
        {"background": {"inner": "#fff"}},
        {"background": {"kind": "image"}},
        {"view": {"diameter": 0.0}},
        {"view": {"center": [0.5]}},
        {"layers": [{"kind": "glow", "source": "height"}]},
        {"layers": [{"kind": "contours", "depletion": [0.003, 0.38]}]},
        {"layers": [{"kind": "contours", "opacity": 1.5}]},
        {"layers": [{"kind": "material", "material": "gold-leaf"}]},
        {"layers": [{"kind": "material", "key_direction": [0.0, 0.0, 1.0]}]},
        {"layers": [{"kind": "material", "body_opacity": [0.2, 1.5]}]},
        {"layers": [{"kind": "material", "color_by": {"colors": ["#112233", "blue"]}}]},
        {"layers": [{"kind": "material", "color_by": {"scale": "seconds"}}]},
        {"layers": [{"relief": 2.0}]},
    ],
)
def test_malformed_values_are_rejected(document):
    with pytest.raises(ValidationError):
        render_settings_from_dict(document)


def test_settings_are_validated_and_frozen_in_code_as_well():
    with pytest.raises(ValidationError):
        replace(ContoursLayer(), opacity=2.0)
    with pytest.raises(ValidationError):
        RenderSettings(size=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        MaterialLayer().relief = 3.0


def test_schema_describes_every_entry():
    definitions = render_settings_schema()["$defs"]
    for cls in (Background, View, GlowLayer, ContoursLayer, ColorBy, MaterialLayer, Post, Output):
        properties = definitions[cls.__name__]["properties"]
        assert set(properties) == _field_names(cls)
        undescribed = [key for key, value in properties.items() if "description" not in value]
        assert not undescribed, f"{cls.__name__} entries without a description: {undescribed}"
    assert definitions["ContoursLayer"]["properties"]["opacity"]["maximum"] == 1.0


def test_settings_file_reproduces_the_render_it_describes(crystal, tmp_path):
    settings = RenderSettings(size=160, layers=(GlowLayer(), MaterialLayer(relief=2.0)))
    path = tmp_path / "settings.toml"
    save_render_settings(settings, path)
    assert np.array_equal(
        render_image(crystal, load_render_settings(path)), render_image(crystal, settings)
    )


def test_saved_render_is_the_dithered_image_with_an_srgb_profile(crystal, tmp_path):
    settings = RenderSettings(size=128, output=Output(dither_seed=3))
    path = tmp_path / "out" / "crystal.png"
    save_render(crystal, settings, path)
    expected = encode_srgb8(render_image(crystal, settings), 3)
    with Image.open(path) as image:
        assert image.mode == "RGB" and image.size == (128, 128)
        assert image.info["icc_profile"] == srgb_icc_profile()
        assert np.array_equal(np.asarray(image), np.asarray(expected))
