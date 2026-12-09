import math
from dataclasses import replace

import numba
import numpy as np
import pytest

from naturans.config import EnvironmentChange
from naturans.lattice import (
    NEIGHBOR_OFFSETS,
    hexagon_mask,
    reflect_across_branch_axis,
    rotate_sixty_degrees,
)
from naturans.simulation import grow_crystal, load_crystal, save_crystal


def _initial_mass(config) -> float:
    sites = 3 * config.domain_radius * (config.domain_radius + 1) + 1
    return config.rho * (sites - 1) + 1.0


def test_first_step_matches_the_update_rules_worked_by_hand(small_config):
    crystal = grow_crystal(replace(small_config, max_steps=1))
    kinetics, rho = small_config.kinetics, small_config.rho
    center = crystal.attached.shape[0] // 2
    # the seed reflects vapor, so each neighbor sees uniform vapor and rho arrives
    quasi_liquid = (1.0 - kinetics.kappa) * rho
    ice = kinetics.kappa * rho
    for di, dj in NEIGHBOR_OFFSETS:
        site = (center + di, center + dj)
        assert not crystal.attached[site]
        assert math.isclose(crystal.boundary_mass[site], (1.0 - kinetics.mu) * quasi_liquid)
        assert math.isclose(crystal.crystal_mass[site], (1.0 - kinetics.gamma) * ice)
        assert math.isclose(crystal.vapor[site], kinetics.mu * quasi_liquid + kinetics.gamma * ice)
    assert crystal.attached.sum() == 1
    assert crystal.crystal_mass[center, center] == 1.0


def test_closed_domain_conserves_mass_without_noise(small_config):
    crystal = grow_crystal(small_config)
    assert crystal.attached.sum() > 1000
    assert math.isclose(crystal.total_mass, _initial_mass(small_config), rel_tol=1e-11)


def test_reservoir_boundary_supplies_vapor(small_config):
    crystal = grow_crystal(replace(small_config, boundary="reservoir"))
    assert crystal.total_mass > _initial_mass(small_config) + 1.0


@pytest.mark.parametrize("boundary", ["closed", "reservoir"])
def test_deterministic_growth_is_exactly_symmetric(small_config, boundary):
    crystal = grow_crystal(replace(small_config, boundary=boundary))
    # attach_step is -1 outside the crystal, so shift it to match the rotation's zero fill
    for field in (crystal.attached, crystal.crystal_mass, crystal.attach_step + 1, crystal.vapor):
        assert np.array_equal(rotate_sixty_degrees(field), field)
        assert np.array_equal(reflect_across_branch_axis(field), field)


def test_growth_stops_at_the_stop_radius(small_config):
    crystal = grow_crystal(small_config)
    assert crystal.tip_radius == small_config.stop_radius
    assert crystal.steps < small_config.max_steps
    assert crystal.attach_step.max() == crystal.steps


def test_growth_stops_at_the_step_limit(small_config):
    crystal = grow_crystal(replace(small_config, max_steps=137))
    assert crystal.steps == 137
    assert crystal.tip_radius < small_config.stop_radius


def test_crystal_fields_are_consistent(small_config):
    crystal = grow_crystal(small_config)
    attached = crystal.attached
    assert (crystal.attach_step[attached] >= 0).all()
    assert (crystal.attach_step[~attached] == -1).all()
    assert (crystal.vapor[attached] == 0.0).all()
    assert (crystal.boundary_mass[attached] == 0.0).all()
    assert (crystal.crystal_mass[attached] > 0.0).all()
    assert not attached[~hexagon_mask(small_config.domain_radius)].any()


@pytest.mark.parametrize("sigma", [0.0, 1e-3])
def test_result_does_not_depend_on_chunking(small_config, sigma):
    # the noise is keyed to the step number, so chunking is checked with noise as well
    config = replace(small_config, sigma=sigma, seed=11)
    whole = grow_crystal(config, chunk_steps=100000)
    chunked = grow_crystal(config, chunk_steps=7)
    assert np.array_equal(whole.crystal_mass, chunked.crystal_mass)
    assert np.array_equal(whole.vapor, chunked.vapor)
    assert whole.steps == chunked.steps


def test_chunks_sized_by_time_give_the_same_crystal_and_report_often(small_config):
    config = replace(small_config, sigma=1e-3, seed=11)
    calls = []
    timed = grow_crystal(config, progress=lambda step, tip_radius: calls.append(step))
    fixed = grow_crystal(config, chunk_steps=2000)
    assert np.array_equal(timed.crystal_mass, fixed.crystal_mass)
    assert timed.steps == fixed.steps
    # the first chunk is small, so even a quick growth reports more than once
    assert len(calls) > 1 and calls[-1] == timed.steps


def test_noise_is_reproducible_and_seed_dependent(small_config):
    noisy = replace(small_config, sigma=1e-3, seed=11)
    first, second = grow_crystal(noisy), grow_crystal(noisy)
    other_seed = grow_crystal(replace(noisy, seed=12))
    assert np.array_equal(first.crystal_mass, second.crystal_mass)
    assert np.array_equal(first.vapor, second.vapor)
    assert not np.array_equal(first.vapor, other_seed.vapor)


def test_noise_does_not_depend_on_thread_count(small_config):
    noisy = replace(small_config, sigma=1e-3, seed=11)
    threads = numba.get_num_threads()
    try:
        numba.set_num_threads(1)
        single = grow_crystal(noisy)
    finally:
        numba.set_num_threads(threads)
    parallel = grow_crystal(noisy)
    assert np.array_equal(single.crystal_mass, parallel.crystal_mass)
    assert np.array_equal(single.vapor, parallel.vapor)


def test_noise_breaks_exact_symmetry_but_keeps_six_similar_branches(small_config):
    crystal = grow_crystal(replace(small_config, sigma=1e-4, seed=3))
    rotated = rotate_sixty_degrees(crystal.attached)
    changed_fraction = (crystal.attached ^ rotated).sum() / crystal.attached.sum()
    assert not np.array_equal(rotate_sixty_degrees(crystal.vapor), crystal.vapor)
    assert changed_fraction < 0.2


def test_vapor_factor_change_applies_once_at_its_step(small_config):
    before = grow_crystal(replace(small_config, max_steps=50))
    expected = before.total_mass - 0.4 * before.vapor.sum()
    change = EnvironmentChange(step=50, vapor_factor=0.6)
    after = grow_crystal(replace(small_config, max_steps=51, changes=(change,)))
    assert math.isclose(after.total_mass, expected, rel_tol=1e-11)


def test_kinetics_change_takes_effect_from_its_step(small_config):
    slow_kinetics = replace(small_config.kinetics, beta=50.0)
    change = EnvironmentChange(step=200, kinetics=slow_kinetics)
    reference = grow_crystal(replace(small_config, max_steps=200))
    changed = grow_crystal(replace(small_config, max_steps=400, changes=(change,)))
    unchanged = grow_crystal(replace(small_config, max_steps=400))
    # with a huge attachment threshold the tips stop growing after the change
    assert changed.tip_radius <= reference.tip_radius + 1
    assert unchanged.tip_radius > reference.tip_radius + 3
    assert np.array_equal(changed.attached & (changed.attach_step <= 200), reference.attached)


def test_vapor_drift_changes_total_mass_at_the_stated_rate(small_config):
    drift = 1e-3
    crystal = grow_crystal(replace(small_config, vapor_drift=drift, max_steps=1))
    arrived = small_config.rho
    boundary_sites_mass = 6 * arrived
    vapor_before_drift = _initial_mass(small_config) - 1.0 - boundary_sites_mass
    kinetics = small_config.kinetics
    released = 6 * (
        kinetics.mu * (1.0 - kinetics.kappa) * arrived + kinetics.gamma * kinetics.kappa * arrived
    )
    expected_vapor = (vapor_before_drift + released) * (1.0 + drift)
    assert math.isclose(crystal.vapor.sum(), expected_vapor, rel_tol=1e-11)


def test_save_and_load_round_trip(small_config, tmp_path):
    crystal = grow_crystal(replace(small_config, max_steps=300, sigma=1e-5, seed=5))
    path = tmp_path / "nested" / "crystal.npz"
    save_crystal(crystal, path)
    loaded = load_crystal(path)
    assert loaded.config == crystal.config
    assert (loaded.steps, loaded.tip_radius) == (crystal.steps, crystal.tip_radius)
    for name in ("attached", "crystal_mass", "attach_step", "vapor", "boundary_mass"):
        assert np.array_equal(getattr(loaded, name), getattr(crystal, name))
        assert getattr(loaded, name).dtype == getattr(crystal, name).dtype
