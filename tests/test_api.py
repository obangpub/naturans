import numpy as np
import pytest

import naturans as nat
from naturans.look import MaterialLayer, Output
from naturans.raster import encode_srgb8
from naturans.recipe import save_recipe
from naturans.results import result_hash

SMALL = 40


@pytest.fixture(scope="module")
def specimen():
    return nat.grow("fern-star", stop_radius=SMALL)


def test_grow_accepts_a_preset_id_a_preset_a_recipe_or_a_recipe_file(specimen, tmp_path):
    preset = nat.get_preset("fern-star")
    path = tmp_path / "fern.toml"
    save_recipe(specimen.recipe, path)
    for source in (preset, specimen.recipe, path, str(path)):
        grown = nat.grow(source, stop_radius=SMALL)
        assert result_hash(grown.result) == result_hash(specimen.result)
        assert grown.recipe == specimen.recipe


def test_seed_and_size_changes_reach_the_recipe_and_the_result(specimen):
    numerics = specimen.recipe.model.numerics
    assert (numerics.stop_radius, numerics.domain_radius) == (SMALL, 60)
    assert specimen.result.extent == SMALL
    assert specimen.name == "fern-star"

    noisy = nat.grow("wild-fern", stop_radius=SMALL, seed=5)
    assert noisy.recipe.model.seed == 5
    assert noisy.result.recipe["model"]["seed"] == 5
    other_seed = nat.grow("wild-fern", stop_radius=SMALL, seed=6)
    assert result_hash(other_seed.result) != result_hash(noisy.result)


def test_progress_is_reported_while_growing():
    reports = []
    nat.grow("fern-star", stop_radius=SMALL, progress=lambda step, tip: reports.append(tip))
    assert reports and reports[-1] == SMALL


def test_render_uses_the_recipe_look_unless_given_another(specimen, tmp_path):
    default = specimen.render(size=96)
    assert default.settings == nat.RenderSettings(size=96)
    assert default.linear.shape == (96, 96, 3)

    look = nat.RenderSettings(size=200, layers=(MaterialLayer(),), output=Output(dither_seed=4))
    path = tmp_path / "look.toml"
    nat.save_render_settings(look, path)
    from_file = specimen.render(path, size=96)
    assert from_file.settings.layers == (MaterialLayer(),)
    assert from_file.settings.size == 96
    assert np.array_equal(from_file.linear, specimen.render(look, size=96).linear)
    assert np.array_equal(
        np.asarray(from_file.image()), np.asarray(encode_srgb8(from_file.linear, 4))
    )


def test_saved_image_regrows_into_the_same_specimen_and_image(specimen, tmp_path):
    first = specimen.render(size=96).save(tmp_path / "first.png")
    again = nat.load(first)
    assert result_hash(again.result) == result_hash(specimen.result)
    assert again.recipe.render == nat.RenderSettings(size=96)
    second = again.render().save(tmp_path / "second.png")
    assert second.read_bytes() == first.read_bytes()

    record = nat.provenance(first)
    assert record["operation"] == "render"
    assert record["input_provenance"]["result"]["operation"] == "grow"


def test_saved_result_and_recipe_load_back(specimen, tmp_path):
    loaded = nat.load(specimen.save(tmp_path / "fern.npz"))
    assert result_hash(loaded.result) == result_hash(specimen.result)
    assert loaded.recipe.model == specimen.recipe.model
    assert nat.provenance(tmp_path / "fern.npz") == specimen.result.provenance

    regrown = nat.load(specimen.save(tmp_path / "fern.json"))
    assert result_hash(regrown.result) == result_hash(specimen.result)


def test_explore_grows_the_base_and_seeded_neighbors():
    reports = []
    gallery = nat.explore(
        "fern-star",
        count=3,
        seed=2,
        stop_radius=30,
        progress=lambda number, total, item: reports.append((number, total, item.name)),
    )
    assert [item.name for item in gallery] == ["fern-star", "fern-star-01", "fern-star-02"]
    assert reports == [(1, 3, "fern-star"), (2, 3, "fern-star-01"), (3, 3, "fern-star-02")]
    assert result_hash(gallery[0].result) == result_hash(
        nat.grow("fern-star", stop_radius=30).result
    )
    again = nat.explore("fern-star", count=3, seed=2, stop_radius=30)
    assert [result_hash(item.result) for item in again] == [
        result_hash(item.result) for item in gallery
    ]
    neighbor = gallery[1].recipe.model.parameters
    base = gallery[0].recipe.model.parameters
    assert neighbor != base
    assert gallery[1].recipe.model.numerics == gallery[0].recipe.model.numerics


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (lambda tmp: nat.grow("snowman"), "no preset"),
        (lambda tmp: nat.load(tmp / "x.gif"), "npz, .png, .tif, .toml, or .json"),
        (lambda tmp: nat.provenance(tmp / "x.toml"), ".png, .tif, or .npz"),
        (lambda tmp: nat.grow("fern-star", stop_radius=20).save(tmp / "x.txt"), "npz, .toml"),
        (
            lambda tmp: nat.grow("fern-star", stop_radius=20).render(size=32).save(tmp / "x.jpg"),
            "png",
        ),
    ],
)
def test_unsupported_inputs_are_reported(tmp_path, call, message):
    with pytest.raises((KeyError, ValueError), match=message):
        call(tmp_path)
