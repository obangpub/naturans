from dataclasses import replace

import numpy as np
import png
import pytest
import tifffile
from PIL import Image

import naturans as nat
from naturans.look import Background, Output
from naturans.raster import encode_srgb8, encode_srgb16, srgb_icc_profile
from naturans.recipe import growth_config
from naturans.render import read_image_provenance, read_image_recipe, render_image
from naturans.results import result_hash

SIZE = 96


@pytest.fixture(scope="module")
def specimen():
    return nat.grow("fern-star", stop_radius=40)


def _settings(transparent: bool = False, bit_depth: int = 8) -> nat.RenderSettings:
    background = Background(kind="transparent") if transparent else Background()
    return nat.RenderSettings(
        size=SIZE, background=background, output=Output(bit_depth=bit_depth, dither_seed=3)
    )


def test_transparent_render_is_premultiplied_rgba(specimen):
    rgba = render_image(specimen.result, _settings(transparent=True))
    assert rgba.shape == (SIZE, SIZE, 4) and rgba.dtype == np.float32
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    assert alpha.min() >= 0.0 and alpha.max() <= 1.0
    # premultiplied, and light never exceeds coverage
    assert (rgb <= alpha[..., None] + 1e-6).all()
    # the far corners are empty; the crystal is covered, though the dark-field ice keeps
    # broad interiors partly clear
    assert alpha[:4, :4].max() == 0.0
    assert alpha[SIZE // 2, SIZE // 2] > 0.2
    assert render_image(specimen.result, _settings()).shape == (SIZE, SIZE, 3)


def test_transparent_render_over_black_equals_a_black_background(specimen):
    rgba = render_image(specimen.result, _settings(transparent=True))
    black = replace(_settings(), background=Background(inner="#000000", outer="#000000"))
    assert np.array_equal(rgba[..., :3], render_image(specimen.result, black))


def test_eight_bit_rgba_png(specimen, tmp_path):
    rendering = specimen.render(_settings(transparent=True))
    path = rendering.save(tmp_path / "clear.png")
    with Image.open(path) as image:
        assert image.mode == "RGBA" and image.info["icc_profile"] == srgb_icc_profile()
        assert np.array_equal(np.asarray(image), np.asarray(encode_srgb8(rendering.linear, 3)))
    assert np.asarray(rendering.image()).shape == (SIZE, SIZE, 4)


@pytest.mark.parametrize("transparent", [False, True])
def test_sixteen_bit_png_decodes_to_the_encoded_levels(specimen, tmp_path, transparent):
    rendering = specimen.render(_settings(transparent, bit_depth=16))
    path = rendering.save(tmp_path / "deep.png")
    width, height, rows, info = png.Reader(filename=str(path)).read()
    channels = 4 if transparent else 3
    assert (width, height, info["bitdepth"], info["planes"]) == (SIZE, SIZE, 16, channels)
    decoded = np.array([np.asarray(row, dtype=np.uint16) for row in rows]).reshape(
        SIZE, SIZE, channels
    )
    assert np.array_equal(decoded, encode_srgb16(rendering.linear))
    assert read_image_recipe(path).render == rendering.settings
    assert read_image_provenance(path)["operation"] == "render"


@pytest.mark.parametrize(
    ("transparent", "bit_depth"), [(False, 8), (True, 8), (False, 16), (True, 16)]
)
def test_tiff_holds_the_pixels_profile_recipe_and_provenance(
    specimen, tmp_path, transparent, bit_depth
):
    rendering = specimen.render(_settings(transparent, bit_depth))
    path = rendering.save(tmp_path / "print.tif")
    with tifffile.TiffFile(path) as tiff:
        page = tiff.pages[0]
        pixels = page.asarray()
        assert page.tags["InterColorProfile"].value == srgb_icc_profile()
        assert page.photometric == tifffile.PHOTOMETRIC.RGB
    expected = (
        np.asarray(encode_srgb8(rendering.linear, 3))
        if bit_depth == 8
        else encode_srgb16(rendering.linear)
    )
    assert pixels.dtype == expected.dtype and np.array_equal(pixels, expected)
    recipe = read_image_recipe(path)
    assert recipe.render == rendering.settings
    assert growth_config(recipe) == growth_config(specimen.recipe)
    assert read_image_provenance(path)["input_provenance"]["result"]["operation"] == "grow"


@pytest.mark.parametrize("suffix", [".png", ".tif"])
def test_images_regrow_into_the_same_file(specimen, tmp_path, suffix):
    first = specimen.render(_settings(transparent=True, bit_depth=16)).save(tmp_path / f"a{suffix}")
    again = nat.load(first)
    assert result_hash(again.result) == result_hash(specimen.result)
    second = again.render().save(tmp_path / f"b{suffix}")
    assert second.read_bytes() == first.read_bytes()
    assert nat.provenance(first)["operation"] == "render"


def test_other_image_formats_are_refused(specimen, tmp_path):
    with pytest.raises(ValueError, match=".png, .tif, or .tiff"):
        specimen.render(_settings()).save(tmp_path / "image.jpg")
