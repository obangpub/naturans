# A printed ornament

![The fern-star ornament as prepared: the crystal in gray, a hanging loop added in red](../_static/ornament.png)

This tutorial makes a snowflake ornament 90 mm across on a desktop 3D printer, the kind that melts plastic through a 0.4 mm nozzle (FDM). It checks whether the printer can make a design, grows a version it can, adds a hanging loop, and writes files for the slicer, the program that turns a part into printer instructions. It assumes you have grown and rendered a crystal before, as in [the first tutorial](first-snowflake.md).

## Will it print?

Every crystal the model grows has branches that taper to nothing, and side branches held on by narrow necks. A printer cannot make a wall much narrower than twice its nozzle, so whether a design prints depends on how wide its branches come out at the size you want. naturans checks this for you:

```python
import naturans as nat

flake = nat.grow("fern-star")
checked = flake.check("fdm-0.4mm", 90)
print(checked.passed)
for finding in checked.findings:
    print(finding)
```

`fern-star` at its preset size fails: too much of it is narrower than 0.8 mm, and without those parts it falls into pieces. `fdm-0.4mm` is one of the process profiles that ship with naturans; `naturans processes` lists them, and [making things](../fabrication.md#process-profiles) says where their values come from.

## Grow it to print

A crystal grown with fewer sites across has wider branches at the same diameter. `fit` grows the design smaller and smaller until the check passes:

```python
found = nat.fit("fern-star", "fdm-0.4mm", 90)
for radius, result in found.tried:
    print(radius, "sites:", "passes" if result.passed else "fails")
ornament = found.specimen
```

It passes at 122 sites. The smaller crystal is a different crystal, not a scaled copy, so look at it before you print it:

```python
ornament.render(size=800).save("ornament-design.png")
```

If you would rather keep the larger crystal, prepare it instead: `flake.prepare("fdm-0.4mm", 90, thicken="tapered")` widens the narrow parts and reports how much area it added ([preparing a design](../fabrication.md#preparing-a-design-that-is-too-delicate)).

To compare several designs at once, a sweep or a gallery can check every one of them and mark each under its picture:

```bash
naturans sweep fern-star ornaments --vary stop_radius=100,122,150,200 --process fdm-0.4mm --diameter 90
```

## Add a loop

An ornament needs something to hang it by. `prepare` adds a loop on the top tip, with a 3 mm hole for a thread or ribbon, and checks the part again:

```python
part = ornament.prepare("fdm-0.4mm", 90, loop_hole_mm=3)
part.save_comparison("ornament-changes.png")
```

The comparison image shows the crystal in gray and what was added in red. The report lists the check before and after, and every change with the area it added:

```python
print(part.report())
```

It ends with `After: can be made.`

## Write the files for the slicer

A flat ornament 2.4 mm thick is twelve layers at a layer height of 0.2 mm:

```python
part.mesh(2.4).save("ornament.3mf")
```

For a part that catches the light, raise the crystal in relief instead: 1.2 mm everywhere, up to 0.6 mm more toward the center, where the ice is oldest, and up to 0.6 mm more along the ridges of the branches. The loop stays flat.

```python
part.relief(1.2, age_mm=0.6, ridges_mm=0.6).save("ornament-relief.3mf")
```

Open either file in your slicer. The part lies flat on the build plate, centered, in millimeters, so it needs no supports and no scaling. The 3MF file also holds the recipe, so `nat.grow` can regrow the crystal from it years later, and a record of every step from the growth to the part.

The profile's values are starting points: a printer and filament that hold finer detail can use a narrower minimum feature. Copy `fdm-0.4mm.toml` from the package's `processes` folder, change it after a test print, and pass your profile to `check`, `fit`, and `prepare`.
