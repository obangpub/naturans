"""Model results as named fields on a lattice, with role bindings, and their file format.

A role is a standard meaning that a field can fill, such as height or growth time. Consumers
like the renderer ask for roles, so they work with any model that binds them, without knowing
the model's own field names.

A result file is an .npz archive with one array per field and a JSON manifest that describes
the lattice, the fields, the role bindings, the model, and the provenance.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast, get_args

import numpy as np

from naturans.lattice import array_size
from naturans.provenance import arrays_hash, content_hash

FieldKind = Literal["occupancy", "scalar", "time"]
Role = Literal["occupancy", "height", "growth_time", "environment"]

ROLES: tuple[Role, ...] = get_args(Role)
# the kind of field each role accepts
ROLE_KINDS: dict[Role, FieldKind] = {
    "occupancy": "occupancy",
    "height": "scalar",
    "growth_time": "time",
    "environment": "scalar",
}
MANIFEST_VERSION = 1


class MissingRoleError(KeyError):
    """A consumer asked for a role that the result does not bind."""

    def __str__(self) -> str:
        return str(self.args[0])


@dataclass(frozen=True)
class HexagonalLattice:
    """Triangular lattice in axial coordinates (see lattice.py) inside a hexagonal domain."""

    domain_radius: int

    @property
    def shape(self) -> tuple[int, int]:
        size = array_size(self.domain_radius)
        return (size, size)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "hexagonal", "domain_radius": self.domain_radius}

    @classmethod
    def from_dict(cls, document: Mapping[str, Any]) -> "HexagonalLattice":
        if document.get("kind") != "hexagonal":
            raise ValueError(f"unsupported lattice kind {document.get('kind')!r}")
        return cls(domain_radius=int(document["domain_radius"]))


@dataclass(frozen=True)
class FieldInfo:
    """What a field holds. units is a plain description, such as "steps"."""

    kind: FieldKind
    units: str
    description: str


@dataclass(frozen=True, eq=False)
class FieldResult:
    """Named fields on a lattice, produced by one model run.

    extent: radius of the structure in lattice spacings, used to frame it in a picture
    duration: number of steps the run took; time fields count steps from 0 to duration
    model: the model's id and version
    recipe: the recipe of the run without its render section (name and model), enough to
        run it again
    """

    lattice: HexagonalLattice
    fields: Mapping[str, np.ndarray]
    info: Mapping[str, FieldInfo]
    roles: Mapping[Role, str]
    extent: float
    duration: int
    model: Mapping[str, str]
    recipe: Mapping[str, Any]
    provenance: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if set(self.fields) != set(self.info):
            raise ValueError("every field needs a FieldInfo, and every FieldInfo a field")
        for name, values in self.fields.items():
            if values.shape != self.lattice.shape:
                raise ValueError(
                    f"field {name!r} has shape {values.shape}, the lattice {self.lattice.shape}"
                )
        for role, name in self.roles.items():
            if role not in ROLE_KINDS:
                raise ValueError(f"unknown role {role!r}; known roles are {', '.join(ROLES)}")
            if name not in self.fields:
                raise ValueError(f"role {role!r} is bound to {name!r}, which is not a field")
            if self.info[name].kind != ROLE_KINDS[role]:
                raise ValueError(
                    f"role {role!r} needs a {ROLE_KINDS[role]} field, "
                    f"but {name!r} is {self.info[name].kind}"
                )
        if set(self.model) != {"id", "version"}:
            raise ValueError("model must have exactly an id and a version")

    def has_role(self, role: Role) -> bool:
        return role in self.roles

    def role(self, role: Role) -> np.ndarray:
        """The field bound to a role. Raises MissingRoleError naming the role if unbound."""
        if role not in self.roles:
            bound = ", ".join(sorted(self.roles)) or "none"
            raise MissingRoleError(
                f"{self.model['id']} results have no {role!r} role (bound roles: {bound})"
            )
        return self.fields[self.roles[role]]


def _description(result: FieldResult) -> dict[str, Any]:
    """Everything in a result except its arrays and its provenance."""
    return {
        "container": "FieldResult",
        "lattice": result.lattice.to_dict(),
        "fields": {
            name: {"kind": info.kind, "units": info.units, "description": info.description}
            for name, info in result.info.items()
        },
        "roles": dict(result.roles),
        "extent": result.extent,
        "duration": result.duration,
        "model": dict(result.model),
        "recipe": dict(result.recipe),
    }


def result_hash(result: FieldResult) -> str:
    """Content hash of a result: its description and its fields, not its provenance."""
    return content_hash({**_description(result), "fields_hash": arrays_hash(result.fields)})


def save_result(result: FieldResult, path: Path) -> None:
    """Write a result as an .npz archive of its fields plus a JSON manifest."""
    manifest = {
        "manifest_version": MANIFEST_VERSION,
        **_description(result),
        "provenance": result.provenance,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    arrays = {f"field.{name}": values for name, values in result.fields.items()}
    # numpy's stubs type every keyword like allow_pickle, so the arrays pass as Any
    np.savez_compressed(path, manifest=json.dumps(manifest), **cast("dict[str, Any]", arrays))


def load_result(path: Path) -> FieldResult:
    """Read a result file. Snow crystal files from save_crystal are read as results too."""
    with np.load(path) as archive:
        if "manifest" not in archive:
            if "config_json" in archive:
                # imported here because the simulation module itself builds on this one
                from naturans.simulation import crystal_result, load_crystal

                return crystal_result(load_crystal(path))
            raise ValueError(f"{path} is neither a result file nor a crystal file")
        manifest = json.loads(str(archive["manifest"]))
        if manifest.get("manifest_version") != MANIFEST_VERSION:
            raise ValueError(
                f"{path} has manifest version {manifest.get('manifest_version')!r}, "
                f"this version of naturans reads {MANIFEST_VERSION}"
            )
        if manifest.get("container") != "FieldResult":
            raise ValueError(f"{path} holds a {manifest.get('container')!r}, not a FieldResult")
        fields = {name: archive[f"field.{name}"] for name in manifest["fields"]}
    return FieldResult(
        lattice=HexagonalLattice.from_dict(manifest["lattice"]),
        fields=fields,
        info={name: FieldInfo(**info) for name, info in manifest["fields"].items()},
        roles=manifest["roles"],
        extent=manifest["extent"],
        duration=manifest["duration"],
        model=manifest["model"],
        recipe=manifest["recipe"],
        provenance=manifest["provenance"],
    )
