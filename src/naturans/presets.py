"""Presets: named recipes that are starting points for designs, each with its source.

Presets are shipped as data, in TOML files under src/naturans/presets. A file names its source
in a [source] table, may give a [defaults] table that is merged into every recipe, and lists
the presets. Each preset has an id, a title, where in the source it comes from, an optional
note on any value that is not taken from the source, the shape measures of the crystal it
grows, and its recipe.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import replace
from difflib import get_close_matches
from functools import cache
from importlib import resources
from typing import Annotated, Any

from pydantic import ConfigDict, Field, TypeAdapter
from pydantic.dataclasses import dataclass

from naturans.config import GrowthConfig
from naturans.descriptors import Morphology
from naturans.recipe import Recipe, growth_config, merge_tables, recipe_from_dict

_SETTINGS = ConfigDict(extra="forbid")
# domain radius over stop radius when a preset is grown at another size, following the rule
# of thumb of a domain 50 % larger than the crystal (Gravner and Griffeath 2008)
DOMAIN_RATIO = 1.5


@dataclass(frozen=True, config=_SETTINGS)
class Source:
    """The publication a set of presets comes from."""

    citation: Annotated[str, Field(min_length=1, description="full reference")]
    doi: Annotated[str, Field(description="DOI, without the https://doi.org/ prefix")] = ""


@dataclass(frozen=True, config=_SETTINGS)
class Preset:
    """A named recipe with its source and the shape measures of the crystal it grows."""

    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9.-]*$", description="preset id")]
    title: Annotated[str, Field(min_length=1, description="short description of the form")]
    source: Source
    location: Annotated[str, Field(description="where in the source, such as a figure")]
    recipe: Recipe
    note: Annotated[str, Field(description="values not taken from the source, and why")] = ""
    morphology: Annotated[
        Morphology | None,
        Field(description="shape measures of the crystal grown from the recipe as given"),
    ] = None


_PRESET_FIELDS = TypeAdapter(Preset)


@cache
def presets() -> tuple[Preset, ...]:
    """All presets shipped with naturans, in file order."""
    found: list[Preset] = []
    for entry in sorted(resources.files("naturans").joinpath("presets").iterdir(), key=str):
        if entry.name.endswith(".toml"):
            found.extend(_read_preset_file(tomllib.loads(entry.read_text(encoding="utf-8"))))
    ids = [preset.id for preset in found]
    repeated = sorted({preset_id for preset_id in ids if ids.count(preset_id) > 1})
    if repeated:
        raise ValueError(f"preset ids repeat: {', '.join(repeated)}")
    return tuple(found)


def get_preset(preset_id: str) -> Preset:
    """The preset with this id. An unknown id raises KeyError naming the closest ids."""
    by_id = {preset.id: preset for preset in presets()}
    if preset_id not in by_id:
        close = get_close_matches(preset_id, by_id, n=3)
        hint = f"; did you mean {', '.join(close)}?" if close else ""
        raise KeyError(f"no preset {preset_id!r}{hint}")
    return by_id[preset_id]


def preset_config(
    preset: Preset,
    stop_radius: int | None = None,
    max_steps: int | None = None,
    seed: int | None = None,
) -> GrowthConfig:
    """The preset's configuration, optionally at another size, step limit, or seed.

    A new stop radius brings a domain DOMAIN_RATIO times as large.
    """
    changes: dict[str, int] = {}
    if stop_radius is not None:
        changes |= {"stop_radius": stop_radius, "domain_radius": round(stop_radius * DOMAIN_RATIO)}
    if max_steps is not None:
        changes["max_steps"] = max_steps
    if seed is not None:
        changes["seed"] = seed
    return replace(growth_config(preset.recipe), **changes)


def preset_to_dict(preset: Preset) -> dict[str, Any]:
    return _PRESET_FIELDS.dump_python(preset, mode="json")


def _read_preset_file(document: Mapping[str, Any]) -> list[Preset]:
    unknown = sorted(set(document) - {"source", "defaults", "presets"})
    if unknown:
        raise ValueError(f"unknown entries in a preset file: {', '.join(unknown)}")
    source = Source(**document["source"])
    defaults = document.get("defaults", {})
    found = []
    for entry in document["presets"]:
        entry = dict(entry)
        recipe = recipe_from_dict(merge_tables(defaults, entry.pop("recipe")))
        morphology = entry.pop("morphology", None)
        found.append(
            Preset(
                source=source,
                recipe=recipe,
                morphology=Morphology(**morphology) if morphology else None,
                **entry,
            )
        )
    return found
