import numpy as np
import pytest
from PIL import Image

from naturans.color import linear_to_srgb
from naturans.raster import downsample, encode_srgb8, srgb_icc_profile


def test_downsampling_averages_in_linear_light():
    checkerboard = np.indices((64, 64)).sum(axis=0) % 2
    image = np.repeat(checkerboard[..., None], 3, axis=2).astype(np.float32)
    small = downsample(image, 16)
    assert small.shape == (16, 16, 3)
    assert small[4:12, 4:12].mean() == pytest.approx(0.5, abs=0.02)
    assert downsample(image, 64) is image


def test_encoding_is_seeded_and_within_the_dither_of_the_exact_value():
    random = np.random.default_rng(0)
    linear = random.random((40, 40, 3), dtype=np.float32)
    first, second = encode_srgb8(linear, seed=3), encode_srgb8(linear, seed=3)
    assert first.mode == "RGB" and first.size == (40, 40)
    assert np.array_equal(np.asarray(first), np.asarray(second))
    assert not np.array_equal(np.asarray(first), np.asarray(encode_srgb8(linear, seed=4)))
    exact = linear_to_srgb(linear) * 255.0
    # the triangular dither spans two levels, so no pixel ends up more than 1.5 levels off
    assert np.abs(np.asarray(first).astype(np.float64) - exact).max() < 1.5


def test_icc_profile_is_srgb_and_identical_on_every_call(tmp_path):
    profile = srgb_icc_profile()
    assert profile == srgb_icc_profile()
    path = tmp_path / "image.png"
    Image.new("RGB", (4, 4)).save(path, icc_profile=profile)
    with Image.open(path) as image:
        assert image.info["icc_profile"] == profile
