# naturans

Snow crystals grown by physics rather than drawn, rendered as images you can print, share, and grow again.

**For artists and makers.** naturans grows snow crystal designs with a published physical model, so every branch and facet comes from the simulation and no two designs need be alike. It renders them in several looks, as PNG or TIFF images up to print resolution, with transparent backgrounds for tracing or engraving; it also writes outlines for laser cutters and flat and relief parts for 3D printers, after checking whether the process can make the design at that size and, where needed, adjusting it with every change reported ([making things](fabrication.md)). Send someone an image, or come back to it in a year: the file alone holds the recipe, so the same crystal and image can be made again exactly. All of this works without code in naturans studio, an app that runs in your web browser: [install naturans](install.md), then follow [the studio tutorial](tutorials/studio.md). To work in Python, start with [the first tutorial](tutorials/first-snowflake.md), then make [a printed ornament](tutorials/ornament.md) and [explore designs](tutorials/exploring.md).

**For scientists.** naturans implements the lattice model of planar snow crystal growth by Gravner and Griffeath, with exactly symmetric growth when there is no noise, reproducible noise when there is, and tests that check the implementation against the update rule. [The model page](model.md) states what is simulated, how it is verified, and its limits.

```{toctree}
:maxdepth: 2

install
tutorials/studio
tutorials/first-snowflake
tutorials/ornament
tutorials/exploring
model
rendering
exploration
fabrication
api
```
