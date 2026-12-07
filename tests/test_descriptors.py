import dataclasses
import json
from dataclasses import replace

import numpy as np
import pytest

import naturans as nat
from naturans import cache
from naturans.descriptors import Descriptors, describe
from naturans.lattice import hex_distance
from naturans.recipe import growth_config, recipe_from_dict
from naturans.results import FieldInfo, FieldResult, HexagonalLattice, result_hash


@pytest.fixture(scope="module")
def plate():
    return nat.grow("fig02-sectored-plate", stop_radius=60).result


@pytest.fixture(scope="module")
def dendrite():
    return nat.grow("lace", stop_radius=60).result


def _shape(occupied: np.ndarray, extent: float) -> FieldResult:
    """A result holding only an occupancy field, for checking the geometry of the measures."""
    radius = (occupied.shape[0] - 3) // 2
    return FieldResult(
        lattice=HexagonalLattice(radius),
        fields={"inside": occupied},
        info={"inside": FieldInfo("occupancy", "", "sites inside the shape")},
        roles={"occupancy": "inside"},
        extent=extent,
        duration=0,
        model={"id": "shape", "version": "1"},
        recipe={"name": "shape"},
    )


def _hexagon(radius: int, domain: int = 40) -> np.ndarray:
    size = 2 * domain + 3
    offsets = np.arange(size) - size // 2
    distance = np.vectorize(hex_distance)(offsets[:, None], offsets[None, :])
    return distance <= radius


def test_plates_are_faceted_compact_and_wide_and_dendrites_are_not(plate, dendrite):
    flat, branched = describe(plate), describe(dendrite)
    assert flat.faceting > 0.8 > branched.faceting
    assert flat.fill_fraction > 0.9 > 0.3 > branched.fill_fraction
    assert branched.boundary_dimension > flat.boundary_dimension + 0.2
    assert flat.thin_width > 5 * branched.thin_width
    assert flat.median_width > 5 * branched.median_width
    assert flat.extent == 60 and branched.duration == dendrite.duration


def test_a_filled_hexagon_measures_as_one(tmp_path):
    hexagon = describe(_shape(_hexagon(30), 30.0))
    assert hexagon.fill_fraction == 1.0
    assert hexagon.faceting > 0.95
    assert hexagon.boundary_dimension == pytest.approx(1.0, abs=0.08)
    assert hexagon.arm_disagreement < 1e-12
    assert hexagon.holes == 0 and hexagon.hole_fraction == 0.0
    # the inscribed circle of a hexagon of radius 30 sites is about 52 sites across
    assert hexagon.median_width == pytest.approx(30 * np.sqrt(3), rel=0.15)
    assert hexagon.relief is None


def test_enclosed_holes_are_counted_with_their_area():
    ring = _hexagon(30) & ~_hexagon(10)
    measured = describe(_shape(ring, 30.0))
    assert measured.holes == 1
    # the hole is the hexagon of radius 10 inside the hexagon of radius 30
    sites = lambda radius: 3 * radius * (radius + 1) + 1  # noqa: E731
    assert measured.hole_fraction == pytest.approx(sites(10) / sites(30), rel=0.15)


def test_noise_shows_as_arm_disagreement_and_symmetry_as_none(dendrite):
    assert describe(dendrite).arm_disagreement < 1e-12
    noisy = describe(nat.grow("wild-fern", stop_radius=100).result)
    assert noisy.arm_disagreement > 1e-4


def test_descriptors_read_roles_not_field_names(dendrite):
    names = {"attached": "inside", "crystal_mass": "ice"}
    renamed = replace(
        dendrite,
        fields={names.get(k, k): v for k, v in dendrite.fields.items()},
        info={names.get(k, k): v for k, v in dendrite.info.items()},
        roles={role: names.get(name, name) for role, name in dendrite.roles.items()},
    )
    assert describe(renamed) == describe(dendrite)
    assert set(dataclasses.asdict(describe(dendrite))) == {
        field.name for field in dataclasses.fields(Descriptors)
    }


def test_sweeps_grow_every_combination_in_order():
    swept = nat.sweep("fern-star", {"beta": [1.3, 1.5], "mu": [0.03, 0.06, 0.09]}, stop_radius=30)
    assert swept.names == ("beta", "mu")
    assert swept.values == ((1.3, 1.5), (0.03, 0.06, 0.09))
    assert len(swept.specimens) == 6
    for i, beta in enumerate(swept.values[0]):
        for j, mu in enumerate(swept.values[1]):
            parameters = swept.at(i, j).recipe.model.parameters
            assert (parameters.beta, parameters.mu) == (beta, mu)
            assert swept.at(i, j).name == f"fern-star-beta{beta:g}-mu{mu:g}"
    assert swept.at(1, 2) is swept.specimens[5]


def test_seed_and_size_can_be_swept():
    seeds = nat.sweep("wild-fern", {"seed": [1, 2]}, stop_radius=30)
    assert [item.recipe.model.seed for item in seeds.specimens] == [1, 2]
    assert result_hash(seeds.specimens[0].result) != result_hash(seeds.specimens[1].result)
    sizes = nat.sweep("fern-star", {"stop_radius": [20, 30]})
    assert [item.result.extent for item in sizes.specimens] == [20, 30]


def test_sweeps_reject_unknown_or_too_many_parameters():
    with pytest.raises(ValueError, match="cannot sweep colour"):
        nat.sweep("fern-star", {"colour": [1, 2]})
    with pytest.raises(ValueError, match="one or two"):
        nat.sweep("fern-star", {"beta": [1.4], "mu": [0.1], "rho": [0.6]})


def test_repeated_sweeps_come_from_the_cache(monkeypatch):
    nat.sweep("fern-star", {"beta": [1.3, 1.4]}, stop_radius=25)

    def fail(*args, **kwargs):
        raise AssertionError("regrew a swept crystal")

    monkeypatch.setattr(cache, "grow_crystal", fail)
    nat.sweep("fern-star", {"beta": [1.3, 1.4]}, stop_radius=25)


def test_sweep_gallery_holds_results_sheet_and_an_index_that_regrows_them(tmp_path):
    from naturans.explore import write_specimen_gallery

    swept = nat.sweep("fern-star", {"beta": [1.3, 1.5]}, stop_radius=25)
    sheet = write_specimen_gallery(swept.specimens, tmp_path, columns=2, shown=swept.names)
    assert sheet.is_file()
    index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert len(index) == 2
    for entry, specimen in zip(index, swept.specimens, strict=True):
        assert entry["descriptors"] == dataclasses.asdict(describe(specimen.result))
        assert (tmp_path / "results" / f"{specimen.name}.npz").is_file()
        regrown = nat.grow(recipe_from_dict(entry["recipe"]), cache=False)
        assert result_hash(regrown.result) == result_hash(specimen.result)
        assert growth_config(regrown.recipe) == growth_config(specimen.recipe)


# the values that docs/exploration.md quotes, for presets grown to a tip radius of 100 sites:
# faceting, thin width, median width, boundary dimension, fill fraction
QUOTED = {
    "fig02-sectored-plate": (0.92, 87.5, 145.3, 1.01, 0.97),
    "fig02-stellar-dendrite": (0.55, 11.6, 24.6, 1.15, 0.44),
    "needle-star": (0.79, 8.8, 11.9, 1.19, 0.23),
    "wild-fern": (0.44, 5.9, 16.5, 1.33, 0.47),
    "fern-star": (0.26, 2.4, 12.4, 1.39, 0.37),
    "lace": (0.43, 1.3, 5.7, 1.39, 0.19),
}


@pytest.mark.parametrize("preset_id", list(QUOTED))
def test_measures_quoted_in_the_documentation(preset_id):
    measured = describe(nat.grow(preset_id, stop_radius=100).result)
    faceting, thin, median, dimension, fill = QUOTED[preset_id]
    assert measured.faceting == pytest.approx(faceting, abs=0.005)
    assert measured.thin_width == pytest.approx(thin, abs=0.05)
    assert measured.median_width == pytest.approx(median, abs=0.05)
    assert measured.boundary_dimension == pytest.approx(dimension, abs=0.005)
    assert measured.fill_fraction == pytest.approx(fill, abs=0.005)
