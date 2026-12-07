"""Numbers that describe the shape of a grown structure, for sorting galleries and presets.

Morphology is the short record that galleries and presets store for a crystal. Descriptors are
measured on any result through its roles, and say more about what it looks like.
"""

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from naturans.lattice import NEIGHBOR_OFFSETS, Viewport, resample_to_image, rotate_sixty_degrees
from naturans.results import FieldResult
from naturans.simulation import Crystal


@dataclass(frozen=True)
class Morphology:
    """A few numbers that describe the shape of a grown crystal.

    fill_fraction: crystal sites over the sites in the hexagon through the tips
    edge_fraction: crystal sites touching vapor, over all crystal sites
    asymmetry: sites that change under a 60 degree rotation, over all crystal sites
    """

    steps: int
    tip_radius: int
    sites: int
    fill_fraction: float
    edge_fraction: float
    asymmetry: float


def measure_morphology(crystal: Crystal) -> Morphology:
    attached = crystal.attached
    sites = int(attached.sum())
    enclosing_hexagon_sites = 3 * crystal.tip_radius * (crystal.tip_radius + 1) + 1
    has_vapor_neighbor = np.zeros_like(attached)
    for di, dj in NEIGHBOR_OFFSETS:
        has_vapor_neighbor |= ~np.roll(attached, (di, dj), axis=(0, 1))
    rotated = rotate_sixty_degrees(attached)
    return Morphology(
        steps=crystal.steps,
        tip_radius=crystal.tip_radius,
        sites=sites,
        fill_fraction=sites / enclosing_hexagon_sites,
        edge_fraction=float((attached & has_vapor_neighbor).sum()) / sites,
        asymmetry=float((attached ^ rotated).sum()) / sites,
    )


# raster resolution for the measures that need Cartesian geometry, in pixels per lattice site
_PIXELS_PER_SITE = 2.0
# a facet is a straight run of at least this many flat boundary sites along a lattice axis
_FACET_RUN = 4
# smallest enclosed hole counted, in sites
_SMALLEST_HOLE = 2.0


@dataclass(frozen=True)
class Descriptors:
    """Numbers that describe what a structure looks like, measured on its roles.

    extent, duration, sites
        Tip radius in lattice spacings, steps the run took, and sites in the structure.
    fill_fraction
        Sites over the sites of the hexagon through the tips.
    boundary_fraction
        Sites that touch the outside, over all sites.
    boundary_dimension
        Box-counting dimension of the edge, from 1 (smooth) toward 2 (very branched).
    faceting
        Share of the edge (the outside sites next to the structure) that lies on straight
        runs of flat edge along a lattice axis.
    arm_disagreement
        How much the six arms differ after rotating each onto the others, measured on lightly
        smoothed shapes, from 0 (identical) to 1.
    thin_width, median_width
        Widths, in lattice spacings, of the thinnest 5 % and of half of the area: opening the
        shape with a disk of that diameter removes that share of it. Tips hold little area,
        so they do not pull these down.
    holes, hole_fraction
        Enclosed holes of at least two sites, and their share of the area inside the outline.
    relief
        Coefficient of variation of the height role over the structure (None without one).
    """

    extent: float
    duration: int
    sites: int
    fill_fraction: float
    boundary_fraction: float
    boundary_dimension: float
    faceting: float
    arm_disagreement: float
    thin_width: float
    median_width: float
    holes: int
    hole_fraction: float
    relief: float | None


def describe(result: FieldResult) -> Descriptors:
    """Measure a result through its occupancy role, and its height role if it has one."""
    occupied = np.asarray(result.role("occupancy"), dtype=bool)
    sites = int(occupied.sum())
    extent = float(result.extent)
    tips = round(extent)
    neighbors = [np.roll(occupied, offset, axis=(0, 1)) for offset in NEIGHBOR_OFFSETS]
    touches_outside = np.zeros_like(occupied)
    for neighbor in neighbors:
        touches_outside |= ~neighbor
    mask = _raster(occupied, extent)
    thin_width, median_width = _widths(mask)
    holes, hole_fraction = _holes(mask)
    relief = None
    if result.has_role("height"):
        height = result.role("height")[occupied]
        relief = float(height.std() / height.mean()) if height.mean() > 0 else 0.0
    return Descriptors(
        extent=extent,
        duration=result.duration,
        sites=sites,
        fill_fraction=sites / (3 * tips * (tips + 1) + 1),
        boundary_fraction=float((occupied & touches_outside).sum()) / sites,
        boundary_dimension=_boundary_dimension(mask),
        faceting=_faceting(occupied, neighbors),
        arm_disagreement=_arm_disagreement(occupied),
        thin_width=thin_width,
        median_width=median_width,
        holes=holes,
        hole_fraction=hole_fraction,
        relief=relief,
    )


def _raster(occupied: np.ndarray, extent: float) -> np.ndarray:
    """The structure on a Cartesian pixel grid, each site drawn as its hexagonal cell."""
    size = int(2 * (extent + 4) * _PIXELS_PER_SITE) + 1
    viewport = Viewport.centered(size, 1.0 / _PIXELS_PER_SITE, 0.0)
    return resample_to_image(occupied.astype(np.float64), viewport, nearest=True) > 0.5


def _boundary_dimension(mask: np.ndarray) -> float:
    """Box-counting dimension of the edge pixels, over boxes from 2 pixels to a quarter size."""
    edge = mask & ~ndimage.binary_erosion(mask)
    size = mask.shape[0]
    box_sizes, counts = [], []
    box = 2
    while box <= size // 4:
        blocks = -(-size // box)
        padded = np.zeros((blocks * box, blocks * box), dtype=bool)
        padded[:size, :size] = edge
        occupied_boxes = padded.reshape(blocks, box, blocks, box).any(axis=(1, 3)).sum()
        if occupied_boxes:
            box_sizes.append(box)
            counts.append(occupied_boxes)
        box *= 2
    if len(box_sizes) < 2:
        return 1.0
    slope = np.polyfit(np.log(box_sizes), np.log(counts), 1)[0]
    return float(-slope)


def _faceting(occupied: np.ndarray, neighbors: list[np.ndarray]) -> float:
    """Share of the edge sites on straight runs of flat edge along a lattice axis.

    An edge site is an outside site next to the structure. It is flat when exactly two of its
    neighbors belong to the structure and those two neighbors are next to each other, as along
    a facet; a tip has one, and a concave corner three or more.
    """
    outside = ~occupied
    count = np.sum(neighbors, axis=0)
    edge = outside & (count > 0)
    flat = np.zeros_like(occupied)
    for k in range(6):
        flat |= neighbors[k] & neighbors[(k + 1) % 6]
    flat &= outside & (count == 2)
    on_facet = np.zeros_like(occupied)
    for direction in NEIGHBOR_OFFSETS[:3]:
        starts = flat.copy()
        for step in range(1, _FACET_RUN):
            starts &= np.roll(flat, tuple(-step * part for part in direction), axis=(0, 1))
        for step in range(_FACET_RUN):
            on_facet |= np.roll(starts, tuple(step * part for part in direction), axis=(0, 1))
    edge_sites = int(edge.sum())
    return float((on_facet & flat).sum()) / edge_sites if edge_sites else 0.0


def _arm_disagreement(occupied: np.ndarray) -> float:
    """Mean difference between the smoothed shape and its five rotations by 60 degrees."""
    smooth = occupied.astype(np.float64)
    for _ in range(2):
        total = smooth.copy()
        for offset in NEIGHBOR_OFFSETS:
            total += np.roll(smooth, offset, axis=(0, 1))
        smooth = total / 7.0
    rotated = smooth
    differences = []
    for _ in range(5):
        rotated = rotate_sixty_degrees(rotated)
        differences.append(np.abs(smooth - rotated).sum() / (smooth.sum() + rotated.sum()))
    return float(np.mean(differences))


def _widths(mask: np.ndarray) -> tuple[float, float]:
    """Disk diameters, in sites, whose opening removes 5 % and 50 % of the area.

    Opening by a disk of radius r keeps the pixels within r of the pixels at least r from the
    edge, so each opening is two distance transforms. The diameters are interpolated between
    radii spaced by a factor of about 1.25.
    """
    area = mask.sum()
    if area == 0:
        return 0.0, 0.0
    inside = ndimage.distance_transform_edt(mask)
    radii = [0.5]
    while radii[-1] < inside.max():
        radii.append(radii[-1] * 1.25)
    kept = [1.0]
    for radius in radii[1:]:
        core = inside >= radius
        if not core.any():
            kept.append(0.0)
            continue
        opened = ndimage.distance_transform_edt(~core) <= radius
        kept.append(float((opened & mask).sum()) / area)
    diameters = 2.0 * np.array(radii) / _PIXELS_PER_SITE
    removed = 1.0 - np.array(kept)

    def diameter_removing(share: float) -> float:
        above = np.flatnonzero(removed >= share)
        if above.size == 0:
            return float(diameters[-1])
        i = above[0]
        if i == 0:
            return float(diameters[0])
        fraction = (share - removed[i - 1]) / max(removed[i] - removed[i - 1], 1e-12)
        return float(diameters[i - 1] + fraction * (diameters[i] - diameters[i - 1]))

    return diameter_removing(0.05), diameter_removing(0.5)


def _holes(mask: np.ndarray) -> tuple[int, float]:
    """Enclosed holes of at least _SMALLEST_HOLE sites, and their share of the enclosed area."""
    labels, count = ndimage.label(~mask)
    border = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    pixels_per_site = _PIXELS_PER_SITE * _PIXELS_PER_SITE * np.sqrt(3.0) / 2.0
    areas = np.bincount(labels.ravel(), minlength=count + 1)
    enclosed = [
        area
        for label, area in enumerate(areas)
        if label != 0 and label not in border and area >= _SMALLEST_HOLE * pixels_per_site
    ]
    hole_area = float(sum(enclosed))
    inside = float(mask.sum()) + hole_area
    return len(enclosed), hole_area / inside if inside else 0.0
