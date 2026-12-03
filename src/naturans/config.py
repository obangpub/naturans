"""Physical and numerical parameters for growing one crystal, read from TOML."""

import tomllib
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any, Literal

BoundaryCondition = Literal["closed", "reservoir"]
BOUNDARY_CONDITIONS: tuple[BoundaryCondition, ...] = ("closed", "reservoir")


class ConfigError(ValueError):
    """Raised for a missing, unknown, or out-of-range configuration entry."""


@dataclass(frozen=True)
class Kinetics:
    """Attachment and boundary-layer parameters, named as in the paper.

    beta: boundary mass needed to attach at a tip or flat edge (1 or 2 attached neighbors)
    alpha: boundary mass needed to fill a concave corner (3 attached neighbors) once the
        nearby vapor drops below theta (the knife-edge rule)
    theta: nearby vapor level below which the knife-edge rule applies
    kappa: fraction of arriving vapor that freezes straight to ice
    mu: fraction of the boundary mass that melts back to vapor each step
    gamma: fraction of the unattached ice that melts back to vapor each step
    """

    beta: float
    alpha: float
    theta: float
    kappa: float
    mu: float
    gamma: float

    def __post_init__(self) -> None:
        _require(self.beta > 0.0, "kinetics.beta must be positive")
        _require(self.alpha >= 0.0, "kinetics.alpha must not be negative")
        _require(self.theta >= 0.0, "kinetics.theta must not be negative")
        for name in ("kappa", "mu", "gamma"):
            _require(0.0 <= getattr(self, name) <= 1.0, f"kinetics.{name} must lie in [0, 1]")


@dataclass(frozen=True)
class EnvironmentChange:
    """A change in growth conditions, applied at the start of step `step`.

    vapor_factor scales the whole vapor field once. The other entries replace the current
    values from that step on.
    """

    step: int
    vapor_factor: float = 1.0
    vapor_drift: float | None = None
    kinetics: Kinetics | None = None

    def __post_init__(self) -> None:
        _require(self.step > 0, "changes.step must be positive")
        _require(self.vapor_factor > 0.0, "changes.vapor_factor must be positive")


@dataclass(frozen=True)
class GrowthConfig:
    """All the inputs for one crystal. The same config always grows the same crystal.

    rho: starting vapor per site, and the vapor held at the edge for a reservoir boundary
    vapor_drift: fractional change applied to the vapor field every step
    sigma: size of the random perturbation of the vapor field every step
    seed: seed for that perturbation
    domain_radius: radius of the hexagonal domain, in lattice sites
    boundary: "closed" reflects vapor at the domain edge, so mass is conserved, and
        "reservoir" keeps the vapor just outside the edge at rho
    stop_radius: stop once the farthest crystal site reaches this radius
    max_steps: stop after this many steps even if stop_radius is not reached
    """

    name: str
    rho: float
    kinetics: Kinetics
    domain_radius: int
    stop_radius: int
    max_steps: int
    boundary: BoundaryCondition = "closed"
    vapor_drift: float = 0.0
    sigma: float = 0.0
    seed: int = 0
    changes: tuple[EnvironmentChange, ...] = ()

    def __post_init__(self) -> None:
        _require(bool(self.name), "name must not be empty")
        _require(self.rho > 0.0, "vapor.rho must be positive")
        _require(
            self.boundary in BOUNDARY_CONDITIONS,
            f"vapor.boundary must be one of {BOUNDARY_CONDITIONS}",
        )
        _require(0.0 <= self.sigma < 1.0, "noise.sigma must lie in [0, 1)")
        _require(self.seed >= 0, "noise.seed must not be negative")
        _require(self.domain_radius >= 8, "lattice.domain_radius must be at least 8 sites")
        _require(
            0 < self.stop_radius < self.domain_radius - 1,
            "lattice.stop_radius must be positive and at least 2 sites inside the domain edge",
        )
        _require(self.max_steps > 0, "lattice.max_steps must be positive")
        change_steps = [change.step for change in self.changes]
        _require(
            change_steps == sorted(set(change_steps)),
            "changes must have distinct, increasing steps",
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert to nested dicts and lists (the reverse of growth_config_from_dict)."""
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


def load_growth_config(path: Path) -> GrowthConfig:
    """Read a growth configuration from a TOML file."""
    with path.open("rb") as toml_file:
        document = tomllib.load(toml_file)
    try:
        return growth_config_from_dict(document)
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error


def load_candidate_configs(path: Path) -> list[GrowthConfig]:
    """Read a list of configs from a TOML file.

    The file has an optional [defaults] table and one [[candidates]] table per config. Each
    candidate only lists what differs from the defaults, and the two are merged table by
    table.
    """
    with path.open("rb") as toml_file:
        document = tomllib.load(toml_file)
    try:
        _reject_unknown_keys(document, {"defaults", "candidates"}, "top level")
        _require(bool(document.get("candidates")), "no [[candidates]] tables")
        defaults = document.get("defaults", {})
        configs = [
            growth_config_from_dict(_merged(defaults, candidate))
            for candidate in document["candidates"]
        ]
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error
    names = [config.name for config in configs]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    _require(not duplicates, f"{path}: candidate names repeat: {', '.join(duplicates)}")
    return configs


def _merged(defaults: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    merged = dict(defaults)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merged(merged[key], value)
        else:
            merged[key] = value
    return merged


def growth_config_from_dict(document: dict[str, Any]) -> GrowthConfig:
    """Build a config from nested dicts (as parsed from TOML or JSON), checking every entry."""
    _reject_unknown_keys(
        document, {"name", "vapor", "kinetics", "noise", "lattice", "changes"}, "top level"
    )
    for table_name in ("name", "vapor", "kinetics", "lattice"):
        _require(table_name in document, f"missing required entry [{table_name}]")
    vapor, lattice, noise = document["vapor"], document["lattice"], document.get("noise", {})
    _reject_unknown_keys(vapor, {"rho", "drift", "boundary"}, "[vapor]")
    _reject_unknown_keys(noise, {"sigma", "seed"}, "[noise]")
    _reject_unknown_keys(lattice, {"domain_radius", "stop_radius", "max_steps"}, "[lattice]")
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


def _reject_unknown_keys(table: dict[str, Any], known: set[str], where: str) -> None:
    unknown = sorted(set(table) - known)
    _require(not unknown, f"unknown entries in {where}: {', '.join(unknown)}")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ConfigError(message)
