"""Form fields generated from the JSON Schema of the settings dataclasses.

The studio draws its inputs from these fields, so a setting's name, range, default, and
description come from the same schema that the API and recipe files validate against, and
the two cannot disagree. Values typed into a form are checked by the same validation, so a
value that a recipe file would refuse is refused in the studio too.
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import TypeAdapter

FieldKind = Literal[
    "number", "integer", "choice", "switch", "text", "color", "numbers", "palette", "section"
]
HEX_COLOR_PATTERN = "^#[0-9a-fA-F]{6}$"


@dataclass(frozen=True)
class FormField:
    """One input of a form.

    minimum and maximum are inclusive bounds that the input can enforce as the value is
    typed; exclusive bounds, such as a parameter that must be above zero, are left to the
    validation when the form is read. A "numbers" field is a fixed number of numbers, such as
    a direction (length); a "palette" field is a palette name or a list of colors; a
    "section" field holds the fields of a nested group of settings.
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
    length: int | None = None
    fields: tuple["FormField", ...] = ()


def form_fields(settings: type, symbols: dict[str, str] | None = None) -> list[FormField]:
    """The fields of a settings dataclass, in the order of its schema.

    symbols gives labels for names that have a conventional symbol, such as the Greek
    letters of the physical parameters; other fields use the schema's title.
    """
    schema = TypeAdapter(settings).json_schema()
    return _fields(schema, schema.get("$defs", {}), symbols or {})


def read_form(settings: type, values: dict[str, Any]) -> Any:
    """The settings built from a form's values, validated as a recipe file would be.

    Raises pydantic's ValidationError, whose messages name each field that is wrong.
    """
    return TypeAdapter(settings).validate_python(values)


def _fields(schema: dict[str, Any], definitions: dict[str, Any], symbols: dict[str, str]):
    required = set(schema.get("required", ()))
    fields = []
    for name, spec in schema["properties"].items():
        spec = _resolved(spec, definitions)
        kind = _kind(spec)
        nested = ()
        if kind == "section":
            nested = tuple(_fields(spec, definitions, {}))
        fields.append(
            FormField(
                name=name,
                label=symbols.get(name) or spec.get("title", name),
                description=spec.get("description", ""),
                kind=kind,
                default=spec.get("default"),
                required=name in required,
                minimum=spec.get("minimum"),
                maximum=spec.get("maximum"),
                choices=_choices(spec),
                length=spec.get("maxItems") if kind == "numbers" else None,
                fields=nested,
            )
        )
    return fields


def _choices(spec: dict[str, Any]) -> tuple[Any, ...]:
    """The allowed values of a choice; a single allowed value is a constant in the schema."""
    if "enum" in spec:
        return tuple(spec["enum"])
    if "const" in spec:
        return (spec["const"],)
    return ()


def _resolved(spec: dict[str, Any], definitions: dict[str, Any]) -> dict[str, Any]:
    """A field's schema with a reference to a definition followed and the null alternative
    of an optional field removed; the field's own description and default are kept."""
    if "$ref" in spec:
        target = definitions[spec["$ref"].rsplit("/", 1)[-1]]
        own = {key: value for key, value in spec.items() if key != "$ref"}
        return {**target, **own}
    options = spec.get("anyOf")
    if options and not _is_palette(spec):
        kept = [option for option in options if option.get("type") != "null"]
        if len(kept) != 1:
            raise ValueError(f"cannot make one input for the alternatives {options}")
        own = {key: value for key, value in spec.items() if key != "anyOf"}
        return {**own, **_resolved(kept[0], definitions)}
    return spec


def _is_palette(spec: dict[str, Any]) -> bool:
    """A choice between a list of colors and a palette name."""
    options = spec.get("anyOf", ())
    lists_colors = any(
        option.get("type") == "array"
        and option.get("items", {}).get("pattern") == HEX_COLOR_PATTERN
        for option in options
    )
    names = any(option.get("type") == "string" for option in options)
    return lists_colors and names


def _kind(spec: dict[str, Any]) -> FieldKind:
    if _is_palette(spec):
        return "palette"
    if "enum" in spec:
        return "choice"
    if "const" in spec:
        return "choice"
    kind = spec.get("type")
    if kind == "object":
        return "section"
    if kind == "string" and spec.get("pattern") == HEX_COLOR_PATTERN:
        return "color"
    if kind == "array" and _fixed_numbers(spec):
        return "numbers"
    kinds: dict[str, FieldKind] = {
        "number": "number",
        "integer": "integer",
        "boolean": "switch",
        "string": "text",
    }
    if kind not in kinds:
        raise ValueError(f"no input for a field of type {kind!r}")
    return kinds[kind]


def _fixed_numbers(spec: dict[str, Any]) -> bool:
    items = spec.get("prefixItems", ())
    return (
        bool(items)
        and spec.get("minItems") == spec.get("maxItems") == len(items)
        and all(item.get("type") in ("number", "integer") for item in items)
    )
