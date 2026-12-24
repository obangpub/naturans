"""Grayscale depth maps for laser engraving.

A depth map is a grayscale image of the crystal at its physical size, in which darker means
deeper: laser software in grayscale mode gives darker pixels more power. Paper white is left
alone. The image records its resolution, so laser software sizes it correctly, and carries
the recipe and provenance, like rendered images: in PNG text entries, or in the TIFF image
description as JSON. It has no color profile, since its gray levels are depths, not colors.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import tifffile
import tomli_w
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from naturans.lattice import Viewport, resample_to_image
from naturans.look import GrowthTimeScale as AgeScale
from naturans.mesh import age_heights, ridge_heights
from naturans.provenance import provenance_record
from naturans.render import PNG_PROVENANCE_KEY, PNG_RECIPE_KEY
from naturans.results import FieldResult, result_hash

MM_PER_INCH = 25.4


@dataclass(frozen=True, eq=False)
class Engraving:
    """A depth map: depth from 0 (not engraved) to 1 (deepest), one value per pixel, with
    rows from top to bottom and one branch pointing up."""

    depth: np.ndarray
    pixel_mm: float
    recipe: dict[str, Any]
    provenance: dict[str, Any]

    @property
    def size_mm(self) -> float:
        return self.depth.shape[0] * self.pixel_mm

    def save(self, path: str | Path, bits: int = 8) -> Path:
        """Write the map as a grayscale PNG or TIFF, with 8 or 16 bits per pixel."""
        path = Path(path)
        if bits not in (8, 16):
            raise ValueError("depth maps have 8 or 16 bits per pixel")
        maximum = 2**bits - 1
        gray = np.round((1.0 - self.depth) * maximum).astype(np.uint8 if bits == 8 else np.uint16)
        recipe = tomli_w.dumps(self.recipe)
        provenance = json.dumps(self.provenance, indent=2)
        dots_per_inch = MM_PER_INCH / self.pixel_mm
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".png":
            info = PngInfo()
            info.add_itxt(PNG_RECIPE_KEY, recipe, zip=True)
            info.add_itxt(PNG_PROVENANCE_KEY, provenance, zip=True)
            Image.fromarray(gray).save(path, dpi=(dots_per_inch, dots_per_inch), pnginfo=info)
        elif path.suffix in (".tif", ".tiff"):
            tifffile.imwrite(
                path,
                gray,
                photometric="minisblack",
                compression="zlib",
                predictor=True,
                resolution=(dots_per_inch, dots_per_inch),
                resolutionunit="INCH",
                description=json.dumps({PNG_RECIPE_KEY: recipe, PNG_PROVENANCE_KEY: provenance}),
                metadata=None,
                software=None,
            )
        else:
            raise ValueError(f"{path}: depth maps are saved as .png, .tif, or .tiff")
        return path


def engraving(
    result: FieldResult,
    diameter_mm: float,
    *,
    base: float = 0.2,
    age_share: float = 0.4,
    ridges_share: float = 0.4,
    age: AgeScale = "steps",
    age_power: float = 1.0,
    pixel_mm: float = 0.1,
    margin_mm: float = 2.0,
) -> Engraving:
    """A depth map of the crystal at diameter_mm from tip to tip, with pixels pixel_mm wide.

    Depths are shares of the deepest engraving, as in a relief: the whole crystal is engraved
    at least to base, so that its outline shows, and deeper by up to age_share with the age
    of the ice, deepest at the center, and by up to ridges_share with the crystal mass, along
    the ridges and rims (see naturans.mesh.age_heights and ridge_heights for age and
    age_power). The three shares add up to at most 1. The map is a square with margin_mm of
    paper around the crystal, centered on it, with the outline where the occupancy,
    interpolated between sites, reaches one half, as in rendering.
    """
    if diameter_mm <= 0.0 or pixel_mm <= 0.0:
        raise ValueError("diameter_mm and pixel_mm must be positive")
    shares = (base, age_share, ridges_share)
    if min(shares) < 0.0 or sum(shares) > 1.0 + 1e-9:
        raise ValueError("base, age_share, and ridges_share must not be negative or exceed 1")
    spacing_mm = diameter_mm / (2.0 * result.extent + 1.0)
    size = math.ceil((diameter_mm + 2.0 * margin_mm) / pixel_mm)
    # the same quarter turn as the outline, so a branch points up
    viewport = Viewport.centered(size, pixel_mm / spacing_mm, rotation=math.pi / 2.0)
    occupied = resample_to_image(result.role("occupancy").astype(np.float64), viewport) >= 0.5
    rise = age_share * age_heights(result, age, age_power) + ridges_share * ridge_heights(result)
    values = resample_to_image(rise, viewport)
    depth = np.where(occupied, np.clip(base + values, 0.0, 1.0), 0.0)
    record = provenance_record(
        "engrave",
        {
            "diameter_mm": diameter_mm,
            "base": base,
            "age_share": age_share,
            "ridges_share": ridges_share,
            "age": age,
            "age_power": age_power,
            "pixel_mm": pixel_mm,
            "margin_mm": margin_mm,
        },
        inputs={"result": result_hash(result)},
        input_provenance={"result": result.provenance},
    )
    return Engraving(depth, pixel_mm, dict(result.recipe), record)
