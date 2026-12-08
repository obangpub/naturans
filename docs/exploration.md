# Exploring designs

The parameters of the snow crystal model do not map simply onto appearance. Branching depends on ρ, β, κ, and μ together; raising κ first adds side branches and then removes them [1]; and a crystal grown to a radius of 100 sites is not a smaller copy of the same crystal grown to 300, because side branches and facets develop with size. naturans therefore has no sliders that pretend to control a quality directly. Instead it offers ways to find designs by looking at them, and numbers that measure what a design looks like, so a gallery can be sorted and compared.

## Presets

`naturans presets` lists 36 named starting points. Twenty-eight come from the figures of the paper that introduced the model [1], and each notes any value not taken from it; eight were curated for naturans, and each names the published preset it varies. `naturans preset lace recipe.toml` writes one as a recipe to edit, and `nat.grow("lace")` grows it.

## Variations

`nat.explore("fern-star", count=12, seed=1)` grows a design and random neighbors of it. Each neighbor multiplies ρ, α, θ, κ, μ, and γ by a random factor between about 0.82 and 1.22, and β − 1 by another (so that β stays above 1), drawn from the seed; the same call therefore always returns the same neighbors. The `spread` argument, 0.2 by default, sets the range: the factors lie between e<sup>−spread</sup> and e<sup>spread</sup>. `naturans explore gallery --around recipe.toml` does the same from the command line and writes a gallery.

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

Galleries from `explore` and `sweep` can also check every design against a process at a size, before you fall for one that cannot be made:

```bash
naturans sweep fern-star gallery --vary stop_radius=100,122,150,200 --process fdm-0.4mm --diameter 90
```

Each picture then gets a line saying whether the process can make it, or what stops it, such as the share of the area that is too narrow and the pieces it would break into, and `index.json` holds the full check ([making things](fabrication.md#checking-a-design)). In Python, `specimen.check("fdm-0.4mm", 90).passed` gives the same answer for any specimen.

## Measures

`nat.describe(result)` returns the measures below, and every gallery entry records them, so a gallery of fifty crystals can be sorted for the most plate-like, the most branched, or the most delicate. They are computed from the outline and the thickness of the crystal, so they apply to any model that supplies those.

| Measure | What it tells you | How it is computed |
| ------- | ------------- | ------------- |
| `fill_fraction` | How solid the crystal is: 1 for a full hexagonal plate, near 0.2 for a sparse star | Sites in the crystal over the sites of the hexagon through its tips |
| `boundary_fraction` | How much of the crystal is edge | Sites that touch the outside, over all sites |
| `boundary_dimension` | How complex the edge is: 1 for a smooth outline, rising toward 2 as it branches | Box-counting dimension of the edge, drawn at 2 pixels per site, over boxes from 2 pixels to a quarter of the image |
| `faceting` | How much of the edge is straight facet: above 0.9 for a plain plate | Share of the outside sites next to the crystal that sit on a straight run of flat edge: exactly two of the site's neighbors belong to the crystal, those two are next to each other, and the run holds at least 4 such sites along a lattice axis |
| `arm_disagreement` | How much the six arms differ: 0 when they match | Mean difference between the shape and its five rotations by 60°, after smoothing it twice by averaging each site with its neighbors, over the total of both |
| `thin_width` | How wide the thinnest parts are, in sites | Diameter of the disk that, rolled around inside the shape, cannot reach 5 % of its area; tips hold little area, so they do not pull this down |
| `median_width` | How wide the crystal typically is, in sites | The same, for half of the area |
| `holes`, `hole_fraction` | Enclosed holes, and how much of the outline they take up | Holes of at least two sites, and their share of the area inside the outline |
| `relief` | How much the thickness varies, relative to its average | Coefficient of variation of the crystal mass over the crystal |

The arm disagreement compares smoothed shapes rather than counting the sites that differ, because a branch shifted by a single site would otherwise count as entirely different. It measures the outline only: a noisy crystal whose arms are still identical, such as the noisy dendrite of Fig. 16 of the paper grown to a radius of 100 sites, scores 0 even though its vapor field is not symmetric.

Typical values, for presets grown to a tip radius of 100 sites (the test suite checks these numbers):

| Preset | Form | Faceting | Thin width | Median width | Boundary dimension | Fill fraction |
| ------- | ------------- | ------------- | ------------- | ------------- | ------------- | ------------- |
| `fig02-sectored-plate` | Sectored plate | 0.92 | 87.5 | 145.3 | 1.01 | 0.97 |
| `fig02-stellar-dendrite` | Stellar dendrite | 0.55 | 11.6 | 24.6 | 1.15 | 0.44 |
| `needle-star` | Six thin needles | 0.79 | 8.8 | 11.9 | 1.19 | 0.23 |
| `wild-fern` | Fern with noise | 0.44 | 5.9 | 16.5 | 1.33 | 0.47 |
| `fern-star` | Dense fern | 0.26 | 2.4 | 12.4 | 1.39 | 0.37 |
| `lace` | Delicate, branching dendrite | 0.43 | 1.3 | 5.7 | 1.39 | 0.19 |

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
