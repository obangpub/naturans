# Snow crystal growth model

naturans grows planar snow crystals with the mesoscopic lattice model of Gravner and Griffeath [1]. Three coupled processes produce the crystal's form: diffusion of water vapor toward the crystal, a thin quasi-liquid layer at its edge, and attachment kinetics that depend on the local shape of that edge. No branch, facet, or ridge is drawn. Each one comes from the update rule below, run for thousands of steps from a single frozen site.

## Choice of model

Planar snow crystals (hexagonal plates, sectored plates, and stellar dendrites) grow between about −10 °C and −20 °C, where the prism facets advance much faster than the basal facets. Their form is set by two competing effects [6, 7]. Diffusion-limited growth favors protrusions, because corners and tips reach farther into the vapor; this is the branching instability first analyzed by Mullins and Sekerka [8]. Anisotropic attachment kinetics favor flat facets, because molecules attach more slowly to a molecularly flat face than to a rough or concave one. A useful model has to contain both effects and the sixfold symmetry of ice, and it has to grow a crystal several hundred sites across in seconds to minutes on a laptop.

| Model | Vapor diffusion | Attachment kinetics | Suitability |
| ------- | ------------- | ------------- | ------------- |
| Reiter cellular model [2] | Discrete diffusion on a hexagonal lattice | One constant threshold | Fast and dendritic, but with constant attachment the crystals do not facet, and the forms depend sensitively on the two parameters [1] |
| Phase-field and sharp-interface (Stefan problem) models [3, 4] | Continuum diffusion equation | Anisotropic surface energy and kinetic coefficient | Closest to the macroscopic equations; resolving side branches over a whole crystal needs fine grids and long runs, and strongly faceted ice kinetics are hard to represent |
| Gravner and Griffeath lattice model [1] | Discrete diffusion on a hexagonal lattice | Thresholds that depend on the number of attached neighbors, plus a boundary layer | Grows ridges, side branches, faceted tips, sectored plates, and fern-like dendrites; on a laptop, a dendrite 120 sites in radius grows in about 0.5 s and a sectored plate of the same size in about 4 s |

The Gravner and Griffeath model refines Reiter's model in two ways: the single attachment threshold becomes a set of thresholds that depend on the local geometry, and vapor passes through a boundary layer before it becomes ice. Its authors report that, as the parameters vary, the model reproduces the basic features of most observed varieties of planar snow crystals [1]. A three-dimensional version exists [5]. Planar crystals are thin plates, however, and the two-dimensional model is faster and simpler to render, so naturans uses it.

## Physical picture

The plane is tiled by hexagonal cells, each about 5 μm across, with one lattice site at the center of each cell [1]. The six nearest neighbors of a site lie along the three lattice axes, which correspond to the *a* axes of the basal plane of hexagonal ice (ice I<sub>h</sub>). The lattice supplies the sixfold anisotropy of attachment but not the shape of the crystal: the same lattice produces anything from a compact plate to a fern.

Each site *x* carries an attachment flag *a*(*x*) and three masses:

| Symbol | Field | Physical meaning |
| ------- | ------------- | ------------- |
| *d*(*x*) | diffusive mass | water vapor |
| *b*(*x*) | boundary mass | quasi-liquid layer at the crystal edge |
| *c*(*x*) | crystal mass | ice |

A site with *a* = 1 belongs to the crystal. A boundary site is a site outside the crystal with at least one neighbor in the crystal; only boundary sites carry boundary mass or unattached crystal mass. The authors take one step to represent a few hundredths of a second [1], so a crystal grown in 10 000 steps represents a few minutes of growth.

## Update rule

At the start, the central site is frozen with crystal mass 1, and every other site holds vapor ρ. Each step applies the operations below in order. *N*<sub>*x*</sub> denotes the site *x* together with its six neighbors, and *n*(*x*) the number of neighbors of *x* that belong to the crystal.

1. **Diffusion.** Outside the crystal, the vapor is replaced by its average over *N*<sub>*x*</sub>:

   $$d'(x) = \frac{1}{7} \sum_{y \in N_x} d(y).$$

   A neighbor inside the crystal contributes *d*(*x*) in place of its own value. The crystal surface therefore reflects vapor, which reaches the crystal only by attaching.

2. **Freezing.** At each boundary site, a fraction κ of the vapor freezes directly to ice and the rest joins the quasi-liquid layer: *b* ← *b* + (1 − κ)*d*, *c* ← *c* + κ*d*, *d* ← 0.

3. **Attachment.** A boundary site joins the crystal if
   - *n* = 1 or 2 (a tip or a flat stretch of edge) and *b* ≥ β;
   - *n* = 3 (a concave corner) and either *b* ≥ 1, or *b* ≥ α while the vapor summed over *N*<sub>*x*</sub> is below θ;
   - *n* ≥ 4.

   On attachment, the quasi-liquid becomes ice: *c* ← *c* + *b*, *b* ← 0. Attachment is permanent.

4. **Melting.** At each boundary site that did not attach, a fraction μ of the quasi-liquid and a fraction γ of the unattached ice return to vapor.

5. **Noise.** Each vapor value is multiplied by 1 + σ or 1 − σ with equal probability.

The attachment thresholds encode the anisotropic kinetics. Because β > 1, a tip or a flat edge needs more quasi-liquid to attach than a concave corner does, which is the lattice counterpart of slower growth on molecularly flat facets. The rule with α and θ implements the knife-edge instability: once the vapor near a concave corner falls below θ, the corner fills with only α of quasi-liquid, which lets thin plates spread between the ridges late in growth [1]. Gravner and Griffeath call this rule the most speculative aspect of the model.

Without noise, the update conserves the total mass *b* + *c* + *d* summed over a closed domain, and it preserves the full symmetry of the hexagonal lattice. A crystal grown without noise is exactly invariant under rotation by 60° and reflection across a lattice axis.

## Parameters

Each parameter is set in the `[model.parameters]` table of a recipe under the name in the second column. The ranges are those of the 28 published presets, one for each crystal in the published figures that grows from a single seed [1]. Eight more presets, curated for naturans, are variations of these chosen for forms the published ones do not show; each names the preset it varies. `naturans presets` lists them, `naturans preset <id> recipe.toml` writes one as a recipe to edit, and `naturans explore <dir> --presets` grows them all.

| Symbol | Recipe entry | Role | Range in the published presets |
| ------- | ------------- | ------------- | ------------- |
| ρ | `rho` | Vapor density far from the crystal; plays the role of supersaturation | 0.35 to 0.8 |
| β | `beta` | Attachment threshold at tips and flat edges; sets the attachment anisotropy | 1.06 to 3.2 |
| α | `alpha` | Threshold of the knife-edge rule | 0 to 0.6 |
| θ | `theta` | Vapor level below which the knife-edge rule applies | 0 to 0.112 |
| κ | `kappa` | Fraction of arriving vapor that freezes directly | 0 to 0.15 |
| μ | `mu` | Melting rate of the quasi-liquid layer | 0 to 0.14 |
| γ | `gamma` | Melting rate of unattached ice | 0 to 0.01 |
| σ | `sigma` | Amplitude of the random vapor perturbation | 0 to 5 × 10<sup>−5</sup> |

The single-parameter sweeps among the presets show how the main parameters act. Raising ρ from 0.40 to 0.50 moves the crystal from a plate through a sectored plate to a dendrite. Raising β from 1.9 to 2.7 moves it from a fern through a dendrite to a sectored plate. Raising μ from 0.04 to 0.08 moves it from a delicate stellar dendrite to a stellar plate. Raising κ from 0.003 to 0.03 adds side branches.

The remaining entries set the run itself. `model.seed` selects the noise pattern. In `[model.numerics]`, `domain_radius` is the radius of the hexagonal domain in sites, `stop_radius` the tip radius at which growth stops, `max_steps` a limit on the number of steps, and `boundary` the kind of domain edge.

### Changing environment

Two extensions describe a crystal whose surroundings change as it falls. A vapor drift (`vapor_drift` in `[model.parameters]`) multiplies the vapor field by 1 + drift at every step, which represents air that grows steadily more or less saturated. A schedule of changes (`[[model.schedule]]` tables) acts at chosen steps: each change can multiply the vapor field once (`vapor_factor`), replace the drift (`vapor_drift`), and replace any of β, α, θ, κ, μ, and γ from that step on. A change lists only what it changes, and earlier changes stay in force.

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

Recipes can also be JSON, and they can carry a `[render]` section with the look ([rendering.md](rendering.md)). The model version changes whenever the same recipe would grow a different crystal, and a recipe made with another version is rejected rather than silently grown differently. Files in the older layout, with `[vapor]`, `[kinetics]`, `[noise]`, and `[lattice]` tables, are still read.

## Numerical implementation

The simulation is in `src/naturans/simulation.py` and is compiled with Numba.

- **Lattice storage.** Site (*i*, *j*) of the triangular lattice is stored at element (*i*, *j*) of a square array, in axial coordinates. Its Cartesian position is (*i* − *j*/2, *j*√3/2) bond lengths from the array origin, and its six neighbor offsets are (±1, 0), (0, ±1), and ±(1, 1).
- **Domain.** The simulation runs in a hexagon of sites centered on the seed. By default the edge of the hexagon reflects vapor, so the domain is closed and conserves mass. A reservoir edge (`boundary = "reservoir"` in `[model.numerics]`) instead holds the vapor just outside the domain at ρ. Gravner and Griffeath recommend a domain 50 % larger than the final crystal for fast-growing dendrites and at least twice as large for slow-growing stellar plates [1]; the presets use a domain radius 1.5 times the stop radius. Most presets grow to a tip radius of 200 sites, close to the 400 to 600 sites across that the authors give for a typical simulated crystal [1]; the notes of the others give their sizes and why: one grows larger so that its scheduled vapor drop happens, one slow plate grows to 180 sites, and one stops at its step limit.
- **Exact symmetry.** Floating-point addition is not associative, so a fixed summation order would break the sixfold symmetry at the level of rounding error, and the deterministic dynamics would amplify that error into visible asymmetry. The seven-term sums are therefore formed in an order that every lattice symmetry preserves: opposite neighbors are paired first, and the three pair sums are added smallest first. Any asymmetry in a crystal comes from the noise alone.
- **Reproducible noise.** The random sign in the noise step is a hash of the seed, the step number, and the site index, computed with the SplitMix64 mixing function, not drawn from a sequential generator. The result is therefore the same for any number of threads, and a recipe with its seed reproduces a crystal bit for bit.
- **Parallel update.** Diffusion and noise run over the rows of the domain in parallel. Freezing, attachment, and melting visit only the hexagon that encloses the current crystal. The decision to attach is made in parallel, and the attachments are then applied serially, because each one updates the neighbor counts of adjacent rows.
- **Stopping.** Growth stops when the farthest attached site reaches the stop radius, or after the maximum number of steps.

On an 8-thread laptop processor, the published stellar dendrite grows to a tip radius of 300 sites in a domain of radius 450 sites in 7903 steps and 15.7 s, about 500 steps per second.

## Verification

The test suite in `tests/` checks the implementation against properties that a wrong implementation would fail:

- the first step reproduces the masses worked out by hand from the update rule;
- a closed domain without noise conserves total mass; the test requires a relative error below 10<sup>−11</sup>, and the measured error over the 899 steps in which the test crystal grows to a tip radius of 40 sites is 4 × 10<sup>−16</sup>;
- a crystal grown without noise is invariant, bit for bit, under rotation by 60° and reflection across a lattice axis, for both kinds of domain edge;
- the same seed reproduces a noisy crystal exactly, a different seed changes it, and the result does not depend on the number of threads or on how the run is split into chunks;
- vapor drift and scheduled changes act at the stated rate and step;
- three presets, grown to a tip radius of 60 sites, reproduce stored reference crystals bit for bit on Linux, macOS, and Windows.

## Limitations

- **Two dimensions.** The model grows the outline of a plate. Thickness enters only through the crystal mass per site, which is larger where attachment was harder, along ridges and rims. Gravner and Griffeath note that crystal mass emulates the thickness of real crystals well, for reasons they do not fully understand [1]. Three-dimensional features such as double plates, hollows, and bubbles are outside the model.
- **Mesoscopic parameters.** The kinetic parameters are rates and thresholds at the scale of a 5 μm cell. They are not derived from temperature and supersaturation and are not independent of each other, so the model does not predict which form grows at a given temperature and humidity; parameter values are chosen for the form they produce. The same holds for ρ, which plays the role of supersaturation.
- **Knife-edge rule.** The rule with α and θ is a two-dimensional stand-in for a three-dimensional effect, the faster growth of a very thin edge, and its authors call it the most speculative part of the model [1].
- **No sublimation.** The model assumes that melting and sublimation of the crystal are negligible [1]. Attachment is permanent, so the rounding of tips seen in crystals that have fallen through dry air does not occur.
- **Lattice scale.** At the scale of a single site, edges follow the lattice. Features one or two sites wide are discretization, not physics.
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
