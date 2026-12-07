# naturans

Snow crystals grown by physics rather than drawn, rendered as images you can print, share, and grow again.

**For artists and makers.** naturans grows snow crystal designs with a published physical model, so every branch and facet comes from the simulation and no two designs need be alike. It renders them in several looks, as PNG or TIFF images up to print resolution, with transparent backgrounds for tracing or engraving; outlines for laser cutters, with a check of whether a process can make a design at a given size, are in place, and files for 3D printers are planned ([making things](fabrication.md)). Send someone an image, or come back to it in a year: the file alone holds the recipe, so the same crystal and image can be made again exactly. Start with [the first tutorial](tutorials/first-snowflake.md).

**For scientists.** naturans implements the lattice model of planar snow crystal growth by Gravner and Griffeath, with exactly symmetric growth when there is no noise, reproducible noise when there is, and tests that check the implementation against the update rule. [The model page](model.md) states what is simulated, how it is verified, and its limits.

```{toctree}
:maxdepth: 2

tutorials/first-snowflake
model
rendering
exploration
fabrication
api
```
