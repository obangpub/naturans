# Your first snowflake in Python

This tutorial grows a snow crystal, renders it in several looks, saves it so that it can be made again, and then explores designs around it. Every step is a few lines of Python. The examples grow crystals to a tip radius of 120 sites, which takes a second or two each; leave out `stop_radius` to grow them at the full size of their preset.

## Install

With [uv](https://docs.astral.sh/uv/) installed, and once naturans is released on PyPI, run this in a new folder:

```bash
uv init
uv add naturans
uv run python
```

Until then, work from a clone of the repository: `uv sync` installs everything, and `uv run python` starts Python with naturans available.

The first crystal of a session takes a few seconds longer while the simulation is compiled; later ones start at once.

## Grow a crystal from a preset

naturans comes with 36 presets, the parameter sets of the published figures and eight curated variations of them:

```python
import naturans as nat

for preset in nat.presets()[:3]:
    print(preset.id, "|", preset.title, "|", preset.location)
```

Grow one:

```python
flake = nat.grow("lace", stop_radius=120)
print(flake.name, flake.result.extent, "sites in radius after", flake.result.duration, "steps")
```

`flake` is a specimen: the grown crystal together with the recipe that grew it. Growing the same recipe again takes no time, because results are cached.

## Render it

```python
flake.render(size=1024).save("lace.png")
```

The image is rendered in the default look, dark-field ice, and saved as an 8-bit PNG. Four named looks ship with naturans; try them all:

```python
for look in nat.looks():
    flake.render(look, size=512).save(f"lace-{look}.png")
```

## Make it again

Every image naturans saves carries its recipe. Loading the image grows the same crystal again, and rendering it with the embedded look gives the same file, byte for byte:

```python
again = nat.load("lace.png")
again.render().save("lace-again.png")

with open("lace.png", "rb") as first, open("lace-again.png", "rb") as second:
    print("identical:", first.read() == second.read())
```

The image also records how it was made: the software versions, the platform, and a record of the growth before the render.

```python
record = nat.provenance("lace.png")
print(record["operation"], "of a", record["input_provenance"]["result"]["operation"])
```

## Change the design

A recipe can be saved as a TOML file, edited in any text editor, and grown again:

```python
nat.save_recipe(flake.recipe, "my-lace.toml")
mine = nat.grow("my-lace.toml")
print(mine.recipe.model.parameters.beta)
```

Open `my-lace.toml`, change `beta` under `[model.parameters]`, and grow it again to see what the parameter does; [the model page](../model.md) explains every entry. A preset with noise grows a different crystal for each seed:

```python
for seed in (1, 2, 3):
    nat.grow("wild-fern", seed=seed, stop_radius=120).render(size=512).save(f"wild-fern-{seed}.png")
```

## Explore around it

`explore` grows a design and random neighbors of it, the same ones every time for the same seed. A fast-growing dendrite such as `fern-star` makes a quick start; neighbors of a design close to the plates, such as `lace`, can turn into slow-growing plates themselves:

```python
neighbors = nat.explore("fern-star", count=4, seed=1, stop_radius=120)
for specimen in neighbors:
    print(specimen.name)
```

A sweep grows a design over the values of one or two parameters:

```python
swept = nat.sweep("fern-star", {"beta": [1.3, 1.5, 1.7]}, stop_radius=120)
for specimen in swept.specimens:
    measures = nat.describe(specimen.result)
    print(specimen.name, f"faceting {measures.faceting:.2f}", f"thinnest {measures.thin_width:.1f} sites")
```

`describe` measures what a crystal looks like: how much of it lies on straight facets, how thin its finest branches are, how complex its edge is, and more; [Exploring designs](../exploration.md) defines each measure. From the command line, `naturans sweep fern-star gallery --vary beta=1.3:1.7:3` grows the same sweep and writes a contact sheet.

## Where next

- [The model](../model.md): what is simulated, the parameters, and the limits of the model.
- [Rendering](../rendering.md): looks, layers, palettes, and the file formats.
- [Exploring designs](../exploration.md): presets, variations, sweeps, and the measures.
