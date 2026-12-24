# Installing naturans

naturans installs with [uv](https://docs.astral.sh/uv/), which also fetches a suitable Python, so nothing else needs to be installed first. It runs on Windows, macOS, and Linux.

## 1. Install uv

Install uv with your system's package manager, which checks what it downloads:

| System | Command |
| ------- | ------------- |
| Windows | `winget install --id=astral-sh.uv -e` |
| macOS, with Homebrew | `brew install uv` |
| Linux, with Homebrew | `brew install uv` |
| Linux, otherwise | `pipx install uv`, after installing pipx from your distribution's packages (for example `sudo apt install pipx` on Debian and Ubuntu) |

Then open a new terminal, so that it finds the `uv` command.

## 2. Install naturans with the studio

```bash
uv tool install "naturans[studio]"
```

This installs naturans and the studio in an environment of their own, about 420 MB in all, and puts the `naturans` command on your path. If uv warns that its tool folder is not on your path, run `uv tool update-shell` and open a new terminal.

Until the first release is published on PyPI, install it from the repository instead, which also needs [git](https://git-scm.com/):

```bash
uv tool install "naturans[studio] @ git+https://github.com/obangpub/naturans"
```

## 3. Open the studio

```bash
naturans studio
```

The studio opens in your web browser at `http://127.0.0.1:8765`. It runs on your computer only: other computers on the network cannot open it. To close it, close the browser tab and press Ctrl+C in the terminal. The [studio tutorial](tutorials/studio.md) goes from a preset to a finished image and an ornament file.

The first crystal after installing takes a few seconds longer, while the simulation is compiled for your processor; later ones start at once.

## Updating and removing

```bash
uv tool upgrade naturans
uv tool uninstall naturans
```

## Using naturans from Python

To use naturans in your own Python project, add it to the project instead (from the repository, until the first release, as above):

```bash
uv add naturans
```

The [first tutorial](tutorials/first-snowflake.md) starts from there. To work on naturans itself, clone the repository and run `uv sync` in it.

## How fast it is

On a laptop with an 11th-generation Intel Core i5-1135G7 (four cores, eight threads) and 16 GB of memory:

| Task | Time |
| ------- | ------------- |
| Grow a crystal to a tip radius of 300 sites | 4.5 to 16 s, by preset |
| Render it at 4096 pixels | 15 s |
| Save that render as an 8-bit or 16-bit PNG | 3 to 4 s |
| A studio gallery of 12 crystals | 13 s |

`uv run pytest benchmarks` in a copy of the repository measures the same tasks on your machine.
