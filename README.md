# naturans

Pattern-forming physics for art and fabrication.

naturans grows structures with published models of physical pattern formation and turns them into images and files for laser cutters and 3D printers. The first model is the mesoscopic lattice model of planar snow crystal growth by Gravner and Griffeath (Physica D 237, 385–404, 2008; https://doi.org/10.1016/j.physd.2007.09.008).

This is early work, before the first release: everything described here runs, but the interfaces may still change.

## The studio

naturans studio is an app that runs in your web browser, for growing, exploring, rendering, and making things without writing code. With [uv](https://docs.astral.sh/uv/) installed:

```bash
uv tool install "naturans[studio] @ git+https://github.com/obangpub/naturans"
naturans studio
```

[Installing naturans](docs/install.md) has the details for Windows, macOS, and Linux, and [the studio tutorial](docs/tutorials/studio.md) goes from a preset to a print-quality image and an ornament file.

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
uv run naturans cache                     # grown crystals are cached; --clear empties the cache
uv run naturans fit fern-star --process fdm-0.4mm --diameter 90 --output fern.npz
uv run naturans outline fern.npz fern.svg --diameter 90   # for laser cutting
```

## Documentation

For Python, start with [the first tutorial](docs/tutorials/first-snowflake.md), [a printed ornament](docs/tutorials/ornament.md), and [exploring designs](docs/tutorials/exploring.md); [the model](docs/model.md), [rendering](docs/rendering.md), [exploring designs](docs/exploration.md), and [making things](docs/fabrication.md) go deeper. `uv run --group docs sphinx-build docs docs/_build/html` builds the documentation as a website (Python 3.13 or newer).

## From Python

```python
import naturans as nat

flake = nat.grow("lace", seed=3)          # a preset id, a recipe file, or a Recipe
flake.render(size=2048).save("lace.png")  # the image carries its recipe and provenance
again = nat.load("lace.png")              # grows the same crystal again from the image
gallery = nat.explore("fern-star", count=12, seed=1)
swept = nat.sweep("fern-star", {"beta": [1.3, 1.5, 1.7]})
nat.describe(flake.result)                # fill, faceting, branch widths, ...
```

## License

BSD 3-Clause (see `LICENSE`). The fonts in `src/naturans/fonts`, Cormorant Garamond and EB Garamond, are under the SIL Open Font License 1.1, with the license texts alongside them.
