"""The look recipe: every setting that decides how a result is rendered, as data.

A look has a background, a view that places the structure on the canvas, an ordered list of
layers, post effects, and output options. Layers are composited in order, in linear light. A
layer that draws the environment (glow, contours) is hidden wherever a material layer listed
after it covers the structure, so it shows only around the structure.

The defaults make the dark-field ice look. Entries left out of a settings file take their
defaults, and save_render_settings writes every entry, so a saved file does not depend on the
defaults in the code.
"""

import json
import math
import tomllib
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Annotated, Any, Literal

import tomli_w
from pydantic import ConfigDict, Field, TypeAdapter, field_validator
from pydantic.dataclasses import dataclass

GrowthTimeScale = Literal["fraction_grown", "steps"]

# rotation that points a lattice axis (and so a main branch) straight up
BRANCH_UP = math.pi / 6.0

_SETTINGS = ConfigDict(extra="forbid")


@cache
def palettes() -> dict[str, tuple[str, ...]]:
    """The named palettes shipped with naturans, from looks/palettes.toml."""
    text = resources.files("naturans").joinpath("looks", "palettes.toml").read_text("utf-8")
    return {name: tuple(colors) for name, colors in tomllib.loads(text).items()}


PaletteName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]*$", description="palette name")]

HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$", description="sRGB hex color")]
Fraction = Annotated[float, Field(ge=0.0, le=1.0)]
Direction = Annotated[
    tuple[float, float, float],
    Field(description="direction toward the light: x right, y down, z toward the viewer"),
]


def _check_direction(direction: tuple[float, float, float]) -> tuple[float, float, float]:
    if math.hypot(direction[0], direction[1]) == 0.0:
        raise ValueError("a light direction needs a component in the image plane")
    return direction


@dataclass(frozen=True, config=_SETTINGS)
class Background:
    """A radial gradient centered on the structure, darkest at the far corners, or none.

    With kind "transparent" the image gets an alpha channel and the colors are not used.
    """

    kind: Annotated[
        Literal["radial", "transparent"],
        Field(description='"radial" gradient, or "transparent" for an image with alpha'),
    ] = "radial"
    inner: Annotated[HexColor, Field(description="color at the center (radial only)")] = "#0c1836"
    outer: Annotated[HexColor, Field(description="color at the edge (radial only)")] = "#02040b"
    falloff: Annotated[
        float,
        Field(
            gt=0.0,
            description="distance from the center, as a fraction of the canvas, "
            "at which the outer color is reached",
        ),
    ] = 0.75


@dataclass(frozen=True, config=_SETTINGS)
class View:
    """Where the structure sits on the square canvas."""

    diameter: Annotated[
        float, Field(gt=0.0, description="tip-to-tip size as a fraction of the canvas width")
    ] = 0.62
    center: Annotated[
        tuple[float, float],
        Field(description="center of the structure as fractions of the canvas, from top left"),
    ] = (0.5, 0.5)
    rotation: Annotated[
        float, Field(description="rotation in radians; the default points a branch straight up")
    ] = BRANCH_UP


@dataclass(frozen=True, config=_SETTINGS)
class GlowLayer:
    """Additive light where the environment is depleted, a halo around the structure."""

    kind: Annotated[Literal["glow"], Field(description="layer type")] = "glow"
    source: Annotated[Literal["environment"], Field(description="role that drives the layer")] = (
        "environment"
    )
    color: Annotated[HexColor, Field(description="color of the glow")] = "#2a62a8"
    strength: Annotated[float, Field(ge=0.0, description="brightness where fully depleted")] = 0.10
    power: Annotated[float, Field(gt=0.0, description="exponent of the falloff")] = 1.6


@dataclass(frozen=True, config=_SETTINGS)
class ContoursLayer:
    """Lines of equal depletion of the environment, geometrically spaced."""

    kind: Annotated[Literal["contours"], Field(description="layer type")] = "contours"
    source: Annotated[Literal["environment"], Field(description="role that drives the layer")] = (
        "environment"
    )
    color: Annotated[HexColor, Field(description="color of the lines")] = "#b8c6dc"
    depletion: Annotated[
        tuple[float, float],
        Field(
            description="depletion (1 - value / far-field value) of the innermost and outermost "
            "lines"
        ),
    ] = (0.38, 0.003)
    ratio: Annotated[
        float, Field(gt=0.0, lt=1.0, description="depletion ratio between neighboring lines")
    ] = 0.56
    width: Annotated[
        float, Field(ge=0.0, description="line width as a fraction of the canvas width")
    ] = 0.0004
    opacity: Annotated[Fraction, Field(description="opacity of the innermost line")] = 0.45
    fade: Annotated[
        float, Field(ge=0.0, description="exponent for how fast the lines fade outward")
    ] = 0.9

    @field_validator("depletion")
    @classmethod
    def _decreasing(cls, depletion: tuple[float, float]) -> tuple[float, float]:
        most, least = depletion
        if not 1.0 >= most > least > 0.0:
            raise ValueError("expected 1 >= innermost depletion > outermost depletion > 0")
        return depletion


@dataclass(frozen=True, config=_SETTINGS)
class ColorBy:
    """Tint of a layer by growth time or by height."""

    role: Annotated[
        Literal["growth_time", "height"], Field(description="role that sets the hue")
    ] = "growth_time"
    scale: Annotated[
        GrowthTimeScale,
        Field(description='for growth_time, "fraction_grown" or "steps" (see render.growth_time)'),
    ] = "fraction_grown"
    colors: Annotated[
        tuple[HexColor, ...] | PaletteName,
        Field(
            description="a palette name, or hues from the lowest value to the highest, evenly "
            "spaced (empty turns the tint off)"
        ),
    ] = ("#f2bd62", "#f0cf96", "#e9e4da", "#cddcf0", "#a3c6f5")
    saturation: Annotated[
        Fraction, Field(description="how far the hue replaces the neutral color")
    ] = 0.85

    @field_validator("colors")
    @classmethod
    def _known_palette(cls, colors):
        if isinstance(colors, str) and colors not in palettes():
            raise ValueError(f"unknown palette {colors!r}; known: {', '.join(palettes())}")
        return colors

    def resolved_colors(self) -> tuple[str, ...]:
        """The hex colors, with a palette name replaced by its colors."""
        return palettes()[self.colors] if isinstance(self.colors, str) else self.colors


@dataclass(frozen=True, config=_SETTINGS)
class MaterialLayer:
    """The structure, lit as if height were thickness. Lengths are in lattice sites.

    As in dark-field microscopy, flat ice stays faint and the light comes from wherever the
    thickness changes, because only light bent by a slope reaches the eye.
    """

    kind: Annotated[Literal["material"], Field(description="layer type")] = "material"
    material: Annotated[Literal["dark-field-ice"], Field(description="shading model")] = (
        "dark-field-ice"
    )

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
        float, Field(ge=0.0, description="how strongly surface curvature brightens or darkens")
    ] = 1.2

    thin_color: Annotated[HexColor, Field(description="color of thin ice")] = "#2a66b0"
    thick_color: Annotated[HexColor, Field(description="color of thick ice")] = "#cfe4ff"
    body_brightness: Annotated[float, Field(ge=0.0, description="brightness of the body")] = 0.22
    body_opacity: Annotated[
        tuple[Fraction, Fraction],
        Field(description="how much thin and thick ice hide what is behind"),
    ] = (0.25, 0.85)
    interior_scale: Annotated[
        float,
        Field(gt=0.0, description="distance from an edge past which a plate counts as interior"),
    ] = 2.0
    interior_clarity: Annotated[
        Fraction, Field(description="how much darker and clearer the middle of a broad plate is")
    ] = 0.6

    scatter_slope: Annotated[
        float, Field(gt=0.0, description="slope at which dark-field scattering levels off")
    ] = 0.5
    key_direction: Direction = (-0.45, -0.55, 0.70)
    key_color: Annotated[HexColor, Field(description="color of the cool main light")] = "#eef5ff"
    key_strength: Annotated[float, Field(ge=0.0, description="strength of the main light")] = 1.0
    key_floor: Annotated[
        Fraction, Field(description="how much main light reaches slopes facing away from it")
    ] = 0.2
    key_specular: Annotated[float, Field(ge=0.0, description="strength of the highlight")] = 0.8
    specular_sharpness: Annotated[float, Field(gt=0.0, description="exponent of the highlight")] = (
        30.0
    )
    rim_direction: Direction = (0.62, 0.58, 0.30)
    rim_color: Annotated[HexColor, Field(description="color of the warm, low light")] = "#f2c57a"
    rim_strength: Annotated[
        float, Field(ge=0.0, description="strength of the warm light from the other side")
    ] = 0.3

    color_by: Annotated[ColorBy, Field(description="tint by growth time or height")] = Field(
        default_factory=ColorBy
    )

    @field_validator("key_direction", "rim_direction")
    @classmethod
    def _nonzero_direction(cls, direction: tuple[float, float, float]):
        return _check_direction(direction)


@dataclass(frozen=True, config=_SETTINGS)
class FrostedLayer:
    """The structure as milky, frosted ice: diffusely lit, more opaque where it is thicker."""

    kind: Annotated[Literal["frosted"], Field(description="layer type")] = "frosted"
    surface_smoothing: Annotated[
        float, Field(ge=0.0, description="Gaussian sigma applied to the fields, in sites")
    ] = 1.0
    edge_softness: Annotated[
        float, Field(gt=0.0, description="width of the antialiased outline, in pixels")
    ] = 1.4
    relief: Annotated[
        float, Field(ge=0.0, description="gain from thickness gradient to surface slope")
    ] = 1.0
    thin_color: Annotated[HexColor, Field(description="color of thin ice")] = "#d9e6f2"
    thick_color: Annotated[HexColor, Field(description="color of thick ice")] = "#ffffff"
    opacity: Annotated[
        tuple[Fraction, Fraction], Field(description="opacity of thin and of thick ice")
    ] = (0.45, 0.95)
    light_direction: Direction = (-0.5, -0.6, 0.62)
    shading: Annotated[
        Fraction, Field(description="how much the light direction darkens or brightens slopes")
    ] = 0.5
    color_by: Annotated[ColorBy, Field(description="tint by growth time or height")] = Field(
        default_factory=lambda: ColorBy(colors="ice", saturation=0.6)
    )

    @field_validator("light_direction")
    @classmethod
    def _nonzero_direction(cls, direction: tuple[float, float, float]):
        return _check_direction(direction)


@dataclass(frozen=True, config=_SETTINGS)
class SilhouetteLayer:
    """The structure as a flat cut-out, such as paper, with a drop shadow behind it."""

    kind: Annotated[Literal["silhouette"], Field(description="layer type")] = "silhouette"
    color: Annotated[HexColor, Field(description="color of the cut-out")] = "#f7f3ea"
    surface_smoothing: Annotated[
        float, Field(ge=0.0, description="Gaussian sigma applied to the outline, in sites")
    ] = 0.6
    edge_softness: Annotated[
        float, Field(gt=0.0, description="width of the antialiased outline, in pixels")
    ] = 1.2
    shadow_offset: Annotated[
        tuple[float, float],
        Field(description="shadow offset right and down, as fractions of the canvas width"),
    ] = (0.004, 0.006)
    shadow_blur: Annotated[
        float, Field(ge=0.0, description="shadow blur radius as a fraction of the canvas width")
    ] = 0.004
    shadow_strength: Annotated[Fraction, Field(description="how dark the shadow is")] = 0.45
    color_by: Annotated[ColorBy, Field(description="tint by growth time or height")] = Field(
        default_factory=lambda: ColorBy(colors=())
    )


@dataclass(frozen=True, config=_SETTINGS)
class OutlineLayer:
    """A line along the edge of the structure."""

    kind: Annotated[Literal["outline"], Field(description="layer type")] = "outline"
    color: Annotated[HexColor, Field(description="color of the line")] = "#1d2330"
    width: Annotated[
        float, Field(gt=0.0, description="line width as a fraction of the canvas width")
    ] = 0.0012
    opacity: Annotated[Fraction, Field(description="opacity of the line")] = 1.0
    surface_smoothing: Annotated[
        float, Field(ge=0.0, description="Gaussian sigma applied to the outline, in sites")
    ] = 0.6


@dataclass(frozen=True, config=_SETTINGS)
class IsochronesLayer:
    """Lines inside the structure where it stood at evenly spaced moments of its growth."""

    kind: Annotated[Literal["isochrones"], Field(description="layer type")] = "isochrones"
    count: Annotated[
        int, Field(ge=1, description="number of intervals; the lines lie between them")
    ] = 12
    scale: Annotated[
        GrowthTimeScale, Field(description='"fraction_grown" or "steps" (see render.growth_time)')
    ] = "fraction_grown"
    color: Annotated[HexColor, Field(description="color of the lines")] = "#3a3f4b"
    width: Annotated[
        float, Field(gt=0.0, description="line width as a fraction of the canvas width")
    ] = 0.0006
    opacity: Annotated[Fraction, Field(description="opacity of the lines")] = 0.6
    surface_smoothing: Annotated[
        float, Field(ge=0.0, description="Gaussian sigma applied to the fields, in sites")
    ] = 0.8


Layer = Annotated[
    GlowLayer
    | ContoursLayer
    | MaterialLayer
    | FrostedLayer
    | SilhouetteLayer
    | OutlineLayer
    | IsochronesLayer,
    Field(discriminator="kind"),
]


@dataclass(frozen=True, config=_SETTINGS)
class Post:
    """Effects applied to the composited image."""

    bloom_radius: Annotated[
        float, Field(gt=0.0, description="bloom radius as a fraction of the canvas width")
    ] = 0.004
    bloom_strength: Annotated[float, Field(ge=0.0, description="strength of the bloom")] = 0.06
    exposure: Annotated[float, Field(gt=0.0, description="overall brightness factor")] = 1.0
    highlight_knee: Annotated[
        float,
        Field(
            gt=0.0,
            le=1.0,
            description="level above which highlights are compressed smoothly toward 1 "
            "instead of clipped (1 turns this off)",
        ),
    ] = 0.8


@dataclass(frozen=True, config=_SETTINGS)
class Output:
    """How the image is written to a file. The file suffix chooses PNG or TIFF."""

    bit_depth: Annotated[Literal[8, 16], Field(description="bits per channel, 8 or 16")] = 8
    dither_seed: Annotated[
        int, Field(ge=0, description="seed of the dither applied when exporting to 8 bits")
    ] = 0


@dataclass(frozen=True, config=_SETTINGS)
class RenderSettings:
    """Everything that decides a rendered image of a given result."""

    size: Annotated[int, Field(gt=1, description="canvas side, in pixels")] = 2048
    background: Annotated[Background, Field(description="background")] = Field(
        default_factory=Background
    )
    view: Annotated[View, Field(description="placement of the structure")] = Field(
        default_factory=View
    )
    layers: Annotated[tuple[Layer, ...], Field(description="layers, composited in order")] = Field(
        default_factory=lambda: (GlowLayer(), ContoursLayer(), MaterialLayer())
    )
    post: Annotated[Post, Field(description="post effects")] = Field(default_factory=Post)
    output: Annotated[Output, Field(description="file output")] = Field(default_factory=Output)


_SETTINGS_ADAPTER = TypeAdapter(RenderSettings)


def render_settings_from_dict(document: dict[str, Any]) -> RenderSettings:
    """Validate a settings document, rejecting unknown keys and values of the wrong type."""
    # strict validation of the JSON form accepts arrays for tuples and integers for floats,
    # but not strings for numbers
    return _SETTINGS_ADAPTER.validate_json(json.dumps(document), strict=True)


def render_settings_to_dict(settings: RenderSettings) -> dict[str, Any]:
    return _SETTINGS_ADAPTER.dump_python(settings, mode="json")


def load_render_settings(path: str | Path) -> RenderSettings:
    path = Path(path)
    with path.open("rb") as file:
        return render_settings_from_dict(tomllib.load(file))


def save_render_settings(settings: RenderSettings, path: str | Path) -> None:
    """Write every setting, so the file does not depend on the defaults in the code."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomli_w.dumps(render_settings_to_dict(settings)), encoding="utf-8")


def render_settings_schema() -> dict[str, Any]:
    """JSON Schema of a settings document, with each entry's description and range."""
    return _SETTINGS_ADAPTER.json_schema()


@cache
def looks() -> dict[str, RenderSettings]:
    """The named looks shipped with naturans, one settings file each under looks/."""
    found = {}
    for entry in sorted(resources.files("naturans").joinpath("looks").iterdir(), key=str):
        if entry.name.endswith(".toml") and entry.name != "palettes.toml":
            document = tomllib.loads(entry.read_text(encoding="utf-8"))
            found[entry.name.removesuffix(".toml")] = render_settings_from_dict(document)
    return found


def get_look(name: str) -> RenderSettings:
    """The named look. An unknown name raises KeyError listing the known ones."""
    known = looks()
    if name not in known:
        raise KeyError(f"no look {name!r}; known looks: {', '.join(known)}")
    return known[name]
