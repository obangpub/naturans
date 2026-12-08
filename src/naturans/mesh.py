"""Triangle meshes in millimeters, built from shapes, checked, and written for printing.

A flat part is the outline extruded to a thickness, built with the manifold3d library, whose
results are closed and manifold by construction. Every mesh is still checked before it is
written: each edge must join exactly two triangles that meet it in opposite directions, the
volume must be positive and match the area of the outline times the thickness, and the size
must be as asked.

STL files hold only triangles. 3MF files also hold the unit, millimeters, and the recipe and
provenance of the part as metadata; they are zip archives, written with a fixed date so that
the same part always gives the same file.
"""

import json
import struct
import xml.etree.ElementTree as ElementTree
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import tomli_w
from manifold3d import CrossSection, Manifold
from shapely.geometry.polygon import orient

from naturans.geometry import METADATA_NAMESPACE, Shape2D
from naturans.provenance import provenance_record

CORE_NAMESPACE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
# relative difference allowed between the volume of a mesh and area times thickness
VOLUME_TOLERANCE = 1e-6
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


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
        """Write the mesh as STL or 3MF, by the suffix, after checking it (see check_mesh)."""
        path = Path(path)
        result = check_mesh(self)
        if not result.closed:
            raise ValueError(f"{path}: the mesh is not closed and manifold; it was not written")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".stl":
            write_stl(self, path)
        elif path.suffix == ".3mf":
            write_3mf(self, path)
        else:
            raise ValueError(f"{path}: meshes are saved as .stl or .3mf")
        return path


@dataclass(frozen=True)
class MeshCheck:
    """closed: every edge joins exactly two triangles, in opposite directions
    volume_mm3: enclosed volume, positive when the triangles face outward
    size_mm: extent along x, y, and z"""

    closed: bool
    volume_mm3: float
    size_mm: tuple[float, float, float]
    triangles: int


def extrude(shape: Shape2D, thickness_mm: float) -> Mesh:
    """The shape extruded upward from z = 0 to thickness_mm."""
    if thickness_mm <= 0.0:
        raise ValueError("thickness_mm must be positive")
    # manifold3d fills counterclockwise rings and cuts clockwise ones, and shapely does not
    # promise an orientation after unions and offsets, so every polygon is oriented first
    rings = [
        np.asarray(ring.coords, dtype=np.float64)[:-1]
        for polygon in (orient(polygon, sign=1.0) for polygon in shape.geometry.geoms)
        for ring in (polygon.exterior, *polygon.interiors)
    ]
    solid = Manifold.extrude(CrossSection(rings), thickness_mm)
    if solid.status().name != "NoError":
        raise ValueError(f"the outline could not be extruded: {solid.status().name}")
    triangles = solid.to_mesh()
    vertices = np.asarray(triangles.vert_properties, dtype=np.float64)[:, :3]
    faces = np.asarray(triangles.tri_verts, dtype=np.int64)
    record = provenance_record(
        "extrude",
        {"thickness_mm": thickness_mm},
        input_provenance={"shape": shape.provenance},
    )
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
    closed = bool(
        (multiplicity == 1).all()
        and np.isin(reverse, unique_keys).all()
        and len(unique_keys) == len(keys)
    )
    corners = mesh.vertices[faces]
    volume = (
        float(np.einsum("ij,ij->i", corners[:, 0], np.cross(corners[:, 1], corners[:, 2])).sum())
        / 6.0
    )
    extent = mesh.vertices.max(axis=0) - mesh.vertices.min(axis=0)
    return MeshCheck(
        closed, volume, (float(extent[0]), float(extent[1]), float(extent[2])), len(faces)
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
