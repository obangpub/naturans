"""Form fields generated from the JSON Schema of the settings dataclasses.

The studio draws its inputs from these fields, so a parameter's name, range, default, and
description come from the same schema that the API and recipe files validate against, and
the two cannot disagree. Values typed into a form are checked by the same validation, so a
value that a recipe file would refuse is refused in the studio too.
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import TypeAdapter

FieldKind = Literal["number", "integer", "choice", "switch", "text"]


@dataclass(frozen=True)
class FormField:
    """One input of a form.

    minimum and maximum are inclusive bounds that the input can enforce as the value is
    typed; exclusive bounds, such as a parameter that must be above zero, are left to the
    validation when the form is read.
    """

    name: str
    label: str
    description: str
    kind: FieldKind
    default: Any
    required: bool
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[Any, ...] = ()


def form_fields(settings: type, symbols: dict[str, str] | None = None) -> list[FormField]:
    """The fields of a settings dataclass, in the order of its schema.

    symbols gives labels for names that have a conventional symbol, such as the Greek
    letters of the physical parameters; other fields use the schema's title.
    """
    schema = TypeAdapter(settings).json_schema()
    required = set(schema.get("required", ()))
    fields = []
    for name, spec in schema["properties"].items():
        spec = _without_null(spec)
        label = (symbols or {}).get(name) or spec.get("title", name)
        fields.append(
            FormField(
                name=name,
                label=label,
                description=spec.get("description", ""),
                kind=_kind(spec),
                default=spec.get("default"),
                required=name in required,
                minimum=spec.get("minimum"),
                maximum=spec.get("maximum"),
                choices=tuple(spec.get("enum", ())),
            )
        )
    return fields


def read_form(settings: type, values: dict[str, Any]) -> Any:
    """The settings built from a form's values, validated as a recipe file would be.

    Raises pydantic's ValidationError, whose messages name each field that is wrong.
    """
    return TypeAdapter(settings).validate_python(values)


def _without_null(spec: dict[str, Any]) -> dict[str, Any]:
    """An optional field's schema without its null alternative."""
    options = spec.get("anyOf")
    if not options:
        return spec
    kept = [option for option in options if option.get("type") != "null"]
    if len(kept) != 1:
        raise ValueError(f"cannot make one input for the alternatives {options}")
    return {**{key: value for key, value in spec.items() if key != "anyOf"}, **kept[0]}


def _kind(spec: dict[str, Any]) -> FieldKind:
    if "enum" in spec:
        return "choice"
    kinds: dict[str, FieldKind] = {
        "number": "number",
        "integer": "integer",
        "boolean": "switch",
        "string": "text",
    }
    if spec.get("type") not in kinds:
        raise ValueError(f"no input for a field of type {spec.get('type')!r}")
    return kinds[spec["type"]]
