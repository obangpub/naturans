"""Reference crystals and renders that guard the simulation and the look against drift.

Each fixture is a preset grown to a small radius. Its crystal is stored as
an .npz file, and its 256-pixel render with the default scene and style as an 8-bit sRGB PNG,
both in tests/reference. Growing a fixture must reproduce the stored crystal, and rendering the
stored crystal must match the stored image within RENDER_TOLERANCE. Rendering from the stored
crystal keeps the two checks apart: a change in the look fails only the render test.

After a deliberate change, rewrite the references with

    uv run pytest tests/test_reference.py --regenerate-references

and look at the new images before committing them.
"""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from naturans.config import GrowthConfig
from naturans.look import get_look
from naturans.presets import get_preset, preset_config
from naturans.raster import encode_srgb8
from naturans.render import render_image
from naturans.simulation import Crystal, crystal_result, grow_crystal, load_crystal, save_crystal

REFERENCE_DIR = Path(__file__).parent / "reference"
RENDER_SIZE = 256
DITHER_SEED = 0
# largest and mean difference allowed between a render and its reference, in 8-bit levels
RENDER_TOLERANCE = (2, 0.1)

# thin branches, a broad plate with vapor drift, and the vapor noise
FIXTURES = ("fig02-stellar-dendrite", "fig02-sectored-plate", "fig16-noisy-dendrite")
# one fixture is also rendered at a size where the bloom is computed on a reduced image; its
# reference was made with the bloom computed at full size
LARGE_FIXTURE, LARGE_SIZE = "fig02-stellar-dendrite", 1024
# each named look other than the default is also rendered on one fixture
LOOK_FIXTURE, LOOKS = "fig02-stellar-dendrite", ("frosted-glass", "ink-line", "paper-cut")


def fixture_config(label: str) -> GrowthConfig:
    return preset_config(get_preset(label), stop_radius=60, max_steps=20000, seed=1)


def render_reference_image(
    crystal: Crystal, size: int = RENDER_SIZE, look: str = "dark-field-ice"
) -> np.ndarray:
    """A named look (the default one unless given) at the given size, as 8-bit sRGB."""
    linear = render_image(crystal_result(crystal), replace(get_look(look), size=size))
    return np.asarray(encode_srgb8(linear, DITHER_SEED))


@pytest.fixture
def regenerate(request) -> bool:
    return request.config.getoption("--regenerate-references")


@pytest.mark.parametrize("label", FIXTURES)
def test_fixture_grows_into_its_reference_crystal(label, regenerate):
    path = REFERENCE_DIR / f"{label}.npz"
    grown = grow_crystal(fixture_config(label))
    if regenerate:
        save_crystal(grown, path)
    reference = load_crystal(path)

    assert grown.config == reference.config
    assert (grown.steps, grown.tip_radius) == (reference.steps, reference.tip_radius)
    for field in ("attached", "attach_step", "crystal_mass", "vapor", "boundary_mass"):
        grown_field, reference_field = getattr(grown, field), getattr(reference, field)
        assert grown_field.dtype == reference_field.dtype, field
        assert np.array_equal(grown_field, reference_field), field


@pytest.mark.parametrize(
    ("label", "size", "look"),
    [(label, RENDER_SIZE, "dark-field-ice") for label in FIXTURES]
    + [(LARGE_FIXTURE, LARGE_SIZE, "dark-field-ice")]
    + [(LOOK_FIXTURE, RENDER_SIZE, look) for look in LOOKS],
)
def test_render_of_reference_crystal_matches_its_reference_image(
    label, size, look, regenerate, tmp_path
):
    name = label + ("" if size == RENDER_SIZE else f"-{size}")
    name += "" if look == "dark-field-ice" else f"-{look}"
    path = REFERENCE_DIR / f"{name}.png"
    rendered = render_reference_image(load_crystal(REFERENCE_DIR / f"{label}.npz"), size, look)
    if regenerate:
        Image.fromarray(rendered).save(path)
    reference = np.asarray(Image.open(path).convert("RGB"))

    assert rendered.shape == reference.shape
    difference = np.abs(rendered.astype(np.int16) - reference.astype(np.int16))
    largest, mean = int(difference.max()), float(difference.mean())
    if largest > RENDER_TOLERANCE[0] or mean > RENDER_TOLERANCE[1]:
        Image.fromarray(rendered).save(tmp_path / f"{name}.png")
        pytest.fail(
            f"{name}: largest difference {largest} levels, mean {mean:.3f} "
            f"(allowed {RENDER_TOLERANCE[0]} and {RENDER_TOLERANCE[1]}); "
            f"new render saved to {tmp_path}"
        )
