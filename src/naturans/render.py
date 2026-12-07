"""Render a model result from the fields bound to its roles, following a look recipe.

The renderer reads four roles: occupancy (which sites belong to the structure), height (for a
snow crystal, the ice per site), growth_time (when each site joined), and environment (the
field the structure grew in, the vapor for a snow crystal). A layer that needs a role the
result does not bind raises MissingRoleError naming it. The look recipe, its layers, and their
settings are defined in look.py.
"""

import json
import math
import tomllib
from pathlib import Path
from typing import Any

import numpy as np
import tomli_w
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from scipy import ndimage

from naturans.color import linear_rgb, smoothstep
from naturans.lattice import ROW_HEIGHT, Viewport, resample_to_image
from naturans.look import (
    BRANCH_UP,
    Background,
    ColorBy,
    ContoursLayer,
    GlowLayer,
    GrowthTimeScale,
    MaterialLayer,
    Post,
    RenderSettings,
    render_settings_to_dict,
)
from naturans.provenance import provenance_record
from naturans.raster import encode_srgb8, srgb_icc_profile
from naturans.recipe import Recipe, recipe_from_dict
from naturans.results import FieldResult, result_hash

# PNG text chunks that carry the recipe (TOML) and the provenance record (JSON)
PNG_RECIPE_KEY = "naturans-recipe"
PNG_PROVENANCE_KEY = "naturans-provenance"


def viewport_for(result: FieldResult, settings: RenderSettings) -> Viewport:
    """Mapping from the result's lattice to the canvas described by the settings."""
    size, view = settings.size, settings.view
    center_x, center_y = view.center
    return Viewport(
        image_size=size,
        center_col=center_x * (size - 1),
        center_row=center_y * (size - 1),
        sites_per_pixel=2.0 * result.extent / (view.diameter * size),
        rotation=view.rotation,
    )


def render_image(result: FieldResult, settings: RenderSettings) -> np.ndarray:
    """Render the result as a linear-light float32 RGB image of settings.size pixels."""
    viewport = viewport_for(result, settings)
    image = _background(settings.size, settings.view.center, settings.background)
    # materials are shaded first, because environment layers listed before a material are
    # hidden where it covers the structure
    materials = {
        index: _material(result, viewport, layer)
        for index, layer in enumerate(settings.layers)
        if isinstance(layer, MaterialLayer)
    }
    environment = _EnvironmentCache(result, viewport)
    for index, layer in enumerate(settings.layers):
        if isinstance(layer, MaterialLayer):
            rgb, opacity, _ = materials.pop(index)
            image *= (1.0 - opacity)[..., None]
            image += rgb
            continue
        visibility = np.ones((settings.size, settings.size), dtype=np.float32)
        for later, (_, _, alpha) in materials.items():
            if later > index:
                visibility = visibility * (1.0 - alpha)
        if isinstance(layer, GlowLayer):
            _add_glow(image, environment, layer, visibility)
        elif isinstance(layer, ContoursLayer):
            _add_contours(image, environment, layer, visibility)
    del environment
    _add_bloom(image, settings.size, settings.post)
    image *= settings.post.exposure
    return _soft_clip(image)


def save_render(result: FieldResult, settings: RenderSettings, path: Path) -> None:
    """Render a result and save it as an 8-bit sRGB PNG; see write_png."""
    write_png(result, settings, render_image(result, settings), path)


def write_png(
    result: FieldResult, settings: RenderSettings, linear: np.ndarray, path: Path
) -> None:
    """Save a linear-light render of a result as an 8-bit sRGB PNG with an ICC profile.

    The file also carries its recipe, the model run and the render settings, from which the
    same image can be made again, and a provenance record of the render and of the model run
    before it.
    """
    image = encode_srgb8(linear, settings.output.dither_seed)
    settings_document = render_settings_to_dict(settings)
    recipe = {**result.recipe, "render": settings_document}
    provenance = provenance_record(
        "render",
        settings_document,
        inputs={"result": result_hash(result)},
        input_provenance={"result": result.provenance},
    )
    text = PngInfo()
    text.add_itxt(PNG_RECIPE_KEY, tomli_w.dumps(recipe), zip=True)
    text.add_itxt(PNG_PROVENANCE_KEY, json.dumps(provenance, indent=2), zip=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, icc_profile=srgb_icc_profile(), pnginfo=text)


def read_png_recipe(path: Path) -> Recipe:
    """The recipe embedded by save_render."""
    return recipe_from_dict(tomllib.loads(_png_text(path, PNG_RECIPE_KEY)))


def read_png_provenance(path: Path) -> dict[str, Any]:
    """The provenance record embedded by save_render."""
    return json.loads(_png_text(path, PNG_PROVENANCE_KEY))


def _png_text(path: Path, key: str) -> str:
    with Image.open(path) as image:
        text = getattr(image, "text", {})
        if key not in text:
            raise ValueError(f"{path} has no {key} entry; it was not saved by naturans")
        return text[key]


def _background(size: int, center: tuple[float, float], background: Background) -> np.ndarray:
    """Radial gradient centered on the structure, darkest at the far corners."""
    center_x, center_y = center
    cols = (np.arange(size, dtype=np.float32) / (size - 1) - center_x)[None, :]
    rows = (np.arange(size, dtype=np.float32) / (size - 1) - center_y)[:, None]
    distance = np.sqrt(cols * cols + rows * rows)
    weight = smoothstep(0.0, background.falloff, distance)[..., None]
    inner, outer = linear_rgb(background.inner), linear_rgb(background.outer)
    return (inner * (1.0 - weight) + outer * weight).astype(np.float32)


def _material(
    result: FieldResult, viewport: Viewport, layer: MaterialLayer
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the lit structure (premultiplied RGB), its opacity, and its outline coverage.

    Height is treated as thickness. As in dark-field microscopy, flat ice stays faint and the
    light comes from wherever the thickness changes, because only light bent by a slope
    reaches the eye.
    """
    pixels_per_site = viewport.pixels_per_site
    sigma = layer.surface_smoothing * pixels_per_site
    occupied = result.role("occupancy")
    mass = result.role("height")
    attached = occupied.astype(np.float64)
    coverage = ndimage.gaussian_filter(resample_to_image(attached, viewport), sigma)
    reference_mass = float(np.percentile(mass[occupied], 99.0))
    height = ndimage.gaussian_filter(
        resample_to_image(mass * attached / reference_mass, viewport), sigma
    )

    half_edge = 0.5 * layer.edge_softness / (1.5 * pixels_per_site)
    alpha = smoothstep(0.5 - half_edge, 0.5 + half_edge, coverage)
    # divide by coverage so the soft outline does not look like thin ice
    thickness = np.clip(height / np.maximum(coverage, 0.35), 0.0, 1.3)
    # broad plates are clear in the middle and bright at the edges, while thin branches
    # are all edge and stay bright
    interior = smoothstep(
        0.8, 1.0, ndimage.gaussian_filter(coverage, layer.interior_scale * pixels_per_site)
    )
    clarity = 1.0 - layer.interior_clarity * interior
    del interior
    tint = _growth_time_tint(result, viewport, layer.color_by, coverage, sigma)
    saturation = layer.color_by.saturation
    del coverage

    # shadowgraph: a ridge focuses the light passing through it and a groove spreads it out
    curvature = ndimage.laplace(height) * (pixels_per_site * pixels_per_site)
    lens = np.clip(1.0 - layer.lens_strength * curvature, 0.3, 2.4)
    del curvature

    slope_gain = layer.relief * pixels_per_site
    slope_y, slope_x = np.gradient(height)
    del height
    slope_x *= slope_gain
    slope_y *= slope_gain
    slope = np.sqrt(slope_x * slope_x + slope_y * slope_y)
    scatter = 1.0 - np.exp(-((slope / layer.scatter_slope) ** 2))

    key, rim = _unit(layer.key_direction), _unit(layer.rim_direction)
    safe_slope = np.maximum(slope, 1e-6)
    key_facing = (-slope_x * key[0] - slope_y * key[1]) / (safe_slope * math.hypot(key[0], key[1]))
    rim_facing = (-slope_x * rim[0] - slope_y * rim[1]) / (safe_slope * math.hypot(rim[0], rim[1]))
    # Blinn highlight, with the viewer looking straight down
    half_vector = _unit((key[0], key[1], key[2] + 1.0))
    highlight = (
        np.clip(-slope_x * half_vector[0] - slope_y * half_vector[1] + half_vector[2], 0.0, None)
        / np.sqrt(slope * slope + 1.0)
    ) ** layer.specular_sharpness
    highlight = np.clip(highlight - half_vector[2] ** layer.specular_sharpness, 0.0, None)
    del slope_x, slope_y, slope, safe_slope

    body_mix = smoothstep(0.1, 1.1, thickness)[..., None]
    rgb = linear_rgb(layer.thin_color) * (1.0 - body_mix) + linear_rgb(layer.thick_color) * body_mix
    rgb *= 1.0 - saturation + saturation * tint
    body_level = layer.body_brightness * (0.25 + 0.75 * np.clip(thickness, 0.0, 1.0))
    rgb *= (body_level * lens * clarity)[..., None]
    del lens, body_level

    key_light = layer.key_floor + (1.0 - layer.key_floor) * (0.5 + 0.5 * key_facing)
    key_color = linear_rgb(layer.key_color) * (1.0 - saturation + saturation * tint)
    rgb += key_color * (layer.key_strength * scatter * key_light)[..., None]
    del key_color, tint
    rgb += linear_rgb(layer.key_color) * (layer.key_specular * highlight)[..., None]
    rim_light = np.clip(rim_facing, 0.0, None) ** 2
    rgb += linear_rgb(layer.rim_color) * (layer.rim_strength * scatter * rim_light)[..., None]
    rgb *= alpha[..., None]

    thin_opacity, thick_opacity = layer.body_opacity
    opacity = alpha * clarity * (thin_opacity + (thick_opacity - thin_opacity) * body_mix[..., 0])
    return rgb.astype(np.float32), opacity.astype(np.float32), alpha.astype(np.float32)


def growth_time(result: FieldResult, scale: GrowthTimeScale = "fraction_grown") -> np.ndarray:
    """When each site joined the structure, from 0 to 1 (-1 outside it).

    "steps" is the growth_time step over the duration of the run. "fraction_grown" is the
    fraction of the final structure already grown at that step. It keeps the order of growth
    but spreads the scale evenly over the area, since most of a dendrite's area grows late.
    """
    occupied = result.role("occupancy")
    step = result.role("growth_time")
    if scale == "steps":
        return np.where(occupied, step / max(result.duration, 1), -1.0)
    if scale != "fraction_grown":
        raise ValueError(f"unknown growth time scale {scale!r}")
    sorted_steps = np.sort(step[occupied])
    grown_by_step = np.searchsorted(sorted_steps, step, side="right") / sorted_steps.size
    return np.where(occupied, grown_by_step, -1.0)


def _growth_time_tint(
    result: FieldResult, viewport: Viewport, color_by: ColorBy, coverage: np.ndarray, sigma: float
) -> np.ndarray:
    """Hue at each pixel from its growth time, scaled to unit luminance.

    All ones (no tint) when color_by.colors is empty.
    """
    if not color_by.colors:
        return np.ones((*coverage.shape, 3), dtype=np.float32)
    attached = result.role("occupancy").astype(np.float64)
    weighted_time = ndimage.gaussian_filter(
        resample_to_image(
            np.clip(growth_time(result, color_by.scale), 0.0, 1.0) * attached, viewport
        ),
        sigma,
    )
    time = np.clip(weighted_time / np.maximum(coverage, 1e-6), 0.0, 1.0)
    del weighted_time
    stops = np.stack([linear_rgb(color) for color in color_by.colors])
    luminance_weights = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    stops /= (stops @ luminance_weights)[:, None]
    if len(stops) == 1:
        return np.broadcast_to(stops[0], (*coverage.shape, 3)).astype(np.float32)
    position = time * (len(stops) - 1)
    lower = np.minimum(np.floor(position).astype(np.int64), len(stops) - 2)
    fraction = (position - lower)[..., None].astype(np.float32)
    return (stops[lower] * (1.0 - fraction) + stops[lower + 1] * fraction).astype(np.float32)


class _EnvironmentCache:
    """The smoothed environment on the canvas and the fade toward the domain edge.

    Computed once, on first use, and shared by every environment layer.
    """

    def __init__(self, result: FieldResult, viewport: Viewport) -> None:
        self._result, self._viewport = result, viewport
        self._fields: tuple[np.ndarray, np.ndarray] | None = None

    def fields(self) -> tuple[np.ndarray, np.ndarray]:
        """The environment relative to its far-field value, and the edge fade window."""
        if self._fields is None:
            viewport = self._viewport
            environment = self._result.role("environment")
            far_value = float(environment.max())
            relative = resample_to_image(environment / far_value, viewport)
            relative = ndimage.gaussian_filter(relative, 1.5 * viewport.pixels_per_site)

            # fade out before the edge of the simulation domain shows up in the picture
            size = viewport.image_size
            cols = (np.arange(size, dtype=np.float32) - viewport.center_col)[None, :]
            rows = (np.arange(size, dtype=np.float32) - viewport.center_row)[:, None]
            radius_sites = np.sqrt(cols * cols + rows * rows) * viewport.sites_per_pixel
            domain_inradius = self._result.lattice.domain_radius * ROW_HEIGHT
            window = 1.0 - smoothstep(0.72 * domain_inradius, 0.96 * domain_inradius, radius_sites)
            self._fields = (relative, window)
        return self._fields


def _add_glow(
    image: np.ndarray, environment: _EnvironmentCache, layer: GlowLayer, visibility: np.ndarray
) -> None:
    """Add light where the environment is depleted."""
    relative, window = environment.fields()
    window = window * visibility
    halo = np.clip(1.0 - relative, 0.0, 1.0) ** layer.power
    image += linear_rgb(layer.color) * (layer.strength * halo * window)[..., None]


def _add_contours(
    image: np.ndarray, environment: _EnvironmentCache, layer: ContoursLayer, visibility: np.ndarray
) -> None:
    """Draw lines of equal depletion over the image."""
    relative, window = environment.fields()
    window = window * visibility
    # levels in geometric steps of depletion. Depletion falls off roughly exponentially away
    # from the structure, so the lines come out about evenly spaced
    most, least = layer.depletion
    depletion = np.clip(1.0 - relative, 0.25 * least, 1.0)
    level = np.log(depletion / most) / math.log(layer.ratio)
    del depletion
    gradient = np.hypot(*np.gradient(level))
    pixels_from_line = np.abs(level - np.round(level)) / np.maximum(gradient, 1e-6)
    half_width = 0.5 * layer.width * image.shape[0]
    line = np.clip(half_width + 0.5 - pixels_from_line, 0.0, 1.0)
    last_level = math.log(least / most) / math.log(layer.ratio)
    # fade the lines going outward and drop any outside the chosen range
    fade = np.clip(1.0 - level / last_level, 0.0, 1.0) ** layer.fade
    in_range = (level > -0.5) & (level < last_level + 0.5)
    line *= fade * in_range * window * layer.opacity
    image *= (1.0 - line)[..., None]
    image += linear_rgb(layer.color) * line[..., None]


# the bloom is computed on an image reduced so that its sigma is about this many pixels
_BLOOM_REDUCED_SIGMA = 2.0


def _add_bloom(image: np.ndarray, size: int, post: Post) -> None:
    if post.bloom_strength <= 0.0:
        return
    sigma = post.bloom_radius * size
    factor = int(sigma // _BLOOM_REDUCED_SIGMA)
    for channel in range(3):
        if factor <= 1:
            glow = ndimage.gaussian_filter(image[..., channel], sigma)
        else:
            glow = _reduced_blur(image[..., channel], sigma, factor)
        image[..., channel] += post.bloom_strength * glow


def _reduced_blur(plane: np.ndarray, sigma: float, factor: int) -> np.ndarray:
    """Gaussian blur of a plane, computed on a copy reduced by factor and scaled back up.

    The blur is smooth on the scale of the reduction, so averaging blocks of pixels, blurring,
    and interpolating linearly back to full size changes it very little and saves most of
    the work.
    """
    size = plane.shape[0]
    blocks = -(-size // factor)
    padded = np.pad(plane, ((0, blocks * factor - size), (0, blocks * factor - size)), "edge")
    reduced = padded.reshape(blocks, factor, blocks, factor).mean(axis=(1, 3))
    blurred = ndimage.gaussian_filter(reduced, sigma / factor)
    enlarged = ndimage.zoom(blurred, factor, order=1, grid_mode=True, mode="nearest")
    return enlarged[:size, :size]


def _soft_clip(image: np.ndarray, knee: float = 0.8) -> np.ndarray:
    """Compress values above ``knee`` smoothly toward 1 instead of clipping them."""
    excess = np.clip(image - knee, 0.0, None)
    shoulder = knee + (1.0 - knee) * (1.0 - np.exp(-excess / (1.0 - knee)))
    return np.where(image > knee, shoulder, image).astype(np.float32)


def _unit(vector: tuple[float, float, float]) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float32)
    return array / np.linalg.norm(array)


def render_quicklook(result: FieldResult, image_size: int, margin: float = 1.12) -> np.ndarray:
    """Quick diagnostic picture, as an (image_size, image_size, 3) uint8 array.

    Thick ice is bright. The vapor is dark blue, darkest where the crystal has used it up.
    """
    viewport = Viewport.centered(image_size, 2.0 * margin * result.extent / image_size, BRANCH_UP)
    occupied, mass, environment = (
        result.role("occupancy"),
        result.role("height"),
        result.role("environment"),
    )
    attached = occupied.astype(np.float64)
    coverage = resample_to_image(attached, viewport)
    ice = resample_to_image(mass * attached, viewport)
    vapor = resample_to_image(environment, viewport)

    ice_per_site = ice / np.maximum(coverage, 1e-9)
    low, high = np.percentile(mass[occupied], (2.0, 99.5))
    brightness = 0.25 + 0.75 * np.clip((ice_per_site - low) / max(high - low, 1e-9), 0.0, 1.0)
    vapor_level = np.clip(vapor / max(float(environment.max()), 1e-9), 0.0, 1.0)

    crystal_color = brightness[..., None] * np.array([225.0, 238.0, 255.0])
    vapor_color = 6.0 + vapor_level[..., None] * np.array([10.0, 22.0, 52.0])
    picture = coverage[..., None] * crystal_color + (1.0 - coverage[..., None]) * vapor_color
    return np.clip(picture, 0.0, 255.0).astype(np.uint8)
