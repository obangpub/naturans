"""The studio's form generator, and the studio itself through NiceGUI's simulated user."""

import asyncio
import dataclasses
import socket

import pytest
from pydantic import TypeAdapter, ValidationError

from naturans.explore import SYMBOLS
from naturans.presets import presets
from naturans.recipe import ScheduledChange, SnowCrystalNumerics, SnowCrystalParameters
from naturans.studio.forms import form_fields, read_form


def test_parameter_fields_follow_the_schema():
    schema = TypeAdapter(SnowCrystalParameters).json_schema()["properties"]
    fields = form_fields(SnowCrystalParameters, SYMBOLS)
    assert [field.name for field in fields] == [
        field.name for field in dataclasses.fields(SnowCrystalParameters)
    ]
    for field in fields:
        assert field.kind == "number"
        assert field.description == schema[field.name]["description"]
        assert field.minimum == schema[field.name].get("minimum")
        assert field.maximum == schema[field.name].get("maximum")
    by_name = {field.name: field for field in fields}
    assert by_name["rho"].label == "ρ" and by_name["kappa"].label == "κ"
    # an exclusive bound is left to validation, so the input does not enforce it
    assert by_name["rho"].minimum is None
    assert (by_name["kappa"].minimum, by_name["kappa"].maximum) == (0.0, 1.0)
    assert by_name["sigma"].default == 0.0 and not by_name["sigma"].required
    assert by_name["rho"].required


def test_choices_integers_and_optional_values_get_inputs():
    numerics = {field.name: field for field in form_fields(SnowCrystalNumerics)}
    assert numerics["stop_radius"].kind == "integer"
    assert numerics["boundary"].kind == "choice"
    assert numerics["boundary"].choices == ("closed", "reservoir")
    change = {field.name: field for field in form_fields(ScheduledChange)}
    # an optional parameter of a scheduled change is an ordinary number input
    assert change["beta"].kind == "number" and change["beta"].default is None


def test_forms_read_back_every_preset_and_refuse_what_recipes_refuse():
    for preset in presets():
        parameters = preset.recipe.model.parameters
        assert read_form(SnowCrystalParameters, dataclasses.asdict(parameters)) == parameters
    values = dataclasses.asdict(presets()[0].recipe.model.parameters)
    with pytest.raises(ValidationError, match="rho"):
        read_form(SnowCrystalParameters, {**values, "rho": 0.0})
    with pytest.raises(ValidationError, match="kappa"):
        read_form(SnowCrystalParameters, {**values, "kappa": 1.5})
    with pytest.raises(ValidationError, match="temperature"):
        read_form(SnowCrystalParameters, {**values, "temperature": 1.0})


def _in_studio(scenario):
    """Run scenario(user) against the studio in NiceGUI's simulated browser."""
    pytest.importorskip("nicegui")
    from nicegui.testing.user_simulation import user_simulation

    from naturans.studio.app import root

    async def run():
        async with user_simulation(root=root) as user:
            await user.open("/")
            await scenario(user)

    asyncio.run(run())


def _element(user, marker):
    (element,) = user.find(marker=marker).elements
    return element


def test_studio_shows_every_presets_values_unchanged():
    async def scenario(user):
        await user.should_see("naturans studio")
        for preset in presets():
            _element(user, "preset").value = preset.id
            model = preset.recipe.model
            assert _element(user, "stop_radius").value == model.numerics.stop_radius
            assert _element(user, "seed").value == model.seed
            for name, value in dataclasses.asdict(model.parameters).items():
                assert _element(user, f"parameter-{name}").value == value, (preset.id, name)

    _in_studio(scenario)


def test_studio_grows_the_crystal_in_the_form():
    async def scenario(user):
        _element(user, "preset").value = "fern-star"
        _element(user, "stop_radius").value = 40
        user.find(marker="grow").click()
        await user.should_see("Grown.", retries=600)
        await user.should_see("fern-star: tip radius 40 sites")
        assert _element(user, "preview").source

    _in_studio(scenario)


def test_studio_names_the_value_it_refuses():
    async def scenario(user):
        _element(user, "parameter-rho").value = 0.0
        user.find(marker="grow").click()
        await asyncio.sleep(0.2)
        assert user.notify.contains("rho")
        await user.should_not_see("Grown.")

    _in_studio(scenario)


def test_studio_listens_only_to_this_machine(monkeypatch):
    pytest.importorskip("nicegui")
    from nicegui import ui

    from naturans import studio

    calls = []
    monkeypatch.setattr(ui, "run", lambda *args, **options: calls.append(options))
    studio.run(port=8765, show=False)
    assert calls[0]["host"] == "127.0.0.1"
    assert socket.inet_aton(calls[0]["host"])  # an address, not a name
