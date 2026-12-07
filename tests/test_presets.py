import dataclasses

import pytest

from naturans.config import MODEL_ID
from naturans.descriptors import measure_morphology
from naturans.presets import Preset, get_preset, preset_to_dict, presets
from naturans.recipe import growth_config, recipe_from_dict, recipe_to_dict
from naturans.simulation import grow_crystal

PAPER_DOI = "10.1016/j.physd.2007.09.008"


def _published() -> list:
    return [preset for preset in presets() if preset.location.startswith("Fig. ")]


def _curated() -> list:
    return [preset for preset in presets() if not preset.location.startswith("Fig. ")]


def test_every_published_figure_with_a_single_seed_has_presets():
    ids = [preset.id for preset in presets()]
    assert len(ids) == len(set(ids)) == 36
    assert len(_published()) == 28
    figures = {preset.location.split(",")[0] for preset in _published()}
    assert figures == {f"Fig. {number}" for number in (2, 4, 6, 9, 10, 11, 12, 13, 14, 15, 16)}


def test_presets_cite_their_source_and_explain_values_not_taken_from_it():
    for preset in presets():
        assert preset.source.doi == PAPER_DOI
        assert "Gravner" in preset.source.citation and "Physica D" in preset.source.citation
        assert preset.recipe.name == preset.id
        assert preset.recipe.model.id == MODEL_ID
    # the sweep figures leave the swept value out of the appendix, so those presets say so
    for preset_id in ("fig09-rho-0.45", "fig10-beta-2.3", "fig11-kappa-0.003", "fig12-mu-0.06"):
        assert "leaves out" in get_preset(preset_id).note
    assert get_preset("fig02-stellar-dendrite").note == ""


def test_appendix_values_reach_the_recipes():
    sectored = get_preset("fig02-sectored-plate").recipe.model.parameters
    assert (sectored.rho, sectored.beta, sectored.alpha, sectored.theta) == (0.8, 2.9, 0.006, 0.004)
    assert (sectored.kappa, sectored.mu, sectored.gamma) == (0.05, 0.015, 0.0001)
    assert (sectored.vapor_drift, sectored.sigma) == (0.00002, 0.0)

    star_with_ridges = get_preset("fig15e-vapor-drop").recipe.model
    (change,) = star_with_ridges.schedule
    assert (change.step, change.vapor_factor, change.kappa) == (10000, 0.7, 0.01)
    assert star_with_ridges.parameters.gamma == 0.00001


def test_every_preset_reaches_its_scheduled_changes():
    for preset in presets():
        if preset.recipe.model.schedule:
            last_change = preset.recipe.model.schedule[-1].step
            assert preset.morphology.steps > last_change, preset.id


def test_stored_shape_measures_match_a_regrown_crystal():
    # two of the fastest presets; regrowing all 36 takes several minutes and is not part of
    # the suite
    for preset_id in ("fig02-stellar-dendrite", "fig16-noisy-dendrite"):
        preset = get_preset(preset_id)
        grown = measure_morphology(grow_crystal(growth_config(preset.recipe)))
        assert grown == preset.morphology


def test_unknown_preset_suggests_close_ids():
    with pytest.raises(KeyError, match="fig02-stellar-dendrite"):
        get_preset("fig02-stellar-dendrit")
    with pytest.raises(KeyError, match="no preset 'snowman'"):
        get_preset("snowman")


def test_preset_recipes_round_trip_and_presets_are_frozen():
    preset = get_preset("fig13-simple-star")
    assert recipe_from_dict(recipe_to_dict(preset.recipe)) == preset.recipe
    assert preset_to_dict(preset)["recipe"]["name"] == "fig13-simple-star"
    assert isinstance(preset, Preset)
    with pytest.raises(dataclasses.FrozenInstanceError):
        preset.title = "other"


def test_curated_presets_name_the_published_preset_they_vary():
    published_ids = {preset.id for preset in _published()}
    curated = _curated()
    assert len(curated) == 8
    for preset in curated:
        assert preset.source.citation.startswith("Curated for naturans")
        base = preset.location.removeprefix("Variation of ")
        assert base in published_ids, preset.id
        assert base in preset.note
        assert preset.morphology.tip_radius == preset.recipe.model.numerics.stop_radius


def test_stored_shape_measures_of_a_curated_preset_match_a_regrown_crystal():
    preset = get_preset("fern-star")
    assert measure_morphology(grow_crystal(growth_config(preset.recipe))) == preset.morphology
