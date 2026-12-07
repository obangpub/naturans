import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from naturans.look import RenderSettings
from naturans.render import render_image, render_quicklook
from naturans.results import (
    FieldResult,
    MissingRoleError,
    load_result,
    result_hash,
    save_result,
)
from naturans.simulation import crystal_result, grow_crystal, load_crystal

REFERENCE_DIR = Path(__file__).parent / "reference"


@pytest.fixture(scope="module")
def result() -> FieldResult:
    from naturans.config import GrowthConfig, Kinetics

    config = GrowthConfig(
        name="results-test",
        rho=0.64,
        kinetics=Kinetics(beta=1.6, alpha=0.21, theta=0.0205, kappa=0.07, mu=0.015, gamma=0.00005),
        domain_radius=45,
        stop_radius=30,
        max_steps=5000,
    )
    return crystal_result(grow_crystal(config))


def _renamed(result: FieldResult) -> FieldResult:
    """The same result with different field names bound to the same roles."""
    names = {"attached": "inside", "crystal_mass": "ice", "attach_step": "joined", "vapor": "air"}
    return replace(
        result,
        fields={names.get(name, name): values for name, values in result.fields.items()},
        info={names.get(name, name): info for name, info in result.info.items()},
        roles={role: names[name] for role, name in result.roles.items()},
    )


def test_snow_crystal_binds_the_four_roles_to_its_fields(result):
    assert dict(result.roles) == {
        "occupancy": "attached",
        "height": "crystal_mass",
        "growth_time": "attach_step",
        "environment": "vapor",
    }
    assert result.role("height") is result.fields["crystal_mass"]
    assert result.info["attach_step"].units == "steps"
    assert result.extent == 30.0 and result.duration > 0
    assert result.recipe["name"] == "results-test"
    assert result.recipe["model"]["id"] == "snowcrystal.gravner-griffeath"
    assert result.provenance["operation"] == "grow"


def test_renderer_reads_roles_not_field_names(result):
    renamed = _renamed(result)
    settings = RenderSettings(size=96)
    assert np.array_equal(render_image(renamed, settings), render_image(result, settings))
    assert np.array_equal(render_quicklook(renamed, 64), render_quicklook(result, 64))


def test_missing_role_is_reported_by_name(result):
    without_environment = replace(
        result, roles={role: name for role, name in result.roles.items() if role != "environment"}
    )
    assert not without_environment.has_role("environment")
    with pytest.raises(MissingRoleError, match="'environment' role"):
        render_image(without_environment, RenderSettings(size=64))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda r: {"roles": {**r.roles, "glow": "vapor"}}, "unknown role"),
        (lambda r: {"roles": {**r.roles, "height": "missing"}}, "not a field"),
        (lambda r: {"roles": {**r.roles, "height": "attach_step"}}, "needs a scalar field"),
        (
            lambda r: {"fields": {**r.fields, "vapor": r.fields["vapor"][:-1]}},
            "has shape",
        ),
        (
            lambda r: {"info": {k: v for k, v in r.info.items() if k != "boundary_mass"}},
            "FieldInfo",
        ),
        (lambda r: {"model": {"id": "x"}}, "id and a version"),
    ],
)
def test_inconsistent_results_are_rejected(result, change, message):
    with pytest.raises(ValueError, match=message):
        replace(result, **change(result))


def test_saved_result_loads_back_complete(result, tmp_path):
    path = tmp_path / "out" / "result.npz"
    save_result(result, path)
    loaded = load_result(path)
    assert result_hash(loaded) == result_hash(result)
    assert loaded.provenance == result.provenance
    assert dict(loaded.roles) == dict(result.roles)
    assert dict(loaded.info) == dict(result.info)
    assert (loaded.extent, loaded.duration) == (result.extent, result.duration)
    assert dict(loaded.model) == dict(result.model)
    assert dict(loaded.recipe) == dict(result.recipe)
    for name, values in result.fields.items():
        assert loaded.fields[name].dtype == values.dtype
        assert np.array_equal(loaded.fields[name], values)


def test_crystal_files_are_read_as_results():
    path = REFERENCE_DIR / "fig02-stellar-dendrite.npz"
    loaded = load_result(path)
    expected = crystal_result(load_crystal(path))
    assert result_hash(loaded) == result_hash(expected)
    assert loaded.provenance is None


def test_result_hash_changes_with_fields_and_metadata(result):
    changed_field = dict(result.fields)
    changed_field["vapor"] = result.fields["vapor"] * 1.0001
    assert result_hash(replace(result, fields=changed_field)) != result_hash(result)
    assert result_hash(replace(result, extent=31.0)) != result_hash(result)
    # provenance describes how the result was made, not what it is
    assert result_hash(replace(result, provenance=None)) == result_hash(result)


def test_unreadable_files_are_reported(result, tmp_path):
    other = tmp_path / "other.npz"
    np.savez(other, data=np.zeros(3))
    with pytest.raises(ValueError, match="neither a result file nor a crystal file"):
        load_result(other)

    path = tmp_path / "future.npz"
    save_result(result, path)
    with np.load(path) as archive:
        arrays = {key: archive[key] for key in archive.files}
    manifest = json.loads(str(arrays["manifest"]))
    manifest["manifest_version"] = 99
    arrays["manifest"] = json.dumps(manifest)
    np.savez(path, **arrays)
    with pytest.raises(ValueError, match="manifest version 99"):
        load_result(path)
