import dataclasses
import math

import numpy as np
import pytest
from pydantic import ValidationError
from shapely import Polygon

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
    smaller_lace = nat.api.with_changes(nat.get_preset("lace").recipe, stop_radius=120)
    found = nat.fit(smaller_lace, "fdm-0.4mm", 90.0, smallest_radius=90)
    assert not found.passed
    assert [radius for radius, _ in found.tried] == [120, 102]


@pytest.fixture(scope="module")
def fern():
    # at 60 mm, a crystal of radius 100 has spacings of 0.3 mm: too fine for FDM as it is
    return nat.grow("fern-star", stop_radius=100)


def test_thickening_makes_a_design_printable_and_reports_the_change(fern):
    part = fern.prepare("fdm-0.4mm", 60.0)
    assert not part.before.passed and part.after.passed
    (change,) = part.changes
    assert change.operation == "thicken" and change.area_added_mm2 > 0.0
    assert change.area_removed_mm2 == 0.0
    added = part.prepared.area_mm2 - part.original.area_mm2
    assert change.area_added_mm2 == pytest.approx(added, rel=1e-6)
    assert part.after.small_holes == 0
    report = part.report()
    assert report.startswith("Prepared for fdm-0.4mm at 60 mm from tip to tip.")
    assert "Before: cannot be made as it is" in report and report.endswith("After: can be made.")


def test_the_original_is_never_changed(fern):
    part = fern.prepare("fdm-0.4mm", 60.0, frame_mm=1.6, loop_hole_mm=3.0)
    fresh = fern.outline(60.0)
    assert part.original.geometry.equals(fresh.geometry)
    assert part.prepared.geometry.contains(part.original.geometry.buffer(-1e-6))


def test_pruning_removes_spurs_but_keeps_every_branch_attached(fern):
    part = fern.prepare("fdm-0.4mm", 60.0, prune_mm=2.0, thicken=None)
    (change,) = part.changes
    assert change.operation == "prune" and change.area_removed_mm2 > 0.0
    # removing only dead ends leaves the crystal in one piece
    assert len(part.prepared.geometry.geoms) == 1
    assert part.prepared.area_mm2 < part.original.area_mm2


def test_tapered_thickening_widens_older_parts_more(fern):
    from naturans.fabrication import _growth_time_at
    from naturans.render import growth_time

    shape = fern.outline(60.0)
    times = growth_time(fern.result)
    near_center = Polygon([(-0.2, -0.2), (0.2, -0.2), (0.2, 0.2), (-0.2, 0.2)])
    top = shape.geometry.bounds[3]
    near_tip = Polygon([(-0.2, top - 0.6), (0.2, top - 0.6), (0.2, top - 0.2), (-0.2, top - 0.2)])
    assert _growth_time_at(fern.result, times, shape, near_center) < 0.05
    assert _growth_time_at(fern.result, times, shape, near_tip) > 0.95
    tapered = fern.prepare("fdm-0.4mm", 60.0, thicken="tapered")
    assert tapered.after.passed and "more for older parts" in tapered.changes[0].description


def test_frame_and_loop_are_added_where_stated(fern):
    part = fern.prepare("fdm-0.4mm", 60.0, frame_mm=1.6, loop_hole_mm=3.0)
    assert [change.operation for change in part.changes] == ["thicken", "frame", "loop"]
    left, bottom, right, top = part.prepared.geometry.bounds
    # the ring passes through the thickened tips, a little beyond the original 30 mm, so no
    # tip pokes out of it; the loop sits on top of the ring
    reach = -bottom
    assert 30.0 <= reach < 30.0 + 0.8
    assert right == pytest.approx(reach, rel=1e-3) and -left == pytest.approx(reach, rel=1e-3)
    assert top == pytest.approx(reach + 3.0 + 2 * 0.8, rel=1e-3)
    assert len(part.prepared.geometry.geoms) == 1
    holes = [hole for polygon in part.prepared.geometry.geoms for hole in polygon.interiors]
    assert any(Polygon(hole).area == pytest.approx(math.pi * 1.5**2, rel=0.02) for hole in holes)


def test_prepared_parts_save_with_their_record_and_a_comparison(fern, tmp_path):
    from PIL import Image

    from naturans.geometry import read_svg_metadata

    part = fern.prepare("fdm-0.4mm", 60.0, loop_hole_mm=3.0)
    _, record = read_svg_metadata(part.save(tmp_path / "fern.svg"))
    assert record["operation"] == "prepare"
    assert record["changes"] == [change.description for change in part.changes]
    assert record["input_provenance"]["outline"]["operation"] == "outline"
    image = np.asarray(Image.open(part.save_comparison(tmp_path / "fern.png", size=300)))
    red = (image[..., 0] == 214) & (image[..., 1] == 39)
    gray = (image[..., 0] == 200) & (image[..., 1] == 200)
    assert red.any() and gray.any()


def test_a_design_that_already_passes_is_not_thickened():
    found = nat.fit("fern-star", "fdm-0.4mm", 90.0)
    part = found.specimen.prepare("fdm-0.4mm", 90.0, loop_hole_mm=3.0)
    assert part.before.passed and part.after.passed
    assert [change.operation for change in part.changes] == ["loop"]


@pytest.fixture(scope="module")
def ornament_recipe():
    from naturans.recipe import Fabrication, ReliefSettings

    base = nat.api.with_changes(nat.get_preset("fern-star").recipe, stop_radius=100)
    section = Fabrication(
        process="fdm-0.4mm",
        diameter_mm=60.0,
        frame_mm=1.6,
        loop_hole_mm=3.0,
        thickness_mm=1.2,
        relief=ReliefSettings(age_mm=0.8, ridges_mm=0.4),
    )
    return dataclasses.replace(base, fabrication=section)


def test_fabricate_makes_what_the_section_asks_for(ornament_recipe):
    specimen = nat.grow(ornament_recipe)
    part = specimen.fabricate()
    expected = specimen.prepare("fdm-0.4mm", 60.0, frame_mm=1.6, loop_hole_mm=3.0)
    assert part.report() == expected.report()
    solid = part.solid()
    assert solid.vertices[:, 2].max() <= 1.2 + 0.8 + 0.4 + 1e-5
    explicit = expected.relief(1.2, age_mm=0.8, ridges_mm=0.4)
    np.testing.assert_array_equal(solid.vertices, explicit.vertices)


def test_part_files_carry_the_recipe_that_makes_them_again(ornament_recipe, tmp_path):
    import tomllib

    from naturans.geometry import read_svg_metadata
    from naturans.mesh import read_3mf_metadata
    from naturans.recipe import recipe_from_dict

    part = nat.fabricate(ornament_recipe)
    for suffix in (".svg", ".3mf"):
        first = part.save(tmp_path / f"first{suffix}")
        if suffix == ".svg":
            recipe_text, _ = read_svg_metadata(first)
        else:
            recipe_text, _ = read_3mf_metadata(first)
        carried = recipe_from_dict(tomllib.loads(recipe_text))
        assert carried == ornament_recipe
        again = nat.fabricate(carried).save(tmp_path / f"again{suffix}")
        assert again.read_bytes() == first.read_bytes()


def test_printed_parts_need_a_thickness(ornament_recipe, tmp_path):
    from naturans.recipe import Fabrication

    section = Fabrication(process="fdm-0.4mm", diameter_mm=60.0)
    part = nat.grow(ornament_recipe).fabricate(section)
    assert part.save(tmp_path / "outline.svg").is_file()
    with pytest.raises(ValueError, match="needs its thickness"):
        part.save(tmp_path / "part.3mf")
    without = dataclasses.replace(ornament_recipe, fabrication=None)
    with pytest.raises(ValueError, match="no fabrication section"):
        nat.grow(without).fabricate()
