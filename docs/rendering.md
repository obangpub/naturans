# Rendering

naturans turns a grown crystal into an image in one of four named looks, or in a look of your own. A look is a settings file, so every choice that shapes an image can be saved, edited, and shared, and every image carries the look it was made with.

![The lace preset in the four named looks: dark-field ice, frosted glass, ink line, and paper cut](_static/looks.png)

## The named looks

| Look | Layers | Character |
| ------- | ------------- | ------------- |
| `dark-field-ice` | glow, contours, material | Clear ice lit from the side on midnight blue, tinted by growth time; the default |
| `frosted-glass` | glow, frosted | Milky, softly lit ice on a dusk gradient |
| `ink-line` | contours, isochrones, outline | An engraving on paper: the outline, the growth fronts inside it, and the vapor contours around it |
| `paper-cut` | silhouette | A white paper cut-out with a drop shadow on blue card |

`naturans looks` lists them. From the command line, `naturans render result.npz image.png --look ink-line` renders a grown crystal with one; from Python, `nat.grow("lace").render("paper-cut").save("lace.png")` does the same.

## Making your own look

`naturans settings look.toml --look frosted-glass` writes a named look with every entry, as a starting point, and `naturans render result.npz image.png --settings look.toml` renders with your edited copy. Entries left out of a file take their default values, so a file can hold only what it changes:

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
| `size` | Side of the square image, in pixels |
| `background` | A radial gradient (inner and outer color, and the distance at which the outer color is reached), or `kind = "transparent"` for an image with an alpha channel |
| `view` | Tip-to-tip diameter of the crystal as a fraction of the image width, its center, and its rotation (by default one branch points straight up) |
| `layers` | Any of the layers described below, drawn in order |
| `post` | Bloom, exposure, and how bright highlights are handled |
| `output` | Bits per channel (8 or 16) and the seed of the dither used for 8-bit files |

Layers are drawn in the order listed. A covering layer (material, frosted, or silhouette) is laid over what is below it with its own opacity. A glow or contours layer listed before a covering layer is hidden wherever that layer covers the crystal, so the vapor shows only around it; listed after it, it draws over the crystal as well. Outline and isochrone lines are drawn over whatever is below them.

## Layers

### Material: dark-field ice

The material layer treats the crystal mass per site as thickness, following the observation of Gravner and Griffeath that it resembles the thickness of real snow crystals, with thick ridges along the branches and thinner plates between them [1]. It then shades that thickness with a recipe inspired by dark-field microscopy, in which light reaches the eye mainly after a slope has bent it. The shading is a recipe, not an optical simulation. At each pixel it combines:

- **Slope.** Brightness rises with the steepness of the thickness, so a flat plate stays faint while ridges, steps, and edges are bright. The middle of a broad plate is also made darker and more transparent (`interior_clarity`), while thin branches, which are all edge, stay bright.
- **Key light.** A cool light from the upper left brightens the slopes that face it, so the relief reads as three-dimensional, and adds a small highlight.
- **Curvature.** The curvature of the thickness brightens convex ridges and darkens grooves, which sharpens the ridge lines (`lens_strength`).
- **Rim light.** A weak warm light from the lower right adds a faint warm edge to slopes facing away from the key light.

Before shading, the lattice is sampled by linear interpolation within each lattice triangle and smoothed by a Gaussian of about half a lattice spacing (`surface_smoothing`). This removes the staircase of single sites, an artifact of the lattice; features two or more sites wide stay visible, with softened edges.

### Frosted

The frosted layer shows the crystal as milky ice. It is lit softly from one direction, so slopes that face the light are brighter, and it is whiter and more opaque where the crystal is thicker. By default it is tinted with the `ice` palette.

### Silhouette

The silhouette layer is a flat cut-out of one color in the outline of the crystal, such as paper, with a blurred shadow offset down and to the right. It ignores thickness unless it is tinted.

### Outline and isochrones

The outline layer draws a line along the edge of the crystal, after the same light smoothing. The isochrones layer draws lines inside the crystal where its edge stood at evenly spaced moments of its growth, so the lines are growth fronts. Line widths are fractions of the image width, so they keep their weight at any size.

### Growth time scales

The isochrones and the tints below measure growth time on one of two scales. The default, `scale = "fraction_grown"`, is the share of the final crystal already grown when a site joined it; with `scale = "steps"` it is the step on which the site joined, over the number of steps. Both keep the order of growth, but a dendrite adds most of its area late: the published stellar dendrite grown to a tip radius of 200 sites adds half of its 48 607 sites in the last 31 % of its 5203 steps. On the steps scale most of such a crystal takes the last color, and the spacing of the isochrones shows how fast the edge advanced; on the fraction-grown scale the colors spread evenly over the area, and each band between neighboring isochrones holds the same share of it.

### Tint by growth time or thickness

The material, frosted, and silhouette layers can be tinted by growth time or by thickness, through a list of colors from the lowest value to the highest, or through the name of a palette. The default runs from gold through champagne and silver to ice blue, and is also the palette `gold-to-ice`; the others are `ice`, `ember`, `aurora`, `rose-gold`, and `sepia` (`src/naturans/looks/palettes.toml`). Each color is scaled to the same brightness, so a palette sets hue and saturation only. Thickness is measured against its 99th percentile over the crystal, so that a few unusually thick sites do not push every other thickness into the lowest colors. An empty list turns the tint off.

### Glow

The glow layer adds light where the crystal has drawn down the surrounding vapor, as a faint halo. Real snow crystals have no such glow: the halo is a picture of the vapor the crystal has used up. Its strength and how quickly it fades are set in the layer.

### Contours

The contours layer draws lines of equal vapor depletion around the crystal, at levels spaced geometrically between the innermost and outermost depletion in the layer's `depletion` range. Geometric spacing was chosen because on the presets it gives lines that are roughly evenly spaced in the image. The lines fade outward.

Both vapor layers fade out between 72 % and 96 % of the inner radius of the simulation domain, so that the edge of the domain never shows in the image.

## Post effects

Bloom spreads a soft glow around the brightest highlights, as a camera lens does. By default it is weak: 6 % strength, with a radius of 0.4 % of the image width. The image is then scaled by the exposure, and values above 0.8 are compressed smoothly toward white instead of being clipped. Looks on paper or card, which need pure white, set `highlight_knee = 1` to clip at white instead.

## Size, time, and memory

For a print, the image size in pixels is the print size times the printer resolution: a print 20 cm (7.9 inches) across at 300 pixels per inch needs about 2400 pixels. On an Intel Core i5-1135G7 laptop processor (8 threads) with Python 3.14.6, a 4096-pixel image of a preset crystal took about 17 s to render and 1.5 to 4 s to save, depending on the format, and used about 1.7 GB of memory. Memory grows with the square of the size, so an 8192-pixel image would need about four times as much.

For speed, a bloom whose radius reaches 4 pixels is computed on a reduced copy of the image and scaled back up. Measured on two presets at 4096 pixels, this saved about a quarter of the render time and changed no pixel by more than one level of 255; the test suite checks the same shortcut at 1024 pixels against a reference made without it.

## Export

`naturans render`, and `Rendering.save` in Python, write an sRGB PNG or TIFF, chosen by the file suffix, with 8 or 16 bits per channel as the look's `output` section says. Dark gradients can show visible steps, called banding, when reduced to 8 bits, so an 8-bit file gets a tiny random variation of up to one level, called dither (the sum of two uniform random values); its seed is part of the look, so the file is still reproducible. A 16-bit file is rounded without dither. With a transparent background the file holds straight (unpremultiplied) RGBA, with the alpha stored linearly. Every file embeds an sRGB color profile with a fixed date, so the same crystal and look always give the same file, byte for byte, with the same software.

Each file carries two entries, as PNG text entries or, in a TIFF, as a JSON object in the image description:

| Entry | Contents |
| ------- | ------------- |
| `naturans-recipe` | The full recipe as TOML: the name, the model section (id, version, seed, parameters, numerics, and schedule), and the look |
| `naturans-provenance` | JSON record of the render: the hash of the look, the content hash of the crystal, the crystal's own record, the versions of Python, zlib, and the packages that can change results, and the platform |

`naturans provenance image.png` prints the record. Growing the crystal again from the embedded recipe and rendering it with the embedded look gives an identical file with the same software; the test suite checks this. Records and hashes contain no timestamps or paths.

## Verification

- Three presets, grown to a tip radius of 60 sites and rendered at 256 pixels in the default look, match stored images: no pixel differs by more than 2 levels of 255, and the mean difference is at most 0.1 levels.
- One of them is also rendered at 1024 pixels, where the bloom shortcut applies, and compared within the same limits with a reference made without the shortcut.
- One of them is rendered in each of the other named looks and compared with stored images within the same limits.
- Other tests check that the view places and sizes the crystal as stated, that vapor layers listed before the material change only the background, that the order of layers is respected, that the shadow falls down and to the right, that lines stay on or inside the crystal, and that the growth-time tint makes the first growth warmer than the last.

The reference images are compared on Linux, macOS, and Windows, with Python 3.12, 3.13, and 3.14.

## Limitations

- **Memory at large sizes.** An image is held whole in memory while it is rendered: about 1.7 GB at 4096 pixels, and about four times as much at 8192 pixels.
- **Lattice scale.** Single-site steps along the edge are smoothed away on purpose; they come from the lattice, not from the physics.

## How the renderer works

The renderer (`src/naturans/render.py`) never reads a model's own names for its data. It asks for roles, kinds of information an image needs, and each model supplies the roles it can fill. Any future model that supplies them can use the same looks. The snow crystal model supplies all four:

| Role | Snow crystal field | What it controls in the image |
| ------- | ------------- | ------------- |
| `occupancy` | `attached` | The outline of the crystal |
| `height` | `crystal_mass` | Thickness: ridges, grooves, rims, and the clear middle of broad plates |
| `growth_time` | `attach_step` | Isochrones, and the tint by growth time |
| `environment` | `vapor` | The halo and the contour lines |

Each layer reads only the roles it needs. A result without vapor can still be rendered with a look that has no glow or contours, and a layer that needs a missing role stops the render with an error that names the role.

The layers are combined in linear light, where pixel values are proportional to the amount of light, so adding two layers behaves like shining two lamps on the same spot. The conversion to sRGB, the encoding of ordinary image files, happens only when the image is saved. The look itself is defined in `src/naturans/look.py`.

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
