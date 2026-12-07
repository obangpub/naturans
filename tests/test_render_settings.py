import dataclasses
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image
from pydantic import ValidationError

from naturans.raster import encode_srgb8, srgb_icc_profile
from naturans.render import (
    RenderSettings,
    RenderStyle,
    Scene,
    load_render_settings,
    render_scene,
    render_settings_from_dict,
    render_settings_schema,
    render_settings_to_dict,
    save_render,
    save_render_settings,
)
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
        scene=Scene(canvas_size=640, center_x=0.4),
        style=replace(RenderStyle(), relief=2.0, age_colors=("#112233",)),
        dither_seed=7,
    )
    path = tmp_path / "look" / "settings.toml"
    save_render_settings(settings, path)
    assert load_render_settings(path) == settings

    document = render_settings_to_dict(settings)
    assert set(document) == {"scene", "style", "dither_seed"}
    assert set(document["scene"]) == _field_names(Scene)
    assert set(document["style"]) == _field_names(RenderStyle)


def test_entries_left_out_take_their_defaults(tmp_path):
    path = tmp_path / "partial.toml"
    path.write_text("[style]\nrelief = 2\n", encoding="utf-8")
    settings = load_render_settings(path)
    assert settings.style == replace(RenderStyle(), relief=2.0)
    assert settings.scene == Scene() and settings.dither_seed == 0
    assert render_settings_from_dict({}) == RenderSettings()


@pytest.mark.parametrize(
    ("document", "location"),
    [
        ({"colour": 1}, "colour"),
        ({"scene": {"size": 100}}, "size"),
        ({"style": {"releif": 2.0}}, "releif"),
    ],
)
def test_unknown_entries_are_rejected_by_name(document, location):
    with pytest.raises(ValidationError, match=location):
        render_settings_from_dict(document)


@pytest.mark.parametrize(
    "document",
    [
        {"style": {"relief": "2.0"}},
        {"scene": {"canvas_size": 512.5}},
        {"dither_seed": -1},
        {"style": {"key_color": "#fff"}},
        {"style": {"age_colors": ["#112233", "blue"]}},
        {"style": {"body_opacity": [0.2, 1.5]}},
        {"style": {"body_opacity": [0.2]}},
        {"style": {"isoline_depletion_range": [0.003, 0.38]}},
        {"style": {"key_direction": [0.0, 0.0, 1.0]}},
        {"style": {"age_scale": "seconds"}},
        {"scene": {"crystal_diameter": 0.0}},
    ],
)
def test_malformed_values_are_rejected(document):
    with pytest.raises(ValidationError):
        render_settings_from_dict(document)


def test_settings_are_validated_and_frozen_in_code_as_well():
    with pytest.raises(ValidationError):
        replace(RenderStyle(), isoline_opacity=2.0)
    with pytest.raises(ValidationError):
        Scene(canvas_size=1)
    with pytest.raises(dataclasses.FrozenInstanceError):
        RenderStyle().relief = 3.0


def test_schema_describes_every_scene_and_style_entry():
    schema = render_settings_schema()
    definitions = schema["$defs"]
    for name, cls in (("Scene", Scene), ("RenderStyle", RenderStyle)):
        properties = definitions[name]["properties"]
        assert set(properties) == _field_names(cls)
        undescribed = [key for key, value in properties.items() if "description" not in value]
        assert not undescribed, f"{name} entries without a description: {undescribed}"
    assert definitions["RenderStyle"]["properties"]["isoline_opacity"]["maximum"] == 1.0


def test_settings_file_reproduces_the_render_it_describes(crystal, tmp_path):
    settings = RenderSettings(
        scene=Scene(canvas_size=160), style=replace(RenderStyle(), relief=2.0)
    )
    path = tmp_path / "settings.toml"
    save_render_settings(settings, path)
    loaded = load_render_settings(path)
    assert np.array_equal(
        render_scene(crystal, loaded.scene, loaded.style),
        render_scene(crystal, settings.scene, settings.style),
    )


def test_saved_render_is_the_dithered_image_with_an_srgb_profile(crystal, tmp_path):
    settings = RenderSettings(scene=Scene(canvas_size=128), dither_seed=3)
    path = tmp_path / "out" / "crystal.png"
    save_render(crystal, settings, path)
    expected = encode_srgb8(render_scene(crystal, settings.scene, settings.style), 3)
    with Image.open(path) as image:
        assert image.mode == "RGB" and image.size == (128, 128)
        assert image.info["icc_profile"] == srgb_icc_profile()
        assert np.array_equal(np.asarray(image), np.asarray(expected))
