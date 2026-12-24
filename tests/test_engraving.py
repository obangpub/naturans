import json
import tomllib

import numpy as np
import pytest
import tifffile
from PIL import Image

import naturans as nat
from naturans.engraving import engraving
from naturans.render import PNG_PROVENANCE_KEY, PNG_RECIPE_KEY


@pytest.fixture(scope="module")
def specimen():
    return nat.grow("fern-star", stop_radius=100)


def test_depth_map_has_the_size_and_area_of_the_crystal(specimen):
    depth_map = specimen.engraving(60.0, pixel_mm=0.1, margin_mm=2.0)
    assert depth_map.depth.shape == (640, 640)
    assert depth_map.size_mm == pytest.approx(64.0)
    engraved = depth_map.depth > 0.0
    # the engraved pixels cover the area inside the traced outline
    area = engraved.sum() * 0.1**2
    assert area == pytest.approx(specimen.outline(60.0).area_mm2, rel=0.02)
    # one branch points up, and the crystal spans the diameter from tip to tip
    rows = np.flatnonzero(engraved.any(axis=1))
    assert (rows[-1] - rows[0] + 1) * 0.1 == pytest.approx(60.0, abs=0.3)
    top_columns = np.flatnonzero(engraved[rows[0]])
    assert top_columns.mean() == pytest.approx((640 - 1) / 2.0, abs=1.0)


def test_depth_follows_age_and_ridges_above_the_base(specimen):
    on_crystal = specimen.engraving(60.0).depth
    on_crystal = on_crystal[on_crystal > 0.0]
    assert on_crystal.min() >= 0.2 - 1e-6 and on_crystal.max() <= 1.0
    # the ridges reach their full share, though pixels fall between sites
    ridges = specimen.engraving(60.0, age_share=0.0, ridges_share=0.8).depth
    assert 0.99 < ridges.max() <= 1.0
    # the oldest ice, at the center, is engraved deepest
    by_age = specimen.engraving(60.0, age_share=0.8, ridges_share=0.0, age="fraction_grown").depth
    middle = by_age.shape[0] // 2
    assert by_age[middle - 2 : middle + 3, middle - 2 : middle + 3].min() > 0.95


@pytest.mark.parametrize(("name", "bits"), [("map.png", 8), ("map.png", 16), ("map.tif", 16)])
def test_saved_maps_keep_depth_resolution_and_recipe(specimen, tmp_path, name, bits):
    depth_map = specimen.engraving(60.0, pixel_mm=0.1)
    path = depth_map.save(tmp_path / name, bits=bits)
    maximum = 2**bits - 1
    expected = np.round((1.0 - depth_map.depth) * maximum)
    if path.suffix == ".png":
        image = Image.open(path)
        assert image.mode == ("L" if bits == 8 else "I;16")
        assert image.info["dpi"] == pytest.approx((254.0, 254.0))
        recipe, record = image.info[PNG_RECIPE_KEY], json.loads(image.info[PNG_PROVENANCE_KEY])
        pixels = np.asarray(image)
    else:
        with tifffile.TiffFile(path) as tiff:
            page = tiff.pages[0]
            assert page.dtype == np.uint16
            assert page.tags["XResolution"].value == (254, 1)
            assert page.tags["ResolutionUnit"].value == 2  # inches
            stored = json.loads(page.description)
            recipe, record = stored[PNG_RECIPE_KEY], json.loads(stored[PNG_PROVENANCE_KEY])
            pixels = page.asarray()
    np.testing.assert_array_equal(pixels, expected)
    assert tomllib.loads(recipe) == specimen.result.recipe
    assert record["operation"] == "engrave"
    assert record["input_provenance"]["result"]["operation"] == "grow"
    # paper stays white
    assert pixels[0, 0] == maximum


def test_engraving_refuses_bad_values(specimen, tmp_path):
    with pytest.raises(ValueError, match="positive"):
        engraving(specimen.result, 0.0)
    with pytest.raises(ValueError, match="must not be negative or exceed 1"):
        engraving(specimen.result, 60.0, base=0.5, age_share=0.4, ridges_share=0.4)
    with pytest.raises(ValueError, match="must not be negative or exceed 1"):
        engraving(specimen.result, 60.0, ridges_share=-0.1)
    depth_map = specimen.engraving(60.0)
    with pytest.raises(ValueError, match="8 or 16"):
        depth_map.save(tmp_path / "map.png", bits=12)
    with pytest.raises(ValueError, match=".png, .tif"):
        depth_map.save(tmp_path / "map.jpg")
