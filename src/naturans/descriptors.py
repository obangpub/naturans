"""Numbers that describe the shape of a grown crystal, for sorting galleries and presets."""

from dataclasses import dataclass

import numpy as np

from naturans.lattice import NEIGHBOR_OFFSETS, rotate_sixty_degrees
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
