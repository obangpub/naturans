"""Shapes in millimeters, traced from a result's occupancy, and their export for cutting.

The outline is traced on the lattice itself, by marching triangles: every three mutually
neighboring sites form a triangle, and where a triangle has sites both inside and outside the
structure, the outline crosses it between the midpoints of its mixed edges. With an occupancy
that is only in or out, every crossing point joins exactly two segments, so the segments link
into closed rings without ambiguity, and the outline keeps the exact symmetry of the lattice.
"""

import json
import math
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ezdxf
import numpy as np
import tomli_w
from ezdxf import colors, units
from shapely import MultiPolygon, Polygon, affinity
from shapely.geometry import Point

from naturans.provenance import provenance_record
from naturans.results import FieldResult, result_hash

ROW_HEIGHT = math.sqrt(3.0) / 2.0
# SVG user units per millimeter, at the 96 units per inch that laser software expects
SVG_UNITS_PER_MM = 96.0 / 25.4
SVG_MARGIN_MM = 2.0
CUT_COLOR = "#FF0000"
METADATA_NAMESPACE = "urn:naturans:metadata"
DXF_CUT_LAYER = "CUT"


@dataclass(frozen=True, eq=False)
class Shape2D:
    """Polygons with holes, in millimeters, with the recipe and provenance of their source.

    geometry: the polygons, with y pointing up and the center of the structure at the origin
    spacing_mm: the length of one lattice spacing at this scale
    """

    geometry: MultiPolygon
    spacing_mm: float
    recipe: dict[str, Any]
    provenance: dict[str, Any]

    @property
    def area_mm2(self) -> float:
        return float(self.geometry.area)

    @property
    def size_mm(self) -> tuple[float, float]:
        """Width and height of the bounding box."""
        left, bottom, right, top = self.geometry.bounds
        return right - left, top - bottom

    def save(self, path: str | Path) -> Path:
        """Write the shape for laser cutting as SVG or DXF, by the suffix; see write_svg and
        write_dxf."""
        path = Path(path)
        if path.suffix == ".svg":
            write_svg(self, path)
        elif path.suffix == ".dxf":
            write_dxf(self, path)
        else:
            raise ValueError(f"{path}: shapes are saved as .svg or .dxf")
        return path


def outline(result: FieldResult, diameter_mm: float) -> Shape2D:
    """The outline of a result's occupancy, scaled so that it measures diameter_mm tip to tip.

    The outline passes half a lattice spacing beyond the outermost sites, so a structure with
    a tip radius of r spacings measures 2r + 1 spacings from tip to tip. One main branch points
    straight up.
    """
    if diameter_mm <= 0.0:
        raise ValueError("diameter_mm must be positive")
    occupied = np.asarray(result.role("occupancy"), dtype=bool)
    if not occupied.any():
        raise ValueError("the result has no occupied sites to outline")
    rings = _rings(occupied)
    spacing_mm = diameter_mm / (2.0 * result.extent + 1.0)
    polygons = _polygons_with_holes(rings)
    # a lattice axis lies along x; turn it to point up, and scale to millimeters
    geometry = affinity.scale(
        affinity.rotate(MultiPolygon(polygons), 90.0, origin=(0.0, 0.0)),
        spacing_mm,
        spacing_mm,
        origin=(0.0, 0.0),
    )
    parameters = {"diameter_mm": diameter_mm}
    record = provenance_record(
        "outline",
        parameters,
        inputs={"result": result_hash(result)},
        input_provenance={"result": result.provenance},
    )
    return Shape2D(MultiPolygon(geometry.geoms), spacing_mm, dict(result.recipe), record)


def _rings(occupied: np.ndarray) -> list[np.ndarray]:
    """Closed rings of the outline, as arrays of points in lattice spacings around the center.

    Each ring keeps the structure on its left, so outer boundaries run counterclockwise and
    the boundaries of holes clockwise.
    """
    size = occupied.shape[0]
    i, j = np.meshgrid(np.arange(size - 1), np.arange(size - 1), indexing="ij")
    segments: dict[tuple[int, int], tuple[int, int]] = {}
    # the two triangles of each lattice parallelogram, with corners in counterclockwise order
    for corners in (((0, 0), (1, 0), (1, 1)), ((0, 0), (1, 1), (0, 1))):
        sites = [(i + di, j + dj) for di, dj in corners]
        inside = [occupied[a, b] for a, b in sites]
        count = inside[0].astype(int) + inside[1] + inside[2]
        mixed = (count == 1) | (count == 2)
        for k in range(3):
            # the corner that differs from the other two: inside when count is 1
            odd = mixed & (inside[k] == (count == 1))
            if not odd.any():
                continue
            previous, following = sites[(k - 1) % 3], sites[(k + 1) % 3]
            corner = sites[k]
            # doubled lattice coordinates of the midpoints of the two edges at this corner
            start = (corner[0][odd] + following[0][odd], corner[1][odd] + following[1][odd])
            end = (corner[0][odd] + previous[0][odd], corner[1][odd] + previous[1][odd])
            # walking from start to end turns around the odd corner counterclockwise; keep the
            # structure on the left by reversing where the odd corner is outside
            corner_inside = inside[k][odd]
            for a0, a1, b0, b1, inner in zip(
                start[0], start[1], end[0], end[1], corner_inside, strict=True
            ):
                head, tail = ((int(b0), int(b1)), (int(a0), int(a1)))
                if inner:
                    head, tail = tail, head
                segments[head] = tail
    rings = []
    center = size // 2
    while segments:
        first, following = segments.popitem()
        ring = [first]
        point = following
        while point != first:
            ring.append(point)
            point = segments.pop(point)
        doubled = np.array(ring, dtype=np.float64)
        di = doubled[:, 0] / 2.0 - center
        dj = doubled[:, 1] / 2.0 - center
        rings.append(_without_collinear(np.column_stack([di - dj / 2.0, dj * ROW_HEIGHT])))
    return rings


def _without_collinear(points: np.ndarray) -> np.ndarray:
    """Drop ring points that lie on the straight line through their neighbors."""
    previous = np.roll(points, 1, axis=0)
    following = np.roll(points, -1, axis=0)
    cross = (points[:, 0] - previous[:, 0]) * (following[:, 1] - points[:, 1]) - (
        points[:, 1] - previous[:, 1]
    ) * (following[:, 0] - points[:, 0])
    return points[np.abs(cross) > 1e-9]


def _polygons_with_holes(rings: list[np.ndarray]) -> list[Polygon]:
    """Counterclockwise rings become polygons; each clockwise ring becomes a hole in the
    smallest polygon that contains it."""
    outers, holes = [], []
    for ring in rings:
        x, y = ring[:, 0], ring[:, 1]
        area = 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)
        (outers if area > 0 else holes).append(ring)
    shells = [Polygon(ring) for ring in outers]
    interiors: list[list[np.ndarray]] = [[] for _ in shells]
    for hole in holes:
        probe = Point(hole[0])
        containing = [index for index, shell in enumerate(shells) if shell.contains(probe)]
        if not containing:
            raise ValueError("a hole in the outline lies outside every boundary")
        smallest = min(containing, key=lambda index: shells[index].area)
        interiors[smallest].append(hole)
    return [
        Polygon(shell.exterior.coords, [hole for hole in interiors[index]])
        for index, shell in enumerate(shells)
    ]


def write_dxf(shape: Shape2D, path: Path) -> None:
    """Write a shape as a DXF for laser and CNC software: in millimeters, with every boundary
    as a closed polyline on a layer named CUT, drawn in red.

    DXF has no place for the recipe, so it goes in a sidecar file next to the drawing (see
    write_sidecar)."""
    document = ezdxf.new("R2010", units=units.MM)
    document.layers.add(DXF_CUT_LAYER, color=colors.RED)
    space = document.modelspace()
    for polygon in shape.geometry.geoms:
        for ring in (polygon.exterior, *polygon.interiors):
            space.add_lwpolyline(
                list(ring.coords)[:-1], close=True, dxfattribs={"layer": DXF_CUT_LAYER}
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    document.saveas(path)
    write_sidecar(path, shape.recipe, shape.provenance)


def sidecar_path(path: Path) -> Path:
    """The recipe file that goes with an exported file that cannot hold one."""
    return path.with_name(path.name + ".recipe.toml")


def write_sidecar(path: Path, recipe: dict[str, Any], provenance: dict[str, Any]) -> Path:
    """Write the recipe for a file that cannot hold it, with the provenance record as comments.

    The sidecar is an ordinary recipe file, so it regrows the crystal."""
    comments = "".join(
        f"# {line}\n" for line in ["provenance:", *json.dumps(provenance, indent=2).splitlines()]
    )
    sidecar = sidecar_path(path)
    sidecar.write_bytes((comments + "\n" + tomli_w.dumps(recipe)).encode("utf-8"))
    return sidecar


def write_svg(shape: Shape2D, path: Path) -> None:
    """Write a shape as an SVG for laser cutting: sized in millimeters, at 96 units per inch,
    with every boundary as a red cut line and the recipe and provenance in its metadata."""
    left, bottom, right, top = shape.geometry.bounds
    width = right - left + 2.0 * SVG_MARGIN_MM
    height = top - bottom + 2.0 * SVG_MARGIN_MM
    ElementTree.register_namespace("", "http://www.w3.org/2000/svg")
    ElementTree.register_namespace("naturans", METADATA_NAMESPACE)
    svg = ElementTree.Element(
        "{http://www.w3.org/2000/svg}svg",
        {
            "width": f"{width:.4f}mm",
            "height": f"{height:.4f}mm",
            "viewBox": f"0 0 {width * SVG_UNITS_PER_MM:.4f} {height * SVG_UNITS_PER_MM:.4f}",
        },
    )
    metadata = ElementTree.SubElement(svg, "{http://www.w3.org/2000/svg}metadata")
    recipe = ElementTree.SubElement(metadata, f"{{{METADATA_NAMESPACE}}}recipe")
    recipe.text = tomli_w.dumps(shape.recipe)
    provenance = ElementTree.SubElement(metadata, f"{{{METADATA_NAMESPACE}}}provenance")
    provenance.text = json.dumps(shape.provenance, indent=2)

    def to_svg(x: float, y: float) -> str:
        # SVG has y pointing down
        u = (x - left + SVG_MARGIN_MM) * SVG_UNITS_PER_MM
        v = (top - y + SVG_MARGIN_MM) * SVG_UNITS_PER_MM
        return f"{u:.4f},{v:.4f}"

    commands = []
    for polygon in shape.geometry.geoms:
        for ring in (polygon.exterior, *polygon.interiors):
            coordinates = list(ring.coords)[:-1]
            commands.append("M" + " L".join(to_svg(x, y) for x, y in coordinates) + " Z")
    ElementTree.SubElement(
        svg,
        "{http://www.w3.org/2000/svg}path",
        {
            "d": " ".join(commands),
            "fill": "none",
            "stroke": CUT_COLOR,
            "stroke-width": "0.1",
            "fill-rule": "evenodd",
        },
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    ElementTree.ElementTree(svg).write(path, encoding="utf-8", xml_declaration=True)


def read_svg_metadata(path: Path) -> tuple[str, dict[str, Any]]:
    """The recipe (TOML text) and provenance record that write_svg embedded."""
    root = ElementTree.parse(path).getroot()
    recipe = root.find(f".//{{{METADATA_NAMESPACE}}}recipe")
    record = root.find(f".//{{{METADATA_NAMESPACE}}}provenance")
    if recipe is None or record is None or recipe.text is None or record.text is None:
        raise ValueError(f"{path} has no naturans metadata; it was not saved by naturans")
    return recipe.text, json.loads(record.text)
