import math
import struct
import tomllib
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import replace

import numpy as np
import pytest
import shapely
import trimesh

import naturans as nat
from naturans.geometry import outline
from naturans.lattice import Viewport, hex_distance, resample_to_image
from naturans.mesh import (
    CORE_NAMESPACE,
    age_heights,
    check_mesh,
    extrude,
    read_3mf_metadata,
    ridge_heights,
)
from naturans.provenance import content_hash
from naturans.recipe import recipe_from_dict
from naturans.results import FieldInfo, FieldResult, HexagonalLattice, result_hash

# manifold3d keeps vertex positions in single precision
TOLERANCE = 1e-5


@pytest.fixture(scope="module")
def specimen():
    return nat.grow("fern-star", stop_radius=100)


@pytest.fixture(scope="module")
def part(specimen):
    return specimen.prepare("fdm-0.4mm", 60.0, loop_hole_mm=3.0)


def _shape(occupied: np.ndarray, extent: float) -> FieldResult:
    """A result holding only an occupancy field, for checking the geometry of meshes."""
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


def test_extruded_outline_is_closed_with_the_area_times_the_thickness():
    ring = outline(_shape(_hexagon(20) & ~_hexagon(8), 20.0), 41.0)
    mesh = extrude(ring, 3.0)
    measured = check_mesh(mesh)
    assert measured.closed
    assert measured.volume_mm3 == pytest.approx(ring.area_mm2 * 3.0, rel=TOLERANCE)
    width, height = ring.size_mm
    assert measured.size_mm == pytest.approx((width, height, 3.0), rel=TOLERANCE)
    assert mesh.vertices[:, 2].min() == pytest.approx(0.0, abs=TOLERANCE)
    # a ring with one hole: genus 1, so the Euler characteristic of its surface is 0
    surface = trimesh.Trimesh(mesh.vertices, mesh.faces, process=False)
    assert surface.euler_number == 0


def test_prepared_part_extrudes_to_a_closed_part_of_the_right_size(part):
    mesh = part.mesh(2.4)
    measured = check_mesh(mesh)
    assert measured.closed
    assert measured.volume_mm3 == pytest.approx(part.prepared.area_mm2 * 2.4, rel=TOLERANCE)
    width, height = part.prepared.size_mm
    assert measured.size_mm == pytest.approx((width, height, 2.4), rel=TOLERANCE)


@pytest.mark.parametrize("suffix", [".stl", ".3mf"])
def test_saved_meshes_read_back_closed_in_an_independent_reader(part, tmp_path, suffix):
    mesh = part.mesh(2.4)
    path = mesh.save(tmp_path / f"part{suffix}")
    loaded = trimesh.load(path, force="mesh")
    assert loaded.is_watertight and loaded.is_winding_consistent
    assert loaded.volume == pytest.approx(check_mesh(mesh).volume_mm3, rel=TOLERANCE)
    assert loaded.extents == pytest.approx(check_mesh(mesh).size_mm, rel=TOLERANCE)
    # the same part always gives the same file
    assert mesh.save(tmp_path / f"again{suffix}").read_bytes() == path.read_bytes()


def test_stl_header_and_triangle_count(part, tmp_path):
    mesh = part.mesh(2.4)
    data = mesh.save(tmp_path / "part.stl").read_bytes()
    assert data[:5] != b"solid"  # a binary STL must not look like an ASCII one
    (count,) = struct.unpack("<I", data[80:84])
    assert count == len(mesh.faces) and len(data) == 84 + 50 * count


def test_3mf_holds_units_and_the_recipe_that_regrows_the_crystal(part, specimen, tmp_path):
    path = part.mesh(2.4).save(tmp_path / "part.3mf")
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"}
        model = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
    assert model.get("unit") == "millimeter"
    assert model.find(f"{{{CORE_NAMESPACE}}}build/{{{CORE_NAMESPACE}}}item") is not None

    recipe_text, record = read_3mf_metadata(path)
    regrown = nat.grow(recipe_from_dict(tomllib.loads(recipe_text)))
    assert result_hash(regrown.result) == result_hash(specimen.result)
    # extrude, then prepare, then outline, then grow
    assert record["operation"] == "extrude"
    prepared = record["input_provenance"]["shape"]
    assert prepared["operation"] == "prepare"
    assert prepared["input_provenance"]["outline"]["operation"] == "outline"
    assert (
        prepared["input_provenance"]["outline"]["input_provenance"]["result"]["operation"] == "grow"
    )


def test_broken_meshes_are_refused(part, tmp_path):
    mesh = part.mesh(2.4)
    broken = replace(mesh, faces=mesh.faces[1:])
    assert not check_mesh(broken).closed
    with pytest.raises(ValueError, match="not closed"):
        broken.save(tmp_path / "broken.stl")
    with pytest.raises(ValueError, match=".stl or .3mf"):
        mesh.save(tmp_path / "part.obj")
    with pytest.raises(ValueError, match="positive"):
        extrude(part.prepared, 0.0)


def _integrated_volume(part, base, age_mm, ridges_mm, age, power, step=0.05):
    """Volume of a relief by summing its heights over a fine grid inside the outline."""
    shape = part.prepared
    reach = max(abs(bound) for bound in shape.geometry.bounds)
    size = 2 * math.ceil(reach / step) + 1
    viewport = Viewport.centered(size, step / shape.spacing_mm, rotation=math.pi / 2.0)
    rise = age_mm * age_heights(part.result, age, power) + ridges_mm * ridge_heights(part.result)
    heights = base + resample_to_image(rise, viewport)
    centers = (np.arange(size) - (size - 1) / 2.0) * step
    x, y = np.meshgrid(centers, -centers)
    return float(heights[shapely.contains_xy(shape.geometry, x, y)].sum()) * step**2


@pytest.mark.parametrize(
    ("age_mm", "ridges_mm", "age", "power"),
    [(0.6, 0.6, "steps", 1.0), (1.2, 0.0, "fraction_grown", 2.0), (0.0, 1.2, "steps", 1.0)],
)
def test_relief_is_closed_and_holds_the_volume_under_its_surface(
    part, age_mm, ridges_mm, age, power
):
    mesh = part.relief(1.2, age_mm=age_mm, ridges_mm=ridges_mm, age=age, age_power=power)
    measured = check_mesh(mesh)
    assert measured.closed and measured.shared_positions == 0
    area = part.prepared.area_mm2
    assert area * 1.2 < measured.volume_mm3 < area * 2.4
    expected = _integrated_volume(part, 1.2, age_mm, ridges_mm, age, power)
    assert measured.volume_mm3 == pytest.approx(expected, rel=0.01)
    width, height = part.prepared.size_mm
    assert measured.size_mm[:2] == pytest.approx((width, height), rel=TOLERANCE)
    assert mesh.vertices[:, 2].min() == pytest.approx(0.0, abs=TOLERANCE)
    assert mesh.vertices[:, 2].max() <= 1.2 + age_mm + ridges_mm + TOLERANCE


def test_age_relief_is_highest_at_the_center_and_flat_on_the_loop(part):
    mesh = part.relief(1.2, age_mm=1.2, ridges_mm=0.0)
    vertices = mesh.vertices
    near_center = np.hypot(vertices[:, 0], vertices[:, 1]) < 0.5
    # the first site is the oldest, but the grid samples between sites, just short of it
    assert 2.35 < vertices[near_center, 2].max() <= 2.4 + TOLERANCE
    # the loop sits above the top tip, where there is no crystal
    on_loop = vertices[:, 1] > part.original.geometry.bounds[3] + 0.5
    assert on_loop.any() and vertices[on_loop, 2].max() == pytest.approx(1.2, abs=TOLERANCE)


def test_the_default_relief_slopes_from_center_to_tips_with_full_height_ridges(part):
    """Measured from zero, the crystal mass raised nearly the whole crystal to a plateau at
    80 % of the rise, with low ridges on top and no shape from center to tip."""
    occupied = part.result.role("occupancy")
    ridges = ridge_heights(part.result)[occupied]
    # the ridges use their whole height
    assert (ridges < 0.3).mean() > 0.05 and (ridges > 0.9).mean() > 0.05
    assert ridges.min() == 0.0 and ridges.max() == 1.0
    # with the default rise from age, the inner third is clearly higher than the outer third
    rise = 0.6 * age_heights(part.result) + 0.6 * ridge_heights(part.result)
    size = occupied.shape[0]
    offsets = np.arange(size) - size // 2
    distance = np.vectorize(hex_distance)(offsets[:, None], offsets[None, :])
    reach = part.result.extent
    inner = occupied & (distance < reach / 3)
    outer = occupied & (distance > 2 * reach / 3)
    assert rise[inner].mean() > rise[outer].mean() + 0.2


def test_relief_saves_with_its_provenance(part, tmp_path):
    path = part.relief(1.2, age_mm=0.5, ridges_mm=0.3).save(tmp_path / "relief.3mf")
    loaded = trimesh.load(path, force="mesh")
    assert loaded.is_watertight and loaded.is_winding_consistent
    _, record = read_3mf_metadata(path)
    assert record["operation"] == "relief"
    parameters = {
        "base_mm": 1.2,
        "age_mm": 0.5,
        "ridges_mm": 0.3,
        "age": "steps",
        "age_power": 1.0,
        "resolution_mm": part.prepared.spacing_mm,
    }
    assert record["parameters_hash"] == content_hash(parameters)
    assert record["input_provenance"]["shape"]["operation"] == "prepare"


def test_relief_refuses_bad_values(part):
    with pytest.raises(ValueError, match="base_mm must be positive"):
        part.relief(0.0)
    with pytest.raises(ValueError, match="one must be positive"):
        part.relief(1.2, age_mm=0.0, ridges_mm=0.0)
    with pytest.raises(ValueError, match="must not be negative"):
        part.relief(1.2, age_mm=-0.5)
    with pytest.raises(ValueError, match="power of the age"):
        part.relief(1.2, age_power=0.0)
    with pytest.raises(ValueError, match="resolution_mm must be positive"):
        part.relief(1.2, resolution_mm=0.0)
    with pytest.raises(ValueError, match="unknown growth time scale"):
        age_heights(part.result, "years")


def test_meshes_with_vertices_at_one_position_are_refused(part, tmp_path):
    mesh = part.mesh(2.4)
    # a copy of one vertex, used by one corner of one triangle in place of the original: the
    # edges still pair up by index, but not by position, which is all an STL file keeps
    vertices = np.vstack([mesh.vertices, mesh.vertices[mesh.faces[0, 0]]])
    faces = mesh.faces.copy()
    faces[0, 0] = len(mesh.vertices)
    split = replace(mesh, vertices=vertices, faces=faces)
    measured = check_mesh(split)
    assert measured.shared_positions == 1 and not measured.closed
    with pytest.raises(ValueError, match="not closed"):
        split.save(tmp_path / "split.stl")


def test_stl_gets_a_recipe_sidecar_and_3mf_does_not(part, specimen, tmp_path):
    from naturans.geometry import sidecar_path
    from naturans.recipe import load_recipe

    stl = part.mesh(2.4).save(tmp_path / "part.stl")
    recipe = load_recipe(sidecar_path(stl))
    assert result_hash(nat.grow(recipe).result) == result_hash(specimen.result)
    three_mf = part.mesh(2.4).save(tmp_path / "part.3mf")
    assert not sidecar_path(three_mf).exists()
