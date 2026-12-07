"""A cache of grown results, keyed by the hash of a recipe's model section.

The model section holds everything that decides the result: the model id and version, the
seed, the parameters, the numerics, and the schedule. Its hash is the key, so a change to any
of them, or a new model version, grows a new result. The name of a design is not part of the
key; a result found in the cache is returned under the name that was asked for.

The cache lives in the per-user cache directory, or in NATURANS_CACHE_DIR if that is set. Each
entry is a result file, written to a temporary name first and then renamed, so an interrupted
write never leaves a partial entry. An entry is used only if the model section stored in it
equals the one asked for; an entry that cannot be read is grown again.
"""

import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from platformdirs import user_cache_dir

from naturans.provenance import content_hash
from naturans.recipe import Recipe, growth_config, recipe_from_growth_config, recipe_to_dict
from naturans.results import FieldResult, load_result, save_result
from naturans.simulation import crystal_result, grow_crystal

CACHE_DIR_VARIABLE = "NATURANS_CACHE_DIR"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CacheInfo:
    """Where the cache is, how many results it holds, and their total size in bytes."""

    directory: Path
    entries: int
    size_bytes: int


def cache_dir() -> Path:
    """The cache directory, from NATURANS_CACHE_DIR or the per-user cache directory."""
    configured = os.environ.get(CACHE_DIR_VARIABLE)
    return Path(configured) if configured else Path(user_cache_dir("naturans")) / "results"


def cache_key(recipe: Recipe) -> str:
    """The hash of the recipe's model section in normal form, without the "sha256:" prefix."""
    return content_hash(_model_section(recipe)).removeprefix("sha256:")


def grow_result(
    recipe: Recipe,
    *,
    use_cache: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> FieldResult:
    """The result of a recipe, from the cache if it holds it, grown and stored otherwise.

    progress(step, tip_radius) is called while growing, and not at all for a cached result.
    """
    if use_cache:
        cached = cached_result(recipe)
        if cached is not None:
            return cached
    result = crystal_result(grow_crystal(growth_config(recipe), progress=progress))
    if use_cache:
        store_result(recipe, result)
    return result


def cached_result(recipe: Recipe) -> FieldResult | None:
    """The cached result of a recipe, under the recipe's name, or None."""
    path = _entry_path(recipe)
    if not path.is_file():
        return None
    try:
        result = load_result(path)
    except Exception as error:  # an unreadable entry is grown again
        logger.warning("ignoring unreadable cache entry %s: %s", path, error)
        return None
    stored = result.recipe.get("model")
    if not isinstance(stored, dict) or _without_empty_changes(stored) != _model_section(recipe):
        logger.warning("ignoring cache entry %s: it holds another model section", path)
        return None
    return replace(result, recipe={**result.recipe, "name": recipe.name})


def store_result(recipe: Recipe, result: FieldResult) -> Path:
    """Store a result under the recipe's key, atomically. Returns the entry's path."""
    path = _entry_path(recipe)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-", suffix=".npz")
    os.close(handle)
    try:
        save_result(result, Path(temporary))
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return path


def cache_info() -> CacheInfo:
    directory = cache_dir()
    entries = list(directory.glob("*.npz")) if directory.is_dir() else []
    return CacheInfo(directory, len(entries), sum(entry.stat().st_size for entry in entries))


def clear_cache() -> int:
    """Delete every cached result. Returns how many were deleted."""
    directory = cache_dir()
    if not directory.is_dir():
        return 0
    entries = list(directory.glob("*.npz"))
    for entry in entries:
        entry.unlink()
    return len(entries)


def _model_section(recipe: Recipe) -> dict[str, Any]:
    """The model section in the normal form that results store.

    Equivalent recipes, such as one whose schedule repeats a value already in force, share
    this form, and so share a cache entry.
    """
    normal = recipe_from_growth_config(growth_config(recipe))
    return _without_empty_changes(recipe_to_dict(normal)["model"])


def _without_empty_changes(model: dict[str, Any]) -> dict[str, Any]:
    """The model section without schedule entries that change nothing.

    Such an entry multiplies the vapor by exactly 1 and splits the run at its step, and the
    result does not depend on how a run is split.
    """
    schedule = [
        change
        for change in model["schedule"]
        if change != {"step": change["step"], "vapor_factor": 1.0}
    ]
    return {**model, "schedule": schedule}


def _entry_path(recipe: Recipe) -> Path:
    return cache_dir() / f"{cache_key(recipe)}.npz"
