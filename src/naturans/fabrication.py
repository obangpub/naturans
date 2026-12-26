"""Process profiles, and checks of a shape against them before anything is made.

A process profile describes what a machine and material can make: the narrowest feature,
the smallest hole, and the build area. Profiles ship as data under processes/, one TOML file
each; a value a profile leaves out is not checked, except the smallest hole, which defaults
to the narrowest feature.

The width check opens the shape with a disk as wide as the narrowest feature: the shape is
shrunk by the disk's radius and grown back. Whatever does not come back is narrower than the
process can make, and if what comes back falls into several pieces, the part would break at
its narrow necks. Every branch tip tapers below any width, so opening always removes a little;
a shape passes when what comes back is one piece and the area lost stays within a tolerance.
"""

import dataclasses
import math
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from PIL import Image, ImageDraw
from pydantic import ConfigDict, Field
from pydantic.dataclasses import dataclass as schema
from shapely import MultiPolygon, Point, Polygon, unary_union
from shapely import buffer as shapely_buffer

from naturans.geometry import ROW_HEIGHT, Shape2D, outline
from naturans.look import GrowthTimeScale as AgeScale
from naturans.mesh import Mesh, extrude, relief
from naturans.provenance import provenance_record
from naturans.recipe import Fabrication, Recipe, fabrication_to_dict, recipe_to_dict
from naturans.render import growth_time
from naturans.results import FieldResult

ProcessKind = Literal["extrusion", "resin", "laser-cut"]
# share of the area that the width check may remove, by default, for a shape to pass
THIN_TOLERANCE = 0.02

_SETTINGS = ConfigDict(extra="forbid")


@schema(frozen=True, config=_SETTINGS)
class Process:
    """What a machine and material can make."""

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9.-]*$", description="profile id")]
    title: Annotated[str, Field(min_length=1, description="what the profile is for")]
    kind: Annotated[ProcessKind, Field(description="kind of process")]
    note: Annotated[str, Field(description="where the values come from")]
    min_feature_mm: Annotated[
        float, Field(gt=0.0, description="narrowest feature the process makes reliably")
    ]
    min_hole_mm: Annotated[
        float | None, Field(gt=0.0, description="smallest hole; the narrowest feature if unset")
    ] = None
    layer_height_mm: Annotated[float | None, Field(gt=0.0, description="layer height")] = None
    xy_tolerance_mm: Annotated[
        float | None, Field(ge=0.0, description="positional accuracy in the plane")
    ] = None
    thickness_mm: Annotated[float | None, Field(gt=0.0, description="sheet thickness")] = None
    build_area_mm: Annotated[
        tuple[float, float] | None, Field(description="largest part, width by depth")
    ] = None
    formats: Annotated[tuple[str, ...], Field(description="file formats, preferred first")] = ()

    @property
    def smallest_hole_mm(self) -> float:
        return self.min_hole_mm if self.min_hole_mm is not None else self.min_feature_mm


@cache
def processes() -> tuple[Process, ...]:
    """The process profiles shipped with naturans, by id."""
    found = []
    for entry in sorted(resources.files("naturans").joinpath("processes").iterdir(), key=str):
        if entry.name.endswith(".toml"):
            document = tomllib.loads(entry.read_text(encoding="utf-8"))
            found.append(Process(id=entry.name.removesuffix(".toml"), **document))
    return tuple(found)


def get_process(process_id: str) -> Process:
    """The profile with this id. An unknown id raises KeyError listing the known ones."""
    by_id = {process.id: process for process in processes()}
    if process_id not in by_id:
        raise KeyError(f"no process {process_id!r}; known processes: {', '.join(by_id)}")
    return by_id[process_id]


@dataclass(frozen=True)
class FabricationCheck:
    """The result of checking a shape against a process.

    thin_area_mm2, thin_fraction: area narrower than the narrowest feature, and its share
    pieces: pieces left after removing that area; more than one means the part would break
    small_holes: holes narrower than the smallest hole
    fits: whether the part fits the build area (None when the profile gives none)
    passed: one piece, thin_fraction within the tolerance, no small holes, and it fits
    findings: one sentence per problem, for a report
    """

    process: str
    diameter_mm: float
    spacing_mm: float
    thin_area_mm2: float
    thin_fraction: float
    pieces: int
    small_holes: int
    fits: bool | None
    passed: bool
    findings: tuple[str, ...]


def check(
    shape: Shape2D, process: Process, thin_tolerance: float = THIN_TOLERANCE
) -> FabricationCheck:
    """Check a shape against a process: narrow features, breaking necks, holes, and size."""
    radius = process.min_feature_mm / 2.0
    opened = _opened(shape.geometry, radius)
    thin_area = max(shape.area_mm2 - float(opened.area), 0.0)
    thin_fraction = thin_area / shape.area_mm2
    pieces = len(_polygons(opened))
    hole_radius = process.smallest_hole_mm / 2.0
    small_holes = sum(
        1
        for polygon in shape.geometry.geoms
        for hole in polygon.interiors
        if _opened(Polygon(hole), hole_radius).is_empty
    )
    width, height = shape.size_mm
    fits = None
    if process.build_area_mm is not None:
        area_width, area_depth = process.build_area_mm
        fits = (width <= area_width and height <= area_depth) or (
            height <= area_width and width <= area_depth
        )

    findings = []
    if thin_fraction > thin_tolerance:
        findings.append(
            f"{100 * thin_fraction:.1f} % of the area ({thin_area:.0f} square mm) is narrower "
            f"than {process.min_feature_mm:g} mm"
        )
    if pieces != 1:
        findings.append(
            f"without the parts narrower than {process.min_feature_mm:g} mm, the shape falls "
            f"into {pieces} pieces"
        )
    if small_holes:
        findings.append(f"{small_holes} holes are narrower than {process.smallest_hole_mm:g} mm")
    if fits is False:
        findings.append(f"at {width:.0f} by {height:.0f} mm the part does not fit the build area")
    left, bottom, right, top = shape.geometry.bounds
    return FabricationCheck(
        process=process.id,
        diameter_mm=top - bottom,
        spacing_mm=shape.spacing_mm,
        thin_area_mm2=thin_area,
        thin_fraction=thin_fraction,
        pieces=pieces,
        small_holes=small_holes,
        fits=fits,
        passed=not findings,
        findings=tuple(findings),
    )


def _opened(geometry, radius: float):
    """The geometry shrunk by radius and grown back, with round joins."""
    return geometry.buffer(-radius, join_style="round").buffer(radius, join_style="round")


def _polygons(geometry) -> Sequence[Polygon]:
    if geometry.is_empty:
        return ()
    if isinstance(geometry, MultiPolygon):
        return tuple(geometry.geoms)
    if isinstance(geometry, Polygon):
        return (geometry,)
    return tuple(part for part in geometry.geoms if isinstance(part, Polygon))


# widening steps tried by thickening, as fractions of half the narrowest feature
_THICKEN_STEPS = tuple(step / 10.0 for step in range(1, 11))


@dataclass(frozen=True)
class Change:
    """One change made to a shape to prepare it: what was done, and the area it changed."""

    operation: str
    description: str
    area_added_mm2: float
    area_removed_mm2: float


@dataclass(frozen=True, eq=False)
class Part:
    """A shape prepared for a process, with the unchanged original and every change made.

    original: the outline as grown; prepared: the outline as it will be made
    before, after: the checks of the original and of the prepared outline
    result: the grown result the outline was traced from
    fabrication: the recipe section it was made from, if made by fabricate; it also says
    how to make the printed part (see solid)
    """

    original: Shape2D
    prepared: Shape2D
    process: str
    diameter_mm: float
    changes: tuple[Change, ...]
    before: FabricationCheck
    after: FabricationCheck
    result: FieldResult
    fabrication: Fabrication | None = None

    def report(self) -> str:
        """The checks and changes as plain sentences."""
        lines = [f"Prepared for {self.process} at {self.diameter_mm:g} mm from tip to tip."]
        lines.append("Before: " + _summary(self.before))
        lines += [f"- {change.description}" for change in self.changes] or ["- No changes."]
        lines.append("After: " + _summary(self.after))
        return "\n".join(lines)

    def save(self, path: str | Path) -> Path:
        """Write the part by the suffix: the prepared outline for cutting as SVG or DXF, with
        the report in its record, or the printed part as STL or 3MF (see solid)."""
        path = Path(path)
        if path.suffix in (".stl", ".3mf"):
            return self.solid().save(path)
        return self.prepared.save(path)

    def solid(self) -> Mesh:
        """The printed part that the fabrication section asks for: flat, or in relief."""
        settings = self.fabrication
        if settings is None or settings.thickness_mm is None:
            raise ValueError(
                "a printed part needs its thickness: set thickness_mm in the fabrication "
                "section, or call mesh or relief"
            )
        if settings.relief is None:
            return self.mesh(settings.thickness_mm)
        return self.relief(
            settings.thickness_mm,
            age_mm=settings.relief.age_mm,
            ridges_mm=settings.relief.ridges_mm,
            age=settings.relief.age,
            age_power=settings.relief.age_power,
        )

    def mesh(self, thickness_mm: float) -> Mesh:
        """The prepared outline extruded to a flat part thickness_mm thick, for printing."""
        return extrude(self.prepared, thickness_mm)

    def relief(
        self,
        base_mm: float,
        *,
        age_mm: float = 0.6,
        ridges_mm: float = 0.6,
        age: AgeScale = "steps",
        age_power: float = 1.0,
        resolution_mm: float | None = None,
    ) -> Mesh:
        """The prepared outline as a part base_mm thick that rises up to age_mm more with the
        age of the ice and up to ridges_mm more with the crystal mass; see
        naturans.mesh.relief."""
        return relief(
            self.prepared,
            self.result,
            base_mm,
            age_mm=age_mm,
            ridges_mm=ridges_mm,
            age=age,
            age_power=age_power,
            resolution_mm=resolution_mm,
        )

    def save_comparison(self, path: str | Path, size: int = 1200) -> Path:
        """Save the comparison image (see comparison) as a PNG."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.comparison(size).save(path)
        return path

    def comparison(self, size: int = 1200) -> Image.Image:
        """The original in gray, area added in red, and area removed in blue."""
        original, prepared = self.original.geometry, self.prepared.geometry
        left, bottom, right, top = original.union(prepared).bounds
        scale = 0.92 * size / max(right - left, top - bottom)
        center_x, center_y = (left + right) / 2.0, (bottom + top) / 2.0

        def pixel(x: float, y: float) -> tuple[float, float]:
            return size / 2 + (x - center_x) * scale, size / 2 - (y - center_y) * scale

        image = Image.new("RGB", (size, size), "white")
        for geometry, color in (
            (original.intersection(prepared), (200, 200, 200)),
            (prepared.difference(original), (214, 39, 40)),
            (original.difference(prepared), (31, 119, 180)),
        ):
            # each layer gets its own mask, so a hole in one layer never paints over another
            mask = Image.new("L", (size, size), 0)
            draw = ImageDraw.Draw(mask)
            for polygon in _polygons(geometry):
                draw.polygon([pixel(x, y) for x, y in polygon.exterior.coords], fill=255)
                for hole in polygon.interiors:
                    draw.polygon([pixel(x, y) for x, y in hole.coords], fill=0)
            image.paste(color, (0, 0, size, size), mask)
        return image


def fabricate(result: FieldResult, settings: Fabrication, recipe: Recipe | None = None) -> Part:
    """Prepare a result as a recipe's fabrication section asks.

    The part's files carry recipe, with settings as its fabrication section, so that each
    file regrows the crystal and makes the same part again; without recipe, they carry the
    model run of the result. The part's thickness and relief, if the section gives them,
    are used by Part.save and Part.solid.
    """
    part = prepare(
        result,
        get_process(settings.process),
        settings.diameter_mm,
        prune_mm=settings.prune_mm,
        thicken=None if settings.thicken == "none" else settings.thicken,
        taper=settings.taper,
        frame_mm=settings.frame_mm,
        loop_hole_mm=settings.loop_hole_mm,
    )
    base = recipe_to_dict(recipe) if recipe is not None else dict(result.recipe)
    document = {**base, "fabrication": fabrication_to_dict(settings)}
    return dataclasses.replace(
        part,
        original=dataclasses.replace(part.original, recipe=document),
        prepared=dataclasses.replace(part.prepared, recipe=document),
        fabrication=settings,
    )


def prepare(
    result: FieldResult,
    process: Process,
    diameter_mm: float,
    *,
    prune_mm: float | None = None,
    thicken: Literal["uniform", "tapered"] | None = "uniform",
    taper: float = 0.5,
    frame_mm: float | None = None,
    loop_hole_mm: float | None = None,
    thin_tolerance: float = THIN_TOLERANCE,
) -> Part:
    """Prepare the outline of a result for a process, recording every change.

    The changes are made in this order. prune_mm removes narrow spurs shorter than that
    length: parts narrower than the narrowest feature, at least as long as it, that touch the
    sturdy body in one place only, such as thin tips; narrow necks, which touch it in two, are
    kept, and so are the slivers at the corners of the outline. thicken widens the remaining
    narrow parts by the smallest of ten steps, up to half the narrowest feature, that lets the
    check pass, and fills the holes narrower than the smallest hole that the widening closes
    off, and leaves a shape that already passes as it is; "tapered" widens each part in
    proportion to 1 + taper (1/2 - t), where t is its growth time from 0 to 1, so that older
    parts are widened more than young tips. frame_mm adds a
    ring of that width through the tips, and loop_hole_mm a hanging loop with a hole of that
    diameter on the top tip. The original result and outline are never changed.
    """
    original = outline(result, diameter_mm)
    geometry = original.geometry
    changes = []
    radius = process.min_feature_mm / 2.0

    if prune_mm is not None:
        body = _opened(geometry, radius)
        spurs = [
            piece
            for piece in _polygons(geometry.difference(body))
            if process.min_feature_mm <= _length(piece) < prune_mm and _contacts(piece, body) <= 1
        ]
        if spurs:
            pruned = geometry.difference(unary_union(spurs).buffer(1e-9))
            changes.append(
                Change(
                    "prune",
                    f"Removed {len(spurs)} narrow spurs shorter than {prune_mm:g} mm "
                    f"({_area_text(geometry.area - pruned.area, original.area_mm2)}).",
                    0.0,
                    float(geometry.area - pruned.area),
                )
            )
            geometry = _as_multipolygon(pruned)

    # a shape the process can already make is left as it is
    if (
        thicken is not None
        and not check(_with_shape(original, geometry), process, thin_tolerance).passed
    ):
        thin = _polygons(geometry.difference(_opened(geometry, radius)))
        if thin:
            weights = np.ones(len(thin))
            if thicken == "tapered":
                field = growth_time(result)
                times = [_growth_time_at(result, field, original, piece) for piece in thin]
                weights = 1.0 + taper * (0.5 - np.array(times))
            for step in _THICKEN_STEPS:
                buffers = shapely_buffer(
                    np.array(thin), step * radius * weights, join_style="round"
                )
                widened = _filled(unary_union([geometry, *buffers]), process.smallest_hole_mm / 2.0)
                candidate = _with_shape(original, _as_multipolygon(widened))
                if check(candidate, process, thin_tolerance).passed or step == _THICKEN_STEPS[-1]:
                    break
            added = widened.area - geometry.area
            changes.append(
                Change(
                    "thicken",
                    f"Widened the parts narrower than {process.min_feature_mm:g} mm by up to "
                    f"{step * radius * weights.max():.2f} mm on each side"
                    f"{', more for older parts' if thicken == 'tapered' else ''}, filling the "
                    f"gaps this closed off that are narrower than {process.smallest_hole_mm:g} mm "
                    f"({_area_text(added, original.area_mm2, added=True)}).",
                    float(added),
                    0.0,
                )
            )
            geometry = _as_multipolygon(widened)

    if frame_mm is not None:
        # through the tips of the shape as it now is, which thickening may have lengthened
        top = _reach(geometry)
        width = max(frame_mm, process.min_feature_mm)
        ring = Point(0.0, 0.0).buffer(top).difference(Point(0.0, 0.0).buffer(top - width))
        framed = geometry.union(ring)
        changes.append(
            Change(
                "frame",
                f"Added a ring {width:g} mm wide through the tips "
                f"({_area_text(framed.area - geometry.area, original.area_mm2, added=True)}).",
                float(framed.area - geometry.area),
                0.0,
            )
        )
        geometry = _as_multipolygon(framed)

    if loop_hole_mm is not None:
        top = geometry.bounds[3]
        wall = 2.0 * process.min_feature_mm
        center_y = top + loop_hole_mm / 2.0
        hole = Point(0.0, center_y).buffer(loop_hole_mm / 2.0)
        # the ring, and a disk that joins it to the tip; the hole is cut last, so it stays a
        # full circle
        ring = Point(0.0, center_y).buffer(loop_hole_mm / 2.0 + wall)
        joint = Point(0.0, top - wall / 2.0).buffer(wall)
        loop = ring.union(joint)
        looped = geometry.union(loop).difference(hole)
        changes.append(
            Change(
                "loop",
                f"Added a hanging loop with a {loop_hole_mm:g} mm hole on the top tip "
                f"({_area_text(looped.area - geometry.area, original.area_mm2, added=True)}).",
                float(looped.area - geometry.area),
                0.0,
            )
        )
        geometry = _as_multipolygon(looped)

    before = check(original, process, thin_tolerance)
    parameters = {
        "process": process.id,
        "diameter_mm": diameter_mm,
        "prune_mm": prune_mm,
        "thicken": thicken,
        "taper": taper,
        "frame_mm": frame_mm,
        "loop_hole_mm": loop_hole_mm,
        "thin_tolerance": thin_tolerance,
    }
    record = provenance_record(
        "prepare",
        parameters,
        input_provenance={"outline": original.provenance},
        changes=[change.description for change in changes],
    )
    prepared = Shape2D(geometry, original.spacing_mm, original.recipe, record)
    after = check(prepared, process, thin_tolerance)
    return Part(original, prepared, process.id, diameter_mm, tuple(changes), before, after, result)


def _filled(geometry, hole_radius: float):
    """The geometry with every hole that a disk of hole_radius cannot fit through filled in."""
    polygons = []
    for polygon in _polygons(geometry):
        kept = [
            hole.coords
            for hole in polygon.interiors
            if not _opened(Polygon(hole), hole_radius).is_empty
        ]
        polygons.append(Polygon(polygon.exterior.coords, kept))
    return MultiPolygon(polygons)


def _reach(geometry) -> float:
    """Distance from the center to the farthest point of the geometry."""
    return max(
        math.hypot(x, y) for polygon in _polygons(geometry) for x, y in polygon.exterior.coords
    )


def _summary(result: FabricationCheck) -> str:
    verdict = "can be made" if result.passed else "cannot be made as it is"
    findings = "; ".join(result.findings)
    return verdict + (f" ({findings})." if findings else ".")


def _area_text(area: float, total: float, added: bool = False) -> str:
    sign = "+" if added else ""
    return f"{area:.0f} square mm, {sign}{100 * area / total:.1f} % of the original area"


def _length(polygon: Polygon) -> float:
    """Longest side of the smallest rectangle around the polygon."""
    rectangle = polygon.minimum_rotated_rectangle
    coordinates = list(rectangle.exterior.coords) if isinstance(rectangle, Polygon) else []
    if len(coordinates) < 4:
        return 0.0
    sides = [math.dist(coordinates[k], coordinates[k + 1]) for k in range(2)]
    return max(sides)


def _contacts(piece: Polygon, body) -> int:
    """How many separate places a narrow piece touches the sturdy body."""
    return len(_polygons(piece.buffer(1e-6).intersection(body)))


def _as_multipolygon(geometry) -> MultiPolygon:
    return MultiPolygon(list(_polygons(geometry)))


def _with_shape(original: Shape2D, geometry: MultiPolygon) -> Shape2D:
    return Shape2D(geometry, original.spacing_mm, original.recipe, original.provenance)


def _growth_time_at(
    result: FieldResult, times: np.ndarray, shape: Shape2D, piece: Polygon
) -> float:
    """Growth time, from 0 to 1, at the crystal site nearest the center of a piece."""
    point = piece.representative_point()
    # undo the outline's scaling and its quarter turn to get lattice coordinates
    x, y = point.y / shape.spacing_mm, -point.x / shape.spacing_mm
    j = y / ROW_HEIGHT
    i = x + j / 2.0
    center = result.lattice.shape[0] // 2
    occupied = np.asarray(result.role("occupancy"), dtype=bool)
    site = (int(round(i)) + center, int(round(j)) + center)
    if not occupied[site]:
        rows, cols = np.nonzero(occupied)
        nearest = np.argmin((rows - site[0]) ** 2 + (cols - site[1]) ** 2)
        site = (int(rows[nearest]), int(cols[nearest]))
    return float(times[site])
