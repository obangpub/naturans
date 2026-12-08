import json
import logging
from dataclasses import replace

import numpy as np
from PIL import Image

from naturans.explore import (
    grow_gallery,
    measure_morphology,
    perturbed_candidates,
    preset_candidates,
)
from naturans.presets import presets
from naturans.recipe import growth_config, recipe_from_dict
from naturans.results import load_result
from naturans.simulation import grow_crystal


def test_morphology_of_a_deterministic_crystal(small_config):
    crystal = grow_crystal(small_config)
    morphology = measure_morphology(crystal)
    assert morphology.asymmetry == 0.0
    assert morphology.sites == crystal.attached.sum()
    assert morphology.tip_radius == small_config.stop_radius
    assert 0.1 < morphology.fill_fraction < 1.0
    assert 0.0 < morphology.edge_fraction < 1.0


def test_morphology_of_a_single_site_and_of_a_noisy_crystal(small_config):
    seed_only = grow_crystal(replace(small_config, max_steps=1))
    assert measure_morphology(seed_only).edge_fraction == 1.0
    assert measure_morphology(seed_only).fill_fraction == 1.0
    noisy = grow_crystal(replace(small_config, sigma=1e-3, seed=4))
    assert 0.0 < measure_morphology(noisy).asymmetry < 0.5


def test_perturbed_candidates_are_seeded_neighbors_of_the_base(small_config):
    first = perturbed_candidates(small_config, count=6, spread=0.2, seed=3)
    again = perturbed_candidates(small_config, count=6, spread=0.2, seed=3)
    other = perturbed_candidates(small_config, count=6, spread=0.2, seed=4)
    assert first == again and first != other
    assert first[0] == small_config
    assert len({candidate.name for candidate in first}) == 6
    for candidate in first[1:]:
        assert candidate.kinetics.beta > 1.0
        assert candidate.domain_radius == small_config.domain_radius
        for name in ("alpha", "theta", "kappa", "mu", "gamma"):
            ratio = getattr(candidate.kinetics, name) / getattr(small_config.kinetics, name)
            assert np.exp(-0.21) < ratio < np.exp(0.21) and ratio != 1.0


def test_preset_candidates_cover_every_preset_at_one_size():
    candidates = preset_candidates(stop_radius=40, max_steps=100, seed=9)
    assert [c.name for c in candidates] == [preset.id for preset in presets()]
    assert all(c.stop_radius == 40 and c.max_steps == 100 and c.seed == 9 for c in candidates)


def test_gallery_index_is_enough_to_regrow_each_candidate(small_config, tmp_path):
    base = replace(small_config, stop_radius=25, domain_radius=40, sigma=1e-4, seed=8)
    candidates = perturbed_candidates(base, count=3, spread=0.1, seed=1)
    sheet_path = grow_gallery(candidates, tmp_path / "gallery", thumbnail_size=96, columns=2)

    with Image.open(sheet_path) as sheet:
        assert sheet.width > 2 * 96 and sheet.height > 2 * 96
    index = json.loads((tmp_path / "gallery" / "index.json").read_text(encoding="utf-8"))
    assert [entry["recipe"]["name"] for entry in index] == [c.name for c in candidates]
    for entry, candidate in zip(index, candidates, strict=True):
        assert set(entry["morphology"]) == {
            "steps",
            "tip_radius",
            "sites",
            "fill_fraction",
            "edge_fraction",
            "asymmetry",
        }
        regrown_config = growth_config(recipe_from_dict(entry["recipe"]))
        assert regrown_config == candidate
        saved = load_result(tmp_path / "gallery" / "crystals" / f"{candidate.name}.npz")
        regrown = grow_crystal(regrown_config)
        assert np.array_equal(regrown.crystal_mass, saved.fields["crystal_mass"])
        assert entry["morphology"]["steps"] == regrown.steps == saved.duration


def test_gallery_reports_progress_through_its_callback_and_the_log(
    small_config, tmp_path, capsys, caplog
):
    base = replace(small_config, stop_radius=15, domain_radius=30)
    candidates = perturbed_candidates(base, count=2, spread=0.1, seed=2)
    reports = []
    with caplog.at_level(logging.INFO, logger="naturans.explore"):
        grow_gallery(candidates, tmp_path / "gallery", thumbnail_size=64, progress=reports.append)

    total = len(candidates)
    assert [(report.number, report.total) for report in reports] == [
        (number, total) for number in range(1, total + 1)
    ]
    for report, candidate in zip(reports, candidates, strict=True):
        assert report.config == candidate
        assert report.morphology == measure_morphology(grow_crystal(candidate))
        assert report.seconds >= 0.0
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == total
    assert messages[0].startswith(f"[1/{total}] {candidates[0].name}:")
    assert capsys.readouterr().out == ""


def test_screened_gallery_records_each_check_and_labels_it(tmp_path):
    from naturans.api import sweep
    from naturans.explore import screen_label, write_specimen_gallery
    from naturans.fabrication import get_process

    process = get_process("fdm-0.4mm")
    grown = sweep("fern-star", {"stop_radius": [100, 150]})
    write_specimen_gallery(
        grown.specimens, tmp_path, 2, grown.names, thumbnail_size=96, screen=(process, 90.0)
    )
    index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    checks = [entry["fabrication"] for entry in index]
    # the smaller crystal has wider branches at the same diameter
    assert [checked["passed"] for checked in checks] == [True, False]
    for specimen, checked in zip(grown.specimens, checks, strict=True):
        direct = specimen.check(process, 90.0)
        assert checked["thin_fraction"] == direct.thin_fraction
        assert checked["pieces"] == direct.pieces
    assert screen_label(grown.specimens[0].check(process, 90.0)) == (
        "fdm-0.4mm at 90 mm: can be made"
    )
    failed = grown.specimens[1].check(process, 90.0)
    assert screen_label(failed) == (
        f"fdm-0.4mm at 90 mm: {100 * failed.thin_fraction:.1f} % thin, {failed.pieces} pieces"
    )
