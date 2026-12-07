"""Physical and numerical parameters for growing one crystal.

GrowthConfig is what the simulation runs on. Each parameter's range and description is
declared once here, as an annotated type, and shared with the recipe schema in recipe.py.
The functions at the end read and write the older growth configuration layout (tables
[vapor], [kinetics], [noise], [lattice]), which crystal files and older TOML files use.
"""

from dataclasses import asdict, fields, replace
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, ValidationError, model_validator
from pydantic.dataclasses import dataclass

# identifies the model, and changes whenever the same configuration would grow a different
# crystal
MODEL_ID = "snowcrystal.gravner-griffeath"
MODEL_VERSION = "1"

BoundaryCondition = Literal["closed", "reservoir"]
BOUNDARY_CONDITIONS: tuple[BoundaryCondition, ...] = ("closed", "reservoir")

Rho = Annotated[
    float,
    Field(gt=0.0, description="starting vapor per site, and the vapor held at a reservoir edge"),
]
Beta = Annotated[
    float,
    Field(gt=0.0, description="boundary mass needed to attach at a tip or flat edge"),
]
Alpha = Annotated[
    float,
    Field(
        ge=0.0,
        description="boundary mass needed to fill a concave corner once the nearby vapor drops "
        "below theta (the knife-edge rule)",
    ),
]
Theta = Annotated[
    float, Field(ge=0.0, description="nearby vapor level below which the knife-edge rule applies")
]
Kappa = Annotated[
    float,
    Field(ge=0.0, le=1.0, description="fraction of arriving vapor that freezes straight to ice"),
]
Mu = Annotated[
    float,
    Field(ge=0.0, le=1.0, description="fraction of the boundary mass that melts back each step"),
]
Gamma = Annotated[
    float,
    Field(ge=0.0, le=1.0, description="fraction of the unattached ice that melts back each step"),
]
Sigma = Annotated[
    float,
    Field(ge=0.0, lt=1.0, description="size of the random perturbation of the vapor each step"),
]
VaporDrift = Annotated[
    float, Field(description="fractional change applied to the vapor field every step")
]
Seed = Annotated[int, Field(ge=0, description="seed of the vapor perturbation")]
DomainRadius = Annotated[
    int, Field(ge=8, description="radius of the hexagonal domain, in lattice sites")
]
StopRadius = Annotated[
    int, Field(gt=0, description="stop once the farthest crystal site reaches this radius")
]
MaxSteps = Annotated[
    int,
    Field(gt=0, description="stop after this many steps even if the stop radius is not reached"),
]
Boundary = Annotated[
    BoundaryCondition,
    Field(
        description='"closed" reflects vapor at the domain edge, so mass is conserved; '
        '"reservoir" holds the vapor just outside the edge at rho'
    ),
]
ChangeStep = Annotated[int, Field(gt=0, description="step at whose start the change applies")]
VaporFactor = Annotated[
    float, Field(gt=0.0, description="factor applied once to the whole vapor field")
]

_SETTINGS = ConfigDict(extra="forbid")


class ConfigError(ValueError):
    """Raised for a missing, unknown, or out-of-range configuration entry."""


@dataclass(frozen=True, config=_SETTINGS)
class Kinetics:
    """Attachment and boundary-layer parameters, named as in the paper."""

    beta: Beta
    alpha: Alpha
    theta: Theta
    kappa: Kappa
    mu: Mu
    gamma: Gamma


@dataclass(frozen=True, config=_SETTINGS)
class EnvironmentChange:
    """A change in growth conditions, applied at the start of step `step`.

    vapor_factor scales the whole vapor field once. The other entries replace the current
    values from that step on; None leaves them as they were.
    """

    step: ChangeStep
    vapor_factor: VaporFactor = 1.0
    vapor_drift: VaporDrift | None = None
    kinetics: Kinetics | None = None


@dataclass(frozen=True, config=_SETTINGS)
class GrowthConfig:
    """All the inputs for one crystal. The same config always grows the same crystal."""

    name: Annotated[str, Field(min_length=1, description="name of the crystal")]
    rho: Rho
    kinetics: Kinetics
    domain_radius: DomainRadius
    stop_radius: StopRadius
    max_steps: MaxSteps
    boundary: Boundary = "closed"
    vapor_drift: VaporDrift = 0.0
    sigma: Sigma = 0.0
    seed: Seed = 0
    changes: tuple[EnvironmentChange, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> "GrowthConfig":
        check_stop_radius(self.stop_radius, self.domain_radius)
        check_change_steps([change.step for change in self.changes])
        return self

    def to_dict(self) -> dict[str, Any]:
        """Convert to the older growth configuration layout (see growth_config_from_dict)."""
        document: dict[str, Any] = {
            "name": self.name,
            "vapor": {"rho": self.rho, "drift": self.vapor_drift, "boundary": self.boundary},
            "kinetics": asdict(self.kinetics),
            "noise": {"sigma": self.sigma, "seed": self.seed},
            "lattice": {
                "domain_radius": self.domain_radius,
                "stop_radius": self.stop_radius,
                "max_steps": self.max_steps,
            },
        }
        if self.changes:
            document["changes"] = [_change_to_dict(change) for change in self.changes]
        return document

    def with_overrides(self, **overrides: Any) -> "GrowthConfig":
        """Copy the config, changing top-level or kinetics fields by name."""
        kinetics_names = {field.name for field in fields(Kinetics)}
        kinetics_overrides = {k: v for k, v in overrides.items() if k in kinetics_names}
        top_level_overrides = {k: v for k, v in overrides.items() if k not in kinetics_names}
        kinetics = replace(self.kinetics, **kinetics_overrides)
        return replace(self, kinetics=kinetics, **top_level_overrides)


def check_stop_radius(stop_radius: int, domain_radius: int) -> None:
    if not stop_radius < domain_radius - 1:
        raise ValueError(
            f"stop_radius ({stop_radius}) must be at least 2 sites inside the domain edge "
            f"(domain_radius {domain_radius})"
        )


def check_change_steps(steps: list[int]) -> None:
    if steps != sorted(set(steps)):
        raise ValueError("changes must have distinct, increasing steps")


def growth_config_from_dict(document: dict[str, Any]) -> GrowthConfig:
    """Build a config from the older layout (as parsed from TOML or JSON), checking every entry."""
    _reject_unknown_keys(
        document, {"name", "vapor", "kinetics", "noise", "lattice", "changes"}, "top level"
    )
    for table_name in ("name", "vapor", "kinetics", "lattice"):
        _require(table_name in document, f"missing required entry [{table_name}]")
    vapor, lattice, noise = document["vapor"], document["lattice"], document.get("noise", {})
    _reject_unknown_keys(vapor, {"rho", "drift", "boundary"}, "[vapor]")
    _reject_unknown_keys(noise, {"sigma", "seed"}, "[noise]")
    _reject_unknown_keys(lattice, {"domain_radius", "stop_radius", "max_steps"}, "[lattice]")
    try:
        return _growth_config_from_tables(document, vapor, noise, lattice)
    except ValidationError as error:
        raise ConfigError(_validation_message(error)) from error


def _growth_config_from_tables(
    document: dict[str, Any], vapor: dict[str, Any], noise: dict[str, Any], lattice: dict[str, Any]
) -> GrowthConfig:
    kinetics = _kinetics_from_dict(document["kinetics"])
    return GrowthConfig(
        name=_typed(document, "name", str, "top level"),
        rho=_typed(vapor, "rho", float, "[vapor]"),
        vapor_drift=_typed(vapor, "drift", float, "[vapor]", default=0.0),
        boundary=_typed(vapor, "boundary", str, "[vapor]", default="closed"),
        kinetics=kinetics,
        sigma=_typed(noise, "sigma", float, "[noise]", default=0.0),
        seed=_typed(noise, "seed", int, "[noise]", default=0),
        domain_radius=_typed(lattice, "domain_radius", int, "[lattice]"),
        stop_radius=_typed(lattice, "stop_radius", int, "[lattice]"),
        max_steps=_typed(lattice, "max_steps", int, "[lattice]"),
        changes=_changes_from_list(document.get("changes", []), kinetics),
    )


def _kinetics_from_dict(table: dict[str, Any]) -> Kinetics:
    names = {field.name for field in fields(Kinetics)}
    _reject_unknown_keys(table, names, "[kinetics]")
    return Kinetics(**{name: _typed(table, name, float, "[kinetics]") for name in names})


def _changes_from_list(
    tables: list[dict[str, Any]], initial_kinetics: Kinetics
) -> tuple[EnvironmentChange, ...]:
    """Build the change schedule. A change's kinetics entries override what was in force before."""
    kinetics_names = {field.name for field in fields(Kinetics)}
    kinetics = initial_kinetics
    changes = []
    for table in tables:
        where = "[[changes]]"
        _reject_unknown_keys(table, {"step", "vapor_factor", "vapor_drift"} | kinetics_names, where)
        kinetics_overrides = {
            name: _typed(table, name, float, where) for name in kinetics_names if name in table
        }
        kinetics = replace(kinetics, **kinetics_overrides)
        changes.append(
            EnvironmentChange(
                step=_typed(table, "step", int, where),
                vapor_factor=_typed(table, "vapor_factor", float, where, default=1.0),
                vapor_drift=_typed(table, "vapor_drift", float, where, default=None),
                kinetics=kinetics if kinetics_overrides else None,
            )
        )
    return tuple(changes)


def _change_to_dict(change: EnvironmentChange) -> dict[str, Any]:
    table: dict[str, Any] = {"step": change.step, "vapor_factor": change.vapor_factor}
    if change.vapor_drift is not None:
        table["vapor_drift"] = change.vapor_drift
    if change.kinetics is not None:
        table.update(asdict(change.kinetics))
    return table


_MISSING = object()


def _typed(table: dict[str, Any], key: str, kind: type, where: str, default: Any = _MISSING) -> Any:
    """Get table[key] and check its type (an int is fine where a float is expected)."""
    if key not in table:
        _require(default is not _MISSING, f"missing required entry {key} in {where}")
        return default
    value = table[key]
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    _require(
        isinstance(value, kind) and not isinstance(value, bool),
        f"{key} in {where} must be of type {kind.__name__}, got {value!r}",
    )
    return value


def _validation_message(error: ValidationError) -> str:
    """One line per problem, naming the entry, from a pydantic validation error."""
    lines = []
    for problem in error.errors():
        location = ".".join(str(part) for part in problem["loc"])
        lines.append(f"{location}: {problem['msg']}" if location else problem["msg"])
    return "; ".join(lines)


def _reject_unknown_keys(table: dict[str, Any], known: set[str], where: str) -> None:
    unknown = sorted(set(table) - known)
    _require(not unknown, f"unknown entries in {where}: {', '.join(unknown)}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ConfigError(message)
