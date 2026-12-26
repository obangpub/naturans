import dataclasses
import json
from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from naturans.config import (
    MODEL_VERSION,
    ConfigError,
    EnvironmentChange,
    GrowthConfig,
    Kinetics,
    growth_config_from_dict,
)
from naturans.look import GlowLayer, MaterialLayer, RenderSettings
from naturans.presets import preset_config, presets
from naturans.recipe import (
    ModelSection,
    Recipe,
    ScheduledChange,
    SnowCrystalNumerics,
    SnowCrystalParameters,
    growth_config,
    load_recipe,
    load_recipe_list,
    recipe_from_dict,
    recipe_from_growth_config,
    recipe_schema,
    recipe_to_dict,
    save_recipe,
)
from naturans.simulation import grow_crystal

RECIPE_TOML = """
name = "fern"

[model]
id = "snowcrystal.gravner-griffeath"
version = "1"
seed = 3

[model.parameters]
rho = 0.64
beta = 1.6
alpha = 0.21
theta = 0.0205
kappa = 0.07
mu = 0.015
gamma = 0.00005
sigma = 1e-5

[model.numerics]
domain_radius = 45
stop_radius = 30
max_steps = 5000

[[model.schedule]]
step = 200
beta = 2.2

[[model.schedule]]
step = 400
kappa = 0.01
vapor_factor = 0.9
"""


@pytest.fixture
def recipe_path(tmp_path):
    path = tmp_path / "fern.toml"
    path.write_text(RECIPE_TOML, encoding="utf-8")
    return path


def test_recipe_file_reaches_the_simulation_configuration(recipe_path):
    config = growth_config(load_recipe(recipe_path))
    assert config.name == "fern" and config.seed == 3
    assert (config.rho, config.sigma, config.vapor_drift) == (0.64, 1e-5, 0.0)
    assert config.kinetics == Kinetics(
        beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005
    )
    assert (config.domain_radius, config.stop_radius, config.max_steps) == (45, 30, 5000)
    assert config.boundary == "closed"


def test_schedule_entries_accumulate_onto_the_kinetics_in_force(recipe_path):
    first, second = growth_config(load_recipe(recipe_path)).changes
    assert first.kinetics.beta == 2.2 and first.vapor_factor == 1.0
    # the second change keeps the first change's beta and changes only kappa
    assert (second.kinetics.beta, second.kinetics.kappa) == (2.2, 0.01)
    assert second.vapor_factor == 0.9 and second.vapor_drift is None


@pytest.mark.parametrize("suffix", [".toml", ".json"])
def test_saved_recipes_load_back_equal_with_every_entry(recipe_path, tmp_path, suffix):
    recipe = replace(
        load_recipe(recipe_path), render=RenderSettings(size=512, layers=(MaterialLayer(),))
    )
    path = tmp_path / f"saved{suffix}"
    save_recipe(recipe, path)
    assert load_recipe(path) == recipe

    document = recipe_to_dict(recipe)
    model = document["model"]
    assert set(model) == {field.name for field in dataclasses.fields(ModelSection)}
    assert set(model["parameters"]) == {
        field.name for field in dataclasses.fields(SnowCrystalParameters)
    }
    assert set(model["numerics"]) == {
        field.name for field in dataclasses.fields(SnowCrystalNumerics)
    }
    # schedule entries hold only what they change, since TOML has no empty value
    assert model["schedule"] == [
        {"step": 200, "vapor_factor": 1.0, "beta": 2.2},
        {"step": 400, "vapor_factor": 0.9, "kappa": 0.01},
    ]
    if suffix == ".json":
        assert json.loads(path.read_text(encoding="utf-8")) == document


def test_every_preset_survives_the_trip_through_a_recipe():
    for preset in presets():
        config = preset_config(preset, stop_radius=100, max_steps=1000, seed=2)
        recipe = recipe_from_growth_config(config)
        assert growth_config(recipe) == config
        assert recipe_from_dict(recipe_to_dict(recipe)) == recipe


def test_schedule_lists_only_the_kinetics_that_change():
    base = Kinetics(beta=1.6, alpha=0.21, theta=0.02, kappa=0.07, mu=0.015, gamma=5e-5)
    config = GrowthConfig(
        name="changing",
        rho=0.6,
        kinetics=base,
        domain_radius=40,
        stop_radius=20,
        max_steps=100,
        changes=(
            EnvironmentChange(step=10, kinetics=replace(base, beta=2.0)),
            EnvironmentChange(step=20, vapor_drift=1e-5),
            EnvironmentChange(step=30, kinetics=replace(base, beta=2.0, mu=0.05)),
        ),
    )
    schedule = recipe_from_growth_config(config).model.schedule
    assert schedule == (
        ScheduledChange(step=10, beta=2.0),
        ScheduledChange(step=20, vapor_drift=1e-5),
        ScheduledChange(step=30, mu=0.05),
    )
    assert growth_config(recipe_from_growth_config(config)) == config


def test_older_growth_configuration_layout_is_read_as_a_recipe():
    document = {
        "name": "older",
        "vapor": {"rho": 0.5, "drift": -1e-5},
        "kinetics": {
            "beta": 1.3,
            "alpha": 0.08,
            "theta": 0.025,
            "kappa": 0.003,
            "mu": 0.07,
            "gamma": 5e-5,
        },
        "noise": {"sigma": 1e-5, "seed": 7},
        "lattice": {"domain_radius": 90, "stop_radius": 60, "max_steps": 1000},
        "changes": [{"step": 100, "kappa": 0.01}],
    }
    recipe = recipe_from_dict(document)
    assert growth_config(recipe) == growth_config_from_dict(document)
    assert recipe.model.schedule == (ScheduledChange(step=100, kappa=0.01),)


def test_recipe_grows_the_same_crystal_as_its_configuration(recipe_path):
    recipe = load_recipe(recipe_path)
    from_recipe = grow_crystal(growth_config(recipe))
    from_config = grow_crystal(growth_config(recipe_from_growth_config(from_recipe.config)))
    for field in ("attached", "crystal_mass", "attach_step", "vapor"):
        assert np.array_equal(getattr(from_recipe, field), getattr(from_config, field))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["model"]["parameters"].update(betta=1.0), "betta"),
        (lambda d: d["model"].update(colour="red"), "colour"),
        (lambda d: d.update(extra=1), "extra"),
        (lambda d: d["model"]["parameters"].update(rho="0.5"), "rho"),
        (lambda d: d["model"]["parameters"].update(kappa=1.5), "kappa"),
        (lambda d: d["model"]["parameters"].update(sigma=1.0), "sigma"),
        (lambda d: d["model"]["numerics"].update(stop_radius=44), "stop_radius"),
        (lambda d: d["model"]["numerics"].update(boundary="periodic"), "boundary"),
        (lambda d: d["model"]["parameters"].pop("mu"), "mu"),
        (lambda d: d["model"].update(seed=-1), "seed"),
        (lambda d: d["model"].update(id="other.model"), "id"),
        (lambda d: d["model"].update(version="0"), "version 0 of the model"),
        (lambda d: d["model"]["schedule"].reverse(), "increasing"),
        (lambda d: d["model"]["schedule"][0].update(step=0), "step"),
        (lambda d: d.update(name=""), "name"),
    ],
)
def test_malformed_recipes_are_rejected_naming_the_entry(recipe_path, change, message):
    document = recipe_to_dict(load_recipe(recipe_path))
    change(document)
    with pytest.raises(ValidationError, match=message):
        recipe_from_dict(document)


def test_file_errors_name_the_file(tmp_path):
    broken = tmp_path / "broken.toml"
    broken.write_text(RECIPE_TOML.replace("kappa = 0.07", "kappa = 7.0"), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"broken\.toml.*kappa"):
        load_recipe(broken)
    with pytest.raises(ConfigError, match="toml or .json"):
        load_recipe(tmp_path / "recipe.yaml")
    with pytest.raises(ValueError, match="toml or .json"):
        save_recipe(recipe_from_dict(_minimal()), tmp_path / "recipe.yaml")


def _minimal() -> dict:
    return {
        "name": "minimal",
        "model": {
            "parameters": {
                "rho": 0.6,
                "beta": 1.6,
                "alpha": 0.2,
                "theta": 0.02,
                "kappa": 0.07,
                "mu": 0.015,
                "gamma": 5e-5,
            },
            "numerics": {"domain_radius": 40, "stop_radius": 20, "max_steps": 100},
        },
    }


def test_entries_left_out_take_their_defaults():
    recipe = recipe_from_dict(_minimal())
    assert recipe.model.seed == 0 and recipe.model.schedule == ()
    assert recipe.model.version == MODEL_VERSION
    assert recipe.model.parameters.sigma == 0.0
    assert recipe.model.numerics.boundary == "closed"
    assert recipe.render == RenderSettings()


RECIPE_LIST_TOML = """
[defaults]
model.numerics = { domain_radius = 40, stop_radius = 20, max_steps = 500 }
model.parameters = { beta = 1.6, alpha = 0.2, theta = 0.02, kappa = 0.07, mu = 0.015, gamma = 5e-5 }

[[recipes]]
name = "first"
model.parameters = { rho = 0.5 }

[[recipes]]
name = "second"
model.seed = 4
model.parameters = { rho = 0.6, mu = 0.1 }
"""


def test_recipe_lists_merge_each_recipe_over_the_defaults(tmp_path):
    path = tmp_path / "explore.toml"
    path.write_text(RECIPE_LIST_TOML, encoding="utf-8")
    first, second = load_recipe_list(path)
    assert (first.name, first.model.parameters.rho, first.model.parameters.mu) == (
        "first",
        0.5,
        0.015,
    )
    assert (second.model.parameters.rho, second.model.parameters.mu) == (0.6, 0.1)
    assert second.model.seed == 4 and first.model.seed == 0
    assert first.model.numerics.max_steps == second.model.numerics.max_steps == 500


def test_recipe_list_errors_name_the_file(tmp_path):
    path = tmp_path / "explore.toml"
    path.write_text(RECIPE_LIST_TOML.replace('"second"', '"first"'), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"explore\.toml.*repeat: first"):
        load_recipe_list(path)
    path.write_text(RECIPE_LIST_TOML.replace("mu = 0.1", "mu = 2.0"), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"explore\.toml.*mu"):
        load_recipe_list(path)
    path.write_text("[defaults]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="no recipes"):
        load_recipe_list(path)


def test_schema_describes_every_model_entry():
    definitions = recipe_schema()["$defs"]
    for cls in (SnowCrystalParameters, SnowCrystalNumerics, ModelSection):
        properties = definitions[cls.__name__]["properties"]
        undescribed = [key for key, value in properties.items() if "description" not in value]
        assert not undescribed, f"{cls.__name__} entries without a description: {undescribed}"
    assert definitions["SnowCrystalParameters"]["properties"]["kappa"]["maximum"] == 1.0


def test_recipes_are_frozen_and_validated_in_code():
    recipe = recipe_from_dict(_minimal())
    with pytest.raises(dataclasses.FrozenInstanceError):
        recipe.name = "other"
    with pytest.raises(ValidationError):
        replace(recipe.model.parameters, rho=-1.0)
    assert isinstance(replace(recipe, render=RenderSettings(layers=(GlowLayer(),))), Recipe)


def _with_fabrication(**section):
    from naturans.presets import get_preset

    document = recipe_to_dict(get_preset("fern-star").recipe)
    document["fabrication"] = {"process": "fdm-0.4mm", "diameter_mm": 90, **section}
    return document


def test_recipes_without_a_fabrication_section_are_written_without_one():
    from naturans.presets import get_preset

    assert "fabrication" not in recipe_to_dict(get_preset("fern-star").recipe)


@pytest.mark.parametrize("suffix", [".toml", ".json"])
def test_a_fabrication_section_survives_saving_and_loading(tmp_path, suffix):
    from naturans.recipe import load_recipe, save_recipe

    recipe = recipe_from_dict(
        _with_fabrication(loop_hole_mm=3, thickness_mm=1.2, relief={"age_mm": 0.8})
    )
    save_recipe(recipe, tmp_path / f"part{suffix}")
    loaded = load_recipe(tmp_path / f"part{suffix}")
    assert loaded == recipe
    section = recipe_to_dict(loaded)["fabrication"]
    # entries that are not set are left out, and every other entry is written
    assert "prune_mm" not in section and "frame_mm" not in section
    assert section["thicken"] == "uniform" and section["taper"] == 0.5
    assert section["relief"] == {"age_mm": 0.8, "ridges_mm": 0.6, "age": "steps", "age_power": 1.0}


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ({"process": "laser-on-the-moon"}, "unknown process"),
        ({"diameter_mm": 0}, "diameter_mm"),
        ({"thicken": "lots"}, "thicken"),
        ({"loop_hole_mm": -3}, "loop_hole_mm"),
        ({"relief": {"age_mm": 0, "ridges_mm": 0}}, "age_mm or ridges_mm above zero"),
        ({"glitter": True}, "glitter"),
    ],
)
def test_fabrication_sections_refuse_what_cannot_be_made(section, message):
    with pytest.raises(ValidationError, match=message):
        recipe_from_dict(_with_fabrication(**section))
