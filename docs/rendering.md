# Rendering

naturans renders a model result in three stages. The renderer (`src/naturans/render.py`) reads the fields that the result binds to standard roles and composites the layers of a look into a linear-light floating-point image. The export converts that image to 8-bit sRGB only at the end and embeds the recipe and a provenance record in the file. The look itself is data (`src/naturans/look.py`), so every setting that shapes an image can be saved, edited, and read back from the image.

## Roles

The renderer never reads a model's own field names. It asks for roles, and each model binds its fields to the roles it can fill. The snow crystal model binds all four:

| Role | Snow crystal field | What it controls in the image |
| ------- | ------------- | ------------- |
| `occupancy` | `attached` | The outline of the structure |
| `height` | `crystal_mass` | Surface relief: ridges, grooves, rims, and the clear interior of broad plates |
| `growth_time` | `attach_step` | The hue, from gold for the first growth to ice blue for the last |
| `environment` | `vapor` | The faint halo around the structure and the contour lines |

Each layer reads only the roles it needs. A result without an environment can still be rendered with a look that has only a material layer, and a layer that needs a missing role stops the render with an error that names the role.

## The look

A look has a background, a view, an ordered list of layers, post effects, and output options. `naturans settings look.toml` writes the default look with every entry, and `naturans render result.npz image.png --settings look.toml` renders with it. Entries left out of a file take their default values, so a file can hold only what it changes:

```toml
size = 2048

[view]
diameter = 0.5

[[layers]]
kind = "glow"
strength = 0.2

[[layers]]
kind = "material"
relief = 2.0
```

Unknown entries, values of the wrong type, and values outside their range are rejected with a message that names the entry. Every entry has a description and a range in the schema, which `naturans.look.render_settings_schema()` returns as JSON Schema.

| Section | Entries |
| ------- | ------------- |
| `size` | Side of the square canvas, in pixels |
| `background` | Radial gradient: inner and outer color, and the distance at which the outer color is reached |
| `view` | Tip-to-tip diameter of the structure as a fraction of the canvas, its center, and its rotation (the default points a branch straight up) |
| `layers` | Glow, contours, and material layers, composited in order |
| `post` | Bloom radius and strength, and exposure |
| `output` | Seed of the dither applied when exporting to 8 bits |

### Compositing order

Layers are composited in the order listed, in linear light. A material is composited over what is below it with its own opacity. A glow or contours layer listed before a material is hidden wherever that material covers the structure, so the environment shows only around it; listed after the material, it draws over the structure as well. The default look is a glow, then contours, then a dark-field ice material.

## Layers

### Material: dark-field ice

Gravner and Griffeath note that crystal mass per site emulates the thickness of real snow crystals well, with thick ridges along the main and side branches and thinner plates between them [1]. The material layer therefore treats the `height` role as thickness and lights it in the manner of dark-field illumination, where light reaches the eye only after a slope has bent it:

- **Scattered light.** Brightness comes mainly from where the thickness changes. A flat plate stays faint, while ridges, steps, and edges are bright. Broad plates are also made darker and clearer in their interior (`interior_clarity`), while thin branches, which are all edge, stay bright.
- **Key light.** A cool light from the upper left brightens the slopes that face it, so the relief reads as three-dimensional, and adds a small highlight.
- **Shadowgraph term.** Convex ridges focus the transmitted light and grooves spread it, which sharpens the ridge lines.
- **Rim light.** A weak warm light from the lower right adds a faint warm edge to slopes facing away from the key light.

The lattice fields are sampled by linear interpolation within each lattice triangle and smoothed by about half a lattice spacing (`surface_smoothing`). This removes the lattice staircase, which is a discretization artifact, while keeping every feature that spans two or more sites.

### Color by growth time

The material can be tinted by the `growth_time` role, through a list of colors from the first growth to the last; the default runs from gold through champagne and silver to ice blue. An empty list turns the tint off.

The default scale (`scale = "fraction_grown"`) is the fraction of the final structure already grown when a site joined, not the raw step number. Both scales keep the order of growth, but a dendrite adds most of its area late: the published stellar dendrite grown to a tip radius of 200 sites adds half of its 48 607 sites in the last 31 % of its 5203 steps. On a raw step scale most of such a crystal would take the last color, while the fraction-grown scale spreads the colors evenly over the area. The raw scale is available as `scale = "steps"`.

### Glow

The glow layer adds light where the environment is depleted relative to its far-field value, as a faint halo around the structure. Its strength and falloff exponent are set in the layer.

### Contours

The contours layer draws lines of equal depletion. The levels are spaced geometrically, from the innermost to the outermost depletion in the layer's `depletion` range, with a fixed ratio between neighboring levels. Depletion decays roughly exponentially with distance from the structure, so geometric spacing gives lines that are about evenly spaced in the image. The lines fade outward.

Both environment layers fade out between 72 % and 96 % of the inner radius of the simulation domain, so that the edge of the domain never shows in the image.

## Post effects

A weak bloom (by default 6 % strength, with a radius of 0.4 % of the canvas width) softens the brightest highlights. The image is then scaled by the exposure, and values above 0.8 are compressed smoothly toward 1 instead of being clipped.

## Export

`save_render` writes an 8-bit sRGB PNG. The conversion adds a seeded dither of up to one level, the sum of two uniform random values, which hides banding in dark gradients; the seed is part of the look. The embedded sRGB ICC profile carries a fixed date. The same result and look therefore always give the same file, byte for byte, on the same software.

Each file carries two text entries:

| Entry | Contents |
| ------- | ------------- |
| `naturans-recipe` | The full recipe as TOML: the name, the model section (id, version, seed, parameters, numerics, and schedule), and the look |
| `naturans-provenance` | JSON record of the render: the hash of the look, the content hash of the result, the result's own provenance record, the versions of Python, zlib, and the packages that can change results, and the platform |

`naturans provenance image.png` prints the record. Growing the crystal again from the embedded recipe and rendering it with the embedded look gives an identical file; the test suite checks this. Records and hashes contain no timestamps or paths.

## Verification

The test suite renders three published parameter sets, grown to a tip radius of 60 sites, at 256 pixels with the default look and compares them with stored images: no pixel may differ by more than 2 levels of 255, and the mean difference may not exceed 0.1 levels. Other tests check that the view places and sizes the structure as stated, that environment layers listed before the material change only the background, that the order of layers is respected, that renaming a result's fields leaves the image unchanged as long as the roles are bound, and that the growth-time tint makes the first growth warmer than the last.

## Limitations

- **One material.** The dark-field ice material is the only one so far.
- **Eight bits, no transparency.** Exports are 8-bit RGB with an opaque background.
- **Lattice scale.** Features one or two sites wide are smoothed away on purpose; they come from the lattice, not from the physics.

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
