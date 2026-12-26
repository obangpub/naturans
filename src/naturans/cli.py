"""Command-line tools for growing crystals, making galleries, and taking quick looks."""

import argparse
import json
import logging
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
from PIL import Image

from naturans.api import as_recipe, fit, grow, sweep, with_changes
from naturans.cache import cache_info, clear_cache, grow_result
from naturans.engraving import engraving
from naturans.explore import (
    Screen,
    grow_gallery,
    perturbed_candidates,
    preset_candidates,
    write_specimen_gallery,
)
from naturans.fabrication import FabricationCheck, check, get_process, prepare, processes
from naturans.geometry import outline
from naturans.look import get_look, load_render_settings, looks, save_render_settings
from naturans.presets import get_preset, presets
from naturans.recipe import growth_config, load_recipe, load_recipe_list, save_recipe
from naturans.render import read_image_provenance, render_quicklook, save_render
from naturans.results import load_result, save_result
from naturans.studio import DEFAULT_PORT
from naturans.studio import run as run_studio

logger = logging.getLogger(__name__)
# seconds between log lines about the progress of a growth
LOG_INTERVAL = 2.0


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
    _add_screen_arguments(explore)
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
    _add_screen_arguments(sweep)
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

    cut = commands.add_parser(
        "outline", help="write the outline of a grown crystal as an SVG or DXF for cutting"
    )
    cut.add_argument("result", type=Path, help="result or crystal file")
    cut.add_argument("svg", type=Path, help="outline file: .svg or .dxf")
    cut.add_argument("--diameter", type=float, required=True, help="tip-to-tip size in mm")
    cut.set_defaults(run=_outline)

    engrave = commands.add_parser(
        "engrave", help="write a grayscale depth map of a grown crystal for laser engraving"
    )
    engrave.add_argument("result", type=Path, help="result or crystal file")
    engrave.add_argument("image", type=Path, help="depth map: .png, .tif, or .tiff")
    engrave.add_argument("--diameter", type=float, required=True, help="tip-to-tip size in mm")
    engrave.add_argument(
        "--age", type=float, default=0.4, help="share of the depth that follows age, 0 to 1"
    )
    engrave.add_argument(
        "--ridges", type=float, default=0.4, help="share of the depth that follows ridges, 0 to 1"
    )
    _add_age_arguments(engrave)
    engrave.add_argument("--pixel", type=float, default=0.1, help="pixel size in mm")
    engrave.add_argument(
        "--base", type=float, default=0.2, help="least depth on the crystal, 0 to 1"
    )
    engrave.add_argument("--bits", type=int, choices=[8, 16], default=8)
    engrave.set_defaults(run=_engrave)

    studio = commands.add_parser("studio", help="open naturans studio in the web browser")
    studio.add_argument("--port", type=int, default=DEFAULT_PORT)
    studio.add_argument(
        "--no-browser", action="store_true", help="start the studio without opening a browser"
    )
    studio.set_defaults(run=_studio)

    list_processes = commands.add_parser("processes", help="list the process profiles")
    list_processes.set_defaults(run=_list_processes)

    check_command = commands.add_parser(
        "check", help="check whether a grown crystal can be made by a process"
    )
    check_command.add_argument("result", type=Path, help="result or crystal file")
    check_command.add_argument("--process", required=True, help="process profile id")
    check_command.add_argument("--diameter", type=float, required=True, help="tip to tip, in mm")
    check_command.set_defaults(run=_check)

    fit_command = commands.add_parser(
        "fit", help="grow a design at the largest size a process can make"
    )
    fit_command.add_argument("source", help="preset id, or recipe file (.toml or .json)")
    fit_command.add_argument("--process", required=True, help="process profile id")
    fit_command.add_argument("--diameter", type=float, required=True, help="tip to tip, in mm")
    fit_command.add_argument("--output", type=Path, help="result file for the crystal found")
    fit_command.set_defaults(run=_fit)

    fabricate = commands.add_parser(
        "fabricate", help="make the part that a recipe's [fabrication] section asks for"
    )
    fabricate.add_argument("source", help="recipe file (.toml or .json)")
    fabricate.add_argument("output", type=Path, help="part file: .svg, .dxf, .stl, or .3mf")
    fabricate.add_argument("--comparison", type=Path, help="PNG comparing the changes")
    fabricate.set_defaults(run=_fabricate)

    prepare_command = commands.add_parser(
        "prepare", help="prepare a grown crystal for a process: SVG to cut, STL or 3MF to print"
    )
    prepare_command.add_argument("result", type=Path, help="result or crystal file")
    prepare_command.add_argument("output", type=Path, help="part file: .svg, .stl, or .3mf")
    prepare_command.add_argument(
        "--thickness", type=float, help="part thickness in mm, for .stl and .3mf"
    )
    prepare_command.add_argument(
        "--age", type=float, help="relief in mm above the thickness, rising with age"
    )
    prepare_command.add_argument(
        "--ridges", type=float, help="relief in mm above the thickness, along the ridges"
    )
    _add_age_arguments(prepare_command)
    prepare_command.add_argument("--process", required=True, help="process profile id")
    prepare_command.add_argument("--diameter", type=float, required=True, help="tip to tip, mm")
    prepare_command.add_argument("--prune", type=float, help="remove narrow spurs shorter, mm")
    prepare_command.add_argument(
        "--thicken", choices=["uniform", "tapered", "none"], default="uniform"
    )
    prepare_command.add_argument("--frame", type=float, help="ring through the tips, width mm")
    prepare_command.add_argument("--loop", type=float, help="hanging loop, hole diameter mm")
    prepare_command.add_argument("--comparison", type=Path, help="PNG comparing the changes")
    prepare_command.set_defaults(run=_prepare)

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
    result = grow_result(recipe, use_cache=not arguments.no_cache, progress=_ProgressLog())
    save_result(result, output)
    print(f"{output}: {result.duration} steps, tip radius {result.extent:.0f} sites")


class _ProgressLog:
    """Logs growth progress, at most once every LOG_INTERVAL seconds."""

    def __init__(self) -> None:
        self.last = time.perf_counter()

    def __call__(self, step: int, tip_radius: int) -> None:
        now = time.perf_counter()
        if now - self.last >= LOG_INTERVAL:
            self.last = now
            logger.info("step %d, tip radius %d sites", step, tip_radius)


def _explore(arguments: argparse.Namespace) -> None:
    if arguments.presets:
        candidates = preset_candidates(arguments.stop_radius, arguments.max_steps, arguments.seed)
    elif arguments.candidates:
        candidates = [growth_config(recipe) for recipe in load_recipe_list(arguments.candidates)]
    else:
        base = growth_config(load_recipe(arguments.around))
        candidates = perturbed_candidates(base, arguments.count, arguments.spread, arguments.seed)
    sheet_path = grow_gallery(
        candidates, arguments.gallery_dir, columns=arguments.columns, screen=_screen(arguments)
    )
    print(sheet_path)


def _add_screen_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument("--process", help="check every design against this process profile")
    command.add_argument("--diameter", type=float, help="tip-to-tip size in mm for --process")


def _screen(arguments: argparse.Namespace) -> Screen | None:
    if (arguments.process is None) != (arguments.diameter is None):
        raise SystemExit("--process and --diameter go together")
    if arguments.process is None:
        return None
    return get_process(arguments.process), arguments.diameter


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
    print(
        write_specimen_gallery(
            result.specimens,
            arguments.gallery_dir,
            columns,
            result.names,
            screen=_screen(arguments),
        )
    )


def _parse_vary(item: str) -> tuple[str, list[float]]:
    """NAME=1.4,1.6,1.8 or NAME=start:stop:count into the name and its values."""
    name, _, text = item.partition("=")
    if not text:
        raise SystemExit(f"--vary {item}: expected NAME=VALUES")
    if ":" in text:
        start, stop, count = text.split(":")
        return name, [float(value) for value in np.linspace(float(start), float(stop), int(count))]
    return name, [float(value) for value in text.split(",")]


def _add_age_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--age-by",
        choices=["steps", "fraction_grown"],
        default="steps",
        help="age as the time since the ice froze, or as the share of the crystal grown after it",
    )
    command.add_argument(
        "--age-power",
        type=float,
        default=1.0,
        help="above 1 keeps the height to the oldest ice; below 1, young ice rises quickly too",
    )


def _engrave(arguments: argparse.Namespace) -> None:
    depth_map = engraving(
        load_result(arguments.result),
        arguments.diameter,
        base=arguments.base,
        age_share=arguments.age,
        ridges_share=arguments.ridges,
        age=arguments.age_by,
        age_power=arguments.age_power,
        pixel_mm=arguments.pixel,
    )
    depth_map.save(arguments.image, bits=arguments.bits)
    pixels = depth_map.depth.shape[0]
    print(
        f"{arguments.image}: {pixels} x {pixels} pixels, {depth_map.size_mm:g} mm square at "
        f"{25.4 / arguments.pixel:g} dpi"
    )


def _studio(arguments: argparse.Namespace) -> None:
    run_studio(port=arguments.port, show=not arguments.no_browser)


def _outline(arguments: argparse.Namespace) -> None:
    shape = outline(load_result(arguments.result), arguments.diameter)
    shape.save(arguments.svg)
    width, height = shape.size_mm
    print(f"{arguments.svg}: {width:.1f} x {height:.1f} mm, {shape.area_mm2:.0f} square mm")


def _list_processes(arguments: argparse.Namespace) -> None:
    for process in processes():
        print(f"{process.id:20}  {process.title} (narrowest feature {process.min_feature_mm:g} mm)")


def _report_check(result: FabricationCheck) -> None:
    verdict = "can be made" if result.passed else "cannot be made as it is"
    print(
        f"{result.process}, {result.diameter_mm:g} mm: {verdict} "
        f"(lattice spacing {result.spacing_mm:.2f} mm, {100 * result.thin_fraction:.1f} % of "
        f"the area too narrow, {result.pieces} piece{'s' if result.pieces != 1 else ''})"
    )
    for finding in result.findings:
        print(f"  {finding}")


def _check(arguments: argparse.Namespace) -> None:
    shape = outline(load_result(arguments.result), arguments.diameter)
    _report_check(check(shape, get_process(arguments.process)))


def _fit(arguments: argparse.Namespace) -> None:
    found = fit(arguments.source, arguments.process, arguments.diameter)
    for radius, result in found.tried:
        logger.info(
            "radius %d: %.1f %% too narrow, %d pieces",
            radius,
            100 * result.thin_fraction,
            result.pieces,
        )
    radius = found.specimen.recipe.model.numerics.stop_radius
    print(f"{found.specimen.name} at a tip radius of {radius} sites:")
    _report_check(found.check)
    if arguments.output:
        save_result(found.specimen.result, arguments.output)
        print(arguments.output)


def _fabricate(arguments: argparse.Namespace) -> None:
    recipe = as_recipe(arguments.source)
    if recipe.fabrication is None:
        raise SystemExit(f"{arguments.source}: the recipe has no [fabrication] section")
    part = grow(recipe).fabricate()
    part.save(arguments.output)
    print(part.report())
    print(arguments.output)
    if arguments.comparison:
        print(part.save_comparison(arguments.comparison))


def _prepare(arguments: argparse.Namespace) -> None:
    part = prepare(
        load_result(arguments.result),
        get_process(arguments.process),
        arguments.diameter,
        prune_mm=arguments.prune,
        thicken=None if arguments.thicken == "none" else arguments.thicken,
        frame_mm=arguments.frame,
        loop_hole_mm=arguments.loop,
    )
    if arguments.output.suffix in (".stl", ".3mf"):
        if arguments.thickness is None:
            raise SystemExit(f"{arguments.output}: a printed part needs --thickness")
        if arguments.age is None and arguments.ridges is None:
            part.mesh(arguments.thickness).save(arguments.output)
        else:
            mesh = part.relief(
                arguments.thickness,
                age_mm=arguments.age or 0.0,
                ridges_mm=arguments.ridges or 0.0,
                age=arguments.age_by,
                age_power=arguments.age_power,
            )
            mesh.save(arguments.output)
    else:
        part.save(arguments.output)
    print(part.report())
    print(arguments.output)
    if arguments.comparison:
        print(part.save_comparison(arguments.comparison))


if __name__ == "__main__":
    main()
