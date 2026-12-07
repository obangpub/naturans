import dataclasses

import numpy as np
import pytest
from pydantic import ValidationError

import naturans as nat
from naturans.fabrication import Process, check, get_process, processes
from naturans.geometry import outline
from naturans.lattice import hex_distance
from naturans.results import FieldInfo, FieldResult, HexagonalLattice


def _shape(occupied: np.ndarray, extent: float) -> FieldResult:
    """A result holding only an occupancy field, for checking the geometry of the checks."""
    return FieldResult(
        lattice=HexagonalLattice((occupied.shape[0] - 3) // 2),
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
    return np.vectorize(hex_distance)(offsets[:, None], offsets[None, :]) <= radius


def test_profiles_ship_with_their_sources():
    ids = [process.id for process in processes()]
    assert ids == ["fdm-0.4mm", "fdm-0.6mm", "laser-plywood-3mm", "resin-msla"]
    fdm = get_process("fdm-0.4mm")
    assert (fdm.min_feature_mm, fdm.min_hole_mm, fdm.layer_height_mm) == (0.8, 1.0, 0.2)
    assert fdm.build_area_mm == (250.0, 210.0) and fdm.formats[0] == "3mf"
    plywood = get_process("laser-plywood-3mm")
    assert plywood.min_feature_mm == plywood.thickness_mm == 3.0
    # a profile without a smallest hole uses its narrowest feature
    assert plywood.min_hole_mm is None and plywood.smallest_hole_mm == 3.0
    for process in processes():
        assert process.note and process.title
    with pytest.raises(KeyError, match="known processes: fdm-0.4mm"):
        get_process("cnc")


def test_profiles_are_validated():
    base = dataclasses.asdict(get_process("resin-msla"))
    with pytest.raises(ValidationError):
        Process(**{**base, "min_feature_mm": 0.0})
    with pytest.raises(ValidationError):
        Process(**{**base, "kind": "sculpting"})
    with pytest.raises(ValidationError):
        Process(**{**base, "nozzle": 0.4})


def test_a_sturdy_shape_passes_and_reports_its_margins():
    hexagon = outline(_shape(_hexagon(20), 20.0), 60.0)
    result = check(hexagon, get_process("fdm-0.4mm"))
    assert result.passed and result.findings == ()
    assert result.pieces == 1 and result.small_holes == 0 and result.fits is True
    # only the six corners are rounded off
    assert 0.0 < result.thin_fraction < 0.001
    assert result.diameter_mm == pytest.approx(60.0)


def test_a_delicate_crystal_fails_and_says_why():
    lace = nat.grow("lace", stop_radius=120).outline(90.0)
    result = check(lace, get_process("fdm-0.4mm"))
    assert not result.passed
    assert result.pieces > 1 and result.thin_fraction > 0.02
    assert any("narrower than 0.8 mm" in finding for finding in result.findings)
    assert any("falls into" in finding for finding in result.findings)
    # the same crystal passes for a finer process
    assert check(lace, get_process("resin-msla")).pieces < result.pieces


def test_small_holes_and_the_build_area_are_checked():
    # a hole of 7 sites, about 2 spacings across: 2 mm at 41 mm, but 0.5 mm at 10 mm
    ring = _hexagon(20) & ~_hexagon(1)
    assert check(outline(_shape(ring, 20.0), 41.0), get_process("fdm-0.4mm")).small_holes == 0
    small_hole = check(outline(_shape(ring, 20.0), 10.0), get_process("fdm-0.4mm"))
    assert small_hole.small_holes == 1 and not small_hole.passed
    assert any("holes are narrower" in finding for finding in small_hole.findings)

    too_big = check(outline(_shape(_hexagon(20), 20.0), 300.0), get_process("fdm-0.4mm"))
    assert too_big.fits is False and not too_big.passed
    no_area = check(outline(_shape(_hexagon(20), 20.0), 300.0), get_process("resin-msla"))
    assert no_area.fits is None


def test_the_tolerance_for_narrow_area_can_be_changed():
    fern = nat.grow("fern-star", stop_radius=122)
    assert fern.check("fdm-0.4mm", 90.0).passed
    assert not fern.check("fdm-0.4mm", 90.0, thin_tolerance=0.005).passed


def test_fit_shrinks_the_crystal_until_the_process_can_make_it():
    found = nat.fit("fern-star", "fdm-0.4mm", 90.0)
    radii = [radius for radius, _ in found.tried]
    assert radii[0] == 200 and radii == sorted(radii, reverse=True)
    assert found.passed and all(not result.passed for _, result in found.tried[:-1])
    assert found.specimen.recipe.model.numerics.stop_radius == radii[-1]
    assert found.check == found.tried[-1][1]


def test_fit_reports_failure_when_no_size_down_to_the_limit_works():
    found = nat.fit("lace", "fdm-0.4mm", 90.0, smallest_radius=120)
    assert not found.passed
    assert [radius for radius, _ in found.tried] == [200, 170, 144, 122]
