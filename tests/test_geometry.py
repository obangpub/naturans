import math
import tomllib
import xml.etree.ElementTree as ElementTree

import numpy as np
import pytest
from shapely import affinity

import naturans as nat
from naturans.geometry import SVG_UNITS_PER_MM, outline, read_svg_metadata
from naturans.lattice import hex_distance
from naturans.recipe import recipe_from_dict
from naturans.results import FieldInfo, FieldResult, HexagonalLattice, result_hash

CELL = math.sqrt(3.0) / 2.0  # area of one hexagonal cell, in square lattice spacings


def _expected_area(sites: int, pieces: int, holes: int) -> float:
    """Area enclosed by the outline, in square lattice spacings.

    The outline runs through the midpoints of the bonds that cross it, so it cuts a little off
    each convex corner of the cells and adds a little at each concave one; the net is a quarter
    cell for every piece, less a quarter cell for every hole.
    """
    return (sites - (pieces - holes) / 4.0) * CELL


@pytest.fixture(scope="module")
def specimen():
    return nat.grow("lace", stop_radius=60)


def _shape(occupied: np.ndarray, extent: float) -> FieldResult:
    """A result holding only an occupancy field, for checking the geometry of the outline."""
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


def test_outline_has_the_requested_size_and_one_branch_up(specimen):
    shape = specimen.outline(90.0)
    width, height = shape.size_mm
    assert height == pytest.approx(90.0, abs=1e-9)
    assert width == pytest.approx(90.0 * math.cos(math.radians(30.0)), abs=1e-9)
    assert shape.spacing_mm == pytest.approx(90.0 / (2 * specimen.result.extent + 1))
    left, bottom, right, top = shape.geometry.bounds
    assert top == pytest.approx(-bottom) and right == pytest.approx(-left)


def test_outline_keeps_the_area_and_symmetry_of_the_crystal(specimen):
    shape = specimen.outline(90.0)
    sites = int(specimen.result.role("occupancy").sum())
    assert shape.geometry.is_valid
    expected = _expected_area(sites, 1, 0) * shape.spacing_mm**2
    assert shape.area_mm2 == pytest.approx(expected, rel=1e-12)
    for angle in (60.0, 120.0, 180.0):
        rotated = affinity.rotate(shape.geometry, angle, origin=(0.0, 0.0))
        assert shape.geometry.symmetric_difference(rotated).area < 1e-9 * shape.area_mm2
    mirrored = affinity.scale(shape.geometry, -1.0, 1.0, origin=(0.0, 0.0))
    assert shape.geometry.symmetric_difference(mirrored).area < 1e-9 * shape.area_mm2


def test_a_filled_hexagon_outlines_as_one_hexagon():
    shape = outline(_shape(_hexagon(20), 20.0), 41.0)
    (polygon,) = shape.geometry.geoms
    assert len(polygon.exterior.coords) - 1 == 6
    assert len(polygon.interiors) == 0
    assert shape.spacing_mm == 1.0
    assert shape.area_mm2 == pytest.approx(_expected_area(3 * 20 * 21 + 1, 1, 0), rel=1e-12)


def test_enclosed_holes_become_interior_rings():
    ring = _hexagon(20) & ~_hexagon(8)
    shape = outline(_shape(ring, 20.0), 41.0)
    (polygon,) = shape.geometry.geoms
    assert len(polygon.interiors) == 1
    sites = (3 * 20 * 21 + 1) - (3 * 8 * 9 + 1)
    assert shape.area_mm2 == pytest.approx(_expected_area(sites, 1, 1), rel=1e-12)


def test_outline_rejects_bad_input(specimen):
    with pytest.raises(ValueError, match="positive"):
        specimen.outline(0.0)
    empty = _shape(np.zeros((83, 83), dtype=bool), 0.0)
    with pytest.raises(ValueError, match="no occupied sites"):
        outline(empty, 10.0)


def test_svg_is_sized_in_millimeters_and_carries_the_recipe(specimen, tmp_path):
    shape = specimen.outline(90.0)
    path = shape.save(tmp_path / "lace.svg")
    root = ElementTree.parse(path).getroot()
    width_mm = float(root.get("width").removesuffix("mm"))
    height_mm = float(root.get("height").removesuffix("mm"))
    assert height_mm == pytest.approx(94.0, abs=1e-3)
    view = [float(value) for value in root.get("viewBox").split()]
    assert view[2] == pytest.approx(width_mm * SVG_UNITS_PER_MM, abs=1e-2)
    (drawn,) = root.iter("{http://www.w3.org/2000/svg}path")
    assert drawn.get("stroke") == "#FF0000" and drawn.get("fill") == "none"
    rings = sum(1 + len(polygon.interiors) for polygon in shape.geometry.geoms)
    assert drawn.get("d").count("M") == rings

    recipe_text, record = read_svg_metadata(path)
    recipe = recipe_from_dict(tomllib.loads(recipe_text))
    assert result_hash(nat.grow(recipe).result) == result_hash(specimen.result)
    assert record["operation"] == "outline"
    assert record["inputs"] == {"result": result_hash(specimen.result)}
    assert record["input_provenance"]["result"]["operation"] == "grow"


def test_dxf_holds_every_ring_in_millimeters_with_a_recipe_sidecar(tmp_path):
    import ezdxf
    from shapely import Polygon

    from naturans.geometry import DXF_CUT_LAYER, sidecar_path
    from naturans.recipe import load_recipe

    specimen = nat.grow("fern-star", stop_radius=100)
    shape = specimen.prepare("fdm-0.4mm", 60.0, loop_hole_mm=3.0).prepared
    path = shape.save(tmp_path / "part.dxf")
    document = ezdxf.readfile(path)
    assert document.units == ezdxf.units.MM
    assert not document.audit().has_errors
    rings = list(document.modelspace())
    assert all(ring.dxftype() == "LWPOLYLINE" and ring.closed for ring in rings)
    assert {ring.dxf.layer for ring in rings} == {DXF_CUT_LAYER}
    expected = sum(1 + len(polygon.interiors) for polygon in shape.geometry.geoms)
    assert len(rings) == expected
    # outer rings minus holes: the loop has one hole, so the area must come out exactly
    areas = sorted((Polygon(ring.get_points("xy")).area for ring in rings), reverse=True)
    assert areas[0] - sum(areas[1:]) == pytest.approx(shape.area_mm2, rel=1e-9)

    recipe = load_recipe(sidecar_path(path))
    assert result_hash(nat.grow(recipe).result) == result_hash(specimen.result)
    assert "# provenance:" in sidecar_path(path).read_text(encoding="utf-8")
    with pytest.raises(ValueError, match=".svg or .dxf"):
        shape.save(tmp_path / "part.pdf")
