# Snow crystal growth model

naturans grows planar snow crystals with the lattice model of Gravner and Griffeath [1]. Water vapor diffuses toward the crystal, collects in a thin boundary layer at its edge, and freezes onto the ice at a rate that depends on the local shape of the edge. Diffusion favors whatever sticks out, because tips reach farther into the vapor, and so drives branching; the shape-dependent freezing favors flat faces, and so drives faceting. The balance between the two, set by a handful of parameters, decides whether a crystal grows as a hexagonal plate, a star, or a fern. No branch, facet, or ridge is drawn: each one comes from the update rule below, applied thousands of times to a single frozen site.

## How far to trust it

- **What the model reproduces.** Its authors report that, as the parameters vary, it reproduces the basic features of most observed kinds of planar snow crystal [1]. That comparison was made by eye, against photographs.
- **What naturans checks.** The tests show that the code carries out the update rule exactly: mass is conserved where it should be, deterministic crystals are exactly symmetric, and stored reference crystals regrow bit for bit on Linux, macOS, and Windows. They do not show that the rule matches real snow, and naturans has not compared its crystals with the figures of the paper.
- **What it cannot do.** The model is two-dimensional, its parameters are not derived from temperature and humidity, and its rule for thin-edge growth is, in its authors' words, the most speculative part of it [1]. The [limitations](#limitations) say more.

## Physical picture

The plane is tiled by hexagonal cells, each standing for a patch of ice or air about 5 μm across that holds many millions of water molecules [1]. The rules therefore describe the averaged behavior of these patches, not of molecules; the authors call the model mesoscopic for this reason. One lattice site sits at the center of each cell, and its six nearest neighbors lie along the three lattice axes, which correspond to the *a* axes of the basal plane of hexagonal ice (ice I<sub>h</sub>). The lattice supplies the sixfold symmetry of attachment but not the shape of the crystal: the same lattice produces anything from a compact plate to a fern.

Each site *x* has a marker *a*(*x*), 1 if the site belongs to the crystal and 0 otherwise, and three masses:

| Symbol | Name | What it holds |
| ------- | ------------- | ------------- |
| *d*(*x*) | diffusive mass | water vapor |
| *b*(*x*) | boundary mass | mass waiting at the crystal edge to attach, which the authors interpret as a quasi-liquid layer |
| *c*(*x*) | crystal mass | ice |

A boundary site is a site outside the crystal with at least one neighbor in it. Boundary sites hold the boundary mass, and also a little crystal mass: ice frozen directly from the vapor at that site (step 2 below), which becomes part of the crystal when the site attaches. The authors estimate that one step corresponds to a few hundredths of a second [1], so a crystal grown in 10 000 steps would correspond to a few minutes of growth. The cell size and the step time are their order-of-magnitude estimates, not a calibration; the [limitations](#limitations) explain why.

## Update rule

At the start, the central site is frozen with crystal mass 1, and every other site holds vapor ρ. Each step applies the operations below in order. *N*<sub>*x*</sub> denotes the site *x* together with its six neighbors, and *n*(*x*) the number of neighbors of *x* that belong to the crystal.

1. **Diffusion.** Outside the crystal, the vapor is replaced by its average over *N*<sub>*x*</sub>:

   $$d'(x) = \frac{1}{7} \sum_{y \in N_x} d(y).$$

   A neighbor inside the crystal contributes *d*(*x*) in place of its own value. The crystal surface therefore reflects vapor, which reaches the crystal only by attaching.

2. **Freezing.** At each boundary site, a fraction κ of the vapor freezes directly to ice and the rest joins the boundary mass: *b* ← *b* + (1 − κ)*d*, *c* ← *c* + κ*d*, *d* ← 0.

3. **Attachment.** A boundary site joins the crystal if
   - *n* = 1 or 2 (a tip or a flat stretch of edge) and *b* ≥ β;
   - *n* = 3 (a concave corner) and either *b* ≥ 1, or *b* ≥ α while the vapor of the six neighbors, after freezing, sums to less than θ (boundary and crystal sites hold no vapor at that point, so only the open sites nearby count);
   - *n* ≥ 4.

   On attachment, the boundary mass becomes ice: *c* ← *c* + *b*, *b* ← 0. Attachment is permanent.

4. **Return to vapor.** At each boundary site that did not attach, a fraction μ of the boundary mass and a fraction γ of the ice frozen there return to vapor. The authors call this step melting. It acts only on sites outside the crystal: nothing ever leaves a site that has attached.

5. **Noise.** If σ > 0, each vapor value is multiplied by 1 + σ or 1 − σ with equal probability.

**Why flat faces form.** In the authors' interpretation, the thresholds encode the anisotropy of ice growth [1]. Because β > 1 in every published parameter set (the code requires only β > 0), a site on a tip or a flat face needs more boundary mass to attach than a site in a concave corner. A flat face therefore advances slowly and one row at a time: once a single site on it reaches β, its neighbors along the face have three crystal neighbors, need only a boundary mass of 1, and fill in sideways. A tip faces the same threshold but sits farther out in the vapor, collects mass faster, and outruns the faces. A large β makes faces slow relative to tips and gives plates; a β close to 1 gives ferns.

**The knife-edge rule.** Observed crystals suggest that a sufficiently thin edge of ice suddenly grows faster and needs very little vapor to spread, an effect Libbrecht calls the knife-edge instability [1]. The model has no thickness to make an edge thin, so the rule with α and θ stands in for it: a concave corner where the nearby vapor has fallen below θ fills with a boundary mass of only α. Less vapor nearby thus makes attachment easier, the opposite of every other rule, which is how thin plates come to spread between the ridges late in growth. The authors describe the rule as implementing a growth rate that does not rise steadily with vapor density, call it a two-dimensional stand-in for a three-dimensional effect, and consider it the most speculative part of the model [1].

**What is conserved.** Without noise, without vapor drift or scheduled changes of the vapor (see [Changing environment](#changing-environment)), and with the default closed edge, the update conserves the total mass *b* + *c* + *d* summed over the domain. It also preserves the full symmetry of the lattice: without noise, the set of crystal sites is exactly invariant under rotation by 60° and reflection across a lattice axis.

## Parameters

Each parameter is set in the `[model.parameters]` table of a recipe under the name in the second column. The ranges are those of the 28 published presets, one for each crystal in the published figures that grows from a single frozen site [1]. The fourth column summarizes the authors' description of each parameter's effect [1], illustrated by the single-parameter sweeps of their Figs. 9 to 12. For those sweeps the paper gives the range of the swept parameter but not every value, and some preset values are naturans' choices; each such preset says so in its note.

| Symbol | Recipe entry | Role | Raising it tends to | Range in the published presets |
| ------- | ------------- | ------------- | ------------- | ------------- |
| ρ | `rho` | Starting vapor per site (see below) | Grow faster, from plates through sectored plates to dendrites | 0.35 to 0.8 |
| β | `beta` | Boundary mass needed to attach at tips and flat faces | Delay branching, enlarge the central plate, sharpen faceted tips, and reduce side branching, from fern to sectored plate | 1.06 to 3.2 |
| α | `alpha` | Boundary mass needed by the knife-edge rule | Move late thin growth from the concavities between ridges to the sides of the ridges | 0 to 0.6 |
| θ | `theta` | Vapor level below which the knife-edge rule applies | Shorten the delay before thin growth spreads off the ridges | 0 to 0.112 |
| κ | `kappa` | Fraction of arriving vapor that freezes directly | First add side branches, then remove them | 0 to 0.15 |
| μ | `mu` | Fraction of the boundary mass that returns to vapor each step | Facet the crystal, from delicate stellar dendrite toward stellar plate | 0 to 0.14 |
| γ | `gamma` | Fraction of a boundary site's ice that returns to vapor each step | The same as μ, much more weakly | 0 to 0.01 |
| σ | `sigma` | Size of the random perturbation of the vapor | Make the arms differ from one another | 0 to 5 × 10<sup>−5</sup> |

The vapor density ρ plays the role of supersaturation, but what it fixes depends on the edge of the domain. With the default closed edge, ρ is the vapor every site starts with, and so the whole supply: the vapor far from the crystal falls as the crystal grows, and growth slows once the supply runs low. With a reservoir edge, the vapor just outside the domain is held at ρ.

The remaining entries set the run itself. `model.seed` selects the pattern of the noise, so it changes the crystal only when σ > 0. In `[model.numerics]`, `domain_radius` is the radius of the hexagonal domain in sites, `stop_radius` the tip radius (the distance from the center to the farthest crystal site) at which growth stops, `max_steps` a limit on the number of steps, and `boundary` the kind of domain edge.

### Changing environment

Two extensions describe a crystal whose surroundings change as it falls [1]. A vapor drift (`vapor_drift` in `[model.parameters]`) multiplies the vapor field by 1 + drift at every step, which represents air that grows steadily more or less saturated. A schedule of changes (`[[model.schedule]]` tables) acts at chosen steps: each change can multiply the vapor field once (`vapor_factor`), replace the drift (`vapor_drift`), and replace any of β, α, θ, κ, μ, and γ from that step on. A change lists only what it changes, and earlier changes stay in force.

### Recipe

A recipe holds everything needed to grow a crystal and render it, and `naturans grow recipe.toml` grows it:

```toml
name = "stellar-dendrite"

[model]
id = "snowcrystal.gravner-griffeath"
version = "1"
seed = 0

[model.parameters]
rho = 0.64
beta = 1.6
alpha = 0.21
theta = 0.0205
kappa = 0.07
mu = 0.015
gamma = 0.00005

[model.numerics]
domain_radius = 180
stop_radius = 120
max_steps = 20000
```

`naturans presets` lists the presets, `naturans preset <id> recipe.toml` writes one as a recipe to edit, and [exploring designs](exploration.md) describes them. Recipes can also be JSON, and they can carry a `[render]` section with the look ([rendering](rendering.md)). The model version changes whenever the same recipe would grow a different crystal, and a recipe made with another version is rejected rather than grown differently. Files in the older layout, with `[vapor]`, `[kinetics]`, `[noise]`, and `[lattice]` tables, are still read.

## Choice of model

Planar snow crystals grow where the six prism faces of ice advance much faster than its two basal faces, which the paper places just below freezing and between about −10 °C and −20 °C [1]. Their form comes from the competition described at the top of this page: diffusion-limited growth favors protrusions, the branching instability first analyzed by Mullins and Sekerka [8], and the slower attachment of molecules to flat faces favors facets [6, 7]. A useful model has to contain both effects and the sixfold symmetry of ice, and it has to grow a crystal several hundred sites across in seconds to minutes on a laptop.

| Model | Vapor diffusion | Attachment | Character |
| ------- | ------------- | ------------- | ------------- |
| Reiter cellular model [2] | Discrete diffusion on a hexagonal lattice | One constant threshold | Fast and dendritic, but with a constant threshold the crystals do not facet, and the forms depend sensitively on the two parameters [1] |
| Phase-field and sharp-interface (Stefan problem) models [3, 4] | Continuum diffusion equation | Anisotropic surface energy and kinetic coefficient | Closest to the macroscopic equations; resolving side branches over a whole crystal needs fine grids and long runs |
| Gravner and Griffeath lattice model [1] | Discrete diffusion on a hexagonal lattice | Thresholds that depend on the number of crystal neighbors, plus a boundary layer | Grows ridges, side branches, faceted tips, sectored plates, and fern-like dendrites |

The Gravner and Griffeath model refines Reiter's model in two ways: the single attachment threshold becomes a set of thresholds that depend on the local shape, and vapor passes through a boundary layer before it becomes ice. A three-dimensional version exists [5]. Planar crystals are thin plates, however, and the two-dimensional model is faster and simpler to render, so naturans uses it.

## Numerical implementation

The simulation is in `src/naturans/simulation.py` and is compiled with Numba.

- **Lattice storage.** Site (*i*, *j*) of the triangular lattice is stored at element (*i*, *j*) of a square array, in axial coordinates. Its Cartesian position is (*i* − *j*/2, *j*√3/2) bond lengths from the array origin, and its six neighbor offsets are (±1, 0), (0, ±1), and ±(1, 1).
- **Domain.** The paper's simulations ran on a square grid with periodic edges [1]. naturans instead runs in a hexagon of sites centered on the frozen site, whose edge by default reflects vapor, so the domain is closed and conserves mass; a reservoir edge (`boundary = "reservoir"`) instead holds the vapor just outside the domain at ρ. Gravner and Griffeath recommend a domain 50 % larger than the final crystal for fast-growing dendrites and at least twice as large for slow-growing stellar plates [1]. The presets use a domain radius 1.5 times the stop radius, except `petals`, which in a domain that size runs short of vapor and stalls, and so uses a domain about 2.1 times its stop radius. In a closed domain the size of the domain changes the crystal, because it sets the total supply of vapor.
- **Exact symmetry.** Floating-point addition is not associative, so a fixed summation order would break the sixfold symmetry at the level of rounding error, and the deterministic dynamics would amplify that error into visible asymmetry. The seven-term sums are therefore formed in an order that every lattice symmetry preserves: opposite neighbors are paired first, and the three pair sums are added smallest first. As a result, any difference between the arms of a crystal comes from the noise, not from rounding.
- **Reproducible noise.** The random sign in the noise step is a hash of the seed, the step number, and the site index, computed with the SplitMix64 mixing function, not drawn from a sequential generator. The result is therefore the same for any number of threads and however the run is split into chunks.
- **Parallel update.** Diffusion and noise run over the rows of the domain in parallel. Freezing, attachment, and the return to vapor visit only the hexagon that encloses the current crystal. All boundary sites decide in parallel whether to attach, and the attachments are then applied one at a time, because each one changes the neighbor counts of adjacent rows.
- **Stopping.** Growth stops when the farthest crystal site reaches the stop radius, or after the maximum number of steps.

On an Intel Core i5-1135G7 laptop processor (4 cores, 8 threads), with Python 3.14.6 and Numba 0.68.1, the first compilation excluded and the cache off, the published stellar dendrite grows to a tip radius of 120 sites in 0.6 s and to 300 sites in 9.3 s (7903 steps), and the published sectored plate grows to 120 sites in 2.7 s.

## Verification

The test suite in `tests/` checks that the code carries out the update rule, through properties that a wrong implementation would fail:

- the first step reproduces the masses worked out by hand from the update rule;
- a closed domain without noise or vapor changes conserves total mass to a relative error below 10<sup>−11</sup> while a test crystal grows to a tip radius of 40 sites;
- a crystal grown without noise is invariant, bit for bit, under rotation by 60° and reflection across a lattice axis, for both kinds of domain edge;
- the same seed reproduces a noisy crystal exactly, a different seed changes it, and the result does not depend on the number of threads or, with or without noise, on how the run is split into chunks;
- vapor drift and scheduled changes act at the stated rate and step;
- three presets, grown to a tip radius of 60 sites, reproduce stored reference crystals bit for bit on Linux, macOS, and Windows, with Python 3.12, 3.13, and 3.14.

These tests show that naturans implements the rule as written. Whether the rule resembles real snow is the claim of its authors [1]; nothing in this package tests it, and naturans has not compared its crystals with the published figures.

## Limitations

- **Two dimensions.** The model grows the outline of a plate. Thickness enters only through the crystal mass per site. The authors explain why ridges hold more of it: a tip needs more boundary mass to attach than a concavity, so the sites along a ridge take up more mass before they attach. What they do not fully understand is why the result resembles the thickness of real crystals as closely as it does [1]. Three-dimensional features such as double plates, hollows, and bubbles are outside the model.
- **Mesoscopic parameters.** The parameters are rates and thresholds for cells about 5 μm across. They are not derived from temperature and supersaturation and are not independent of each other, so the model does not predict which form grows at a given temperature and humidity; values are chosen for the form they produce. The same holds for ρ.
- **The boundary layer is bookkeeping.** The boundary mass stands for the quasi-liquid layer on ice in the authors' interpretation, but none of that layer's physics is simulated.
- **Knife-edge rule.** The rule with α and θ is a two-dimensional stand-in for a three-dimensional effect, and its authors call it the most speculative part of the model [1].
- **No sublimation of the crystal.** The model assumes that melting and sublimation of the crystal itself are negligible [1]. Attachment is permanent, so the rounding of tips seen in crystals that have fallen through dry air does not occur.
- **Lattice scale.** At the scale of a single site, edges follow the lattice, and features one or two sites wide are at the resolution of the model; they should not be read as resolved physical structure.
- **Noise.** A single multiplicative perturbation of the vapor field stands in for all residual fluctuations of the growth environment.

## References

1. J. Gravner and D. Griffeath, "Modeling snow crystal growth II: A mesoscopic lattice map with plausible dynamics," *Physica D* **237**, 385–404 (2008). https://doi.org/10.1016/j.physd.2007.09.008
2. C. A. Reiter, "A local cellular model for snow crystal growth," *Chaos, Solitons & Fractals* **23**, 1111–1119 (2005). https://doi.org/10.1016/S0960-0779(04)00374-1
3. R. Kobayashi, "Modeling and numerical simulations of dendritic crystal growth," *Physica D* **63**, 410–423 (1993). https://doi.org/10.1016/0167-2789(93)90120-P
4. J. W. Barrett, H. Garcke, and R. Nürnberg, "Numerical computations of faceted pattern formation in snow crystal growth," *Physical Review E* **86**, 011604 (2012). https://doi.org/10.1103/PhysRevE.86.011604
5. J. Gravner and D. Griffeath, "Modeling snow-crystal growth: A three-dimensional mesoscopic approach," *Physical Review E* **79**, 011601 (2009). https://doi.org/10.1103/PhysRevE.79.011601
6. K. G. Libbrecht, "The physics of snow crystals," *Reports on Progress in Physics* **68**, 855–895 (2005). https://doi.org/10.1088/0034-4885/68/4/R03
7. K. G. Libbrecht, *Snow Crystals*, Princeton University Press (2021). https://doi.org/10.1515/9780691223629
8. W. W. Mullins and R. F. Sekerka, "Morphological stability of a particle growing by diffusion or heat flow," *Journal of Applied Physics* **34**, 323–329 (1963). https://doi.org/10.1063/1.1702607
