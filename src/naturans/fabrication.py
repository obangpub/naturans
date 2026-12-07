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

import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from importlib import resources
from typing import Annotated, Literal

from pydantic import ConfigDict, Field
from pydantic.dataclasses import dataclass as schema
from shapely import MultiPolygon, Polygon

from naturans.geometry import Shape2D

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
