# Your first snowflake in Python

![The lace preset in the default dark-field ice look](../_static/lace.png)

This tutorial grows the crystal above, renders it in several looks, saves it in a form that can be made again, and then explores designs around it. Every step is a few lines of Python.

The crystal grows on a grid of hexagonal cells called sites, outward from a single frozen site at the center. Growth stops when the farthest tip is a set number of sites from the center, the tip radius. The presets grow to 200 sites, which takes from a second to about a minute; to keep the tutorial quick, the examples stop at 120 sites (`stop_radius=120`), which takes a second or two.

## Install

naturans is not yet released on PyPI, so for now work from a copy of the repository. With [uv](https://docs.astral.sh/uv/) installed, run `uv sync` in that folder to install everything, then `uv run python` to start Python with naturans available. Once naturans is released, `uv add naturans` in any project will do the same.

The first crystal of a session takes a few seconds longer while the simulation is compiled; later ones start at once.

## Grow a crystal from a preset

naturans comes with 36 presets: the parameter sets of the crystals in the paper that introduced the model, and eight variations of them curated for naturans. Each has an id, a short title, and its source:

```python
import naturans as nat

for preset in nat.presets()[:3]:
    print(preset.id, "|", preset.title, "|", preset.location)
```

`naturans explore gallery --presets --stop-radius 120` grows them all and writes a contact sheet, so that you can choose one by eye. This tutorial uses `lace`, a delicate, branching crystal curated for naturans:

```python
flake = nat.grow("lace", stop_radius=120)
print(flake.name, "grew to", flake.result.extent, "sites in", flake.result.duration, "steps")
```

`flake` is a specimen: the grown crystal together with the recipe that grew it. naturans keeps grown crystals in a cache on disk, so growing the same recipe again reads the crystal back instead of growing it. `naturans cache` shows where the cache is and how much it holds, and `naturans cache --clear` empties it.

## Render it

```python
flake.render(size=1024).save("lace.png")
```

The image is rendered in the default look, dark-field ice, and saved as a PNG. Four named looks ship with naturans; try them all:

```python
for look in nat.looks():
    flake.render(look, size=512).save(f"lace-{look}.png")
```

## Make it again

Send someone `lace.png`, or come back to it in a year: the file alone is enough to grow the same crystal and render the same image, because every image naturans saves carries its recipe. With the same version of naturans and its libraries, the new file is identical to the old one, byte for byte:

```python
again = nat.load("lace.png")
again.render().save("lace-again.png")

with open("lace.png", "rb") as first, open("lace-again.png", "rb") as second:
    print("identical:", first.read() == second.read())
```

When you need to say exactly how an image was made, for instance in a publication, the image also holds a record of it: the software versions, the platform, and, nested inside, the record of the growth the render started from.

```python
record = nat.provenance("lace.png")
print(record["operation"], "of a", record["input_provenance"]["result"]["operation"])
```

This prints `render of a grow`.

## Change the design

A recipe can be saved as a text file, edited in any text editor, and grown again:

```python
nat.save_recipe(flake.recipe, "my-lace.toml")
mine = nat.grow("my-lace.toml")
print("beta is", mine.recipe.model.parameters.beta)
```

`my-lace.toml` lists every parameter under `[model.parameters]`. The parameter table on [the model page](../model.md#parameters) says what raising each one tends to do; raising `beta` above the 1.06 of `lace`, for instance, tends to reduce side branching and broaden the faceted tips. Change a value, save the file, and grow it again to see the effect.

Crystals grown without noise are perfectly symmetric, and `lace` has none (its `sigma` is 0), so its seed changes nothing. A preset with noise grows a different crystal for each seed:

```python
print("sigma of wild-fern:", nat.get_preset("wild-fern").recipe.model.parameters.sigma)
for seed in (1, 2, 3):
    nat.grow("wild-fern", seed=seed, stop_radius=120).render(size=512).save(f"wild-fern-{seed}.png")
```

## Explore around it

`explore` grows a design and random neighbors of it, the same ones every time for the same seed. A fast-growing dendrite such as `fern-star` makes a quick start. `lace`, by contrast, lies close to the settings where crystals grow as plates, so some of its neighbors grow as plates, which take many times longer:

```python
neighbors = nat.explore("fern-star", count=4, seed=1, stop_radius=120)
for specimen in neighbors:
    print(specimen.name)
```

A sweep grows a design over the values of one or two parameters, and `describe` measures each result, so that you can sort a gallery for the most faceted or the most delicate crystal:

```python
swept = nat.sweep("fern-star", {"beta": [1.3, 1.5, 1.7]}, stop_radius=120)
for specimen in swept.specimens:
    measures = nat.describe(specimen.result)
    print(specimen.name, f"faceting {measures.faceting:.2f}", f"thinnest {measures.thin_width:.1f} sites")
```

[Exploring designs](../exploration.md) explains each measure and gives typical values. From the command line, `naturans sweep fern-star gallery --vary beta=1.3:1.7:3` grows the same sweep and writes a contact sheet.

## Make a print-ready file

For printing, or for tracing in another program, render at the size of the print with a transparent background and 16 bits per channel. A print 20 cm across at 300 pixels per inch needs about 2400 pixels:

```python
from dataclasses import replace

from naturans.look import Background, Output

print_look = replace(
    nat.get_look("paper-cut"),
    size=2400,
    background=Background(kind="transparent"),
    output=Output(bit_depth=16),
)
flake.render(print_look).save("lace-print.tif")
```

The TIFF, like every image naturans saves, carries its recipe.

## Where next

- To understand what is simulated, and how far to trust it: [the model](../model.md).
- To design your own look, or to choose a size and format for a print: [rendering](../rendering.md).
- To find new designs and compare them: [exploring designs](../exploration.md).
