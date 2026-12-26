"""The high-level API: grow a specimen, render it, save it, load it again, and explore around it.

A specimen is one grown structure together with the recipe that grew it. Everything here is a
thin layer over the recipe, simulation, results, and render modules, so the recipe a specimen
carries always reproduces it.
"""

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from naturans.cache import grow_result
from naturans.config import GrowthConfig
from naturans.engraving import Engraving, engraving
from naturans.explore import perturbed_candidates
from naturans.fabrication import (
    THIN_TOLERANCE,
    FabricationCheck,
    Part,
    Process,
    check,
    get_process,
    prepare,
)
from naturans.fabrication import fabricate as fabricate_result
from naturans.geometry import Shape2D, outline
from naturans.look import RenderSettings, get_look, load_render_settings
from naturans.presets import DOMAIN_RATIO, Preset, get_preset
from naturans.raster import encode_srgb8
from naturans.recipe import (
    Fabrication,
    Recipe,
    growth_config,
    load_recipe,
    recipe_from_dict,
    recipe_from_growth_config,
    save_recipe,
)
from naturans.render import (
    IMAGE_SUFFIXES,
    read_image_provenance,
    read_image_recipe,
    render_image,
    write_image,
)
from naturans.results import FieldResult, load_result, save_result

RecipeSource = str | Path | Recipe | Preset
LookSource = RenderSettings | str | Path | None
_RECIPE_SUFFIXES = (".toml", ".json")


@dataclass(frozen=True, eq=False)
class Specimen:
    """A grown structure and the recipe that grew it."""

    recipe: Recipe
    result: FieldResult

    @property
    def name(self) -> str:
        return self.recipe.name

    def render(self, look: LookSource = None, size: int | None = None) -> "Rendering":
        """Render with a look: the recipe's own by default, or a look name, a settings file,
        or settings.

        size, if given, replaces the look's canvas size.
        """
        settings = _look(look, self.recipe.render)
        if size is not None:
            settings = replace(settings, size=size)
        return Rendering(self, settings, render_image(self.result, settings))

    def outline(self, diameter_mm: float) -> Shape2D:
        """The outline of the specimen, scaled to diameter_mm from tip to tip."""
        return outline(self.result, diameter_mm)

    def engraving(self, diameter_mm: float, **options: Any) -> Engraving:
        """A depth map for laser engraving at diameter_mm; see naturans.engraving.engraving."""
        return engraving(self.result, diameter_mm, **options)

    def check(
        self,
        process: str | Process,
        diameter_mm: float,
        thin_tolerance: float = THIN_TOLERANCE,
    ) -> FabricationCheck:
        """Check the outline at diameter_mm against a process profile (see fabrication.py)."""
        profile = get_process(process) if isinstance(process, str) else process
        return check(self.outline(diameter_mm), profile, thin_tolerance)

    def prepare(self, process: str | Process, diameter_mm: float, **fixes: Any) -> Part:
        """Prepare the outline for a process, with the fixes named in fabrication.prepare."""
        profile = get_process(process) if isinstance(process, str) else process
        return prepare(self.result, profile, diameter_mm, **fixes)

    def fabricate(self, settings: Fabrication | None = None) -> Part:
        """Make the part that the recipe's fabrication section, or settings, asks for; see
        fabrication.fabricate. The part's files carry the recipe with that section."""
        settings = settings or self.recipe.fabrication
        if settings is None:
            raise ValueError(f"{self.name}: the recipe has no fabrication section")
        return fabricate_result(self.result, settings, replace(self.recipe, fabrication=settings))

    def save(self, path: str | Path) -> Path:
        """Save the result as an .npz result file, or the recipe as a .toml or .json file."""
        path = Path(path)
        if path.suffix == ".npz":
            save_result(self.result, path)
        elif path.suffix in _RECIPE_SUFFIXES:
            save_recipe(self.recipe, path)
        else:
            raise ValueError(f"{path}: a specimen saves as .npz, .toml, or .json")
        return path


@dataclass(frozen=True, eq=False)
class Rendering:
    """A rendered specimen, in linear light, with the settings that made it."""

    specimen: Specimen
    settings: RenderSettings
    linear: np.ndarray

    def image(self) -> Image.Image:
        """The 8-bit sRGB image, dithered with the look's seed (RGBA if transparent)."""
        return encode_srgb8(self.linear, self.settings.output.dither_seed)

    def save(self, path: str | Path) -> Path:
        """Save as PNG or TIFF, by the suffix, with the recipe and provenance embedded."""
        path = Path(path)
        write_image(self.specimen.result, self.settings, self.linear, path)
        return path


def grow(
    source: RecipeSource,
    *,
    seed: int | None = None,
    stop_radius: int | None = None,
    cache: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> Specimen:
    """Grow a specimen from a preset id, a recipe file, a Recipe, or a Preset.

    seed replaces the recipe's seed. stop_radius grows the crystal to another size, with a
    domain DOMAIN_RATIO times as large. A result already in the cache is reused unless cache
    is False (see cache.py). progress(step, tip_radius) is called while growing, about ten
    times a second; it may raise an exception to stop the growth, which then leaves grow
    with nothing cached.
    """
    recipe = with_changes(as_recipe(source), seed=seed, stop_radius=stop_radius)
    return Specimen(recipe, grow_result(recipe, use_cache=cache, progress=progress))


def load(path: str | Path) -> Specimen:
    """Load a specimen from a result file (.npz), or regrow it from a recipe or an image."""
    path = Path(path)
    if path.suffix == ".npz":
        result = load_result(path)
        return Specimen(recipe_from_dict(dict(result.recipe)), result)
    if path.suffix in IMAGE_SUFFIXES:
        return grow(read_image_recipe(path))
    if path.suffix in _RECIPE_SUFFIXES:
        return grow(load_recipe(path))
    raise ValueError(f"{path}: specimens load from .npz, .png, .tif, .toml, or .json files")


def provenance(path: str | Path) -> dict[str, Any] | None:
    """The provenance record in an image or a result file (None for older result files)."""
    path = Path(path)
    if path.suffix in IMAGE_SUFFIXES:
        return read_image_provenance(path)
    if path.suffix == ".npz":
        return load_result(path).provenance
    raise ValueError(f"{path}: provenance is read from .png, .tif, or .npz files")


def explore(
    around: RecipeSource,
    *,
    count: int = 12,
    spread: float = 0.2,
    seed: int = 0,
    stop_radius: int | None = None,
    progress: Callable[[int, int, Specimen], None] | None = None,
    growth_progress: Callable[[int, int], None] | None = None,
) -> list[Specimen]:
    """Grow the base design and count - 1 random neighbors of it.

    Each neighbor multiplies ρ and the kinetic parameters by random factors up to exp(spread),
    drawn with the given seed, so the same call returns the same neighbors. progress(number,
    count, specimen) is called after each one, and growth_progress(step, tip_radius) while
    each grows; either may raise an exception to stop, as in grow.
    """
    base = with_changes(as_recipe(around), stop_radius=stop_radius)
    specimens = []
    configs: list[GrowthConfig] = perturbed_candidates(growth_config(base), count, spread, seed)
    for number, config in enumerate(configs, start=1):
        specimen = grow(
            recipe_from_growth_config(config, render=base.render), progress=growth_progress
        )
        specimens.append(specimen)
        if progress is not None:
            progress(number, len(configs), specimen)
    return specimens


SWEEPABLE = (
    "rho",
    "beta",
    "alpha",
    "theta",
    "kappa",
    "mu",
    "gamma",
    "sigma",
    "vapor_drift",
    "seed",
    "stop_radius",
)


@dataclass(frozen=True, eq=False)
class Sweep:
    """Specimens grown over a grid of one or two parameters.

    names holds the swept parameters, values the values of each, and specimens one specimen
    per combination, with the last parameter varying fastest.
    """

    names: tuple[str, ...]
    values: tuple[tuple[float, ...], ...]
    specimens: tuple[Specimen, ...]

    def at(self, *indices: int) -> Specimen:
        """The specimen at these value indices, one per swept parameter."""
        position = 0
        for index, values in zip(indices, self.values, strict=True):
            position = position * len(values) + index
        return self.specimens[position]


def sweep(
    around: RecipeSource,
    values: Mapping[str, Sequence[float]],
    *,
    stop_radius: int | None = None,
    progress: Callable[[int, int, Specimen], None] | None = None,
) -> Sweep:
    """Grow the design for every combination of the given values of one or two parameters.

    values maps each parameter to its values, such as {"beta": [1.4, 1.6, 1.8]}; see
    SWEEPABLE. stop_radius sets the size of every specimen, unless the size is swept.
    Specimens come from the cache when it holds them. progress(number, total, specimen) is
    called after each one.
    """
    if not 1 <= len(values) <= 2:
        raise ValueError("a sweep varies one or two parameters")
    unknown = sorted(set(values) - set(SWEEPABLE))
    if unknown:
        raise ValueError(f"cannot sweep {', '.join(unknown)}; choose from {', '.join(SWEEPABLE)}")
    base = with_changes(as_recipe(around), stop_radius=stop_radius)
    names = tuple(values)
    grid = tuple(tuple(values[name]) for name in names)
    combinations = list(itertools.product(*grid))
    specimens = []
    for number, combination in enumerate(combinations, start=1):
        recipe = base
        for name, value in zip(names, combination, strict=True):
            recipe = with_parameter(recipe, name, value)
        label = "-".join(f"{name}{value:g}" for name, value in zip(names, combination, strict=True))
        specimen = grow(replace(recipe, name=f"{base.name}-{label}"))
        specimens.append(specimen)
        if progress is not None:
            progress(number, len(combinations), specimen)
    return Sweep(names, grid, tuple(specimens))


def with_parameter(recipe: Recipe, name: str, value: float) -> Recipe:
    """The recipe with one parameter replaced; seed and stop_radius take whole numbers."""
    if name == "seed":
        return with_changes(recipe, seed=int(value))
    if name == "stop_radius":
        return with_changes(recipe, stop_radius=int(value))
    if name not in SWEEPABLE:
        raise ValueError(f"unknown parameter {name!r}; choose from {', '.join(SWEEPABLE)}")
    model = recipe.model
    parameters = replace(model.parameters, **{name: float(value)})
    return replace(recipe, model=replace(model, parameters=parameters))


@dataclass(frozen=True, eq=False)
class Fit:
    """A specimen grown at a size a process can make, and the sizes tried on the way.

    specimen is the first size that passed, or the smallest tried if none did; tried holds
    (stop radius, check) for each size, largest first.
    """

    specimen: Specimen
    check: FabricationCheck
    tried: tuple[tuple[int, FabricationCheck], ...]

    @property
    def passed(self) -> bool:
        return self.check.passed


def fabricate(source: RecipeSource) -> Part:
    """Grow a design and make the part its recipe's fabrication section asks for:
    grow(source).fabricate()."""
    return grow(source).fabricate()


def fit(
    source: RecipeSource,
    process: str | Process,
    diameter_mm: float,
    *,
    smallest_radius: int = 40,
    step: float = 0.85,
    thin_tolerance: float = THIN_TOLERANCE,
) -> Fit:
    """Grow the design at the largest size that a process can make at diameter_mm.

    A smaller crystal at the same diameter has larger lattice spacings, so its narrowest
    branches are wider in millimeters. Starting from the recipe's own stop radius, each try
    shrinks the radius by the factor step until the check passes or the radius would fall below
    smallest_radius. A crystal grown smaller is a different crystal, not a scaled copy: its
    side branches and facets develop differently, so it is worth looking at before it is made.
    """
    profile = get_process(process) if isinstance(process, str) else process
    recipe = as_recipe(source)
    radius = recipe.model.numerics.stop_radius
    tried = []
    while True:
        specimen = grow(recipe, stop_radius=radius)
        result = specimen.check(profile, diameter_mm, thin_tolerance)
        tried.append((radius, result))
        following = int(radius * step)
        if result.passed or following < smallest_radius:
            return Fit(specimen, result, tuple(tried))
        radius = following


def as_recipe(source: RecipeSource) -> Recipe:
    """A recipe from a preset id, a recipe file path, a Recipe, or a Preset."""
    if isinstance(source, Recipe):
        return source
    if isinstance(source, Preset):
        return source.recipe
    path = Path(source)
    if path.suffix in _RECIPE_SUFFIXES:
        return load_recipe(path)
    if isinstance(source, str):
        return get_preset(source).recipe
    raise ValueError(f"{source}: expected a preset id, a recipe file, or a Recipe")


def with_changes(
    recipe: Recipe, *, seed: int | None = None, stop_radius: int | None = None
) -> Recipe:
    """The recipe with another seed or size. A new size brings a proportional domain."""
    model = recipe.model
    if seed is not None:
        model = replace(model, seed=seed)
    if stop_radius is not None:
        numerics = replace(
            model.numerics,
            stop_radius=stop_radius,
            domain_radius=round(stop_radius * DOMAIN_RATIO),
        )
        model = replace(model, numerics=numerics)
    return replace(recipe, model=model)


def _look(look: LookSource, default: RenderSettings) -> RenderSettings:
    """Settings from a look name, a settings file, or settings; the default if None."""
    if look is None:
        return default
    if isinstance(look, RenderSettings):
        return look
    if isinstance(look, str) and Path(look).suffix not in _RECIPE_SUFFIXES:
        return get_look(look)
    return load_render_settings(Path(look))
