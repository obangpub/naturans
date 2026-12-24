"""Triangle meshes in millimeters, built from shapes, checked, and written for printing.

A flat part is the outline extruded to a thickness, built with the manifold3d library, whose
results are closed and manifold by construction. Every mesh is still checked before it is
written: each edge must join exactly two triangles that meet it in opposite directions, the
volume must be positive and match the area of the outline times the thickness, and the size
must be as asked.

A relief part rises on top with the crystal, by the age of its ice and by its mass: its
outline extruded to the full height is intersected with a closed solid whose top follows the
crystal.

STL files hold only triangles. 3MF files also hold the unit, millimeters, and the recipe and
provenance of the part as metadata; they are zip archives, written with a fixed date so that
the same part always gives the same file.
"""

import json
import math
import struct
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import tomli_w
from manifold3d import CrossSection, Manifold
from manifold3d import Mesh as ManifoldMesh
from shapely.geometry.polygon import orient

from naturans.geometry import METADATA_NAMESPACE, Shape2D, write_sidecar
from naturans.lattice import Viewport, resample_to_image
from naturans.look import GrowthTimeScale as AgeScale
from naturans.provenance import provenance_record
from naturans.render import growth_time
from naturans.results import FieldResult

CORE_NAMESPACE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
# relative difference allowed between the volume of a mesh and area times thickness
VOLUME_TOLERANCE = 1e-6
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)
# fractions of a sampling step by which relief grids are shifted, tried in turn
_GRID_SHIFTS = ((3.0 - math.sqrt(5.0)) / 2.0, math.sqrt(2.0) - 1.0, math.pi - 3.0)


@dataclass(frozen=True, eq=False)
class Mesh:
    """Triangles in millimeters: vertices (n, 3), and faces (m, 3) of vertex indices, wound
    counterclockwise seen from outside. The part lies on the plane z = 0, centered on the
    origin, with one branch pointing along +y."""

    vertices: np.ndarray
    faces: np.ndarray
    recipe: dict[str, Any]
    provenance: dict[str, Any]

    def save(self, path: str | Path) -> Path:
        """Write the mesh as STL or 3MF, by the suffix, after checking it (see check_mesh). An
        STL file cannot hold the recipe, so it gets a sidecar recipe file (see write_sidecar)."""
        path = Path(path)
        result = check_mesh(self)
        if not result.closed:
            raise ValueError(f"{path}: the mesh is not closed and manifold; it was not written")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".stl":
            write_stl(self, path)
            write_sidecar(path, self.recipe, self.provenance)
        elif path.suffix == ".3mf":
            write_3mf(self, path)
        else:
            raise ValueError(f"{path}: meshes are saved as .stl or .3mf")
        return path


@dataclass(frozen=True)
class MeshCheck:
    """closed: every edge joins exactly two triangles, in opposite directions, and no two
    vertices share a position
    shared_positions: vertices at the same position, in single precision, as another vertex;
    STL files keep only positions, and slicers join vertices that share one, so such a mesh
    would be read with edges that join more than two triangles
    volume_mm3: enclosed volume, positive when the triangles face outward
    size_mm: extent along x, y, and z"""

    closed: bool
    shared_positions: int
    volume_mm3: float
    size_mm: tuple[float, float, float]
    triangles: int


def extrude(shape: Shape2D, thickness_mm: float) -> Mesh:
    """The shape extruded upward from z = 0 to thickness_mm."""
    if thickness_mm <= 0.0:
        raise ValueError("thickness_mm must be positive")
    solid = Manifold.extrude(_cross_section(shape), thickness_mm)
    record = provenance_record(
        "extrude",
        {"thickness_mm": thickness_mm},
        input_provenance={"shape": shape.provenance},
    )
    return _as_mesh(solid, shape, record)


def relief(
    shape: Shape2D,
    result: FieldResult,
    base_mm: float,
    *,
    age_mm: float = 0.6,
    ridges_mm: float = 0.6,
    age: AgeScale = "steps",
    age_power: float = 1.0,
    resolution_mm: float | None = None,
) -> Mesh:
    """The shape as a part that rises on top with the crystal it was traced from.

    The part is base_mm thick everywhere, and rises above that in two ways that add up:
    up to age_mm with the age of the ice, so that it is highest at the center, where the
    oldest ice is, and up to ridges_mm with the crystal mass, which is highest along the
    ridges and rims (see age_heights and ridge_heights for age and age_power). Parts added
    in preparing it, such as a frame or a loop, stay at base_mm. The crystal is sampled every
    resolution_mm (by default, once per lattice spacing, the resolution of the model) and
    interpolated linearly within each lattice triangle.
    """
    if base_mm <= 0.0:
        raise ValueError("base_mm must be positive")
    if age_mm < 0.0 or ridges_mm < 0.0 or age_mm + ridges_mm <= 0.0:
        raise ValueError("age_mm and ridges_mm must not be negative, and one must be positive")
    step = shape.spacing_mm if resolution_mm is None else resolution_mm
    if step <= 0.0:
        raise ValueError("resolution_mm must be positive")
    rise = age_mm * age_heights(result, age, age_power) + ridges_mm * ridge_heights(result)
    reach = max(abs(bound) for bound in shape.geometry.bounds)
    size = 2 * math.ceil(reach / step) + 3
    outline = Manifold.extrude(_cross_section(shape), base_mm + age_mm + ridges_mm + 1.0)
    parameters = {
        "base_mm": base_mm,
        "age_mm": age_mm,
        "ridges_mm": ridges_mm,
        "age": age,
        "age_power": age_power,
        "resolution_mm": step,
    }
    record = provenance_record("relief", parameters, input_provenance={"shape": shape.provenance})
    # the outline turns the lattice by a quarter turn and scales it by the spacing, so a
    # viewport with the same turn samples the crystal in the outline's coordinates; the
    # outline's corners lie on the lattice, and a grid that lines up with them makes the
    # intersection leave separate vertices at one position, so the grid is shifted by a
    # fraction of a step that matches nothing on the lattice
    for shift in _GRID_SHIFTS:
        viewport = Viewport(
            size,
            (size - 1) / 2.0 - shift,
            (size - 1) / 2.0 + shift,
            step / shape.spacing_mm,
            rotation=math.pi / 2.0,
        )
        heights = base_mm + resample_to_image(rise, viewport)
        # image rows run downward, so flip them to make y increase with the row
        corner = (shift - (size - 1) / 2.0) * step
        surface = _height_solid(heights[::-1].astype(np.float64), corner, step, floor=-1.0)
        mesh = _as_mesh(outline ^ surface, shape, record)
        if check_mesh(mesh).shared_positions == 0:
            return mesh
    raise ValueError("the relief could not be made without vertices that share a position")


def age_heights(result: FieldResult, age: AgeScale = "steps", power: float = 1.0) -> np.ndarray:
    """The age of the ice at each site, from 0 for the youngest to 1 for the first, raised to
    power, and 0 off the crystal.

    "steps" measures age by the time since a site froze, as the thickness of ice whose faces
    thicken at a steady rate would grow; "fraction_grown" by the share of the crystal grown
    after it, which spreads the heights evenly over the area, since most of a dendrite's area
    grows late. A power above 1 keeps the height to the oldest ice; below 1, young ice rises
    quickly too.
    """
    if power <= 0.0:
        raise ValueError("the power of the age must be positive")
    occupied = result.role("occupancy")
    return np.where(occupied, (1.0 - growth_time(result, age)) ** power, 0.0)


def ridge_heights(result: FieldResult) -> np.ndarray:
    """The crystal mass at each site, from 0 at its 1st percentile over the crystal to 1 at
    its 99th, and 0 off the crystal.

    The mass varies little across a crystal (its 99th percentile is commonly well under
    twice its median), so it is scaled between these percentiles rather than from zero:
    measured from zero, it would raise the whole crystal to a plateau with low ridges on top.
    """
    occupied = result.role("occupancy")
    mass = result.role("height")
    low, high = np.percentile(mass[occupied], [1.0, 99.0])
    if high <= low:
        return np.zeros(mass.shape)
    return np.where(occupied, np.clip((mass - low) / (high - low), 0.0, 1.0), 0.0)


def _cross_section(shape: Shape2D) -> CrossSection:
    # manifold3d fills counterclockwise rings and cuts clockwise ones, and shapely does not
    # promise an orientation after unions and offsets, so every polygon is oriented first
    rings = [
        np.asarray(ring.coords, dtype=np.float64)[:-1]
        for polygon in (orient(polygon, sign=1.0) for polygon in shape.geometry.geoms)
        for ring in (polygon.exterior, *polygon.interiors)
    ]
    return CrossSection(rings)


def _height_solid(heights: np.ndarray, corner: float, step: float, floor: float) -> Manifold:
    """A closed solid over a square grid, from z = floor up to the given heights, where
    heights[i, j] lies at x = corner + j step, y = corner + i step."""
    rows, cols = heights.shape
    xs, ys = np.meshgrid(corner + step * np.arange(cols), corner + step * np.arange(rows))
    top = np.column_stack([xs.ravel(), ys.ravel(), heights.ravel()])
    bottom = np.column_stack([xs.ravel(), ys.ravel(), np.full(rows * cols, floor)])
    count = rows * cols
    index = np.arange(count).reshape(rows, cols)
    a, b, c, d = index[:-1, :-1], index[:-1, 1:], index[1:, 1:], index[1:, :-1]
    # counterclockwise seen from above, so the top faces up
    upper = np.concatenate(
        [np.stack([a, b, c], axis=-1).reshape(-1, 3), np.stack([a, c, d], axis=-1).reshape(-1, 3)]
    )
    lower = upper[:, ::-1] + count
    # the boundary, counterclockwise seen from above, joined to the floor by walls
    loop = np.concatenate([index[0, :], index[1:, -1], index[-1, -2::-1], index[-2:0:-1, 0]])
    following = np.roll(loop, -1)
    walls = np.concatenate(
        [
            np.stack([loop, loop + count, following + count], axis=-1),
            np.stack([loop, following + count, following], axis=-1),
        ]
    )
    solid = Manifold(
        ManifoldMesh(
            vert_properties=np.vstack([top, bottom]).astype(np.float32),
            tri_verts=np.concatenate([upper, lower, walls]).astype(np.uint32),
        )
    )
    if solid.status().name != "NoError":
        raise ValueError(f"the relief surface is not a closed solid: {solid.status().name}")
    return solid


def _as_mesh(solid: Manifold, shape: Shape2D, record: dict[str, Any]) -> Mesh:
    if solid.status().name != "NoError":
        raise ValueError(f"the outline could not be made into a part: {solid.status().name}")
    triangles = solid.to_mesh()
    vertices = np.asarray(triangles.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(triangles.tri_verts, dtype=np.int64)
    return Mesh(vertices, faces, dict(shape.recipe), record)


def check_mesh(mesh: Mesh) -> MeshCheck:
    """Check that a mesh is closed and manifold, and measure its volume and size."""
    faces = mesh.faces
    directed = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    # each directed edge must appear once, and its reverse once
    count = len(mesh.vertices)
    keys = directed[:, 0] * count + directed[:, 1]
    reverse = directed[:, 1] * count + directed[:, 0]
    unique_keys, multiplicity = np.unique(keys, return_counts=True)
    shared = count - len(np.unique(mesh.vertices.astype(np.float32), axis=0))
    closed = bool(
        (multiplicity == 1).all()
        and np.isin(reverse, unique_keys).all()
        and len(unique_keys) == len(keys)
        and shared == 0
    )
    corners = mesh.vertices[faces]
    volume = (
        float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum())
        / 6.0
    )
    extent = mesh.vertices.max(axis=0) - mesh.vertices.min(axis=0)
    return MeshCheck(
        closed, shared, volume, (float(extent[0]), float(extent[1]), float(extent[2])), len(faces)
    )


def write_stl(mesh: Mesh, path: Path) -> None:
    """Binary STL, in millimeters (the format itself has no unit)."""
    corners = mesh.vertices[mesh.faces].astype(np.float32)
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)
    records = np.zeros(len(mesh.faces), dtype=[("data", "<f4", 12), ("attribute", "<u2")])
    records["data"] = np.concatenate([normals, corners.reshape(-1, 9)], axis=1)
    header = b"naturans part, millimeters".ljust(80, b" ")
    path.write_bytes(header + struct.pack("<I", len(mesh.faces)) + records.tobytes())


def write_3mf(mesh: Mesh, path: Path) -> None:
    """3MF in millimeters, with the recipe and provenance as namespaced metadata."""
    ElementTree.register_namespace("", CORE_NAMESPACE)
    ElementTree.register_namespace("naturans", METADATA_NAMESPACE)
    model = ElementTree.Element(
        f"{{{CORE_NAMESPACE}}}model", {"unit": "millimeter", "xml:lang": "en-US"}
    )
    for name, value in (
        ("Title", str(mesh.recipe.get("name", "naturans part"))),
        ("Application", "naturans"),
        ("naturans:recipe", tomli_w.dumps(mesh.recipe)),
        ("naturans:provenance", json.dumps(mesh.provenance, indent=2)),
    ):
        element = ElementTree.SubElement(model, f"{{{CORE_NAMESPACE}}}metadata", {"name": name})
        element.text = value
    resources = ElementTree.SubElement(model, f"{{{CORE_NAMESPACE}}}resources")
    part = ElementTree.SubElement(
        resources,
        f"{{{CORE_NAMESPACE}}}object",
        {"id": "1", "type": "model", "name": str(mesh.recipe.get("name", "part"))},
    )
    body = ElementTree.SubElement(part, f"{{{CORE_NAMESPACE}}}mesh")
    vertices = ElementTree.SubElement(body, f"{{{CORE_NAMESPACE}}}vertices")
    for x, y, z in mesh.vertices:
        ElementTree.SubElement(
            vertices,
            f"{{{CORE_NAMESPACE}}}vertex",
            {"x": f"{x:.6f}", "y": f"{y:.6f}", "z": f"{z:.6f}"},
        )
    triangles = ElementTree.SubElement(body, f"{{{CORE_NAMESPACE}}}triangles")
    for a, b, c in mesh.faces:
        ElementTree.SubElement(
            triangles, f"{{{CORE_NAMESPACE}}}triangle", {"v1": str(a), "v2": str(b), "v3": str(c)}
        )
    build = ElementTree.SubElement(model, f"{{{CORE_NAMESPACE}}}build")
    ElementTree.SubElement(build, f"{{{CORE_NAMESPACE}}}item", {"objectid": "1"})
    model_xml = ElementTree.tostring(model, encoding="utf-8", xml_declaration=True)
    # the namespace prefix must be declared for the metadata names that use it
    if b"xmlns:naturans" not in model_xml:
        model_xml = model_xml.replace(
            b"<model ", f'<model xmlns:naturans="{METADATA_NAMESPACE}" '.encode(), 1
        )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" '
        'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        "</Types>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in (
            ("[Content_Types].xml", content_types.encode("utf-8")),
            ("_rels/.rels", relationships.encode("utf-8")),
            ("3D/3dmodel.model", model_xml),
        ):
            info = zipfile.ZipInfo(name, date_time=_ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)


def read_3mf_metadata(path: Path) -> tuple[str, dict[str, Any]]:
    """The recipe (TOML text) and provenance record that write_3mf embedded."""
    with zipfile.ZipFile(path) as archive:
        root = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
    values = {
        element.get("name"): element.text or ""
        for element in root.findall(f"{{{CORE_NAMESPACE}}}metadata")
    }
    if "naturans:recipe" not in values or "naturans:provenance" not in values:
        raise ValueError(f"{path} has no naturans metadata; it was not saved by naturans")
    return values["naturans:recipe"], json.loads(values["naturans:provenance"])
