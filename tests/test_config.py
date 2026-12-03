import copy

import pytest

from naturans.config import (
    ConfigError,
    EnvironmentChange,
    Kinetics,
    growth_config_from_dict,
    load_candidate_configs,
    load_growth_config,
)
from naturans.published import PUBLISHED_PARAMETER_SETS


@pytest.fixture
def document() -> dict:
    return {
        "name": "example",
        "vapor": {"rho": 0.5, "drift": -1e-5, "boundary": "reservoir"},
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
        "changes": [
            {"step": 100, "vapor_factor": 0.6},
            {"step": 200, "kappa": 0.01, "vapor_drift": 0.0},
        ],
    }


def test_document_fields_reach_the_matching_config_fields(document):
    config = growth_config_from_dict(document)
    assert (config.rho, config.vapor_drift, config.boundary) == (0.5, -1e-5, "reservoir")
    assert config.kinetics == Kinetics(
        beta=1.3, alpha=0.08, theta=0.025, kappa=0.003, mu=0.07, gamma=5e-5
    )
    assert (config.sigma, config.seed) == (1e-5, 7)
    assert (config.domain_radius, config.stop_radius, config.max_steps) == (90, 60, 1000)


def test_change_overrides_accumulate_onto_the_kinetics_in_force(document):
    first, second = growth_config_from_dict(document).changes
    assert first == EnvironmentChange(step=100, vapor_factor=0.6)
    assert second.kinetics.kappa == 0.01
    assert second.kinetics.beta == 1.3
    assert second.vapor_drift == 0.0


def test_to_dict_round_trips(document):
    config = growth_config_from_dict(document)
    assert growth_config_from_dict(config.to_dict()) == config


def test_noise_table_is_optional_and_integers_are_accepted_as_floats(document):
    del document["noise"]
    document["vapor"]["rho"] = 1
    config = growth_config_from_dict(document)
    assert (config.sigma, config.seed, config.rho) == (0.0, 0, 1.0)


@pytest.mark.parametrize(
    ("table", "key", "bad_value"),
    [
        ("vapor", "rho", -0.1),
        ("vapor", "rho", "0.5"),
        ("vapor", "boundary", "periodic"),
        ("kinetics", "kappa", 1.5),
        ("kinetics", "beta", 0.0),
        ("noise", "sigma", 1.0),
        ("noise", "seed", 1.5),
        ("lattice", "stop_radius", 89),
        ("lattice", "max_steps", True),
    ],
)
def test_out_of_range_or_mistyped_values_are_rejected(document, table, key, bad_value):
    document[table][key] = bad_value
    with pytest.raises(ConfigError, match=key):
        growth_config_from_dict(document)


@pytest.mark.parametrize("table", ["vapor", "kinetics", "noise", "lattice"])
def test_misspelled_keys_are_rejected(document, table):
    document[table]["betta"] = 1.0
    with pytest.raises(ConfigError, match="betta"):
        growth_config_from_dict(document)


@pytest.mark.parametrize(
    ("table", "key"), [("kinetics", "mu"), ("lattice", "stop_radius"), ("vapor", "rho")]
)
def test_missing_required_values_are_rejected(document, table, key):
    del document[table][key]
    with pytest.raises(ConfigError, match=key):
        growth_config_from_dict(document)


def test_changes_must_be_in_increasing_step_order(document):
    document["changes"] = list(reversed(copy.deepcopy(document["changes"])))
    with pytest.raises(ConfigError, match="increasing"):
        growth_config_from_dict(document)


def test_with_overrides_routes_kinetics_names_into_kinetics(document):
    config = growth_config_from_dict(document)
    changed = config.with_overrides(rho=0.7, mu=0.1, name="changed")
    assert (changed.rho, changed.kinetics.mu, changed.name) == (0.7, 0.1, "changed")
    assert changed.kinetics.beta == config.kinetics.beta


def test_every_published_parameter_set_builds_a_valid_config():
    labels = [parameter_set.label for parameter_set in PUBLISHED_PARAMETER_SETS]
    assert len(labels) == len(set(labels))
    for parameter_set in PUBLISHED_PARAMETER_SETS:
        config = parameter_set.to_growth_config(stop_radius=100, max_steps=1000)
        assert growth_config_from_dict(config.to_dict()) == config


CANDIDATES_TOML = """
[defaults]
lattice = { domain_radius = 90, stop_radius = 60, max_steps = 1000 }
noise = { sigma = 1e-6, seed = 4 }
kinetics = { beta = 1.3, alpha = 0.08, theta = 0.025, kappa = 0.003, mu = 0.07, gamma = 5e-5 }

[[candidates]]
name = "first"
vapor = { rho = 0.5 }

[[candidates]]
name = "second"
vapor = { rho = 0.6 }
kinetics = { mu = 0.1 }
noise = { seed = 5 }
"""


def test_candidates_are_merged_over_the_defaults_table_by_table(tmp_path):
    path = tmp_path / "explore.toml"
    path.write_text(CANDIDATES_TOML, encoding="utf-8")
    first, second = load_candidate_configs(path)
    assert (first.name, first.rho, first.kinetics.mu, first.seed) == ("first", 0.5, 0.07, 4)
    assert (second.rho, second.kinetics.mu, second.seed, second.sigma) == (0.6, 0.1, 5, 1e-6)
    assert second.kinetics.beta == 1.3 and second.stop_radius == 60


def test_candidate_errors_name_the_file_and_repeated_names_are_rejected(tmp_path):
    path = tmp_path / "explore.toml"
    path.write_text(CANDIDATES_TOML.replace('"second"', '"first"'), encoding="utf-8")
    with pytest.raises(ConfigError, match="explore.toml.*repeat: first"):
        load_candidate_configs(path)
    path.write_text(CANDIDATES_TOML.replace("mu = 0.1", "mu = 2.0"), encoding="utf-8")
    with pytest.raises(ConfigError, match="explore.toml.*mu"):
        load_candidate_configs(path)


def test_load_error_names_the_file(tmp_path):
    path = tmp_path / "broken.toml"
    path.write_text('name = "x"\n[vapor]\nrho = 0.5\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="broken.toml"):
        load_growth_config(path)
