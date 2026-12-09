from dataclasses import replace

import pytest

import naturans as nat
from naturans import cache
from naturans.recipe import ScheduledChange
from naturans.results import result_hash

SMALL = 30


@pytest.fixture
def recipe():
    return nat.api.with_changes(nat.get_preset("fern-star").recipe, stop_radius=SMALL)


def _forbid_growing(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("grew a crystal that should have come from the cache")

    monkeypatch.setattr(cache, "grow_crystal", fail)


def test_second_grow_comes_from_the_cache(recipe, monkeypatch):
    first = cache.grow_result(recipe)
    assert cache.cache_info().entries == 1
    _forbid_growing(monkeypatch)
    reports = []
    second = cache.grow_result(recipe, progress=lambda *report: reports.append(report))
    assert result_hash(second) == result_hash(first)
    assert second.provenance == first.provenance
    assert reports == []


def test_name_is_not_part_of_the_key(recipe, monkeypatch):
    cache.grow_result(recipe)
    _forbid_growing(monkeypatch)
    renamed = cache.grow_result(replace(recipe, name="my-star"))
    assert renamed.recipe["name"] == "my-star"
    assert cache.cache_key(replace(recipe, name="my-star")) == cache.cache_key(recipe)


def test_anything_that_changes_the_crystal_changes_the_key(recipe):
    model = recipe.model
    variants = [
        replace(model, seed=model.seed + 1),
        replace(model, parameters=replace(model.parameters, rho=0.6)),
        replace(model, numerics=replace(model.numerics, max_steps=500)),
        replace(model, schedule=(ScheduledChange(step=100, beta=2.0),)),
    ]
    keys = {cache.cache_key(replace(recipe, model=variant)) for variant in variants}
    assert len(keys) == len(variants)
    assert cache.cache_key(recipe) not in keys


def test_equivalent_recipes_share_an_entry(recipe, monkeypatch):
    cache.grow_result(recipe)
    beta = recipe.model.parameters.beta
    # a schedule entry that sets beta to the value already in force changes nothing
    restated = replace(
        recipe, model=replace(recipe.model, schedule=(ScheduledChange(step=50, beta=beta),))
    )
    assert cache.cache_key(restated) == cache.cache_key(recipe)
    _forbid_growing(monkeypatch)
    cache.grow_result(restated)


def test_cache_can_be_bypassed(recipe):
    cache.grow_result(recipe, use_cache=False)
    assert cache.cache_info().entries == 0
    nat.grow(recipe, cache=False)
    assert cache.cache_info().entries == 0
    nat.grow(recipe)
    assert cache.cache_info().entries == 1


def test_unreadable_or_mismatched_entries_are_grown_again(recipe):
    expected = result_hash(cache.grow_result(recipe))
    entry = cache.cache_dir() / f"{cache.cache_key(recipe)}.npz"

    entry.write_bytes(b"not a result file")
    assert cache.cached_result(recipe) is None
    assert result_hash(cache.grow_result(recipe)) == expected

    # an entry holding another model's result, stored under this recipe's key
    other = replace(recipe, model=replace(recipe.model, seed=9))
    cache.store_result(recipe, cache.grow_result(other, use_cache=False))
    assert cache.cached_result(recipe) is None
    assert result_hash(cache.grow_result(recipe)) == expected


def test_entries_are_written_whole_and_can_be_cleared(recipe):
    cache.grow_result(recipe)
    cache.grow_result(replace(recipe, model=replace(recipe.model, seed=1)))
    directory = cache.cache_dir()
    assert sorted(path.name.startswith(".partial-") for path in directory.iterdir()) == [
        False,
        False,
    ]
    info = cache.cache_info()
    assert (info.directory, info.entries) == (directory, 2) and info.size_bytes > 0
    assert cache.clear_cache() == 2
    assert cache.cache_info().entries == 0
    assert cache.clear_cache() == 0


def test_cache_directory_follows_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(cache.CACHE_DIR_VARIABLE, str(tmp_path / "elsewhere"))
    assert cache.cache_dir() == tmp_path / "elsewhere"
    monkeypatch.delenv(cache.CACHE_DIR_VARIABLE)
    assert cache.cache_dir().name == "results"
    assert "naturans" in cache.cache_dir().parent.parts


def test_a_growth_stopped_by_its_progress_callback_is_not_cached(recipe):
    class Stop(Exception):
        pass

    def stop(step, tip_radius):
        raise Stop

    # a seed no other test grows, so the crystal cannot already be in the cache
    unique = nat.api.with_changes(recipe, seed=4242)
    with pytest.raises(Stop):
        nat.grow(unique, progress=stop)
    assert cache.cached_result(unique) is None
