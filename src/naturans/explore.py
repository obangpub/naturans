"""Grow sets of candidate crystals and lay them out as a gallery."""

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from naturans.config import GrowthConfig
from naturans.descriptors import Descriptors, Morphology, describe, measure_morphology
from naturans.fabrication import FabricationCheck, Process, check
from naturans.geometry import outline
from naturans.presets import preset_config, presets
from naturans.render import render_quicklook
from naturans.results import FieldResult, save_result
from naturans.simulation import crystal_result, grow_crystal
from naturans.typography import FONT_DIR

LABEL_FONT = FONT_DIR / "EBGaramond-wght.ttf"
# a process and a diameter in mm to check every specimen of a gallery against
Screen = tuple[Process, float]
# a label line, alone or with its color
Line = str | tuple[str, tuple[int, int, int]]
_PASSED_COLOR = (140, 205, 150)
_FAILED_COLOR = (230, 135, 120)

logger = logging.getLogger(__name__)

# parameters that perturbed_candidates varies, each on a log scale
_PERTURBED_PARAMETERS = ("rho", "beta", "alpha", "theta", "kappa", "mu", "gamma")


@dataclass(frozen=True)
class GalleryProgress:
    """Reported after each candidate in a gallery has grown.

    number counts from 1 up to total, and seconds is the time taken to grow and measure it.
    """

    number: int
    total: int
    config: GrowthConfig
    morphology: Morphology
    seconds: float


def preset_candidates(stop_radius: int, max_steps: int, seed: int) -> list[GrowthConfig]:
    """One config for each preset, all at the same size, step limit, and seed."""
    return [preset_config(preset, stop_radius, max_steps, seed) for preset in presets()]


def perturbed_candidates(
    base: GrowthConfig, count: int, spread: float, seed: int
) -> list[GrowthConfig]:
    """Make random neighbors of base, with base itself first.

    Each parameter is multiplied by exp(u * spread), with u drawn uniformly from [-1, 1] for
    each parameter. We perturb beta - 1 instead of beta so beta stays above 1.
    """
    random = np.random.default_rng(seed)
    candidates = [base]
    for index in range(1, count):
        factors = np.exp(random.uniform(-1.0, 1.0, len(_PERTURBED_PARAMETERS)) * spread)
        factor_of = dict(zip(_PERTURBED_PARAMETERS, factors, strict=True))
        kinetics = base.kinetics
        candidates.append(
            base.with_overrides(
                name=f"{base.name}-{index:02d}",
                rho=_rounded(base.rho * factor_of["rho"]),
                beta=_rounded(1.0 + (kinetics.beta - 1.0) * factor_of["beta"]),
                alpha=_rounded(kinetics.alpha * factor_of["alpha"]),
                theta=_rounded(kinetics.theta * factor_of["theta"]),
                kappa=_rounded(min(kinetics.kappa * factor_of["kappa"], 1.0)),
                mu=_rounded(min(kinetics.mu * factor_of["mu"], 1.0)),
                gamma=_rounded(min(kinetics.gamma * factor_of["gamma"], 1.0)),
            )
        )
    return candidates


def _rounded(value: float) -> float:
    """Round to three significant figures so the gallery label is enough to regrow it."""
    return float(f"{value:.3g}")


def grow_gallery(
    candidates: list[GrowthConfig],
    gallery_dir: Path,
    thumbnail_size: int = 420,
    columns: int = 5,
    progress: Callable[[GalleryProgress], None] | None = None,
    screen: Screen | None = None,
) -> Path:
    """Grow every candidate and save the crystals, an index, and a labeled contact sheet.

    Returns the path of the contact sheet. index.json has the recipe of every candidate,
    so any of them can be regrown. If given, progress is called after each candidate, and
    every candidate is checked against screen, a process and a diameter in mm (see
    screen_label).
    """
    crystals_dir = gallery_dir / "crystals"
    crystals_dir.mkdir(parents=True, exist_ok=True)
    thumbnails, labels, index = [], [], []
    for number, config in enumerate(candidates, start=1):
        start = time.perf_counter()
        crystal = grow_crystal(config)
        morphology = measure_morphology(crystal)
        report = GalleryProgress(
            number, len(candidates), config, morphology, time.perf_counter() - start
        )
        logger.info(
            "[%d/%d] %s: %d steps, tip radius %d sites, %.0f s",
            report.number,
            report.total,
            config.name,
            morphology.steps,
            morphology.tip_radius,
            report.seconds,
        )
        if progress is not None:
            progress(report)
        result = crystal_result(crystal)
        save_result(result, crystals_dir / f"{config.name}.npz")
        thumbnails.append(render_quicklook(result, thumbnail_size))
        label: list[Line] = list(_candidate_label(config, morphology))
        entry = {"recipe": dict(result.recipe), "morphology": asdict(morphology)}
        if screen is not None:
            label.append(_screen(result, screen, entry))
        labels.append(label)
        index.append(entry)

    index_text = json.dumps(index, indent=2, ensure_ascii=False) + "\n"
    (gallery_dir / "index.json").write_bytes(index_text.encode("utf-8"))
    sheet_path = gallery_dir / "contact_sheet.png"
    _contact_sheet(thumbnails, labels, columns).save(sheet_path)
    return sheet_path


_SYMBOLS = {
    "rho": "ρ",
    "beta": "β",
    "alpha": "α",
    "theta": "θ",
    "kappa": "κ",
    "mu": "μ",
    "gamma": "γ",
    "sigma": "σ",
    "vapor_drift": "drift",
    "seed": "seed",
    "stop_radius": "radius",
}


def write_specimen_gallery(
    specimens: Sequence[Any],
    gallery_dir: Path,
    columns: int,
    shown: Sequence[str] = (),
    thumbnail_size: int = 420,
    screen: Screen | None = None,
) -> Path:
    """Save specimens as result files with a contact sheet and an index of recipes and measures.

    shown names the parameters to print under each thumbnail, such as the swept ones. Returns
    the path of the contact sheet. index.json holds each specimen's recipe and descriptors,
    and, if screen gives a process and a diameter in mm, its fabrication check (see
    screen_label).
    """
    results_dir = gallery_dir / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    thumbnails, labels, index = [], [], []
    for specimen in specimens:
        descriptors = describe(specimen.result)
        save_result(specimen.result, results_dir / f"{specimen.name}.npz")
        thumbnails.append(render_quicklook(specimen.result, thumbnail_size))
        label: list[Line] = list(_specimen_label(specimen, descriptors, shown))
        entry = {"recipe": dict(specimen.result.recipe), "descriptors": asdict(descriptors)}
        if screen is not None:
            label.append(_screen(specimen.result, screen, entry))
        labels.append(label)
        index.append(entry)
    index_text = json.dumps(index, indent=2, ensure_ascii=False) + "\n"
    (gallery_dir / "index.json").write_bytes(index_text.encode("utf-8"))
    sheet_path = gallery_dir / "contact_sheet.png"
    _contact_sheet(thumbnails, labels, columns).save(sheet_path)
    return sheet_path


def screen_label(result: FabricationCheck) -> str:
    """One short line on whether a process can make a design: the process and size, then
    "can be made", or what stops it: the share that is too narrow, the pieces it would
    break into, the holes that are too small, and whether it is too big for the machine."""
    heading = f"{result.process} at {result.diameter_mm:g} mm: "
    if result.passed:
        return heading + "can be made"
    problems = []
    if result.thin_fraction > 0.0:
        problems.append(f"{100.0 * result.thin_fraction:.1f} % thin")
    if result.pieces > 1:
        problems.append(f"{result.pieces} pieces")
    if result.small_holes:
        problems.append(f"{result.small_holes} small holes")
    if result.fits is False:
        problems.append("too big")
    return heading + ", ".join(problems)


def _screen(result: FieldResult, screen: Screen, entry: dict[str, Any]) -> Line:
    """Check a result for the screen, record the check in its index entry, and label it."""
    process, diameter_mm = screen
    checked = check(outline(result, diameter_mm), process)
    entry["fabrication"] = asdict(checked)
    return screen_label(checked), _PASSED_COLOR if checked.passed else _FAILED_COLOR


def _specimen_label(specimen: Any, descriptors: Descriptors, shown: Sequence[str]) -> list[str]:
    model = specimen.recipe.model
    values = []
    for name in shown:
        if name == "seed":
            value = model.seed
        elif name == "stop_radius":
            value = model.numerics.stop_radius
        else:
            value = getattr(model.parameters, name)
        values.append(f"{_SYMBOLS[name]} {value:g}")
    return [
        specimen.name,
        "  ".join(values),
        f"fill {descriptors.fill_fraction:.2f}  facets {descriptors.faceting:.2f}"
        f"  dimension {descriptors.boundary_dimension:.2f}",
        f"widths {descriptors.thin_width:.1f} / {descriptors.median_width:.1f}"
        f"  arms {descriptors.arm_disagreement:.3f}",
        f"{descriptors.duration} steps",
    ]


def _candidate_label(config: GrowthConfig, morphology: Morphology) -> list[str]:
    kinetics = config.kinetics
    lines = [
        config.name,
        f"ρ {config.rho:g}  β {kinetics.beta:g}  α {kinetics.alpha:g}  θ {kinetics.theta:g}",
        f"κ {kinetics.kappa:g}  μ {kinetics.mu:g}  γ {kinetics.gamma:g}  σ {config.sigma:g}",
        f"{morphology.steps} steps  fill {morphology.fill_fraction:.2f}"
        f"  asym {morphology.asymmetry:.3f}",
    ]
    extras = []
    if config.vapor_drift:
        extras.append(f"drift {config.vapor_drift:g}")
    extras += [f"×{change.vapor_factor:g} at {change.step}" for change in config.changes]
    if extras:
        lines.append("  ".join(extras))
    return lines


def _contact_sheet(
    thumbnails: list[np.ndarray], labels: list[list[Line]], columns: int
) -> Image.Image:
    thumbnail_size = thumbnails[0].shape[0]
    font_size = max(12, thumbnail_size // 24)
    line_height = round(font_size * 1.25)
    label_height = line_height * max(5, *(len(lines) for lines in labels)) + font_size // 2
    margin = font_size
    cell_width = thumbnail_size + margin
    cell_height = thumbnail_size + label_height + margin
    rows = -(-len(thumbnails) // columns)
    background = (6, 9, 18)
    sheet = Image.new(
        "RGB", (columns * cell_width + margin, rows * cell_height + margin), background
    )
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(LABEL_FONT), font_size)
    for position, (thumbnail, lines) in enumerate(zip(thumbnails, labels, strict=True)):
        left = margin + (position % columns) * cell_width
        top = margin + (position // columns) * cell_height
        sheet.paste(Image.fromarray(thumbnail), (left, top))
        for line_number, line in enumerate(lines):
            if isinstance(line, tuple):
                line, color = line
            else:
                color = (232, 226, 205) if line_number == 0 else (150, 160, 180)
            text_top = top + thumbnail_size + font_size // 3 + line_number * line_height
            draw.text((left, text_top), line, font=font, fill=color)
    return sheet
