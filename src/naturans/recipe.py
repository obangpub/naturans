"""Recipes: the file format that defines a design, from the model run to the render.

A recipe names the design and holds a [model] section, with the model's id and version, the
seed, the physical parameters, the numerical settings, and an optional schedule of changes,
an optional [render] section with the look (see look.py), and an optional [fabrication]
section that says how the design is made (see Fabrication). Recipes are read and written as
TOML or JSON, chosen by the file suffix.

Saving writes every entry of the model section and the look, so a saved recipe does not
depend on defaults in the code. A schedule entry lists only what it changes.
"""

import json
import tomllib
from dataclasses import fields, replace
from pathlib import Path
from typing import Annotated, Any, Literal

import tomli_w
from pydantic import (
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.dataclasses import dataclass

from naturans.config import (
    MODEL_ID,
    MODEL_VERSION,
    Alpha,
    Beta,
    Boundary,
    ChangeStep,
    ConfigError,
    DomainRadius,
    EnvironmentChange,
    Gamma,
    GrowthConfig,
    Kappa,
    Kinetics,
    MaxSteps,
    Mu,
    Rho,
    Seed,
    Sigma,
    StopRadius,
    Theta,
    VaporDrift,
    VaporFactor,
    check_change_steps,
    check_stop_radius,
    growth_config_from_dict,
)
from naturans.look import GrowthTimeScale, RenderSettings

_SETTINGS = ConfigDict(extra="forbid")
_KINETICS_NAMES = tuple(field.name for field in fields(Kinetics))


@dataclass(frozen=True, config=_SETTINGS)
class SnowCrystalParameters:
    """Physical parameters of the snow crystal model, named as in Gravner and Griffeath."""

    rho: Rho
    beta: Beta
    alpha: Alpha
    theta: Theta
    kappa: Kappa
    mu: Mu
    gamma: Gamma
    sigma: Sigma = 0.0
    vapor_drift: VaporDrift = 0.0


@dataclass(frozen=True, config=_SETTINGS)
class SnowCrystalNumerics:
    """Size of the simulation and when it stops."""

    domain_radius: DomainRadius
    stop_radius: StopRadius
    max_steps: MaxSteps
    boundary: Boundary = "closed"

    @model_validator(mode="after")
    def _stop_inside_domain(self) -> "SnowCrystalNumerics":
        check_stop_radius(self.stop_radius, self.domain_radius)
        return self


@dataclass(frozen=True, config=_SETTINGS)
class ScheduledChange:
    """A change in growth conditions at the start of a step. Entries left out stay as they are."""

    step: ChangeStep
    vapor_factor: VaporFactor = 1.0
    vapor_drift: VaporDrift | None = None
    beta: Beta | None = None
    alpha: Alpha | None = None
    theta: Theta | None = None
    kappa: Kappa | None = None
    mu: Mu | None = None
    gamma: Gamma | None = None


@dataclass(frozen=True, config=_SETTINGS)
class ModelSection:
    """The model run: which model, its seed, parameters, numerics, and schedule."""

    parameters: Annotated[SnowCrystalParameters, Field(description="physical parameters")]
    numerics: Annotated[SnowCrystalNumerics, Field(description="size and stopping")]
    id: Annotated[Literal["snowcrystal.gravner-griffeath"], Field(description="model id")] = (
        MODEL_ID
    )
    version: Annotated[str, Field(description="model version the recipe was made with")] = (
        MODEL_VERSION
    )
    seed: Seed = 0
    schedule: Annotated[
        tuple[ScheduledChange, ...], Field(description="changes in growth conditions, by step")
    ] = ()

    @field_validator("version")
    @classmethod
    def _current_version(cls, version: str) -> str:
        if version != MODEL_VERSION:
            raise ValueError(
                f"the recipe was made with version {version} of the model, and this naturans "
                f"has version {MODEL_VERSION}, which grows different crystals"
            )
        return version

    @field_validator("schedule")
    @classmethod
    def _increasing_steps(cls, schedule: tuple[ScheduledChange, ...]):
        check_change_steps([change.step for change in schedule])
        return schedule


@dataclass(frozen=True, config=_SETTINGS)
class ReliefSettings:
    """A printed part that rises on top with the crystal (see naturans.mesh.relief)."""

    age_mm: Annotated[
        float,
        Field(ge=0.0, description="rise in mm with the age of the ice, highest at the center"),
    ] = 0.6
    ridges_mm: Annotated[
        float, Field(ge=0.0, description="rise in mm along the ridges, with the crystal mass")
    ] = 0.6
    age: Annotated[
        GrowthTimeScale,
        Field(description='age by the "steps" since the ice froze, or by "fraction_grown"'),
    ] = "steps"
    age_power: Annotated[
        float,
        Field(
            gt=0.0,
            description="1 rises in proportion to age; above 1 keeps the height to the oldest ice",
        ),
    ] = 1.0

    @model_validator(mode="after")
    def _rises(self) -> "ReliefSettings":
        if self.age_mm + self.ridges_mm <= 0.0:
            raise ValueError("a relief needs age_mm or ridges_mm above zero")
        return self


@dataclass(frozen=True, config=_SETTINGS)
class Fabrication:
    """How the design is made: the process and size, the fixes, and the printed part.

    The fixes are those of naturans.fabrication.prepare. thickness_mm is needed for a printed
    part, and relief, when given, raises its top; outlines for cutting need neither.
    """

    process: Annotated[str, Field(min_length=1, description="process profile, such as fdm-0.4mm")]
    diameter_mm: Annotated[float, Field(gt=0.0, description="size from tip to tip, in mm")]
    thicken: Annotated[
        Literal["uniform", "tapered", "none"],
        Field(
            description='widen narrow parts evenly ("uniform"), older parts more ("tapered"), '
            'or not at all ("none")'
        ),
    ] = "uniform"
    taper: Annotated[
        float,
        Field(ge=0.0, lt=2.0, description="how much more older parts are widened, if tapered"),
    ] = 0.5
    prune_mm: Annotated[
        float | None, Field(gt=0.0, description="remove narrow spurs shorter than this, in mm")
    ] = None
    frame_mm: Annotated[
        float | None, Field(gt=0.0, description="add a ring of this width through the tips, in mm")
    ] = None
    loop_hole_mm: Annotated[
        float | None, Field(gt=0.0, description="add a hanging loop with a hole this wide, in mm")
    ] = None
    thickness_mm: Annotated[
        float | None, Field(gt=0.0, description="thickness of a printed part, in mm")
    ] = None
    relief: Annotated[
        ReliefSettings | None, Field(description="raise the top of a printed part")
    ] = None

    @field_validator("process")
    @classmethod
    def _known_process(cls, process: str) -> str:
        # imported here, since the fabrication module itself reads recipes
        from naturans.fabrication import processes

        known = [profile.id for profile in processes()]
        if process not in known:
            raise ValueError(f"unknown process {process!r}; known: {', '.join(known)}")
        return process


@dataclass(frozen=True, config=_SETTINGS)
class Recipe:
    """A design: a named model run, the look it is rendered with, and, optionally, how it is
    made."""

    name: Annotated[str, Field(min_length=1, description="name of the design")]
    model: Annotated[ModelSection, Field(description="the model run")]
    render: Annotated[RenderSettings, Field(description="the look")] = Field(
        default_factory=RenderSettings
    )
    fabrication: Annotated[Fabrication | None, Field(description="how the design is made")] = None


_RECIPE_ADAPTER = TypeAdapter(Recipe)


def recipe_from_dict(document: dict[str, Any]) -> Recipe:
    """Validate a recipe document, rejecting unknown keys and values of the wrong type.

    A document in the older growth configuration layout (with a [vapor] table instead of a
    [model] section) is converted first.
    """
    if "model" not in document and "vapor" in document:
        return recipe_from_growth_config(growth_config_from_dict(document))
    # strict validation of the JSON form accepts arrays for tuples and integers for floats,
    # but not strings for numbers
    return _RECIPE_ADAPTER.validate_json(json.dumps(document), strict=True)


def recipe_to_dict(recipe: Recipe) -> dict[str, Any]:
    """The recipe as plain data. Schedule entries hold only what they change, and the
    fabrication section, which is optional, only the entries it sets."""
    document = _RECIPE_ADAPTER.dump_python(recipe, mode="json")
    document["model"]["schedule"] = [
        {key: value for key, value in change.items() if value is not None}
        for change in document["model"]["schedule"]
    ]
    document.pop("fabrication")
    if recipe.fabrication is not None:
        document["fabrication"] = fabrication_to_dict(recipe.fabrication)
    return document


def fabrication_to_dict(fabrication: Fabrication) -> dict[str, Any]:
    """A fabrication section as plain data, with only the entries it sets."""
    document = TypeAdapter(Fabrication).dump_python(fabrication, mode="json")
    return {key: value for key, value in document.items() if value is not None}


def load_recipe(path: str | Path) -> Recipe:
    """Read a recipe from a .toml or .json file."""
    path = Path(path)
    return _with_path(path, lambda: recipe_from_dict(_read_document(path)))


def save_recipe(recipe: Recipe, path: str | Path) -> None:
    """Write a recipe to a .toml or .json file, with every entry."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = recipe_to_dict(recipe)
    if path.suffix == ".json":
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    elif path.suffix == ".toml":
        path.write_text(tomli_w.dumps(document), encoding="utf-8")
    else:
        raise ValueError(f"{path}: recipes are .toml or .json files")


def load_recipe_list(path: str | Path) -> list[Recipe]:
    """Read several recipes from one .toml or .json file.

    The file has an optional "defaults" table and a list of "recipes". Each recipe lists only
    what differs from the defaults, and the two are merged table by table. Recipe names must
    not repeat.
    """
    path = Path(path)

    def read() -> list[Recipe]:
        document = _read_document(path)
        unknown = sorted(set(document) - {"defaults", "recipes"})
        if unknown:
            raise ConfigError(f"unknown entries at the top level: {', '.join(unknown)}")
        if not document.get("recipes"):
            raise ConfigError("no recipes listed")
        defaults = document.get("defaults", {})
        recipes = [recipe_from_dict(merge_tables(defaults, entry)) for entry in document["recipes"]]
        names = [recipe.name for recipe in recipes]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ConfigError(f"recipe names repeat: {', '.join(repeated)}")
        return recipes

    return _with_path(path, read)


def recipe_schema() -> dict[str, Any]:
    """JSON Schema of a recipe document, with each entry's description and range."""
    return _RECIPE_ADAPTER.json_schema()


def growth_config(recipe: Recipe) -> GrowthConfig:
    """The configuration the simulation runs on, with schedule entries applied cumulatively."""
    model = recipe.model
    parameters, numerics = model.parameters, model.numerics
    kinetics = Kinetics(**{name: getattr(parameters, name) for name in _KINETICS_NAMES})
    changes = []
    for change in model.schedule:
        overrides = {
            name: getattr(change, name)
            for name in _KINETICS_NAMES
            if getattr(change, name) is not None
        }
        kinetics = replace(kinetics, **overrides)
        changes.append(
            EnvironmentChange(
                step=change.step,
                vapor_factor=change.vapor_factor,
                vapor_drift=change.vapor_drift,
                kinetics=kinetics if overrides else None,
            )
        )
    return GrowthConfig(
        name=recipe.name,
        rho=parameters.rho,
        kinetics=Kinetics(**{name: getattr(parameters, name) for name in _KINETICS_NAMES}),
        domain_radius=numerics.domain_radius,
        stop_radius=numerics.stop_radius,
        max_steps=numerics.max_steps,
        boundary=numerics.boundary,
        vapor_drift=parameters.vapor_drift,
        sigma=parameters.sigma,
        seed=model.seed,
        changes=tuple(changes),
    )


def recipe_from_growth_config(config: GrowthConfig, render: RenderSettings | None = None) -> Recipe:
    """The recipe of a configuration. Schedule entries list only the kinetics that change."""
    kinetics = config.kinetics
    schedule = []
    for change in config.changes:
        overrides: dict[str, float] = {}
        if change.kinetics is not None:
            overrides = {
                name: getattr(change.kinetics, name)
                for name in _KINETICS_NAMES
                if getattr(change.kinetics, name) != getattr(kinetics, name)
            }
            kinetics = change.kinetics
        schedule.append(
            ScheduledChange(
                step=change.step,
                vapor_factor=change.vapor_factor,
                vapor_drift=change.vapor_drift,
                **overrides,
            )
        )
    return Recipe(
        name=config.name,
        model=ModelSection(
            seed=config.seed,
            parameters=SnowCrystalParameters(
                rho=config.rho,
                sigma=config.sigma,
                vapor_drift=config.vapor_drift,
                **{name: getattr(config.kinetics, name) for name in _KINETICS_NAMES},
            ),
            numerics=SnowCrystalNumerics(
                domain_radius=config.domain_radius,
                stop_radius=config.stop_radius,
                max_steps=config.max_steps,
                boundary=config.boundary,
            ),
            schedule=tuple(schedule),
        ),
        render=render or RenderSettings(),
    )


def _read_document(path: Path) -> dict[str, Any]:
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    if path.suffix == ".toml":
        with path.open("rb") as file:
            return tomllib.load(file)
    raise ConfigError("recipes are .toml or .json files")


def _with_path(path: Path, read):
    """Run read(), naming the file in any configuration or validation error."""
    try:
        return read()
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc'])}: {problem['msg']}"
            for problem in error.errors()
        )
        raise ConfigError(f"{path}: {problems}") from error
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error


def merge_tables(defaults: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Merge overrides into defaults table by table; other values in overrides replace."""
    merged = dict(defaults)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_tables(merged[key], value)
        else:
            merged[key] = value
    return merged
