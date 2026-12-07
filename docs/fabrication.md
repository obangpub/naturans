# Making things

naturans prepares crystals for laser cutting and 3D printing. So far it traces the outline of a crystal, exports it for cutting, and checks whether a process can make it at a given size; extruded and relief parts for printing come next.

## Outlines for cutting

```python
flake = nat.grow("fig02-stellar-dendrite")
flake.outline(90).save("dendrite.svg")
```

```bash
naturans outline result.npz dendrite.svg --diameter 90
```

The outline is traced on the lattice itself, so it keeps the exact sixfold symmetry of the crystal, and it is scaled so that the crystal measures the given diameter from tip to tip, with one branch pointing up. Enclosed holes become their own cut lines. The SVG is sized in millimeters at 96 units per inch, the convention of laser software, with every line in red, the usual color for cutting, and it carries the recipe and provenance of the crystal in its metadata.

## Process profiles

A process profile describes what a machine and material can make. `naturans processes` lists the profiles that ship with naturans:

| Profile | Narrowest feature | Source of the values |
| ------- | ------------- | ------------- |
| `fdm-0.4mm` | 0.8 mm | A slicer prints walls down to about twice the nozzle width; also a smallest hole of 1 mm and a build area of 250 by 210 mm |
| `fdm-0.6mm` | 1.2 mm | The same rule for a 0.6 mm nozzle |
| `resin-msla` | 0.3 mm | A typical desktop resin printer |
| `laser-plywood-3mm` | 3 mm | Bridges narrower than about the sheet thickness break |

These are starting points, not guarantees: copy a profile from `src/naturans/processes/` and adjust it to your machine. A value a profile leaves out is not checked, except the smallest hole, which defaults to the narrowest feature.

## Checking a design

```python
flake.check("fdm-0.4mm", 90)
```

```bash
naturans check result.npz --process fdm-0.4mm --diameter 90
```

The check opens the outline with a disk as wide as the narrowest feature: it shrinks the shape by the disk's radius and grows it back. Whatever does not come back is narrower than the process can make. If what comes back falls into several pieces, the part would break at its narrow necks, the thin stems that hold the side branches to the arms. The check also looks for holes narrower than the smallest hole and, where the profile gives one, whether the part fits the build area.

Every branch tip tapers below any width, so the check always removes a little. A design passes when what comes back is one piece, at most 2 % of the area is too narrow (`thin_tolerance` changes this), no hole is too small, and the part fits.

## Growing at a size the process can make

A crystal with fewer sites across has wider branches at the same diameter, because each lattice spacing is larger. `fit` uses this:

```python
found = nat.fit("fern-star", "fdm-0.4mm", 90)
found.specimen, found.check, found.tried
```

```bash
naturans fit fern-star --process fdm-0.4mm --diameter 90 --output fern.npz
```

Starting from the recipe's own size, `fit` grows the crystal smaller and smaller, each time with a tip radius 85 % of the last, until the check passes or the radius would fall below 40 sites, and reports every size it tried. `fern-star`, for instance, cannot be printed at 90 mm with a 0.4 mm nozzle at its preset tip radius of 200 sites, where the necks are thinner than 0.8 mm, but can be at 122 sites. Some designs need a radius so small that they lose the detail that made them attractive; `lace` still fails at 122 sites.

A crystal grown smaller is a different crystal, not a scaled copy of the larger one: side branches and facets develop with size. Look at it before you make it.
