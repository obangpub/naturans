"""Render a simulated crystal from its lattice fields.

Only four simulated fields go into the image: which sites are ice, how much ice each site
holds, the step when each site joined the crystal, and the vapor around it. The ice mass is
lit as if it were thickness, the attachment step sets the hue (gold for the first ice, blue
for the last), and the vapor shows up as a faint halo and contour lines.
"""

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import ndimage

from naturans.color import linear_rgb, smoothstep
from naturans.lattice import ROW_HEIGHT, Viewport, resample_to_image
from naturans.simulation import Crystal

GrowthTimeScale = Literal["fraction_grown", "steps"]

# rotation that points a lattice axis (and so a main branch) straight up
BRANCH_UP = math.pi / 6.0


@dataclass(frozen=True)
class Scene:
    """Where the crystal sits on a square canvas.

    crystal_diameter is the tip-to-tip size as a fraction of the canvas width. center_x and
    center_y are the crystal center as fractions of the canvas, from the top left.
    """

    canvas_size: int
    crystal_diameter: float = 0.62
    center_x: float = 0.5
    center_y: float = 0.5
    rotation: float = BRANCH_UP

    def viewport(self, crystal: Crystal) -> Viewport:
        return Viewport(
            image_size=self.canvas_size,
            center_col=self.center_x * (self.canvas_size - 1),
            center_row=self.center_y * (self.canvas_size - 1),
            sites_per_pixel=2.0 * crystal.tip_radius / (self.crystal_diameter * self.canvas_size),
            rotation=self.rotation,
        )


@dataclass(frozen=True)
class RenderStyle:
    """Artistic settings. Lengths are in lattice sites unless noted, and colors are sRGB hex.

    Ice surface
        surface_smoothing: Gaussian sigma applied to the lattice fields before shading
        edge_softness: width of the antialiased outline, in pixels
        relief: gain from thickness gradient to surface slope
        lens_strength: how strongly surface curvature brightens or darkens (shadowgraph)
        body_opacity: how much thin and thick ice hide the background
        interior_scale: distance from an edge past which a plate counts as interior
        interior_clarity: how much darker and clearer the middle of a broad plate is
        scatter_slope: slope at which dark-field scattering levels off
    Lights (direction toward the light: x right, y down, z toward the viewer)
        key_*: cool main light. key_floor is how much of it reaches slopes facing away
        rim_*: warm, low light from the other side
    Growth time
        age_colors: hues from the first ice to the last, evenly spaced in growth time
            (an empty tuple turns this off)
        age_saturation: how far the hue replaces the neutral key light color
        age_scale: "fraction_grown" or "steps" (see growth_time)
    Vapor field
        halo_strength: brightness of the halo where vapor is depleted
        isoline_depletion_range: depletion (1 - vapor / far-field vapor) of the innermost and
            outermost contour lines
        isoline_ratio: depletion ratio between neighboring contour lines
        isoline_width: line width as a fraction of the canvas width
        isoline_fade: exponent for how fast the lines fade outward
    """

    surface_smoothing: float = 0.5
    edge_softness: float = 1.4
    relief: float = 1.5
    lens_strength: float = 1.2

    ice_thin_color: str = "#2a66b0"
    ice_thick_color: str = "#cfe4ff"
    body_brightness: float = 0.22
    body_opacity: tuple[float, float] = (0.25, 0.85)
    interior_scale: float = 2.0
    interior_clarity: float = 0.6

    scatter_slope: float = 0.5
    key_direction: tuple[float, float, float] = (-0.45, -0.55, 0.70)
    key_color: str = "#eef5ff"
    key_strength: float = 1.0
    key_floor: float = 0.2
    key_specular: float = 0.8
    specular_sharpness: float = 30.0

    rim_direction: tuple[float, float, float] = (0.62, 0.58, 0.30)
    rim_color: str = "#f2c57a"
    rim_strength: float = 0.3

    age_colors: tuple[str, ...] = ("#f2bd62", "#f0cf96", "#e9e4da", "#cddcf0", "#a3c6f5")
    age_saturation: float = 0.85
    age_scale: GrowthTimeScale = "fraction_grown"

    background_center_color: str = "#0c1836"
    background_edge_color: str = "#02040b"
    background_falloff: float = 0.75

    halo_color: str = "#2a62a8"
    halo_strength: float = 0.10
    halo_power: float = 1.6

    isoline_color: str = "#b8c6dc"
    isoline_depletion_range: tuple[float, float] = (0.38, 0.003)
    isoline_ratio: float = 0.56
    isoline_width: float = 0.0004
    isoline_opacity: float = 0.45
    isoline_fade: float = 0.9

    bloom_radius: float = 0.004
    bloom_strength: float = 0.06
    exposure: float = 1.0


def render_scene(crystal: Crystal, scene: Scene, style: RenderStyle) -> np.ndarray:
    """Render the crystal and its vapor field as a linear-light float32 RGB image."""
    viewport = scene.viewport(crystal)
    image = _background(scene, style)
    ice_rgb, ice_opacity, ice_alpha = _ice(crystal, viewport, style)
    _add_vapor_field(image, crystal, viewport, style, 1.0 - ice_alpha)
    image *= (1.0 - ice_opacity)[..., None]
    image += ice_rgb
    del ice_rgb, ice_opacity, ice_alpha
    _add_bloom(image, scene, style)
    image *= style.exposure
    return _soft_clip(image)


def _background(scene: Scene, style: RenderStyle) -> np.ndarray:
    """Radial gradient centered on the crystal, darkest at the far corners."""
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
    crystal: Crystal, viewport: Viewport, style: RenderStyle
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the lit crystal (premultiplied RGB), its opacity, and its outline coverage.

    Ice mass is treated as thickness. As in dark-field microscopy, flat ice stays faint and the
    light comes from wherever the thickness changes, because only light bent by a slope
    reaches the eye.
    """
    pixels_per_site = viewport.pixels_per_site
    sigma = style.surface_smoothing * pixels_per_site
    attached = crystal.attached.astype(np.float64)
    coverage = ndimage.gaussian_filter(resample_to_image(attached, viewport), sigma)
    reference_mass = float(np.percentile(crystal.crystal_mass[crystal.attached], 99.0))
    height = ndimage.gaussian_filter(
        resample_to_image(crystal.crystal_mass * attached / reference_mass, viewport), sigma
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
    tint = _growth_time_tint(crystal, viewport, style, coverage, sigma)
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


def growth_time(crystal: Crystal, scale: GrowthTimeScale = "fraction_grown") -> np.ndarray:
    """When each site joined the crystal, from 0 to 1 (-1 outside the crystal).

    "steps" is the attachment step over the total number of steps. "fraction_grown" is the
    fraction of the final crystal already grown at that step. It keeps the order of growth but
    spreads the scale evenly over the area, since most of a dendrite's area grows late.
    """
    attach_step = crystal.attach_step
    if scale == "steps":
        return np.where(crystal.attached, attach_step / max(crystal.steps, 1), -1.0)
    if scale != "fraction_grown":
        raise ValueError(f"unknown growth time scale {scale!r}")
    sorted_steps = np.sort(attach_step[crystal.attached])
    grown_by_step = np.searchsorted(sorted_steps, attach_step, side="right") / sorted_steps.size
    return np.where(crystal.attached, grown_by_step, -1.0)


def _growth_time_tint(
    crystal: Crystal, viewport: Viewport, style: RenderStyle, coverage: np.ndarray, sigma: float
) -> np.ndarray:
    """Hue of the ice at each pixel from its growth time, scaled to unit luminance.

    All ones (no tint) when style.age_colors is empty.
    """
    if not style.age_colors:
        return np.ones((*coverage.shape, 3), dtype=np.float32)
    attached = crystal.attached.astype(np.float64)
    weighted_time = ndimage.gaussian_filter(
        resample_to_image(
            np.clip(growth_time(crystal, style.age_scale), 0.0, 1.0) * attached, viewport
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
    crystal: Crystal,
    viewport: Viewport,
    style: RenderStyle,
    visibility: np.ndarray,
) -> None:
    """Draw the depletion halo and the vapor contour lines onto the background."""
    pixels_per_site = viewport.pixels_per_site
    far_vapor = float(crystal.vapor.max())
    vapor = resample_to_image(crystal.vapor / far_vapor, viewport)
    vapor = ndimage.gaussian_filter(vapor, 1.5 * pixels_per_site)

    # fade out before the edge of the simulation domain shows up in the picture
    size = viewport.image_size
    cols = (np.arange(size, dtype=np.float32) - viewport.center_col)[None, :]
    rows = (np.arange(size, dtype=np.float32) - viewport.center_row)[:, None]
    radius_sites = np.sqrt(cols * cols + rows * rows) * viewport.sites_per_pixel
    domain_inradius = crystal.config.domain_radius * ROW_HEIGHT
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


def render_quicklook(crystal: Crystal, image_size: int, margin: float = 1.12) -> np.ndarray:
    """Quick diagnostic picture, as an (image_size, image_size, 3) uint8 array.

    Thick ice is bright. The vapor is dark blue, darkest where the crystal has used it up.
    """
    viewport = Viewport.centered(
        image_size, 2.0 * margin * crystal.tip_radius / image_size, BRANCH_UP
    )
    attached = crystal.attached.astype(np.float64)
    coverage = resample_to_image(attached, viewport)
    ice = resample_to_image(crystal.crystal_mass * attached, viewport)
    vapor = resample_to_image(crystal.vapor, viewport)

    ice_per_site = ice / np.maximum(coverage, 1e-9)
    low, high = np.percentile(crystal.crystal_mass[crystal.attached], (2.0, 99.5))
    brightness = 0.25 + 0.75 * np.clip((ice_per_site - low) / max(high - low, 1e-9), 0.0, 1.0)
    vapor_level = np.clip(vapor / max(float(crystal.vapor.max()), 1e-9), 0.0, 1.0)

    crystal_color = brightness[..., None] * np.array([225.0, 238.0, 255.0])
    vapor_color = 6.0 + vapor_level[..., None] * np.array([10.0, 22.0, 52.0])
    picture = coverage[..., None] * crystal_color + (1.0 - coverage[..., None]) * vapor_color
    return np.clip(picture, 0.0, 255.0).astype(np.uint8)
