"""Provenance records: what produced a result, from which inputs, and with which software.

Records and hashes leave out timestamps and paths, so the same inputs give the same record and
the same hash on any machine with the same software.
"""

import hashlib
import json
import platform
import zlib
from collections.abc import Mapping
from importlib import metadata
from typing import Any

import numpy as np

# packages whose versions can change numerical results or exported bytes
_RECORDED_PACKAGES = ("naturans", "numpy", "numba", "scipy", "pillow", "pydantic")


def canonical_json(document: Any) -> str:
    """JSON with sorted keys and no optional whitespace, the form that hashes are taken over."""
    return json.dumps(
        document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_hash(document: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()


def arrays_hash(arrays: Mapping[str, np.ndarray]) -> str:
    """Hash of named arrays, covering each array's name, dtype, shape, and contents."""
    digest = hashlib.sha256()
    for name in sorted(arrays):
        array = np.ascontiguousarray(arrays[name])
        header = {"name": name, "dtype": array.dtype.str, "shape": list(array.shape)}
        digest.update(canonical_json(header).encode("utf-8"))
        digest.update(array.tobytes())
    return "sha256:" + digest.hexdigest()


def software_versions() -> dict[str, str]:
    """Versions of Python, zlib, and the packages that can change results or exported files."""
    versions = {"python": platform.python_version(), "zlib": zlib.ZLIB_RUNTIME_VERSION}
    for package in _RECORDED_PACKAGES:
        versions[package] = metadata.version(package)
    return versions


def provenance_record(
    operation: str,
    parameters: Any,
    inputs: Mapping[str, str] | None = None,
    **details: Any,
) -> dict[str, Any]:
    """A record of one operation.

    parameters is the operation's full parameter document, recorded by its hash; inputs maps
    input names to their content hashes; details holds anything else worth recording, such as
    the model version or the records of the inputs.
    """
    return {
        "operation": operation,
        "parameters_hash": content_hash(parameters),
        "inputs": dict(inputs or {}),
        **details,
        "software": software_versions(),
        "platform": f"{platform.system()} {platform.machine()}",
    }
