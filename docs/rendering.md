# Rendering

naturans renders a model result in three stages. The renderer (`src/naturans/render.py`) reads the fields that the result binds to standard roles and composites the layers of a look into a linear-light floating-point image. The export converts that image to 8- or 16-bit sRGB only at the end, as PNG or TIFF, and embeds the recipe and a provenance record in the file. The look itself is data (`src/naturans/look.py`), so every setting that shapes an image can be saved, edited, and read back from the image.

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

A look has a background, a view, an ordered list of layers, post effects, and output options. Four named looks ship with naturans, one settings file each under `src/naturans/looks/`:

| Look | Layers | Character |
| ------- | ------------- | ------------- |
| `dark-field-ice` | glow, contours, material | Clear ice lit as in dark-field microscopy on midnight blue, tinted by growth time; the default |
| `frosted-glass` | glow, frosted | Milky, diffusely lit ice on a dusk gradient |
| `ink-line` | contours, isochrones, outline | An engraving on paper: the outline, growth fronts inside it, and the vapor contours around it |
| `paper-cut` | silhouette | A white paper cut-out with a drop shadow on blue card |

`naturans looks` lists them, `naturans render result.npz image.png --look ink-line` renders with one, and `nat.grow("lace").render("paper-cut")` does the same from Python. `naturans settings look.toml --look frosted-glass` writes a look with every entry, as a starting point for your own, and `--settings look.toml` renders with it. Entries left out of a file take their default values, so a file can hold only what it changes:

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
| `background` | A radial gradient (inner and outer color, and the distance at which the outer color is reached), or `kind = "transparent"` for an image with an alpha channel |
| `view` | Tip-to-tip diameter of the structure as a fraction of the canvas, its center, and its rotation (the default points a branch straight up) |
| `layers` | Glow, contours, and material layers, composited in order |
| `post` | Bloom radius and strength, and exposure |
| `output` | Bits per channel (8 or 16) and the seed of the dither applied when exporting to 8 bits |

### Compositing order

Layers are composited in the order listed, in linear light. A covering layer (material, frosted, or silhouette) is composited over what is below it with its own opacity. A glow or contours layer listed before a covering layer is hidden wherever that layer covers the structure, so the environment shows only around it; listed after it, it draws over the structure as well. Outline and isochrone lines are drawn over whatever is below them.

## Layers

### Material: dark-field ice

Gravner and Griffeath note that crystal mass per site emulates the thickness of real snow crystals well, with thick ridges along the main and side branches and thinner plates between them [1]. The material layer therefore treats the `height` role as thickness and lights it in the manner of dark-field illumination, where light reaches the eye only after a slope has bent it:

- **Scattered light.** Brightness comes mainly from where the thickness changes. A flat plate stays faint, while ridges, steps, and edges are bright. Broad plates are also made darker and clearer in their interior (`interior_clarity`), while thin branches, which are all edge, stay bright.
- **Key light.** A cool light from the upper left brightens the slopes that face it, so the relief reads as three-dimensional, and adds a small highlight.
- **Shadowgraph term.** Convex ridges focus the transmitted light and grooves spread it, which sharpens the ridge lines.
- **Rim light.** A weak warm light from the lower right adds a faint warm edge to slopes facing away from the key light.

The lattice fields are sampled by linear interpolation within each lattice triangle and smoothed by about half a lattice spacing (`surface_smoothing`). This removes the lattice staircase, which is a discretization artifact, while keeping every feature that spans two or more sites.

### Frosted

The frosted layer shows the structure as milky ice. It is lit diffusely from one direction, so slopes that face the light are brighter, and it is whiter and more opaque where the `height` role is larger. By default it is tinted with the `ice` palette.

### Silhouette

The silhouette layer is a flat cut-out of one color with the outline of the structure, such as paper, with a blurred shadow offset down and to the right. It reads only the `occupancy` role unless it is tinted.

### Outline and isochrones

The outline layer draws a line where the smoothed outline of the structure crosses half coverage. The isochrones layer draws lines inside the structure where its edge stood at evenly spaced moments of its growth, so the lines are growth fronts. On the default fraction-grown scale (described below) each band between neighboring lines holds the same share of the final area; with `scale = "steps"` the moments are evenly spaced in steps, and the spacing of the lines shows how fast the edge advanced. Line widths are fractions of the canvas width, so they keep their weight at any size.

### Color by growth time or height

The material, frosted, and silhouette layers can be tinted by the `growth_time` role or by the `height` role, through a list of colors from the lowest value to the highest, or through the name of a palette. The default runs from gold through champagne and silver to ice blue, and is also the palette `gold-to-ice`; the others are `ice`, `ember`, `aurora`, `rose-gold`, and `sepia` (`src/naturans/looks/palettes.toml`). Each color is scaled to the same luminance, so a palette sets hue and saturation only. Height is taken relative to its 99th percentile over the structure. An empty list turns the tint off.

The default scale (`scale = "fraction_grown"`) is the fraction of the final structure already grown when a site joined, not the raw step number. Both scales keep the order of growth, but a dendrite adds most of its area late: the published stellar dendrite grown to a tip radius of 200 sites adds half of its 48 607 sites in the last 31 % of its 5203 steps. On a raw step scale most of such a crystal would take the last color, while the fraction-grown scale spreads the colors evenly over the area. The raw scale is available as `scale = "steps"`.

### Glow

The glow layer adds light where the environment is depleted relative to its far-field value, as a faint halo around the structure. Its strength and falloff exponent are set in the layer.

### Contours

The contours layer draws lines of equal depletion. The levels are spaced geometrically, from the innermost to the outermost depletion in the layer's `depletion` range, with a fixed ratio between neighboring levels. Depletion decays roughly exponentially with distance from the structure, so geometric spacing gives lines that are about evenly spaced in the image. The lines fade outward.

Both environment layers fade out between 72 % and 96 % of the inner radius of the simulation domain, so that the edge of the domain never shows in the image.

## Post effects

A weak bloom (by default 6 % strength, with a radius of 0.4 % of the canvas width) softens the brightest highlights. Once its radius reaches 4 pixels, the bloom is computed on a copy of the image reduced so that the radius is about 2 pixels, then scaled back up; at 4096 pixels this saves about a quarter of the render time and changes no pixel by more than one level of 255. The image is then scaled by the exposure, and values above 0.8 are compressed smoothly toward 1 instead of being clipped. Looks on paper or card, which need true whites, set `highlight_knee = 1` to clip at 1 instead.

## Export

`save_render` writes an sRGB PNG or TIFF, chosen by the file suffix, with 8 or 16 bits per channel as the look's `output` section says. An 8-bit conversion adds a seeded dither of up to one level, the sum of two uniform random values, which hides banding in dark gradients; the seed is part of the look. A 16-bit conversion rounds without dither. With a transparent background the file holds straight (unpremultiplied) RGBA, with the alpha stored linearly. Every file embeds an sRGB ICC profile with a fixed date, so the same result and look always give the same file, byte for byte, on the same software. At 4096 pixels a render takes about 17 s and saving it about 1.5 to 4 s on an 8-thread laptop processor.

Each file carries two entries, as PNG text entries or, in a TIFF, as a JSON object in the image description:

| Entry | Contents |
| ------- | ------------- |
| `naturans-recipe` | The full recipe as TOML: the name, the model section (id, version, seed, parameters, numerics, and schedule), and the look |
| `naturans-provenance` | JSON record of the render: the hash of the look, the content hash of the result, the result's own provenance record, the versions of Python, zlib, and the packages that can change results, and the platform |

`naturans provenance image.png` prints the record. Growing the crystal again from the embedded recipe and rendering it with the embedded look gives an identical file; the test suite checks this. Records and hashes contain no timestamps or paths.

## Verification

The test suite renders three presets, grown to a tip radius of 60 sites, at 256 pixels with the default look, one of them also at 1024 pixels, where the bloom is computed on a reduced image, and one in each of the other named looks; it compares them with stored images, the 1024-pixel one made with the bloom computed at full size: no pixel may differ by more than 2 levels of 255, and the mean difference may not exceed 0.1 levels. Other tests check that the view places and sizes the structure as stated, that environment layers listed before the material change only the background, that the order of layers is respected, that renaming a result's fields leaves the image unchanged as long as the roles are bound, and that the growth-time tint makes the first growth warmer than the last.

## Limitations

- **Memory at large sizes.** A render holds the whole canvas in memory: about 1.7 GB at 4096 pixels. It grows with the square of the size, so an 8192-pixel render would need about four times as much.
- **Lattice scale.** Features one or two sites wide are smoothed away on purpose; they come from the lattice, not from the physics.

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
