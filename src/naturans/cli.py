"""Command-line tools for growing crystals, making galleries, and taking quick looks."""

import argparse
import json
import logging
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

from naturans.api import as_recipe, sweep, with_changes
from naturans.cache import cache_info, clear_cache, grow_result
from naturans.explore import (
    grow_gallery,
    perturbed_candidates,
    preset_candidates,
    write_specimen_gallery,
)
from naturans.geometry import outline
from naturans.look import get_look, load_render_settings, looks, save_render_settings
from naturans.presets import get_preset, presets
from naturans.recipe import growth_config, load_recipe, load_recipe_list, save_recipe
from naturans.render import read_image_provenance, render_quicklook, save_render
from naturans.results import load_result, save_result

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(prog="naturans", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    grow = commands.add_parser("grow", help="grow the crystal of a preset or a recipe")
    grow.add_argument("source", help="preset id, or recipe file (.toml or .json)")
    grow.add_argument("--seed", type=int, help="replace the recipe's seed")
    grow.add_argument("--stop-radius", type=int, help="grow to this tip radius instead")
    grow.add_argument("--no-cache", action="store_true", help="grow again even if cached")
    grow.add_argument("--output", type=Path, help="result file (default output/runs/<name>.npz)")
    grow.set_defaults(run=_grow)

    explore = commands.add_parser("explore", help="grow a gallery of candidate crystals")
    explore.add_argument("gallery_dir", type=Path)
    source = explore.add_mutually_exclusive_group(required=True)
    source.add_argument("--presets", action="store_true", help="every preset")
    source.add_argument("--candidates", type=Path, help="file listing candidate recipes")
    source.add_argument("--around", type=Path, help="random neighbors of this recipe")
    explore.add_argument("--count", type=int, default=15, help="candidates for --around")
    explore.add_argument("--spread", type=float, default=0.2, help="log-scale spread for --around")
    explore.add_argument("--seed", type=int, default=0)
    explore.add_argument("--stop-radius", type=int, default=220, help="for --presets, in sites")
    explore.add_argument("--max-steps", type=int, default=60000, help="for --presets")
    explore.add_argument("--columns", type=int, default=5)
    explore.set_defaults(run=_explore)

    sweep = commands.add_parser("sweep", help="grow a design over values of one or two parameters")
    sweep.add_argument("source", help="preset id, or recipe file (.toml or .json)")
    sweep.add_argument("gallery_dir", type=Path)
    sweep.add_argument(
        "--vary",
        action="append",
        required=True,
        metavar="NAME=VALUES",
        help="a parameter and its values, as 1.4,1.6,1.8 or start:stop:count; give once or twice",
    )
    sweep.add_argument("--stop-radius", type=int, help="grow to this tip radius instead")
    sweep.set_defaults(run=_sweep)

    quicklook = commands.add_parser("quicklook", help="diagnostic picture of a grown crystal")
    quicklook.add_argument("result", type=Path, help="result or crystal file")
    quicklook.add_argument("image", type=Path)
    quicklook.add_argument("--size", type=int, default=1200, help="image side in pixels")
    quicklook.set_defaults(run=_quicklook)

    render = commands.add_parser("render", help="render a grown crystal as a PNG image")
    render.add_argument("result", type=Path, help="result or crystal file")
    render.add_argument("image", type=Path)
    look = render.add_mutually_exclusive_group()
    look.add_argument("--settings", type=Path, help="render settings file")
    look.add_argument("--look", help="a named look, as listed by the looks command")
    render.add_argument("--size", type=int, help="canvas side in pixels, overriding the settings")
    render.set_defaults(run=_render)

    settings = commands.add_parser(
        "settings", help="write the default render settings, every entry, to a file"
    )
    settings.add_argument("output", type=Path)
    settings.add_argument("--look", help="start from this named look instead of the default")
    settings.set_defaults(run=_write_settings)

    list_looks = commands.add_parser("looks", help="list the named looks")
    list_looks.set_defaults(run=_list_looks)

    cut = commands.add_parser("outline", help="write the outline of a grown crystal as an SVG")
    cut.add_argument("result", type=Path, help="result or crystal file")
    cut.add_argument("svg", type=Path)
    cut.add_argument("--diameter", type=float, required=True, help="tip-to-tip size in mm")
    cut.set_defaults(run=_outline)

    list_presets = commands.add_parser("presets", help="list the presets")
    list_presets.set_defaults(run=_list_presets)

    preset = commands.add_parser("preset", help="write a preset's recipe to a file to edit")
    preset.add_argument("id", help="preset id, as listed by the presets command")
    preset.add_argument("output", type=Path, help="recipe file (.toml or .json)")
    preset.set_defaults(run=_write_preset)

    cache = commands.add_parser("cache", help="show where cached results are, or clear them")
    cache.add_argument("--clear", action="store_true", help="delete every cached result")
    cache.set_defaults(run=_cache)

    provenance = commands.add_parser(
        "provenance", help="print the provenance record embedded in a rendered image"
    )
    provenance.add_argument("image", type=Path)
    provenance.set_defaults(run=_print_provenance)

    arguments = parser.parse_args()
    # progress goes to stderr, so stdout carries only the paths of what was written
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    arguments.run(arguments)


def _grow(arguments: argparse.Namespace) -> None:
    recipe = with_changes(
        as_recipe(arguments.source), seed=arguments.seed, stop_radius=arguments.stop_radius
    )
    output = arguments.output or Path("output") / "runs" / f"{recipe.name}.npz"
    result = grow_result(recipe, use_cache=not arguments.no_cache, progress=_log_progress)
    save_result(result, output)
    print(f"{output}: {result.duration} steps, tip radius {result.extent:.0f} sites")


def _log_progress(step: int, tip_radius: int) -> None:
    logger.info("step %d, tip radius %d sites", step, tip_radius)


def _explore(arguments: argparse.Namespace) -> None:
    if arguments.presets:
        candidates = preset_candidates(arguments.stop_radius, arguments.max_steps, arguments.seed)
    elif arguments.candidates:
        candidates = [growth_config(recipe) for recipe in load_recipe_list(arguments.candidates)]
    else:
        base = growth_config(load_recipe(arguments.around))
        candidates = perturbed_candidates(base, arguments.count, arguments.spread, arguments.seed)
    sheet_path = grow_gallery(candidates, arguments.gallery_dir, columns=arguments.columns)
    print(sheet_path)


def _quicklook(arguments: argparse.Namespace) -> None:
    result = load_result(arguments.result)
    arguments.image.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(render_quicklook(result, arguments.size)).save(arguments.image)


def _render(arguments: argparse.Namespace) -> None:
    if arguments.settings:
        settings = load_render_settings(arguments.settings)
    else:
        settings = get_look(arguments.look or "dark-field-ice")
    if arguments.size is not None:
        settings = replace(settings, size=arguments.size)
    save_render(load_result(arguments.result), settings, arguments.image)
    print(arguments.image)


def _write_settings(arguments: argparse.Namespace) -> None:
    save_render_settings(get_look(arguments.look or "dark-field-ice"), arguments.output)
    print(arguments.output)


def _print_provenance(arguments: argparse.Namespace) -> None:
    print(json.dumps(read_image_provenance(arguments.image), indent=2))


def _list_presets(arguments: argparse.Namespace) -> None:
    for entry in presets():
        print(f"{entry.id:26}  {entry.title} ({entry.location})")


def _write_preset(arguments: argparse.Namespace) -> None:
    entry = get_preset(arguments.id)
    save_recipe(entry.recipe, arguments.output)
    print(arguments.output)


def _cache(arguments: argparse.Namespace) -> None:
    if arguments.clear:
        print(f"deleted {clear_cache()} cached results")
        return
    info = cache_info()
    print(f"{info.directory}: {info.entries} results, {info.size_bytes / 1e6:.1f} MB")


def _list_looks(arguments: argparse.Namespace) -> None:
    for name, settings in looks().items():
        kinds = ", ".join(layer.kind for layer in settings.layers)
        print(f"{name:16}  layers: {kinds}")


def _sweep(arguments: argparse.Namespace) -> None:
    values = dict(_parse_vary(item) for item in arguments.vary)
    result = sweep(
        arguments.source,
        values,
        stop_radius=arguments.stop_radius,
        progress=lambda number, total, item: logger.info("[%d/%d] %s", number, total, item.name),
    )
    columns = len(result.values[-1])
    print(write_specimen_gallery(result.specimens, arguments.gallery_dir, columns, result.names))


def _parse_vary(item: str) -> tuple[str, list[float]]:
    """NAME=1.4,1.6,1.8 or NAME=start:stop:count into the name and its values."""
    name, _, text = item.partition("=")
    if not text:
        raise SystemExit(f"--vary {item}: expected NAME=VALUES")
    if ":" in text:
        start, stop, count = text.split(":")
        return name, [float(value) for value in np.linspace(float(start), float(stop), int(count))]
    return name, [float(value) for value in text.split(",")]


def _outline(arguments: argparse.Namespace) -> None:
    shape = outline(load_result(arguments.result), arguments.diameter)
    shape.save(arguments.svg)
    width, height = shape.size_mm
    print(f"{arguments.svg}: {width:.1f} x {height:.1f} mm, {shape.area_mm2:.0f} square mm")


if __name__ == "__main__":
    main()
