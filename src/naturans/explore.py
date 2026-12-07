"""Grow sets of candidate crystals and lay them out as a gallery."""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from naturans.config import GrowthConfig
from naturans.lattice import NEIGHBOR_OFFSETS, rotate_sixty_degrees
from naturans.published import PUBLISHED_PARAMETER_SETS
from naturans.render import render_quicklook
from naturans.results import save_result
from naturans.simulation import Crystal, crystal_result, grow_crystal
from naturans.typography import FONT_DIR

LABEL_FONT = FONT_DIR / "EBGaramond-wght.ttf"

logger = logging.getLogger(__name__)

# parameters that perturbed_candidates varies, each on a log scale
_PERTURBED_PARAMETERS = ("rho", "beta", "alpha", "theta", "kappa", "mu", "gamma")


@dataclass(frozen=True)
class Morphology:
    """A few numbers that describe the shape of a grown crystal.

    fill_fraction: crystal sites over the sites in the hexagon through the tips
    edge_fraction: crystal sites touching vapor, over all crystal sites
    asymmetry: sites that change under a 60 degree rotation, over all crystal sites
    """

    steps: int
    tip_radius: int
    sites: int
    fill_fraction: float
    edge_fraction: float
    asymmetry: float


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


def measure_morphology(crystal: Crystal) -> Morphology:
    attached = crystal.attached
    sites = int(attached.sum())
    enclosing_hexagon_sites = 3 * crystal.tip_radius * (crystal.tip_radius + 1) + 1
    has_vapor_neighbor = np.zeros_like(attached)
    for di, dj in NEIGHBOR_OFFSETS:
        has_vapor_neighbor |= ~np.roll(attached, (di, dj), axis=(0, 1))
    rotated = rotate_sixty_degrees(attached)
    return Morphology(
        steps=crystal.steps,
        tip_radius=crystal.tip_radius,
        sites=sites,
        fill_fraction=sites / enclosing_hexagon_sites,
        edge_fraction=float((attached & has_vapor_neighbor).sum()) / sites,
        asymmetry=float((attached ^ rotated).sum()) / sites,
    )


def published_candidates(stop_radius: int, max_steps: int, seed: int) -> list[GrowthConfig]:
    """Make one config for each parameter set published by Gravner and Griffeath."""
    return [
        parameter_set.to_growth_config(stop_radius, max_steps, seed=seed)
        for parameter_set in PUBLISHED_PARAMETER_SETS
    ]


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
) -> Path:
    """Grow every candidate and save the crystals, an index, and a labeled contact sheet.

    Returns the path of the contact sheet. index.json has the full config of every candidate,
    so any of them can be regrown. If given, progress is called after each candidate.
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
        labels.append(_candidate_label(config, morphology))
        index.append({"config": config.to_dict(), "morphology": asdict(morphology)})

    index_text = json.dumps(index, indent=2, ensure_ascii=False) + "\n"
    (gallery_dir / "index.json").write_bytes(index_text.encode("utf-8"))
    sheet_path = gallery_dir / "contact_sheet.png"
    _contact_sheet(thumbnails, labels, columns).save(sheet_path)
    return sheet_path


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
    thumbnails: list[np.ndarray], labels: list[list[str]], columns: int
) -> Image.Image:
    thumbnail_size = thumbnails[0].shape[0]
    font_size = max(12, thumbnail_size // 24)
    line_height = round(font_size * 1.25)
    label_height = line_height * 5 + font_size // 2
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
            color = (232, 226, 205) if line_number == 0 else (150, 160, 180)
            text_top = top + thumbnail_size + font_size // 3 + line_number * line_height
            draw.text((left, text_top), line, font=font, fill=color)
    return sheet
