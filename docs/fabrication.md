# Making things

naturans prepares crystals for laser cutting, laser engraving, and 3D printing. It traces the outline of a crystal and exports it for cutting, checks whether a process can make it at a given size, prepares it with reported changes when it cannot, makes flat or relief parts for printing, and writes depth maps for engraving.

## Outlines for cutting

```python
flake = nat.grow("fig02-stellar-dendrite")
flake.outline(90).save("dendrite.svg")
```

```bash
naturans outline result.npz dendrite.svg --diameter 90
```

Saving with `.dxf` instead writes a DXF for laser and CNC software that prefers it: in millimeters, with every boundary a closed polyline on a layer named `CUT`, drawn in red.

The outline is traced on the lattice itself, so it keeps the exact sixfold symmetry of the crystal, and it is scaled so that the crystal measures the given diameter from tip to tip, with one branch pointing up. Enclosed holes become their own cut lines. The SVG is sized in millimeters at 96 units per inch, the convention of laser software, with every line in red, the usual color for cutting, and it carries the recipe and provenance of the crystal in its metadata. DXF and STL files have no place for them, so they get a sidecar file next to them, such as `dendrite.dxf.recipe.toml`: an ordinary recipe that regrows the crystal, with the provenance record as comments at the top.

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

Starting from the recipe's own size, `fit` grows the crystal smaller and smaller, each time with a tip radius 85 % of the last, until the check passes or the radius would fall below 40 sites, and reports every size it tried. `fern-star`, for instance, cannot be printed at 90 mm with a 0.4 mm nozzle at its preset tip radius of 200 sites, where the necks are thinner than 0.8 mm, but can be at 122 sites. Some designs need a radius so small that they lose the detail that made them attractive; `lace` still fails at 102 sites.

A crystal grown smaller is a different crystal, not a scaled copy of the larger one: side branches and facets develop with size. Look at it before you make it.

## Preparing a design that is too delicate

To keep the crystal you chose, rather than grow a smaller one, prepare it for the process instead:

```python
part = flake.prepare("fdm-0.4mm", 90, thicken="uniform", frame_mm=1.6, loop_hole_mm=3)
print(part.report())
part.save("ornament.svg")
part.save_comparison("ornament-changes.png")
```

```bash
naturans prepare result.npz ornament.svg --process fdm-0.4mm --diameter 90 --frame 1.6 --loop 3 --comparison ornament-changes.png
```

The fixes are applied in this order, each only when asked for:

| Fix | What it does |
| ------- | ------------- |
| `prune_mm` | Removes narrow spurs shorter than the given length: parts narrower than the narrowest feature, at least as long as it, that touch the sturdy body in one place only, such as thin tips. Narrow necks, which hold a branch to the body at both ends of the narrow part, are kept, so no branch is cut off |
| `thicken` | Widens the parts that remain too narrow by the smallest amount, in ten steps up to half the narrowest feature, that lets the check pass, and fills the gaps narrower than the smallest hole that the widening closes off. A design that already passes is left as it is. `"uniform"` (the default) widens every narrow part by the same amount; `"tapered"` widens older parts more than young tips, by growth time |
| `frame_mm` | Adds a ring of the given width through the tips |
| `loop_hole_mm` | Adds a hanging loop with a hole of the given diameter on top |

The original crystal and its outline are never changed. The report lists the check before and after and every change with the area it added or removed, and the saved SVG carries the same list in its record. The comparison image shows the original in gray, area added in red, and area removed in blue.

How much a design changes depends on how far it is from what the process can make. At 90 mm on FDM with a 0.4 mm nozzle, `lace` needs so much thickening that its delicate branches become noticeably heavier; growing it smaller with `fit`, or choosing a finer process such as resin, may suit it better.

## Printed parts

A prepared outline extruded to a thickness is a flat ornament, ready for a slicer:

```python
part = flake.prepare("fdm-0.4mm", 90, loop_hole_mm=3)
part.mesh(2.4).save("ornament.3mf")
```

```bash
naturans prepare result.npz ornament.3mf --process fdm-0.4mm --diameter 90 --thickness 2.4 --loop 3
```

The mesh is built with the manifold3d library, whose results are closed and manifold by construction, and it is checked again before it is written: every edge must join exactly two triangles that meet it in opposite directions, so the part has no gaps or loose faces. The part lies on the build plate, centered, with one branch along +y. A 3MF file records its unit, millimeters, and carries the recipe and the provenance of the whole chain, from the growth through the outline and the fixes to the extrusion; an STL file holds only the triangles, also in millimeters, so the check also refuses a mesh in which two separate vertices share a position, since slicers join vertices by position. The same part always gives the same file.

## Relief parts

A relief part keeps the outline but rises on top with the crystal itself:

```python
part.relief(1.2, 1.2).save("ornament-relief.3mf")                       # crystal mass
part.relief(1.2, 1.2, field="growth_time").save("ornament-age.3mf")     # oldest parts highest
```

```bash
naturans prepare result.npz ornament-relief.3mf --process fdm-0.4mm --diameter 90 --thickness 1.2 --relief 1.2
```

The part is 1.2 mm thick everywhere and up to 1.2 mm more on top. With `"height"`, the default, the top follows the crystal mass, relative to its 99th percentile over the crystal, as the renderer does, so ridges rise along the branches. With `"growth_time"`, the oldest parts are highest and the part rises toward its center. Area added in preparing the part, such as a frame or a loop, stays at the base thickness.

The field is sampled once per lattice spacing, the resolution of the model, and interpolated within each lattice triangle; `resolution_mm` changes the spacing. The part is the outline extruded to the full height, cut by a closed solid whose top follows the field, so it is closed and manifold like the flat part. Detail finer than the nozzle or the layer height still prints, but softened.

## Depth maps for engraving

```python
flake.engraving(90).save("dendrite-engraving.png")
```

```bash
naturans engrave result.npz dendrite-engraving.png --diameter 90 [--field growth_time] [--pixel 0.1] [--bits 16]
```

A depth map is a grayscale image of the crystal at its physical size in which darker means deeper, as laser software in grayscale mode expects; the paper around the crystal stays white. The whole crystal is engraved at least to `base`, a fifth of the full depth by default, so that its outline shows, and deeper with the field, as in a relief: crystal mass by default, or `"growth_time"` for the oldest parts deepest.

Pixels are 0.1 mm wide by default, 254 dots per inch, and the image records its resolution, so laser software places it at the right size. PNG files have 8 or 16 bits per pixel and TIFF files 16; both carry the recipe and provenance, and neither carries a color profile, since the gray levels are depths, not colors.

