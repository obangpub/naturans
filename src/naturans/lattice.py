"""Triangular lattice stored on a square array (axial coordinates).

Site (i, j) sits at (i - j/2, j*sqrt(3)/2) relative to the array origin. The six nearest
neighbors are the offsets in NEIGHBOR_OFFSETS, and every bond has length 1.
"""

import math
from dataclasses import dataclass

import numpy as np
from numba import njit, prange

# counterclockwise from +x in 60 degree steps, and entry k + 3 is opposite entry k
NEIGHBOR_OFFSETS = ((1, 0), (1, 1), (0, 1), (-1, 0), (-1, -1), (0, -1))

ROW_HEIGHT = math.sqrt(3.0) / 2.0


@njit(cache=True, inline="always")
def hex_distance(di: int, dj: int) -> int:
    """Number of nearest-neighbor steps between two sites separated by ``(di, dj)``."""
    if (di >= 0) == (dj >= 0):
        return max(abs(di), abs(dj))
    return abs(di) + abs(dj)


@njit(cache=True, inline="always")
def row_span(di: int, radius: int) -> tuple[int, int]:
    """Inclusive ``dj`` range of the sites on row ``di`` within ``radius`` of the origin."""
    if di >= 0:
        return di - radius, radius
    return -radius, radius + di


def array_size(domain_radius: int) -> int:
    """Side of the square array holding a hexagonal domain plus a one-site ghost margin."""
    return 2 * domain_radius + 3


def hexagon_mask(domain_radius: int) -> np.ndarray:
    """Boolean array marking the sites within ``domain_radius`` of the central site."""
    size = array_size(domain_radius)
    offsets = np.arange(size) - size // 2
    di, dj = np.meshgrid(offsets, offsets, indexing="ij")
    same_sign = (di >= 0) == (dj >= 0)
    distance = np.where(same_sign, np.maximum(np.abs(di), np.abs(dj)), np.abs(di) + np.abs(dj))
    return distance <= domain_radius


def rotate_sixty_degrees(field: np.ndarray) -> np.ndarray:
    """Rotate a lattice field 60 degrees about the center site.

    Offset (di, dj) goes to (di - dj, di). Sites rotated off the array are dropped, and sites
    that nothing rotates onto are set to zero.
    """
    size = field.shape[0]
    center = size // 2
    offsets = np.arange(size) - center
    di, dj = np.meshgrid(offsets, offsets, indexing="ij")
    image_i, image_j = di - dj + center, di + center
    inside = (image_i >= 0) & (image_i < size)
    rotated = np.zeros_like(field)
    rotated[image_i[inside], image_j[inside]] = field[inside]
    return rotated


def reflect_across_branch_axis(field: np.ndarray) -> np.ndarray:
    """Mirror a lattice field across the lattice axis through the central site at 60 degrees."""
    return field.T.copy()


@dataclass(frozen=True)
class Viewport:
    """Square pixel grid placed over the lattice.

    The center site lands on pixel (center_row, center_col), one pixel covers sites_per_pixel
    lattice spacings, and the lattice is turned counterclockwise by rotation (radians).
    """

    image_size: int
    center_col: float
    center_row: float
    sites_per_pixel: float
    rotation: float = 0.0

    @classmethod
    def centered(cls, image_size: int, sites_per_pixel: float, rotation: float = 0.0) -> "Viewport":
        middle = (image_size - 1) / 2.0
        return cls(image_size, middle, middle, sites_per_pixel, rotation)

    @property
    def pixels_per_site(self) -> float:
        return 1.0 / self.sites_per_pixel


def resample_to_image(field: np.ndarray, viewport: Viewport, nearest: bool = False) -> np.ndarray:
    """Sample a lattice field onto the viewport's pixels, as float32.

    Linear sampling interpolates within each lattice triangle. Nearest sampling takes the
    closest site, so each site shows up as a hexagon. Pixels off the array are zero.
    """
    return _resample(
        np.ascontiguousarray(field, dtype=np.float64),
        viewport.image_size,
        viewport.center_col,
        viewport.center_row,
        viewport.sites_per_pixel,
        viewport.rotation,
        nearest,
    )


@njit(cache=True, parallel=True)
def _resample(field, image_size, center_col, center_row, sites_per_pixel, rotation, nearest):
    size = field.shape[0]
    center = size // 2
    cos_r, sin_r = math.cos(rotation), math.sin(rotation)
    image = np.zeros((image_size, image_size), dtype=np.float32)
    for row in prange(image_size):
        y_image = (center_row - row) * sites_per_pixel
        for col in range(image_size):
            x_image = (col - center_col) * sites_per_pixel
            x = cos_r * x_image + sin_r * y_image
            y = -sin_r * x_image + cos_r * y_image
            v = y / ROW_HEIGHT
            u = x + 0.5 * v
            i0 = math.floor(u)
            j0 = math.floor(v)
            fu = u - i0
            fv = v - j0
            i = i0 + center
            j = j0 + center
            if i < 0 or j < 0 or i + 1 >= size or j + 1 >= size:
                continue
            # split each lattice rhombus along its (1, 1) diagonal into two triangles
            if fu >= fv:
                w_origin, w_side, w_far = 1.0 - fu, fu - fv, fv
                side = field[i + 1, j]
            else:
                w_origin, w_side, w_far = 1.0 - fv, fv - fu, fu
                side = field[i, j + 1]
            origin = field[i, j]
            far = field[i + 1, j + 1]
            if nearest:
                if w_origin >= w_side and w_origin >= w_far:
                    image[row, col] = origin
                elif w_side >= w_far:
                    image[row, col] = side
                else:
                    image[row, col] = far
            else:
                image[row, col] = w_origin * origin + w_side * side + w_far * far
    return image
