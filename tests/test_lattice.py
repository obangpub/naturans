import math

import numpy as np

from naturans.lattice import (
    NEIGHBOR_OFFSETS,
    ROW_HEIGHT,
    Viewport,
    array_size,
    hexagon_mask,
    reflect_across_branch_axis,
    resample_to_image,
    rotate_sixty_degrees,
)


def _site_coordinates(size: int) -> tuple[np.ndarray, np.ndarray]:
    offsets = np.arange(size, dtype=np.float64) - size // 2
    di, dj = np.meshgrid(offsets, offsets, indexing="ij")
    return di - 0.5 * dj, ROW_HEIGHT * dj


def test_neighbor_bonds_have_unit_length_and_sixty_degree_spacing():
    angles = []
    for di, dj in NEIGHBOR_OFFSETS:
        x, y = di - 0.5 * dj, ROW_HEIGHT * dj
        assert math.isclose(math.hypot(x, y), 1.0)
        angles.append(math.degrees(math.atan2(y, x)) % 360.0)
    assert np.allclose(angles, [0.0, 60.0, 120.0, 180.0, 240.0, 300.0])


def test_hexagon_mask_has_centered_hexagonal_number_of_sites():
    radius = 17
    mask = hexagon_mask(radius)
    assert mask.shape == (array_size(radius), array_size(radius))
    assert mask.sum() == 3 * radius * (radius + 1) + 1


def test_rotation_preserves_distance_from_center_and_has_order_six():
    radius = 12
    mask = hexagon_mask(radius)
    random = np.random.default_rng(0)
    field = np.where(mask, random.random(mask.shape), 0.0)
    x, y = _site_coordinates(mask.shape[0])
    squared_distance = np.where(mask, x * x + y * y, 0.0)

    assert np.allclose(rotate_sixty_degrees(squared_distance), squared_distance)
    rotated = field
    for _ in range(6):
        assert not np.array_equal(rotate_sixty_degrees(rotated), rotated)
        rotated = rotate_sixty_degrees(rotated)
    assert np.array_equal(rotated, field)


def test_reflection_preserves_distance_from_center_and_is_an_involution():
    mask = hexagon_mask(9)
    x, y = _site_coordinates(mask.shape[0])
    squared_distance = np.where(mask, x * x + y * y, 0.0)
    assert np.allclose(reflect_across_branch_axis(squared_distance), squared_distance)
    assert np.array_equal(reflect_across_branch_axis(reflect_across_branch_axis(mask)), mask)


def test_linear_resampling_reproduces_cartesian_coordinates():
    size = array_size(40)
    x, y = _site_coordinates(size)
    image_size, sites_per_pixel = 64, 0.37
    viewport = Viewport.centered(image_size, sites_per_pixel)
    half = (image_size - 1) / 2.0
    pixel_x = (np.arange(image_size) - half) * sites_per_pixel
    pixel_y = (half - np.arange(image_size)) * sites_per_pixel

    assert np.allclose(resample_to_image(x, viewport), pixel_x[None, :], atol=1e-4)
    assert np.allclose(resample_to_image(y, viewport), pixel_y[:, None], atol=1e-4)


def test_rotation_argument_turns_the_lattice_counterclockwise():
    size = array_size(40)
    x, _ = _site_coordinates(size)
    image_size, sites_per_pixel = 65, 0.5
    viewport = Viewport.centered(image_size, sites_per_pixel, rotation=math.pi / 2.0)
    quarter_turn = resample_to_image(x, viewport)
    # after a quarter turn counterclockwise, the lattice +x axis points up
    assert quarter_turn[0, image_size // 2] > 0.0
    assert quarter_turn[-1, image_size // 2] < 0.0
    assert math.isclose(quarter_turn[image_size // 2, 0], 0.0, abs_tol=1e-5)


def test_nearest_resampling_returns_site_values_only():
    size = array_size(20)
    random = np.random.default_rng(1)
    field = random.integers(0, 1000, (size, size)).astype(np.float64)
    image = resample_to_image(field, Viewport.centered(80, 0.21, rotation=0.3), nearest=True)
    assert np.isin(image, field).all()


def test_viewport_center_places_the_central_site():
    size = array_size(20)
    field = np.zeros((size, size))
    field[size // 2, size // 2] = 1.0
    viewport = Viewport(image_size=50, center_col=12.0, center_row=31.0, sites_per_pixel=0.25)
    image = resample_to_image(field, viewport)
    assert np.unravel_index(image.argmax(), image.shape) == (31, 12)
    assert image.dtype == np.float32
