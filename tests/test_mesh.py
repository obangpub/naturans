import struct
import tomllib
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import replace

import numpy as np
import pytest
import trimesh

import naturans as nat
from naturans.geometry import outline
from naturans.lattice import hex_distance
from naturans.mesh import CORE_NAMESPACE, check_mesh, extrude, read_3mf_metadata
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
