# Exploring designs

The parameters of the model do not map simply onto what a crystal looks like, so the quickest way to a design you like is to grow many and choose. This tutorial grows variations of a design, compares them by measures as well as by eye, sweeps one parameter to see what it does, checks which designs a printer can make, and keeps the favorite in a recipe. It assumes you have grown a crystal in Python before, as in [the first tutorial](first-snowflake.md); the studio's Gallery tab does the same without code ([the studio tutorial](studio.md)).

The crystals here are grown small, to a tip radius of 80 sites, so that each takes a second or less. A crystal grown larger develops more side branches, so grow your favorite at full size before you judge it.

## Variations around a design

`nat.explore` grows a design and random neighbors of it: each neighbor multiplies the physical parameters by random factors, up to a limit set by `spread`. The seed makes the neighbors repeatable, so the same call always returns the same crystals.

```python
import naturans as nat

neighbors = nat.explore("fern-star", count=8, spread=0.2, seed=2, stop_radius=80)
for specimen in neighbors:
    print(specimen.name)
```

The design itself comes first, then its neighbors, `fern-star-01` to `fern-star-07`. To look at them side by side, write a gallery: a folder with a contact sheet, a result file for each crystal, and an index of their recipes and measures.

```python
from pathlib import Path

from naturans.explore import write_specimen_gallery

sheet = write_specimen_gallery(neighbors, Path("variations"), columns=4, thumbnail_size=240)
print(sheet)
```

Open `variations/contact_sheet.png` to see them. Any entry in `variations/index.json` holds the recipe that grows its crystal again.

## Compare them by measures

Measures make it possible to sort a gallery that is too large to compare by eye. `nat.describe` measures a crystal: how solid it is, how much of its edge is straight facet, how wide its thinnest parts are, and more ([exploring designs](../exploration.md#measures) lists them all).

```python
for specimen in sorted(neighbors, key=lambda s: nat.describe(s.result).faceting, reverse=True):
    measures = nat.describe(specimen.result)
    print(
        f"{specimen.name}: faceting {measures.faceting:.2f}, "
        f"fill {measures.fill_fraction:.2f}, thinnest width {measures.thin_width:.1f} sites"
    )
```

The list starts with the crystal with the most straight edge and ends with the one with the least.

## See what one parameter does

Random neighbors change everything at once. A sweep changes one parameter, or two, over chosen values, and keeps everything else, which shows what that parameter does. β is the amount of boundary mass a site on a tip or a flat face needs before it freezes ([the model](../model.md#parameters)):

```python
swept = nat.sweep("fern-star", {"beta": [1.3, 1.5, 1.7]}, stop_radius=80)
for specimen in swept.specimens:
    measures = nat.describe(specimen.result)
    print(
        f"{specimen.name}: fill {measures.fill_fraction:.2f}, "
        f"thinnest width {measures.thin_width:.1f} sites"
    )
```

As β rises, tips grow more slowly relative to the rest of the edge, so the branches come out wider and the crystal more solid. `naturans sweep fern-star sweep --vary beta=1.3:1.7:3` writes the same sweep as a gallery from the command line.

## Check which ones a printer can make

A design that looks good on screen may be too delicate to make. Each specimen can be checked against a process profile at the size you intend, here a desktop 3D printer with a 0.4 mm nozzle and an ornament 60 mm across:

```python
for specimen in swept.specimens:
    checked = specimen.check("fdm-0.4mm", 60)
    print(f"{specimen.name}: {'can be made' if checked.passed else 'too delicate'}")
```

The narrowest branches belong to the smallest β, and that crystal fails: too much of it is narrower than the printer can make at this size. A gallery can run the same check on every crystal and mark each under its picture, which saves growing your favorite at full size only to find it cannot be made:

```python
write_specimen_gallery(
    swept.specimens,
    Path("sweep"),
    columns=3,
    thumbnail_size=240,
    screen=(nat.get_process("fdm-0.4mm"), 60.0),
)
```

## Refine around a favorite

Say the middle crystal of the sweep is the one. Explore around it with a smaller spread, for variations closer to it:

```python
favorite = swept.at(1)
closer = nat.explore(favorite.recipe, count=4, spread=0.1, seed=3)
for specimen in closer:
    print(f"{specimen.name}: fill {nat.describe(specimen.result).fill_fraction:.2f}")
```

Each round can start from the crystal you liked best in the last. The variations keep the size of the design they vary, here 80 sites.

## Keep it

When one is right, grow it at full size and save its recipe. The recipe holds everything that grows the crystal, so the same crystal grows from it anywhere:

```python
from naturans.recipe import save_recipe
from naturans.results import result_hash

chosen = nat.grow(closer[2].recipe, stop_radius=150)
save_recipe(chosen.recipe, "my-fern.toml")

again = nat.grow("my-fern.toml")
print("same crystal:", result_hash(again.result) == result_hash(chosen.result))
```

This prints `same crystal: True`. From here, [the first tutorial](first-snowflake.md) renders it in the looks, and [a printed ornament](ornament.md) makes it into a part for a printer.
