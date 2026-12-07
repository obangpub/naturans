"""Render a model result from the fields bound to its roles.

Four roles go into the image: occupancy (which sites belong to the structure), height (for a
snow crystal, the ice per site), growth_time (when each site joined), and environment (the
field the structure grew in, the vapor for a snow crystal). Height is lit as if it were
thickness, growth time sets the hue (gold for the first growth, blue for the last), and the
environment shows up as a faint halo and contour lines.
"""

import json
import math
import tomllib
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import tomli_w
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from pydantic import ConfigDict, Field, TypeAdapter, field_validator
from pydantic.dataclasses import dataclass
from scipy import ndimage

from naturans.color import linear_rgb, smoothstep
from naturans.config import GrowthConfig, growth_config_from_dict
from naturans.lattice import ROW_HEIGHT, Viewport, resample_to_image
from naturans.provenance import provenance_record
from naturans.raster import encode_srgb8, srgb_icc_profile
from naturans.results import FieldResult, result_hash
from naturans.simulation import MODEL_ID

GrowthTimeScale = Literal["fraction_grown", "steps"]

# rotation that points a lattice axis (and so a main branch) straight up
BRANCH_UP = math.pi / 6.0

_SETTINGS = ConfigDict(extra="forbid")

HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$", description="sRGB hex color")]
Fraction = Annotated[float, Field(ge=0.0, le=1.0)]
Direction = Annotated[
    tuple[float, float, float],
    Field(description="direction toward the light: x right, y down, z toward the viewer"),
]


@dataclass(frozen=True, config=_SETTINGS)
class Scene:
    """Where the crystal sits on a square canvas."""

    canvas_size: Annotated[int, Field(gt=1, description="canvas side, in pixels")] = 2048
    crystal_diameter: Annotated[
        float, Field(gt=0.0, description="tip-to-tip size as a fraction of the canvas width")
    ] = 0.62
    center_x: Annotated[
        float, Field(description="crystal center as a fraction of the width, from the left")
    ] = 0.5
    center_y: Annotated[
        float, Field(description="crystal center as a fraction of the height, from the top")
    ] = 0.5
    rotation: Annotated[
        float, Field(description="rotation in radians; the default points a branch straight up")
    ] = BRANCH_UP

    def viewport(self, result: FieldResult) -> Viewport:
        return Viewport(
            image_size=self.canvas_size,
            center_col=self.center_x * (self.canvas_size - 1),
            center_row=self.center_y * (self.canvas_size - 1),
            sites_per_pixel=2.0 * result.extent / (self.crystal_diameter * self.canvas_size),
            rotation=self.rotation,
        )


@dataclass(frozen=True, config=_SETTINGS)
class RenderStyle:
    """Artistic settings. Lengths are in lattice sites unless a description says otherwise."""

    # ice surface
    surface_smoothing: Annotated[
        float, Field(ge=0.0, description="Gaussian sigma applied to the fields before shading")
    ] = 0.5
    edge_softness: Annotated[
        float, Field(gt=0.0, description="width of the antialiased outline, in pixels")
    ] = 1.4
    relief: Annotated[
        float, Field(ge=0.0, description="gain from thickness gradient to surface slope")
    ] = 1.5
    lens_strength: Annotated[
        float,
        Field(ge=0.0, description="how strongly surface curvature brightens or darkens"),
    ] = 1.2

    ice_thin_color: HexColor = "#2a66b0"
    ice_thick_color: HexColor = "#cfe4ff"
    body_brightness: Annotated[float, Field(ge=0.0, description="brightness of the ice body")] = (
        0.22
    )
    body_opacity: Annotated[
        tuple[Fraction, Fraction],
        Field(description="how much thin and thick ice hide the background"),
    ] = (0.25, 0.85)
    interior_scale: Annotated[
        float,
        Field(gt=0.0, description="distance from an edge past which a plate counts as interior"),
    ] = 2.0
    interior_clarity: Annotated[
        Fraction, Field(description="how much darker and clearer the middle of a broad plate is")
    ] = 0.6

    # lights
    scatter_slope: Annotated[
        float, Field(gt=0.0, description="slope at which dark-field scattering levels off")
    ] = 0.5
    key_direction: Direction = (-0.45, -0.55, 0.70)
    key_color: HexColor = "#eef5ff"
    key_strength: Annotated[float, Field(ge=0.0, description="strength of the cool main light")] = (
        1.0
    )
    key_floor: Annotated[
        Fraction, Field(description="how much key light reaches slopes facing away from it")
    ] = 0.2
    key_specular: Annotated[float, Field(ge=0.0, description="strength of the highlight")] = 0.8
    specular_sharpness: Annotated[float, Field(gt=0.0, description="exponent of the highlight")] = (
        30.0
    )

    rim_direction: Direction = (0.62, 0.58, 0.30)
    rim_color: HexColor = "#f2c57a"
    rim_strength: Annotated[
        float, Field(ge=0.0, description="strength of the warm, low light from the other side")
    ] = 0.3

    # growth time
    age_colors: Annotated[
        tuple[HexColor, ...],
        Field(
            description="hues from the first ice to the last, evenly spaced in growth time "
            "(empty turns the tint off)"
        ),
    ] = ("#f2bd62", "#f0cf96", "#e9e4da", "#cddcf0", "#a3c6f5")
    age_saturation: Annotated[
        Fraction, Field(description="how far the hue replaces the neutral key light color")
    ] = 0.85
    age_scale: Annotated[
        GrowthTimeScale, Field(description='"fraction_grown" or "steps" (see growth_time)')
    ] = "fraction_grown"

    background_center_color: HexColor = "#0c1836"
    background_edge_color: HexColor = "#02040b"
    background_falloff: Annotated[
        float,
        Field(
            gt=0.0,
            description="distance from the center, as a fraction of the canvas, "
            "at which the background reaches its edge color",
        ),
    ] = 0.75

    # vapor field
    halo_color: HexColor = "#2a62a8"
    halo_strength: Annotated[
        float, Field(ge=0.0, description="brightness of the halo where vapor is depleted")
    ] = 0.10
    halo_power: Annotated[float, Field(gt=0.0, description="exponent of the halo falloff")] = 1.6

    isoline_color: HexColor = "#b8c6dc"
    isoline_depletion_range: Annotated[
        tuple[float, float],
        Field(
            description="depletion (1 - vapor / far-field vapor) of the innermost and outermost "
            "contour lines"
        ),
    ] = (0.38, 0.003)
    isoline_ratio: Annotated[
        float,
        Field(gt=0.0, lt=1.0, description="depletion ratio between neighboring contour lines"),
    ] = 0.56
    isoline_width: Annotated[
        float, Field(ge=0.0, description="line width as a fraction of the canvas width")
    ] = 0.0004
    isoline_opacity: Annotated[Fraction, Field(description="opacity of the contour lines")] = 0.45
    isoline_fade: Annotated[
        float, Field(ge=0.0, description="exponent for how fast the lines fade outward")
    ] = 0.9

    # finishing
    bloom_radius: Annotated[
        float, Field(gt=0.0, description="bloom radius as a fraction of the canvas width")
    ] = 0.004
    bloom_strength: Annotated[float, Field(ge=0.0, description="strength of the bloom")] = 0.06
    exposure: Annotated[float, Field(gt=0.0, description="overall brightness factor")] = 1.0

    @field_validator("key_direction", "rim_direction")
    @classmethod
    def _nonzero_direction(cls, direction: tuple[float, float, float]):
        if math.hypot(direction[0], direction[1]) == 0.0:
            raise ValueError("a light direction needs a component in the image plane")
        return direction

    @field_validator("isoline_depletion_range")
    @classmethod
    def _decreasing_depletion(cls, depletion_range: tuple[float, float]):
        most, least = depletion_range
        if not 1.0 >= most > least > 0.0:
            raise ValueError("expected 1 >= innermost depletion > outermost depletion > 0")
        return depletion_range


@dataclass(frozen=True, config=_SETTINGS)
class RenderSettings:
    """Everything that decides a rendered image of a given crystal.

    A settings file holds [scene] and [style] tables and an optional dither_seed. Entries left
    out take their default values; save_render_settings writes every value.
    """

    scene: Scene = Field(default_factory=Scene)
    style: RenderStyle = Field(default_factory=RenderStyle)
    dither_seed: Annotated[
        int, Field(ge=0, description="seed of the dither applied when exporting to 8 bits")
    ] = 0


_SETTINGS_ADAPTER = TypeAdapter(RenderSettings)


def render_settings_from_dict(document: dict[str, Any]) -> RenderSettings:
    """Validate a settings document, rejecting unknown keys and values of the wrong type."""
    # strict validation of the JSON form accepts arrays for tuples and integers for floats,
    # but not strings for numbers
    return _SETTINGS_ADAPTER.validate_json(json.dumps(document), strict=True)


def render_settings_to_dict(settings: RenderSettings) -> dict[str, Any]:
    return _SETTINGS_ADAPTER.dump_python(settings, mode="json")


def load_render_settings(path: Path) -> RenderSettings:
    with path.open("rb") as file:
        return render_settings_from_dict(tomllib.load(file))


def save_render_settings(settings: RenderSettings, path: Path) -> None:
    """Write every setting, so the file does not depend on the defaults in the code."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(render_settings_to_dict(settings)), encoding="utf-8")


def render_settings_schema() -> dict[str, Any]:
    """JSON Schema of a settings document, with each entry's description and range."""
    return _SETTINGS_ADAPTER.json_schema()


def render_scene(result: FieldResult, scene: Scene, style: RenderStyle) -> np.ndarray:
    """Render the structure and its environment as a linear-light float32 RGB image."""
    viewport = scene.viewport(result)
    image = _background(scene, style)
    ice_rgb, ice_opacity, ice_alpha = _ice(result, viewport, style)
    _add_vapor_field(image, result, viewport, style, 1.0 - ice_alpha)
    image *= (1.0 - ice_opacity)[..., None]
    image += ice_rgb
    del ice_rgb, ice_opacity, ice_alpha
    _add_bloom(image, scene, style)
    image *= style.exposure
    return _soft_clip(image)


# PNG text chunks that carry the recipe (TOML) and the provenance record (JSON)
PNG_RECIPE_KEY = "naturans-recipe"
PNG_PROVENANCE_KEY = "naturans-provenance"


def save_render(result: FieldResult, settings: RenderSettings, path: Path) -> None:
    """Render a result and save it as an 8-bit sRGB PNG with an embedded ICC profile.

    The file also carries its recipe, the model's parameters and the render settings, from
    which the same image can be made again, and a provenance record of the render and of the
    model run before it.
    """
    linear = render_scene(result, settings.scene, settings.style)
    image = encode_srgb8(linear, settings.dither_seed)
    settings_document = render_settings_to_dict(settings)
    recipe = {
        "model": dict(result.model),
        "parameters": dict(result.parameters),
        "render": settings_document,
    }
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


def read_png_recipe(path: Path) -> tuple[GrowthConfig, RenderSettings]:
    """The growth configuration and render settings embedded by save_render."""
    recipe = tomllib.loads(_png_text(path, PNG_RECIPE_KEY))
    model_id = recipe["model"]["id"]
    if model_id != MODEL_ID:
        raise ValueError(f"{path} was made with model {model_id!r}, which naturans cannot rerun")
    return (
        growth_config_from_dict(recipe["parameters"]),
        render_settings_from_dict(recipe["render"]),
    )


def read_png_provenance(path: Path) -> dict[str, Any]:
    """The provenance record embedded by save_render."""
    return json.loads(_png_text(path, PNG_PROVENANCE_KEY))


def _png_text(path: Path, key: str) -> str:
    with Image.open(path) as image:
        text = getattr(image, "text", {})
        if key not in text:
            raise ValueError(f"{path} has no {key} entry; it was not saved by naturans")
        return text[key]


def _background(scene: Scene, style: RenderStyle) -> np.ndarray:
    """Radial gradient centered on the structure, darkest at the far corners."""
    size = scene.canvas_size
    cols = (np.arange(size, dtype=np.float32) / (size - 1) - scene.center_x)[None, :]
    rows = (np.arange(size, dtype=np.float32) / (size - 1) - scene.center_y)[:, None]
    distance = np.sqrt(cols * cols + rows * rows)
    weight = smoothstep(0.0, style.background_falloff, distance)[..., None]
    center, edge = (
        linear_rgb(style.background_center_color),
        linear_rgb(style.background_edge_color),
    )
    return (center * (1.0 - weight) + edge * weight).astype(np.float32)


def _ice(
    result: FieldResult, viewport: Viewport, style: RenderStyle
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the lit structure (premultiplied RGB), its opacity, and its outline coverage.

    Ice mass is treated as thickness. As in dark-field microscopy, flat ice stays faint and the
    light comes from wherever the thickness changes, because only light bent by a slope
    reaches the eye.
    """
    pixels_per_site = viewport.pixels_per_site
    sigma = style.surface_smoothing * pixels_per_site
    occupied = result.role("occupancy")
    mass = result.role("height")
    attached = occupied.astype(np.float64)
    coverage = ndimage.gaussian_filter(resample_to_image(attached, viewport), sigma)
    reference_mass = float(np.percentile(mass[occupied], 99.0))
    height = ndimage.gaussian_filter(
        resample_to_image(mass * attached / reference_mass, viewport), sigma
    )

    half_edge = 0.5 * style.edge_softness / (1.5 * pixels_per_site)
    alpha = smoothstep(0.5 - half_edge, 0.5 + half_edge, coverage)
    # divide by coverage so the soft outline does not look like thin ice
    thickness = np.clip(height / np.maximum(coverage, 0.35), 0.0, 1.3)
    # broad plates are clear in the middle and bright at the edges, while thin branches
    # are all edge and stay bright
    interior = smoothstep(
        0.8, 1.0, ndimage.gaussian_filter(coverage, style.interior_scale * pixels_per_site)
    )
    clarity = 1.0 - style.interior_clarity * interior
    del interior
    tint = _growth_time_tint(result, viewport, style, coverage, sigma)
    del coverage

    # shadowgraph: a ridge focuses the light passing through it and a groove spreads it out
    curvature = ndimage.laplace(height) * (pixels_per_site * pixels_per_site)
    lens = np.clip(1.0 - style.lens_strength * curvature, 0.3, 2.4)
    del curvature

    slope_gain = style.relief * pixels_per_site
    slope_y, slope_x = np.gradient(height)
    del height
    slope_x *= slope_gain
    slope_y *= slope_gain
    slope = np.sqrt(slope_x * slope_x + slope_y * slope_y)
    scatter = 1.0 - np.exp(-((slope / style.scatter_slope) ** 2))

    key, rim = _unit(style.key_direction), _unit(style.rim_direction)
    safe_slope = np.maximum(slope, 1e-6)
    key_facing = (-slope_x * key[0] - slope_y * key[1]) / (safe_slope * math.hypot(key[0], key[1]))
    rim_facing = (-slope_x * rim[0] - slope_y * rim[1]) / (safe_slope * math.hypot(rim[0], rim[1]))
    # Blinn highlight, with the viewer looking straight down
    half_vector = _unit((key[0], key[1], key[2] + 1.0))
    highlight = (
        np.clip(-slope_x * half_vector[0] - slope_y * half_vector[1] + half_vector[2], 0.0, None)
        / np.sqrt(slope * slope + 1.0)
    ) ** style.specular_sharpness
    highlight = np.clip(highlight - half_vector[2] ** style.specular_sharpness, 0.0, None)
    del slope_x, slope_y, slope, safe_slope

    body_mix = smoothstep(0.1, 1.1, thickness)[..., None]
    rgb = (
        linear_rgb(style.ice_thin_color) * (1.0 - body_mix)
        + linear_rgb(style.ice_thick_color) * body_mix
    )
    rgb *= 1.0 - style.age_saturation + style.age_saturation * tint
    body_level = style.body_brightness * (0.25 + 0.75 * np.clip(thickness, 0.0, 1.0))
    rgb *= (body_level * lens * clarity)[..., None]
    del lens, body_level

    key_light = style.key_floor + (1.0 - style.key_floor) * (0.5 + 0.5 * key_facing)
    key_color = linear_rgb(style.key_color) * (
        1.0 - style.age_saturation + style.age_saturation * tint
    )
    rgb += key_color * (style.key_strength * scatter * key_light)[..., None]
    del key_color, tint
    rgb += linear_rgb(style.key_color) * (style.key_specular * highlight)[..., None]
    rim_light = np.clip(rim_facing, 0.0, None) ** 2
    rgb += linear_rgb(style.rim_color) * (style.rim_strength * scatter * rim_light)[..., None]
    rgb *= alpha[..., None]

    thin_opacity, thick_opacity = style.body_opacity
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
    result: FieldResult, viewport: Viewport, style: RenderStyle, coverage: np.ndarray, sigma: float
) -> np.ndarray:
    """Hue of the ice at each pixel from its growth time, scaled to unit luminance.

    All ones (no tint) when style.age_colors is empty.
    """
    if not style.age_colors:
        return np.ones((*coverage.shape, 3), dtype=np.float32)
    attached = result.role("occupancy").astype(np.float64)
    weighted_time = ndimage.gaussian_filter(
        resample_to_image(
            np.clip(growth_time(result, style.age_scale), 0.0, 1.0) * attached, viewport
        ),
        sigma,
    )
    time = np.clip(weighted_time / np.maximum(coverage, 1e-6), 0.0, 1.0)
    del weighted_time
    stops = np.stack([linear_rgb(color) for color in style.age_colors])
    luminance_weights = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    stops /= (stops @ luminance_weights)[:, None]
    if len(stops) == 1:
        return np.broadcast_to(stops[0], (*coverage.shape, 3)).astype(np.float32)
    position = time * (len(stops) - 1)
    lower = np.minimum(np.floor(position).astype(np.int64), len(stops) - 2)
    fraction = (position - lower)[..., None].astype(np.float32)
    return (stops[lower] * (1.0 - fraction) + stops[lower + 1] * fraction).astype(np.float32)


def _add_vapor_field(
    image: np.ndarray,
    result: FieldResult,
    viewport: Viewport,
    style: RenderStyle,
    visibility: np.ndarray,
) -> None:
    """Draw the depletion halo and the vapor contour lines onto the background."""
    pixels_per_site = viewport.pixels_per_site
    environment = result.role("environment")
    far_vapor = float(environment.max())
    vapor = resample_to_image(environment / far_vapor, viewport)
    vapor = ndimage.gaussian_filter(vapor, 1.5 * pixels_per_site)

    # fade out before the edge of the simulation domain shows up in the picture
    size = viewport.image_size
    cols = (np.arange(size, dtype=np.float32) - viewport.center_col)[None, :]
    rows = (np.arange(size, dtype=np.float32) - viewport.center_row)[:, None]
    radius_sites = np.sqrt(cols * cols + rows * rows) * viewport.sites_per_pixel
    domain_inradius = result.lattice.domain_radius * ROW_HEIGHT
    window = 1.0 - smoothstep(0.72 * domain_inradius, 0.96 * domain_inradius, radius_sites)
    window *= visibility
    del radius_sites

    halo = np.clip(1.0 - vapor, 0.0, 1.0) ** style.halo_power
    image += linear_rgb(style.halo_color) * (style.halo_strength * halo * window)[..., None]
    del halo

    # contour levels in geometric steps of depletion. Depletion falls off roughly
    # exponentially away from the crystal, so the lines come out about evenly spaced
    most, least = style.isoline_depletion_range
    depletion = np.clip(1.0 - vapor, 0.25 * least, 1.0)
    level = np.log(depletion / most) / math.log(style.isoline_ratio)
    del depletion
    gradient = np.hypot(*np.gradient(level))
    pixels_from_line = np.abs(level - np.round(level)) / np.maximum(gradient, 1e-6)
    half_width = 0.5 * style.isoline_width * size
    line = np.clip(half_width + 0.5 - pixels_from_line, 0.0, 1.0)
    last_level = math.log(least / most) / math.log(style.isoline_ratio)
    # fade the lines going outward and drop any outside the chosen range
    fade = np.clip(1.0 - level / last_level, 0.0, 1.0) ** style.isoline_fade
    in_range = (level > -0.5) & (level < last_level + 0.5)
    line *= fade * in_range * window * style.isoline_opacity
    image *= (1.0 - line)[..., None]
    image += linear_rgb(style.isoline_color) * line[..., None]


def _add_bloom(image: np.ndarray, scene: Scene, style: RenderStyle) -> None:
    if style.bloom_strength <= 0.0:
        return
    sigma = style.bloom_radius * scene.canvas_size
    for channel in range(3):
        image[..., channel] += style.bloom_strength * ndimage.gaussian_filter(
            image[..., channel], sigma
        )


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
