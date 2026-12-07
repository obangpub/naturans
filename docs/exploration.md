# Exploring designs

The parameters of the snow crystal model do not map simply onto appearance. Branching depends on ρ, β, κ, and μ together; raising κ first adds side branches and then removes them [1]; and a crystal grown to a radius of 100 sites is not a smaller copy of the same crystal grown to 300, because side branches and facets develop with size. naturans therefore offers ways to find designs by looking at them, and numbers that measure what a design looks like, rather than sliders that pretend to control a quality directly.

## Presets

`naturans presets` lists 36 named starting points: 28 from the figures of the paper that introduced the model [1], each with a note on any value not taken from it, and 8 curated for naturans, each a variation of one of the published ones. `naturans preset lace recipe.toml` writes one as a recipe to edit, and `nat.grow("lace")` grows it.

## Variations

`nat.explore("fern-star", count=12, seed=1)` grows a design and random neighbors of it: each neighbor multiplies ρ and the kinetic parameters by random factors of up to e<sup>0.2</sup> by default, drawn from the seed, so the same call always returns the same neighbors. `naturans explore gallery --around recipe.toml` does the same from the command line and writes a gallery.

## Sweeps

A sweep grows a design over the values of one or two parameters:

```python
swept = nat.sweep("fern-star", {"beta": [1.3, 1.5, 1.7], "mu": [0.03, 0.06]})
swept.at(2, 1)   # beta 1.7, mu 0.06
```

```bash
naturans sweep fern-star gallery --vary beta=1.3:1.7:3 --vary mu=0.03,0.06
```

Values are given as a list or as `start:stop:count`. Any of ρ, β, α, θ, κ, μ, γ, σ, the vapor drift, the seed, and the stop radius can be swept. The gallery holds a result file for each crystal, a contact sheet with one row per value of the first parameter, and `index.json` with each crystal's recipe and measures; any entry regrows its crystal exactly. Crystals already grown come from the cache.

## Measures

`nat.describe(result)` measures a result through its roles, so the same measures apply to any model that binds them. Each gallery entry records them.

| Measure | Definition |
| ------- | ------------- |
| `fill_fraction` | Sites in the structure over the sites of the hexagon through its tips |
| `boundary_fraction` | Sites that touch the outside, over all sites |
| `boundary_dimension` | Box-counting dimension of the edge, drawn at 2 pixels per site, over boxes from 2 pixels to a quarter of the image: 1 for a smooth outline, rising toward 2 as it branches |
| `faceting` | Share of the edge on straight facets: an outside site next to the structure counts when exactly two of its neighbors belong to the structure, those two are next to each other (as along a flat face), and it lies on a straight run of at least 4 such sites along a lattice axis |
| `arm_disagreement` | Mean difference between the shape and its five rotations by 60°, after smoothing it twice by averaging each site with its neighbors, over the total of both; 0 for identical arms |
| `thin_width`, `median_width` | Widths, in lattice spacings, of the thinnest 5 % and of half of the area: opening the shape with a disk of that diameter removes that share of it. Tips hold little area, so they do not pull these down |
| `holes`, `hole_fraction` | Enclosed holes of at least two sites, and their share of the area inside the outline |
| `relief` | Coefficient of variation of the height role over the structure |

The arm disagreement replaces counting the sites that change under a rotation, which treats a branch shifted by one site as entirely different. On the presets grown to a radius of 100 sites, the plain plates of Figs. 2 and 9 have a faceting of 0.92 and 0.99, the plates with ribs and with a rim 0.72 and 0.66, and the dendrites and stars measured 0.43 to 0.57; `lace` has a thin width of 1.3 sites and a boundary dimension of 1.39, and the sectored plate of Fig. 2 a thin width of 88 sites and a dimension of 1.01. A noisy crystal can still have identical arms early in its growth: the noisy dendrite of Fig. 16 is exactly symmetric at a radius of 100 sites.

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
