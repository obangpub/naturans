# naturans

Pattern-forming physics for art and fabrication.

naturans grows structures with published models of physical pattern formation and turns them into images and, eventually, files for laser cutters and 3D printers. The first model is the mesoscopic lattice model of planar snow crystal growth by Gravner and Griffeath (Physica D 237, 385–404, 2008; https://doi.org/10.1016/j.physd.2007.09.008).

This is early work. The simulation, the renderer, and the gallery tools run, but the interfaces will change.

## Running from source

```bash
uv sync
uv run pytest
uv run naturans presets                   # the published parameter sets, as starting points
uv run naturans explore gallery --presets --stop-radius 120
uv run naturans quicklook gallery/crystals/fig02-stellar-dendrite.npz look.png
uv run naturans settings look.toml        # every render setting, ready to edit
uv run naturans render gallery/crystals/fig02-stellar-dendrite.npz crystal.png --settings look.toml
uv run naturans provenance crystal.png     # the record embedded in the image
```

## License

BSD 3-Clause (see `LICENSE`). The fonts in `src/naturans/fonts`, Cormorant Garamond and EB Garamond, are under the SIL Open Font License 1.1, with the license texts alongside them.
