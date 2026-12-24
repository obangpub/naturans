"""The performance targets of the first release, measured from an empty cache."""

import asyncio
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import pytest

import naturans as nat
from naturans.api import with_changes

GROW_RADIUS = 300
RENDER_SIZE = 4096


@pytest.fixture(scope="module", autouse=True)
def compiled():
    # compile the kernels first, so that compiling is not counted
    nat.grow(with_changes(nat.get_preset("lace").recipe, stop_radius=20), cache=False)


@pytest.fixture(scope="module")
def rendering():
    specimen = nat.grow(
        with_changes(nat.get_preset("fig02-stellar-dendrite").recipe, stop_radius=GROW_RADIUS)
    )
    return specimen.render(size=RENDER_SIZE)


@pytest.mark.parametrize("preset", ["fig02-stellar-dendrite", "lace", "fern-star"])
def test_a_crystal_of_radius_300_grows_within_a_minute(preset, timing):
    recipe = with_changes(nat.get_preset(preset).recipe, stop_radius=GROW_RADIUS)
    start = time.perf_counter()
    specimen = nat.grow(recipe, cache=False)
    seconds = time.perf_counter() - start
    assert specimen.result.extent >= GROW_RADIUS
    timing(f"grow {preset}, radius 300", seconds, 60.0, f"{specimen.result.duration} steps")


def test_a_4096_pixel_render_takes_under_30_seconds(timing):
    specimen = nat.grow(
        with_changes(nat.get_preset("fig02-stellar-dendrite").recipe, stop_radius=GROW_RADIUS)
    )
    start = time.perf_counter()
    specimen.render(size=RENDER_SIZE)
    timing("render 4096 pixels", time.perf_counter() - start, 30.0, "dark-field-ice")


@pytest.mark.parametrize("bits", [8, 16])
def test_exporting_the_render_takes_under_10_seconds(rendering, bits, timing):
    settings = rendering.settings
    image = replace(
        rendering, settings=replace(settings, output=replace(settings.output, bit_depth=bits))
    )
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "export.png"
        start = time.perf_counter()
        image.save(path)
        seconds = time.perf_counter() - start
        megabytes = path.stat().st_size / 2**20
    timing(f"export {bits}-bit PNG", seconds, 10.0, f"{megabytes:.0f} MB")


def test_the_studio_shows_a_gallery_of_12_within_a_minute(timing):
    from nicegui.testing.user_simulation import user_simulation

    from naturans.studio.app import GALLERY_COUNT, GALLERY_RADIUS, root

    async def run() -> float:
        async with user_simulation(root=root) as user:
            await user.open("/")
            start = time.perf_counter()
            user.find(marker="vary").click()
            await user.should_see(f"{GALLERY_COUNT} crystals", retries=6000)
            return time.perf_counter() - start

    seconds = asyncio.run(run())
    timing(f"studio gallery of {GALLERY_COUNT}", seconds, 60.0, f"radius {GALLERY_RADIUS}")
