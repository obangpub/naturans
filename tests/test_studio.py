"""The studio's form generator, and the studio itself through NiceGUI's simulated user."""

import asyncio
import dataclasses
import json
import re
import socket
import tempfile
import time
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from naturans.explore import SYMBOLS
from naturans.mesh import check_mesh
from naturans.presets import get_preset, presets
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


def test_every_look_setting_gets_an_input():
    from naturans.look import Background, MaterialLayer, Post, View
    from naturans.studio.app import LAYER_TYPES

    for settings in (Background, View, Post, *(type(layer) for layer in LAYER_TYPES.values())):
        for field in form_fields(settings):
            if field.kind == "choice":
                # a constant, such as the kind of a layer, is a choice of one
                assert field.choices, (settings.__name__, field.name)
    material = {field.name: field for field in form_fields(MaterialLayer)}
    assert material["kind"].choices == ("material",)
    assert material["thin_color"].kind == "color"
    assert (material["key_direction"].kind, material["key_direction"].length) == ("numbers", 3)
    color_by = {field.name: field for field in material["color_by"].fields}
    assert material["color_by"].kind == "section" and color_by["colors"].kind == "palette"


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
    """Run scenario(user) against the studio in NiceGUI's simulated browser. Returns the
    studio's state, for checks that the page does not show."""
    pytest.importorskip("nicegui")
    from nicegui.testing.user_simulation import user_simulation

    from naturans.studio.app import Studio

    made = []

    def root():
        made.append(Studio())
        made[-1].build()

    async def run():
        async with user_simulation(root=root) as user:
            await user.open("/")
            # a scenario that takes two arguments also gets the studio's state
            if scenario.__code__.co_argcount == 2:
                await scenario(user, made[-1])
            else:
                await scenario(user)

    asyncio.run(run())
    return made[-1]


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


def _cards(user):
    """The names of the gallery's crystals, in the order shown."""
    grid = _element(user, "gallery")
    return [
        marker.removeprefix("card-")
        for card in grid.default_slot.children
        for marker in card._markers
        if marker.startswith("card-")
    ]


def test_gallery_varies_the_design_and_refines_around_favorites():
    async def scenario(user):
        _element(user, "stop_radius").value = 30
        _element(user, "count").value = 4
        _element(user, "gallery_radius").value = 30
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 4 crystals", retries=900)
        assert _cards(user) == ["lace", "lace-r1-01", "lace-r1-02", "lace-r1-03"]
        assert not _element(user, "refine").enabled

        user.find(marker="thumbnail-lace-r1-02").click()
        await user.should_see("Round 1 (from the Grow tab): 4 crystals; 1 favorite")
        assert _element(user, "refine").enabled
        user.find(marker="refine").click()
        await user.should_see("Round 2 (from round 1): 4 crystals", retries=900)
        # the favorite comes first among its own variations, and stays a favorite
        assert _cards(user) == ["lace-r1-02", "lace-r2-01", "lace-r2-02", "lace-r2-03"]
        # favorites belong to the round they were chosen in
        assert "ring-4" not in _element(user, "card-lace-r1-02").classes
        assert not _element(user, "refine").enabled

    _in_studio(scenario)


def test_gallery_opens_a_variation_in_the_grow_tab():
    async def scenario(user):
        from naturans.api import explore

        _element(user, "count").value = 2
        _element(user, "gallery_radius").value = 30
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 2 crystals", retries=900)
        user.find(marker="open-lace-r1-01").click()
        await user.should_see("Design: lace-r1-01")
        # the same variation as explore makes with the round's seed
        variation = explore("lace", count=2, seed=1, stop_radius=30)[1]
        for name, value in dataclasses.asdict(variation.recipe.model.parameters).items():
            assert _element(user, f"parameter-{name}").value == value, name
        assert _element(user, "stop_radius").value == 30

    _in_studio(scenario)


def test_gallery_shows_stalled_variations_where_they_stalled_and_opens_them_in_full():
    async def scenario(user):
        _element(user, "count").value = 4
        _element(user, "gallery_radius").value = 30
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 4 crystals", retries=900)
        user.find(marker="thumbnail-lace-r1-03").click()
        _element(user, "count").value = 6
        user.find(marker="refine").click()
        # two variations of lace-r1-03 stall at 29 sites, even with the full 100000 steps
        await user.should_see("Round 2 (from round 1): 6 crystals, 2 stalled", retries=900)
        await user.should_see("lace-r2-01, stalled at 29 sites")
        user.find(marker="open-lace-r2-01").click()
        await user.should_see("Design: lace-r2-01")

    studio = _in_studio(scenario)
    full_budget = get_preset("lace").recipe.model.numerics.max_steps
    assert studio.growing.base.model.numerics.max_steps == full_budget


def test_gallery_keeps_every_round_and_refines_from_an_earlier_one(monkeypatch):
    from naturans.studio import app

    async def scenario(user):
        _element(user, "count").value = 3
        _element(user, "gallery_radius").value = 30
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 3 crystals", retries=900)
        user.find(marker="thumbnail-lace-r1-01").click()
        user.find(marker="refine").click()
        await user.should_see("Round 2 (from round 1): 3 crystals", retries=900)
        user.find(marker="thumbnail-lace-r2-02").click()
        user.find(marker="refine").click()
        await user.should_see("Round 3 (from round 2): 3 crystals", retries=900)
        assert _cards(user) == ["lace-r2-02", "lace-r3-01", "lace-r3-02"]

        # going back shows round 1 as it was, with its favorite, and grows nothing
        def fail(*args, **options):
            raise AssertionError("an earlier round was grown again")

        monkeypatch.setattr(app, "explore", fail)
        user.find(marker="round-1").click()
        await user.should_see("Round 1 (from the Grow tab): 3 crystals; 1 favorite")
        assert _cards(user) == ["lace", "lace-r1-01", "lace-r1-02"]
        assert "ring-4" in _element(user, "card-lace-r1-01").classes
        monkeypatch.undo()

        # refining from round 1 in another direction adds round 4 and keeps rounds 2 and 3
        user.find(marker="thumbnail-lace-r1-01").click()
        user.find(marker="thumbnail-lace-r1-02").click()
        user.find(marker="refine").click()
        await user.should_see("Round 4 (from round 1): 3 crystals", retries=900)
        assert _cards(user)[0] == "lace-r1-02"
        for number in (1, 2, 3, 4):
            assert user.find(marker=f"round-{number}").elements
        user.find(marker="round-3").click()
        assert _cards(user) == ["lace-r2-02", "lace-r3-01", "lace-r3-02"]

    _in_studio(scenario)


def test_look_editor_reads_every_named_look_back_unchanged():
    from naturans.look import looks

    async def scenario(user, studio):
        for name, settings in looks().items():
            studio.look.show(settings)
            assert studio.look.read() == settings, name

    _in_studio(scenario)


def test_look_tab_changes_the_designs_look_and_names_a_wrong_value():
    from naturans.look import get_look

    async def scenario(user, studio):
        _element(user, "stop_radius").value = 30
        user.find(marker="grow").click()
        await user.should_see("Grown.", retries=600)
        studio.tabs.set_value(studio.look_tab)
        await user.should_see("lace in this look", retries=100)

        _element(user, "look").value = "ink-line"
        assert studio.design_look() == get_look("ink-line")
        await user.should_see("lace in this look", retries=100)

        _element(user, "look-post-exposure").value = 1.5
        for _ in range(40):
            if studio.design_look().post.exposure == 1.5:
                break
            await asyncio.sleep(0.1)
        assert studio.design_look().post.exposure == 1.5
        # a changed look is no longer the named one
        assert _element(user, "look").value is None

        _element(user, "look-post-exposure").value = 0.0
        await user.should_see("exposure", retries=40)
        assert studio.design_look().post.exposure == 1.5

        # the look stays with the design when another preset is chosen
        _element(user, "look-post-exposure").value = 1.5
        await asyncio.sleep(0.5)
        _element(user, "preset").value = "fern-star"
        assert studio.design_look().post.exposure == 1.5
        assert studio.current_recipe().render.post.exposure == 1.5

    _in_studio(scenario)


def test_make_tab_asks_for_a_crystal_first():
    async def scenario(user):
        user.find(marker="prepare").click()
        await asyncio.sleep(0.2)
        assert user.notify.contains("Grow a crystal on the Grow tab first.")

    _in_studio(scenario)


def test_make_tab_prepares_the_grown_crystal_as_the_api_does():
    from naturans.api import grow, with_changes
    from naturans.fabrication import get_process, prepare

    async def scenario(user, studio):
        _element(user, "preset").value = "fern-star"
        _element(user, "stop_radius").value = 40
        user.find(marker="grow").click()
        await user.should_see("Grown.", retries=600)
        _element(user, "frame").value = True
        user.find(marker="prepare").click()
        await user.should_see("fern-star for fdm-0.4mm at 90 mm: can be made.", retries=600)
        await user.should_see("Flat part: ")
        await user.should_see("closed")

        # the same choices through the API give the same report
        specimen = grow(with_changes(get_preset("fern-star").recipe, stop_radius=40))
        expected = prepare(
            specimen.result, get_process("fdm-0.4mm"), 90.0, frame_mm=1.6, loop_hole_mm=3.0
        )
        assert studio.make.part.report() == expected.report()
        assert [change.operation for change in studio.make.part.changes] == ["frame", "loop"]

        _element(user, "part_kind").value = "relief"
        _element(user, "thickness").value = 1.2
        _element(user, "relief_age").value = 0.8
        _element(user, "relief_ridges").value = 0.0
        user.find(marker="prepare").click()
        await user.should_see("Relief part: ", retries=600)
        assert studio.make.mesh.vertices[:, 2].max() <= 2.0 + 1e-5
        assert check_mesh(studio.make.mesh).closed

    _in_studio(scenario)


async def _grow_small(user, radius=30):
    _element(user, "stop_radius").value = radius
    user.find(marker="grow").click()
    await user.should_see("Grown.", retries=600)


async def _download(user, marker, count=1, timeout=30.0):
    """Click a download button and return the contents of the count files it sends,
    counted from the click, since several can arrive at once."""
    before = len(user.download.http_responses)
    user.find(marker=marker).click()
    for _ in range(int(timeout * 10)):
        if len(user.download.http_responses) >= before + count:
            break
        await asyncio.sleep(0.1)
    responses = user.download.http_responses[before : before + count]
    assert len(responses) == count, f"{marker}: {len(responses)} of {count} downloads arrived"
    return [response.content for response in responses]


def _upload(user, name, data):
    from nicegui.elements.upload_files import SmallFileUpload

    upload = _element(user, "open")
    return upload.handle_uploads([SmallFileUpload(name, "application/octet-stream", data)])


def test_downloaded_recipe_and_image_are_what_the_api_makes(tmp_path):
    from naturans.api import grow
    from naturans.recipe import recipe_from_dict
    from naturans.results import result_hash

    async def scenario(user, studio):
        await _grow_small(user)
        (data,) = await _download(user, "download_recipe")
        recipe = recipe_from_dict(tomllib.loads(data.decode()))
        assert recipe == studio.current_recipe()
        assert result_hash(grow(recipe).result) == result_hash(studio.growing.specimen.result)

        _element(user, "image_size").value = 128
        (image,) = await _download(user, "download_image")
        expected = grow(recipe).render(size=128).save(tmp_path / "api.png").read_bytes()
        assert image == expected

    _in_studio(scenario)


def test_part_files_carry_a_recipe_that_regrows_the_crystal(tmp_path):
    from naturans.api import grow
    from naturans.mesh import read_3mf_metadata
    from naturans.recipe import recipe_from_dict
    from naturans.results import result_hash

    async def scenario(user, studio):
        _element(user, "preset").value = "fern-star"
        await _grow_small(user, radius=40)
        user.find(marker="prepare").click()
        await user.should_see("Flat part: ", retries=600)

        (data,) = await _download(user, "download_3mf")
        three_mf = tmp_path / "part.3mf"
        three_mf.write_bytes(data)
        recipe_text, record = read_3mf_metadata(three_mf)
        regrown = grow(recipe_from_dict(tomllib.loads(recipe_text)))
        assert result_hash(regrown.result) == result_hash(studio.growing.specimen.result)
        assert record["operation"] == "extrude"

        # an STL cannot hold the recipe, so its sidecar comes with it
        _, sidecar = await _download(user, "download_stl", count=2)
        sidecar = sidecar.decode()
        assert tomllib.loads(sidecar)["name"] == "fern-star"
        await user.should_see(
            "fern-star-fdm-0.4mm-90mm.stl and fern-star-fdm-0.4mm-90mm.stl.recipe.toml"
        )

    _in_studio(scenario)


def test_export_waits_for_the_design_to_be_grown():
    async def scenario(user):
        await _grow_small(user)
        _element(user, "seed").value = 5
        user.find(marker="download_image").click()
        await asyncio.sleep(0.2)
        assert user.notify.contains("Grow the design on the Grow tab first.")

    _in_studio(scenario)


def test_a_recipe_made_with_the_api_opens_and_grows_the_same_crystal(tmp_path):
    from naturans.api import grow, with_changes
    from naturans.recipe import save_recipe
    from naturans.results import result_hash

    recipe = with_changes(get_preset("wild-fern").recipe, seed=7, stop_radius=35)
    save_recipe(recipe, tmp_path / "mine.toml")

    async def scenario(user, studio):
        await _upload(user, "mine.toml", (tmp_path / "mine.toml").read_bytes())
        await user.should_see("Grown.", retries=600)
        await user.should_see("Design: wild-fern")
        assert _element(user, "seed").value == 7
        assert result_hash(studio.growing.specimen.result) == result_hash(grow(recipe).result)

        await _upload(user, "notes.txt", b"not a recipe")
        # the upload's handler runs in the background
        await asyncio.sleep(0.3)
        assert user.notify.contains(
            "notes.txt: the studio opens .toml and .json recipes, .png and .tif images"
        )

    _in_studio(scenario)


def test_a_saved_session_opens_with_its_design_choices_and_gallery():
    saved = {}

    async def save(user, studio):
        _element(user, "preset").value = "fern-star"
        await _grow_small(user)
        _element(user, "count").value = 2
        _element(user, "gallery_radius").value = 30
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 2 crystals", retries=900)
        user.find(marker="thumbnail-fern-star-r1-01").click()
        _element(user, "diameter").value = 60.0
        _element(user, "loop").value = False
        (saved["data"],) = await _download(user, "download_session")
        saved["design"] = studio.current_recipe()

    async def reopen(user, studio):
        await _upload(user, "fern-star.naturans.json", saved["data"])
        await user.should_see("Grown.", retries=600)
        assert studio.current_recipe() == saved["design"]
        assert _element(user, "diameter").value == 60.0 and _element(user, "loop").value is False
        await user.should_see("Round 1 (from the Grow tab): 2 crystals; 1 favorite")
        assert _cards(user) == ["fern-star", "fern-star-r1-01"]
        assert "ring-4" in _element(user, "card-fern-star-r1-01").classes

    _in_studio(save)
    _in_studio(reopen)


def test_the_studio_tutorial_works_as_written():
    """Walk through docs/tutorials/studio.md, with a smaller gallery and image to save time,
    and check that every label the tutorial names in bold is in the studio."""
    tutorial = Path(__file__).parent.parent / "docs" / "tutorials" / "studio.md"
    named = set(re.findall(r"\*\*([^*]+)\*\*", tutorial.read_text(encoding="utf-8")))
    seen = []

    def remember(user):
        seen.append(json.dumps([element._to_dict() for element in user.client.elements.values()]))

    async def scenario(user, studio):
        # Grow a crystal
        _element(user, "preset").value = "fern-star"
        _element(user, "stop_radius").value = 122
        user.find(marker="grow").click()
        await user.should_see("Growing...")
        remember(user)  # while Stop is shown
        await user.should_see("Grown.", retries=600)
        # Find a variation you like
        _element(user, "count").value = 4
        user.find(marker="vary").click()
        await user.should_see("Round 1 (from the Grow tab): 4 crystals", retries=900)
        user.find(marker="thumbnail-fern-star-r1-02").click()
        user.find(marker="refine").click()
        await user.should_see("Round 2 (from round 1): 4 crystals", retries=900)
        user.find(marker="open-fern-star-r2-01").click()
        await user.should_see("Design: fern-star-r2-01")
        assert _element(user, "stop_radius").value == 100
        _element(user, "stop_radius").value = 122
        user.find(marker="grow").click()
        # "Grown." is still shown from the first growth, so wait for this crystal's summary
        await user.should_see("fern-star-r2-01: tip radius 122 sites", retries=600)
        # Choose a look
        studio.tabs.set_value(studio.look_tab)
        _element(user, "look").value = "frosted-glass"
        await user.should_see("fern-star-r2-01 in this look", retries=100)
        # Save a print-quality image
        _element(user, "image_size").value = 256
        (image,) = await _download(user, "download_image")
        assert image[1:4] == b"PNG"  # the PNG signature
        # Prepare the ornament
        user.find(marker="prepare").click()
        await user.should_see("Flat part: ", retries=600)
        # Save the files for making, and keep your work
        for marker in ("download_3mf", "download_svg", "download_recipe", "download_session"):
            await _download(user, marker)
        remember(user)

    _in_studio(scenario)
    shown = " ".join(seen)
    missing = sorted(term for term in named if not term.isdigit() and term not in shown)
    assert not missing, f"the tutorial names labels the studio does not show: {missing}"


def test_a_recipe_saved_after_making_a_part_makes_the_same_file_through_the_api():
    from naturans.api import fabricate
    from naturans.recipe import recipe_from_dict

    async def scenario(user, studio):
        _element(user, "preset").value = "fern-star"
        await _grow_small(user, radius=40)
        _element(user, "diameter").value = 60.0
        _element(user, "part_kind").value = "relief"
        _element(user, "relief_age").value = 0.8
        user.find(marker="prepare").click()
        await user.should_see("Relief part: ", retries=600)
        (studio_3mf,) = await _download(user, "download_3mf")
        (recipe_text,) = await _download(user, "download_recipe")
        recipe = recipe_from_dict(tomllib.loads(recipe_text.decode()))
        assert recipe.fabrication == studio.make.fabrication()
        assert recipe.fabrication.relief.age_mm == 0.8
        with tempfile.TemporaryDirectory() as folder:
            api_3mf = fabricate(recipe).save(Path(folder) / "api.3mf").read_bytes()
        assert api_3mf == studio_3mf

    _in_studio(scenario)


def test_a_recipe_with_a_fabrication_section_sets_the_make_tab(tmp_path):
    from naturans.api import grow, with_changes
    from naturans.recipe import Fabrication, save_recipe

    section = Fabrication(
        process="fdm-0.4mm", diameter_mm=70.0, frame_mm=2.0, loop_hole_mm=None, thickness_mm=3.0
    )
    recipe = replace(
        with_changes(get_preset("fern-star").recipe, stop_radius=40), fabrication=section
    )
    save_recipe(recipe, tmp_path / "ornament.toml")

    async def scenario(user, studio):
        await _upload(user, "ornament.toml", (tmp_path / "ornament.toml").read_bytes())
        await user.should_see("Grown.", retries=600)
        assert _element(user, "diameter").value == 70.0
        assert _element(user, "frame").value is True and _element(user, "frame_mm").value == 2.0
        assert _element(user, "loop").value is False
        assert _element(user, "thickness").value == 3.0
        assert studio.make.fabrication() == section
        # the design itself holds no fabrication section; the Make tab does
        assert studio.current_recipe().fabrication is None
        user.find(marker="prepare").click()
        await user.should_see("Flat part: ", retries=600)
        assert studio.make.part.report() == grow(recipe).fabricate().report()

    _in_studio(scenario)


def test_stop_ends_a_growth_promptly_and_caches_nothing():
    from naturans import cache
    from naturans.api import with_changes

    async def scenario(user):
        # a size no other test grows, large enough to take several seconds
        _element(user, "stop_radius").value = 260
        await user.should_not_see(marker="stop")
        user.find(marker="grow").click()
        await user.should_see("Growing...")
        await asyncio.sleep(0.5)
        assert _element(user, "stop").enabled and _element(user, "stop").visible
        user.find(marker="stop").click()
        started = time.perf_counter()
        await user.should_see("Stopped at tip radius", retries=100)
        # chunks of steps take about a tenth of a second
        assert time.perf_counter() - started < 1.0
        assert _element(user, "grow").enabled
        await user.should_not_see(marker="stop")
        await user.should_not_see("Grown.")

    _in_studio(scenario)
    assert cache.cached_result(with_changes(get_preset("lace").recipe, stop_radius=260)) is None


def test_stop_ends_a_gallery_round_and_keeps_what_has_grown():
    async def scenario(user):
        _element(user, "count").value = 8
        _element(user, "gallery_radius").value = 70
        user.find(marker="vary").click()
        for _ in range(600):
            if len(_cards(user)) >= 2:
                break
            await asyncio.sleep(0.05)
        user.find(marker="gallery_stop").click()
        await user.should_see("stopped after", retries=200)
        shown = _cards(user)
        assert 2 <= len(shown) < 8 and shown[0] == "lace"
        assert _element(user, "vary").enabled
        await user.should_not_see(marker="gallery_stop")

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
