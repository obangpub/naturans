import json
import logging
import sys

import numpy as np
import pytest
from PIL import Image

from naturans.cli import main
from naturans.look import RenderSettings, load_render_settings
from naturans.recipe import load_recipe
from naturans.results import load_result

CONFIG = """
name = "cli-test"

[model]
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
domain_radius = 60
stop_radius = 40
max_steps = 5000

[[model.schedule]]
step = 300
beta = 2.2
"""


def _run(monkeypatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["naturans", *map(str, arguments)])
    main()


def test_grow_then_quicklook(tmp_path, monkeypatch, capsys, caplog):
    config_path = tmp_path / "cli.toml"
    config_path.write_text(CONFIG, encoding="utf-8")
    crystal_path = tmp_path / "runs" / "cli.npz"
    _run(monkeypatch, "grow", config_path, "--output", crystal_path)
    # stdout names only the file written; progress goes to the log (see the next test)
    assert capsys.readouterr().out.splitlines() == [
        f"{crystal_path}: {load_result(crystal_path).duration} steps, tip radius 40 sites"
    ]
    result = load_result(crystal_path)
    assert result.recipe["name"] == "cli-test"
    assert result.recipe["model"]["schedule"] == [{"step": 300, "vapor_factor": 1.0, "beta": 2.2}]
    assert result.extent == 40
    assert result.provenance["operation"] == "grow"

    quicklook_path = tmp_path / "look" / "cli.png"
    _run(monkeypatch, "quicklook", crystal_path, quicklook_path, "--size", 120)
    with Image.open(quicklook_path) as quicklook:
        assert np.asarray(quicklook).shape == (120, 120, 3)


def test_growth_progress_is_logged_at_most_every_two_seconds(monkeypatch, caplog):
    from naturans import cli

    clock = [100.0]
    monkeypatch.setattr(cli.time, "perf_counter", lambda: clock[0])
    log = cli._ProgressLog()
    with caplog.at_level(logging.INFO, logger="naturans"):
        for step in range(1, 51):
            # chunks of about a tenth of a second; an eighth is exact in binary, so the
            # intervals add up to two seconds exactly
            clock[0] += 0.125
            log(step * 100, step)
    # six and a quarter seconds of progress, one line every two seconds
    assert [record.getMessage() for record in caplog.records] == [
        "step 1600, tip radius 16 sites",
        "step 3200, tip radius 32 sites",
        "step 4800, tip radius 48 sites",
    ]


def test_explore_around_a_configuration(tmp_path, monkeypatch):
    config_path = tmp_path / "cli.toml"
    config_path.write_text(CONFIG.replace("stop_radius = 40", "stop_radius = 20"), encoding="utf-8")
    gallery = tmp_path / "gallery"
    _run(monkeypatch, "explore", gallery, "--around", config_path, "--count", 2, "--seed", 5)
    assert sorted(path.name for path in (gallery / "crystals").iterdir()) == [
        "cli-test-01.npz",
        "cli-test.npz",
    ]
    assert (gallery / "contact_sheet.png").is_file()


def test_settings_then_render(tmp_path, monkeypatch, capsys):
    config_path = tmp_path / "cli.toml"
    config_path.write_text(CONFIG.replace("stop_radius = 40", "stop_radius = 20"), encoding="utf-8")
    crystal_path = tmp_path / "cli.npz"
    _run(monkeypatch, "grow", config_path, "--output", crystal_path)

    settings_path = tmp_path / "look.toml"
    _run(monkeypatch, "settings", settings_path)
    assert load_render_settings(settings_path) == RenderSettings()

    image_path = tmp_path / "render" / "cli.png"
    capsys.readouterr()
    _run(monkeypatch, "render", crystal_path, image_path, "--settings", settings_path, "--size", 96)
    assert capsys.readouterr().out.splitlines() == [str(image_path)]
    with Image.open(image_path) as image:
        assert image.size == (96, 96)


def test_provenance_of_a_rendered_image(tmp_path, monkeypatch, capsys):
    config_path = tmp_path / "cli.toml"
    config_path.write_text(CONFIG.replace("stop_radius = 40", "stop_radius = 20"), encoding="utf-8")
    crystal_path, image_path = tmp_path / "cli.npz", tmp_path / "cli.png"
    _run(monkeypatch, "grow", config_path, "--output", crystal_path)
    _run(monkeypatch, "render", crystal_path, image_path, "--size", 64)
    capsys.readouterr()
    _run(monkeypatch, "provenance", image_path)
    record = json.loads(capsys.readouterr().out)
    assert record["operation"] == "render"
    assert record["input_provenance"]["result"]["operation"] == "grow"


def test_presets_are_listed_and_written_as_editable_recipes(tmp_path, monkeypatch, capsys):
    _run(monkeypatch, "presets")
    listing = capsys.readouterr().out.splitlines()
    assert len(listing) == 36
    assert listing[1].split()[0] == "fig02-stellar-dendrite"
    assert "Stellar dendrite (Fig. 2, bottom right)" in listing[1]

    path = tmp_path / "dendrite.toml"
    _run(monkeypatch, "preset", "fig02-stellar-dendrite", path)
    recipe = load_recipe(path)
    assert recipe.name == "fig02-stellar-dendrite"
    assert recipe.model.parameters.beta == 1.6
    assert recipe.model.numerics.stop_radius == 200


def test_grow_takes_a_preset_id_with_seed_and_size(tmp_path, monkeypatch):
    path = tmp_path / "lace.npz"
    _run(monkeypatch, "grow", "lace", "--seed", 4, "--stop-radius", 30, "--output", path)
    result = load_result(path)
    assert result.recipe["name"] == "lace"
    assert result.recipe["model"]["seed"] == 4
    assert result.extent == 30


def test_cache_is_shown_and_cleared(monkeypatch, capsys):
    from naturans.api import grow

    grow("fern-star", stop_radius=20)
    capsys.readouterr()
    _run(monkeypatch, "cache")
    assert ": 1 results," in capsys.readouterr().out
    _run(monkeypatch, "cache", "--clear")
    assert capsys.readouterr().out.strip() == "deleted 1 cached results"


def test_looks_are_listed_written_and_used_by_name(tmp_path, monkeypatch, capsys):
    from naturans.look import get_look

    _run(monkeypatch, "looks")
    listing = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in listing] == [
        "dark-field-ice",
        "frosted-glass",
        "ink-line",
        "paper-cut",
    ]
    settings_path = tmp_path / "ink.toml"
    _run(monkeypatch, "settings", settings_path, "--look", "ink-line")
    assert load_render_settings(settings_path) == get_look("ink-line")

    crystal_path = tmp_path / "lace.npz"
    _run(monkeypatch, "grow", "lace", "--stop-radius", 30, "--output", crystal_path)
    image_path = tmp_path / "lace.png"
    _run(monkeypatch, "render", crystal_path, image_path, "--look", "paper-cut", "--size", 64)
    from naturans.render import read_image_recipe

    assert read_image_recipe(image_path).render.layers == get_look("paper-cut").layers


def test_sweep_writes_a_grid_gallery(tmp_path, monkeypatch, capsys):
    gallery = tmp_path / "sweep"
    _run(
        monkeypatch,
        "sweep",
        "fern-star",
        gallery,
        "--vary",
        "beta=1.3:1.5:2",
        "--vary",
        "mu=0.03,0.06",
        "--stop-radius",
        25,
    )
    assert capsys.readouterr().out.strip() == str(gallery / "contact_sheet.png")
    index = json.loads((gallery / "index.json").read_text(encoding="utf-8"))
    names = [entry["recipe"]["name"] for entry in index]
    assert names == [
        "fern-star-beta1.3-mu0.03",
        "fern-star-beta1.3-mu0.06",
        "fern-star-beta1.5-mu0.03",
        "fern-star-beta1.5-mu0.06",
    ]
    assert sorted(path.name for path in (gallery / "results").iterdir()) == sorted(
        f"{name}.npz" for name in names
    )


def test_outline_writes_a_cutting_svg(tmp_path, monkeypatch, capsys):
    result_path = tmp_path / "lace.npz"
    _run(monkeypatch, "grow", "lace", "--stop-radius", 30, "--output", result_path)
    capsys.readouterr()
    svg_path = tmp_path / "lace.svg"
    _run(monkeypatch, "outline", result_path, svg_path, "--diameter", 80)
    assert capsys.readouterr().out.startswith(f"{svg_path}: 69.3 x 80.0 mm")
    assert svg_path.is_file()


def test_processes_check_and_fit(tmp_path, monkeypatch, capsys):
    _run(monkeypatch, "processes")
    assert capsys.readouterr().out.splitlines()[0].startswith("fdm-0.4mm")

    result_path = tmp_path / "fern.npz"
    _run(
        monkeypatch,
        "fit",
        "fern-star",
        "--process",
        "fdm-0.4mm",
        "--diameter",
        90,
        "--output",
        result_path,
    )
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "fern-star at a tip radius of 122 sites:"
    assert lines[1].startswith("fdm-0.4mm, 90 mm: can be made")
    assert result_path.is_file()

    _run(monkeypatch, "check", result_path, "--process", "laser-plywood-3mm", "--diameter", 90)
    report = capsys.readouterr().out.splitlines()
    assert report[0].startswith("laser-plywood-3mm, 90 mm: cannot be made as it is")
    assert any("narrower than 3 mm" in line for line in report[1:])


def test_prepare_writes_the_part_its_report_and_a_comparison(tmp_path, monkeypatch, capsys):
    result_path = tmp_path / "fern.npz"
    _run(monkeypatch, "grow", "fern-star", "--stop-radius", 100, "--output", result_path)
    capsys.readouterr()
    svg_path, comparison = tmp_path / "fern.svg", tmp_path / "fern.png"
    _run(
        monkeypatch,
        "prepare",
        result_path,
        svg_path,
        "--process",
        "fdm-0.4mm",
        "--diameter",
        60,
        "--loop",
        3,
        "--comparison",
        comparison,
    )
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Prepared for fdm-0.4mm at 60 mm from tip to tip."
    assert lines[1].startswith("Before: cannot be made as it is")
    assert lines[-3] == "After: can be made."
    assert lines[-2:] == [str(svg_path), str(comparison)]
    assert svg_path.is_file() and comparison.is_file()


def test_prepare_writes_a_printable_part(tmp_path, monkeypatch, capsys):
    import trimesh

    result_path = tmp_path / "fern.npz"
    _run(monkeypatch, "grow", "fern-star", "--stop-radius", 100, "--output", result_path)
    part_path = tmp_path / "fern.3mf"
    _run(
        monkeypatch,
        "prepare",
        result_path,
        part_path,
        "--process",
        "fdm-0.4mm",
        "--diameter",
        60,
        "--thickness",
        2.4,
        "--loop",
        3,
    )
    assert capsys.readouterr().out.splitlines()[-1] == str(part_path)
    assert trimesh.load(part_path, force="mesh").is_watertight
    with pytest.raises(SystemExit, match="needs --thickness"):
        _run(
            monkeypatch,
            "prepare",
            result_path,
            tmp_path / "x.stl",
            "--process",
            "fdm-0.4mm",
            "--diameter",
            60,
        )


def test_prepare_writes_a_relief_part(tmp_path, monkeypatch, capsys):
    import trimesh

    result_path = tmp_path / "fern.npz"
    _run(monkeypatch, "grow", "fern-star", "--stop-radius", 100, "--output", result_path)
    part_path = tmp_path / "fern.stl"
    _run(
        monkeypatch,
        "prepare",
        result_path,
        part_path,
        "--process",
        "fdm-0.4mm",
        "--diameter",
        60,
        "--thickness",
        1.2,
        "--age",
        0.8,
        "--age-by",
        "fraction_grown",
    )
    capsys.readouterr()
    loaded = trimesh.load(part_path, force="mesh")
    assert loaded.is_watertight
    assert loaded.extents[2] == pytest.approx(2.0, abs=1e-3)


def test_engrave_and_outline_as_dxf(tmp_path, monkeypatch, capsys):
    from PIL import Image

    result_path = tmp_path / "fern.npz"
    _run(monkeypatch, "grow", "fern-star", "--stop-radius", 100, "--output", result_path)
    capsys.readouterr()
    image_path = tmp_path / "fern.png"
    _run(monkeypatch, "engrave", result_path, image_path, "--diameter", 60, "--bits", "16")
    assert (
        capsys.readouterr().out.strip()
        == f"{image_path}: 640 x 640 pixels, 64 mm square at 254 dpi"
    )
    assert Image.open(image_path).mode == "I;16"
    dxf_path = tmp_path / "fern.dxf"
    _run(monkeypatch, "outline", result_path, dxf_path, "--diameter", 60)
    assert dxf_path.is_file() and (tmp_path / "fern.dxf.recipe.toml").is_file()


def test_screened_sweep_needs_both_process_and_diameter(tmp_path, monkeypatch, capsys):
    gallery = tmp_path / "sweep"
    _run(
        monkeypatch,
        "sweep",
        "fern-star",
        gallery,
        "--vary",
        "stop_radius=100",
        "--process",
        "fdm-0.4mm",
        "--diameter",
        90,
    )
    capsys.readouterr()
    (entry,) = json.loads((gallery / "index.json").read_text(encoding="utf-8"))
    assert entry["fabrication"]["process"] == "fdm-0.4mm" and entry["fabrication"]["passed"]
    with pytest.raises(SystemExit, match="go together"):
        _run(
            monkeypatch,
            "sweep",
            "fern-star",
            gallery,
            "--vary",
            "stop_radius=100",
            "--process",
            "fdm-0.4mm",
        )


def test_fabricate_makes_the_part_a_recipe_asks_for(tmp_path, monkeypatch, capsys):
    import naturans as nat
    from naturans.recipe import recipe_from_dict, recipe_to_dict, save_recipe

    document = recipe_to_dict(
        nat.api.with_changes(nat.get_preset("fern-star").recipe, stop_radius=100)
    )
    plain = recipe_from_dict(document)
    document["fabrication"] = {
        "process": "fdm-0.4mm",
        "diameter_mm": 60,
        "loop_hole_mm": 3,
        "thickness_mm": 2.4,
    }
    recipe = recipe_from_dict(document)
    save_recipe(recipe, tmp_path / "ornament.toml")
    _run(monkeypatch, "fabricate", tmp_path / "ornament.toml", tmp_path / "cli.3mf")
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Prepared for fdm-0.4mm at 60 mm from tip to tip."
    assert lines[-1] == str(tmp_path / "cli.3mf")
    api = nat.fabricate(recipe).save(tmp_path / "api.3mf")
    assert (tmp_path / "cli.3mf").read_bytes() == api.read_bytes()

    save_recipe(plain, tmp_path / "plain.toml")
    with pytest.raises(SystemExit, match="no \\[fabrication\\] section"):
        _run(monkeypatch, "fabricate", tmp_path / "plain.toml", tmp_path / "x.3mf")
