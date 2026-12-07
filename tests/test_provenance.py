from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from naturans.look import Output, RenderSettings, render_settings_to_dict
from naturans.provenance import arrays_hash, content_hash, software_versions
from naturans.recipe import growth_config, recipe_from_growth_config, recipe_to_dict
from naturans.render import read_png_provenance, read_png_recipe, save_render
from naturans.results import result_hash
from naturans.simulation import (
    MODEL_ID,
    MODEL_VERSION,
    crystal_result,
    grow_crystal,
    load_crystal,
    save_crystal,
)

REFERENCE_DIR = Path(__file__).parent / "reference"
RECORD_KEYS = {"operation", "parameters_hash", "inputs", "software", "platform"}


@pytest.fixture(scope="module")
def crystal():
    from naturans.config import GrowthConfig, Kinetics

    config = GrowthConfig(
        name="provenance-test",
        rho=0.64,
        kinetics=Kinetics(beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005),
        domain_radius=45,
        stop_radius=30,
        max_steps=5000,
        sigma=1e-5,
        seed=4,
    )
    return grow_crystal(config)


def test_content_hash_ignores_key_order_but_not_values():
    assert content_hash({"a": 1, "b": [1, 2]}) == content_hash({"b": [1, 2], "a": 1})
    assert content_hash({"a": 1}) != content_hash({"a": 2})
    assert content_hash({"a": 1}).startswith("sha256:")


def test_arrays_hash_covers_contents_dtype_and_shape():
    values = np.arange(6, dtype=np.float64)
    base = arrays_hash({"x": values})
    assert arrays_hash({"x": values.copy()}) == base
    assert arrays_hash({"x": values.astype(np.float32)}) != base
    assert arrays_hash({"x": values.reshape(2, 3)}) != base
    assert arrays_hash({"y": values}) != base
    changed = values.copy()
    changed[3] += 1e-12
    assert arrays_hash({"x": changed}) != base


def test_grown_crystal_records_model_parameters_and_software(crystal):
    record = crystal.provenance
    assert set(record) == RECORD_KEYS | {"model"}
    assert record["operation"] == "grow"
    assert record["model"] == {"id": MODEL_ID, "version": MODEL_VERSION}
    model_section = recipe_to_dict(recipe_from_growth_config(crystal.config))["model"]
    assert record["parameters_hash"] == content_hash(model_section)
    assert record["inputs"] == {}
    assert set(record["software"]) == set(software_versions())
    assert {"python", "zlib", "naturans", "numpy", "numba", "scipy"} <= set(record["software"])


def test_provenance_survives_saving_and_older_files_load_without_it(crystal, tmp_path):
    path = tmp_path / "crystal.npz"
    save_crystal(crystal, path)
    loaded = load_crystal(path)
    assert loaded.provenance == crystal.provenance
    assert result_hash(crystal_result(loaded)) == result_hash(crystal_result(crystal))

    # the reference crystals were saved before records existed
    older = load_crystal(REFERENCE_DIR / "fig02-stellar-dendrite.npz")
    assert older.provenance is None


def test_result_hash_identifies_the_grown_crystal(crystal):
    result = crystal_result(crystal)
    assert result_hash(crystal_result(grow_crystal(crystal.config))) == result_hash(result)
    other = crystal_result(grow_crystal(replace(crystal.config, seed=5)))
    assert result_hash(other) != result_hash(result)


def test_render_embeds_its_recipe_and_provenance(crystal, tmp_path):
    settings = RenderSettings(size=96, output=Output(dither_seed=2))
    path = tmp_path / "crystal.png"
    result = crystal_result(crystal)
    save_render(result, settings, path)

    recipe = read_png_recipe(path)
    assert growth_config(recipe) == crystal.config
    assert recipe.render == settings

    record = read_png_provenance(path)
    assert set(record) == RECORD_KEYS | {"input_provenance"}
    assert record["operation"] == "render"
    assert record["parameters_hash"] == content_hash(render_settings_to_dict(settings))
    assert record["inputs"] == {"result": result_hash(result)}
    assert record["input_provenance"] == {"result": crystal.provenance}


def test_embedded_recipe_remakes_the_same_file(crystal, tmp_path):
    first = tmp_path / "first.png"
    save_render(crystal_result(crystal), RenderSettings(size=96), first)

    recipe = read_png_recipe(first)
    second = tmp_path / "second.png"
    save_render(crystal_result(grow_crystal(growth_config(recipe))), recipe.render, second)
    assert second.read_bytes() == first.read_bytes()


def test_image_without_a_recipe_is_reported(tmp_path):
    from PIL import Image

    path = tmp_path / "plain.png"
    Image.new("RGB", (4, 4)).save(path)
    with pytest.raises(ValueError, match="naturans-recipe"):
        read_png_recipe(path)
    with pytest.raises(ValueError, match="naturans-provenance"):
        read_png_provenance(path)
