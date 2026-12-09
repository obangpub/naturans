"""Mesoscopic lattice model of planar snow crystal growth (Gravner and Griffeath, 2008).

Each site has an attachment flag and three masses: vapor (diffusive mass), quasi-liquid
(boundary mass), and ice (crystal mass). Each step does, in order, vapor diffusion,
freezing at the crystal boundary, attachment, melting, and optionally a random
perturbation of the vapor.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numba import njit, prange

from naturans.config import MODEL_ID, MODEL_VERSION, GrowthConfig, growth_config_from_dict
from naturans.lattice import array_size, hex_distance, hexagon_mask, row_span
from naturans.provenance import provenance_record
from naturans.recipe import recipe_from_growth_config, recipe_to_dict
from naturans.results import FieldInfo, FieldResult, HexagonalLattice, Role

# chunks of growth steps are sized to take about this long, so progress is reported often
# and growth can be stopped promptly
CHUNK_SECONDS = 0.1
FIRST_CHUNK_STEPS = 50
MIN_CHUNK_STEPS = 10
MAX_CHUNK_STEPS = 20000

# marks crystal sites in the attached-neighbor count array
ATTACHED = -1

_GOLDEN_GAMMA = np.uint64(0x9E3779B97F4A7C15)
_MIX_1 = np.uint64(0xBF58476D1CE4E5B9)
_MIX_2 = np.uint64(0x94D049BB133111EB)
_SHIFT_30 = np.uint64(30)
_SHIFT_27 = np.uint64(27)
_SHIFT_31 = np.uint64(31)
_ONE = np.uint64(1)


@dataclass(frozen=True)
class Crystal:
    """A grown crystal and the fields around it, on the array layout from lattice.py.

    attached: crystal sites
    crystal_mass: ice per site, higher where attaching was harder (ridges, rims)
    attach_step: step when each site attached, -1 outside the crystal
    vapor: vapor per site at the end of growth
    boundary_mass: quasi-liquid per site at the end of growth
    provenance: how the crystal was grown (None for files saved without a record)
    """

    config: GrowthConfig
    attached: np.ndarray
    crystal_mass: np.ndarray
    attach_step: np.ndarray
    vapor: np.ndarray
    boundary_mass: np.ndarray
    steps: int
    tip_radius: int
    provenance: dict[str, Any] | None = None

    @property
    def total_mass(self) -> float:
        domain = hexagon_mask(self.config.domain_radius)
        return float((self.vapor + self.boundary_mass + self.crystal_mass)[domain].sum())


def _next_chunk(steps_done: int, seconds: float) -> int:
    """Steps for the next chunk, scaled from the last one toward CHUNK_SECONDS."""
    if seconds <= 0.0:
        return MAX_CHUNK_STEPS
    scaled = steps_done * CHUNK_SECONDS / seconds
    # change by at most a factor of four per chunk, so one slow or fast chunk cannot swing it
    return int(min(max(scaled, steps_done / 4, MIN_CHUNK_STEPS), steps_done * 4, MAX_CHUNK_STEPS))


def grow_crystal(
    config: GrowthConfig,
    chunk_steps: int | None = None,
    progress: Callable[[int, int], None] | None = None,
) -> Crystal:
    """Grow one crystal from a single frozen site, up to the stop radius or the step limit.

    The steps run in chunks: of chunk_steps steps if given, and otherwise sized so that each
    takes about CHUNK_SECONDS, whatever the size of the crystal. The result does not depend
    on the chunks. If given, progress(step, tip_radius) is called after each chunk; it may
    raise an exception to stop the growth, which the exception then leaves.
    """
    size_of_chunk = chunk_steps or FIRST_CHUNK_STEPS
    size = array_size(config.domain_radius)
    center = size // 2
    domain = hexagon_mask(config.domain_radius)

    vapor = np.where(domain, config.rho, 0.0)
    if config.boundary == "reservoir":
        vapor[~domain] = config.rho
    vapor_scratch = vapor.copy()
    boundary_mass = np.zeros((size, size))
    crystal_mass = np.zeros((size, size))
    attached_neighbors = np.zeros((size, size), dtype=np.int8)
    attach_step = np.full((size, size), -1, dtype=np.int32)
    joining = np.zeros((size, size), dtype=np.uint8)

    vapor[center, center] = 0.0
    crystal_mass[center, center] = 1.0
    attach_step[center, center] = 0
    attached_neighbors[center, center] = ATTACHED
    for di, dj in ((1, 0), (1, 1), (0, 1), (-1, 0), (-1, -1), (0, -1)):
        attached_neighbors[center + di, center + dj] = 1

    kinetics = config.kinetics
    vapor_drift = config.vapor_drift
    far_vapor = config.rho
    pending_changes = list(config.changes)
    step, tip_radius = 0, 0
    while step < config.max_steps and tip_radius < config.stop_radius:
        if pending_changes and pending_changes[0].step == step:
            change = pending_changes.pop(0)
            vapor[domain] *= change.vapor_factor
            far_vapor *= change.vapor_factor
            kinetics = change.kinetics or kinetics
            vapor_drift = vapor_drift if change.vapor_drift is None else change.vapor_drift
        next_stop = pending_changes[0].step if pending_changes else config.max_steps
        steps_requested = min(size_of_chunk, next_stop - step, config.max_steps - step)
        started = time.perf_counter()
        steps_done, tip_radius = _advance(
            vapor,
            vapor_scratch,
            boundary_mass,
            crystal_mass,
            attached_neighbors,
            attach_step,
            joining,
            config.domain_radius,
            far_vapor,
            config.boundary == "closed",
            kinetics.beta,
            kinetics.alpha,
            kinetics.theta,
            kinetics.kappa,
            kinetics.mu,
            kinetics.gamma,
            config.sigma,
            vapor_drift,
            np.uint64(config.seed),
            step,
            steps_requested,
            tip_radius,
            config.stop_radius,
        )
        step += steps_done
        if chunk_steps is None:
            size_of_chunk = _next_chunk(steps_done, time.perf_counter() - started)
        if progress is not None:
            progress(step, tip_radius)

    return Crystal(
        config=config,
        attached=attached_neighbors == ATTACHED,
        crystal_mass=crystal_mass,
        attach_step=attach_step,
        vapor=np.where(domain, vapor, 0.0),
        boundary_mass=boundary_mass,
        steps=step,
        tip_radius=tip_radius,
        provenance=provenance_record(
            "grow", _run_recipe(config)["model"], model={"id": MODEL_ID, "version": MODEL_VERSION}
        ),
    )


# what each field of a crystal holds, and the roles the snow crystal model binds
_FIELD_INFO = {
    "attached": FieldInfo("occupancy", "", "sites that belong to the crystal"),
    "crystal_mass": FieldInfo(
        "scalar", "mass per site (the seed holds 1)", "ice per site, higher along ridges and rims"
    ),
    "attach_step": FieldInfo("time", "steps", "step when each site attached, -1 outside"),
    "vapor": FieldInfo("scalar", "mass per site (the seed holds 1)", "vapor at the end of growth"),
    "boundary_mass": FieldInfo(
        "scalar", "mass per site (the seed holds 1)", "quasi-liquid at the end of growth"
    ),
}
_ROLES: dict[Role, str] = {
    "occupancy": "attached",
    "height": "crystal_mass",
    "growth_time": "attach_step",
    "environment": "vapor",
}


def _run_recipe(config: GrowthConfig) -> dict[str, Any]:
    """The recipe document of a run, without a render section."""
    document = recipe_to_dict(recipe_from_growth_config(config))
    del document["render"]
    return document


def crystal_result(crystal: Crystal) -> FieldResult:
    """The crystal as a FieldResult, with the snow crystal model's role bindings."""
    return FieldResult(
        lattice=HexagonalLattice(crystal.config.domain_radius),
        fields={name: getattr(crystal, name) for name in _FIELD_INFO},
        info=_FIELD_INFO,
        roles=_ROLES,
        extent=float(crystal.tip_radius),
        duration=crystal.steps,
        model={"id": MODEL_ID, "version": MODEL_VERSION},
        recipe=_run_recipe(crystal.config),
        provenance=crystal.provenance,
    )


@njit(cache=True, inline="always")
def _symmetric_sum(center, n0, n1, n2, n3, n4, n5):
    """Sum a site and its six neighbors in an order that every lattice symmetry preserves.

    Floating-point addition is not associative, so a fixed order would break the sixfold
    symmetry at the rounding level, and the growth would amplify it. We add opposite neighbors
    first (symmetries map opposite pairs to opposite pairs) and then add the three pair sums
    smallest first.
    """
    p0 = n0 + n3
    p1 = n1 + n4
    p2 = n2 + n5
    low01 = min(p0, p1)
    high01 = max(p0, p1)
    low = min(low01, p2)
    rest = max(low01, p2)
    middle = min(high01, rest)
    high = max(high01, rest)
    return ((low + middle) + high) + center


@njit(cache=True, inline="always")
def _step_key(seed, step):
    z = seed + np.uint64(step) * _GOLDEN_GAMMA
    z = (z ^ (z >> _SHIFT_30)) * _MIX_1
    z = (z ^ (z >> _SHIFT_27)) * _MIX_2
    return z ^ (z >> _SHIFT_31)


@njit(cache=True, inline="always")
def _random_bit(step_key, site_index):
    """Random bit hashed from the step key and site, so noise ignores thread scheduling."""
    z = step_key ^ (np.uint64(site_index) * _GOLDEN_GAMMA)
    z = (z ^ (z >> _SHIFT_30)) * _MIX_1
    z = (z ^ (z >> _SHIFT_27)) * _MIX_2
    z = z ^ (z >> _SHIFT_31)
    return z & _ONE


@njit(cache=True, inline="always")
def _neighbor_vapor(vapor, attached_neighbors, i, j, own, center, radius, far_vapor, closed):
    """Vapor a site sees at neighbor (i, j), reflecting off the crystal and off a closed edge."""
    if attached_neighbors[i, j] == ATTACHED:
        return own
    if hex_distance(i - center, j - center) > radius:
        return own if closed else far_vapor
    return vapor[i, j]


@njit(cache=True, inline="always")
def _free_vapor(vapor, attached_neighbors, i, j):
    """Vapor at a neighbor after freezing, which empties crystal and boundary sites."""
    if attached_neighbors[i, j] == 0:
        return vapor[i, j]
    return 0.0


@njit(cache=True, parallel=True)
def _advance(
    vapor,
    vapor_scratch,
    boundary_mass,
    crystal_mass,
    attached_neighbors,
    attach_step,
    joining,
    radius,
    far_vapor,
    closed,
    beta,
    alpha,
    theta,
    kappa,
    mu,
    gamma,
    sigma,
    vapor_drift,
    seed,
    first_step,
    steps_requested,
    tip_radius,
    stop_radius,
):
    """Advance the fields in place by up to steps_requested steps.

    Returns the number of steps taken and the new tip radius, stopping early once the tip
    reaches stop_radius. attached_neighbors holds each non-crystal site's count of attached
    neighbors, and ATTACHED at crystal sites.
    """
    size = vapor.shape[0]
    center = size // 2
    current = vapor
    following = vapor_scratch
    steps_done = 0
    perturb_vapor = sigma != 0.0 or vapor_drift != 0.0
    for step_offset in range(steps_requested):
        if tip_radius >= stop_radius:
            break
        step = first_step + step_offset

        # (i) diffusion: average over the site and its six neighbors
        for di in prange(-radius, radius + 1):
            i = center + di
            low, high = row_span(di, radius)
            on_edge_row = di == -radius or di == radius
            for dj in range(low, high + 1):
                j = center + dj
                neighbors = attached_neighbors[i, j]
                if neighbors == ATTACHED:
                    following[i, j] = 0.0
                    continue
                own = current[i, j]
                if neighbors == 0 and low < dj < high and not on_edge_row:
                    total = _symmetric_sum(
                        own,
                        current[i + 1, j],
                        current[i + 1, j + 1],
                        current[i, j + 1],
                        current[i - 1, j],
                        current[i - 1, j - 1],
                        current[i, j - 1],
                    )
                else:
                    total = _symmetric_sum(
                        own,
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i + 1,
                            j,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i + 1,
                            j + 1,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i,
                            j + 1,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i - 1,
                            j,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i - 1,
                            j - 1,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                        _neighbor_vapor(
                            current,
                            attached_neighbors,
                            i,
                            j - 1,
                            own,
                            center,
                            radius,
                            far_vapor,
                            closed,
                        ),
                    )
                following[i, j] = total / 7.0
        current, following = following, current

        # (ii)-(iv) freezing, attachment, and melting at boundary sites. A boundary site never
        # reads another boundary site here, so rows can run in parallel
        reach = tip_radius + 1
        for di in prange(-reach, reach + 1):
            i = center + di
            low, high = row_span(di, reach)
            for dj in range(low, high + 1):
                j = center + dj
                neighbors = attached_neighbors[i, j]
                if neighbors <= 0:
                    continue
                arriving = current[i, j]
                quasi_liquid = boundary_mass[i, j] + (1.0 - kappa) * arriving
                ice = crystal_mass[i, j] + kappa * arriving

                if neighbors >= 4:
                    attaches = True
                elif neighbors == 3:
                    attaches = quasi_liquid >= 1.0
                    if not attaches and quasi_liquid >= alpha:
                        nearby_vapor = _symmetric_sum(
                            0.0,
                            _free_vapor(current, attached_neighbors, i + 1, j),
                            _free_vapor(current, attached_neighbors, i + 1, j + 1),
                            _free_vapor(current, attached_neighbors, i, j + 1),
                            _free_vapor(current, attached_neighbors, i - 1, j),
                            _free_vapor(current, attached_neighbors, i - 1, j - 1),
                            _free_vapor(current, attached_neighbors, i, j - 1),
                        )
                        attaches = nearby_vapor < theta
                else:
                    attaches = quasi_liquid >= beta

                if attaches:
                    crystal_mass[i, j] = ice + quasi_liquid
                    boundary_mass[i, j] = 0.0
                    current[i, j] = 0.0
                    joining[i, j] = 1
                else:
                    crystal_mass[i, j] = (1.0 - gamma) * ice
                    boundary_mass[i, j] = (1.0 - mu) * quasi_liquid
                    current[i, j] = mu * quasi_liquid + gamma * ice

        # apply attachments one at a time, since neighbor counts are shared between rows
        for di in range(-reach, reach + 1):
            i = center + di
            low, high = row_span(di, reach)
            for dj in range(low, high + 1):
                j = center + dj
                if joining[i, j] == 0:
                    continue
                joining[i, j] = 0
                attached_neighbors[i, j] = ATTACHED
                attach_step[i, j] = step + 1
                tip_radius = max(tip_radius, hex_distance(di, dj))
                if attached_neighbors[i + 1, j] != ATTACHED:
                    attached_neighbors[i + 1, j] += 1
                if attached_neighbors[i + 1, j + 1] != ATTACHED:
                    attached_neighbors[i + 1, j + 1] += 1
                if attached_neighbors[i, j + 1] != ATTACHED:
                    attached_neighbors[i, j + 1] += 1
                if attached_neighbors[i - 1, j] != ATTACHED:
                    attached_neighbors[i - 1, j] += 1
                if attached_neighbors[i - 1, j - 1] != ATTACHED:
                    attached_neighbors[i - 1, j - 1] += 1
                if attached_neighbors[i, j - 1] != ATTACHED:
                    attached_neighbors[i, j - 1] += 1

        # (v) noise, plus any steady drift in the vapor supply
        if perturb_vapor:
            step_key = _step_key(seed, step)
            for di in prange(-radius, radius + 1):
                i = center + di
                low, high = row_span(di, radius)
                for dj in range(low, high + 1):
                    j = center + dj
                    if attached_neighbors[i, j] == ATTACHED:
                        continue
                    factor = 1.0 + vapor_drift
                    if sigma != 0.0:
                        if _random_bit(step_key, i * size + j) == _ONE:
                            factor *= 1.0 + sigma
                        else:
                            factor *= 1.0 - sigma
                    current[i, j] *= factor

        steps_done += 1

    if steps_done % 2 == 1:
        vapor[:, :] = vapor_scratch
    return steps_done, tip_radius


def save_crystal(crystal: Crystal, path: Path) -> None:
    """Write a crystal and its configuration to a compressed ``.npz`` file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arrays: dict[str, Any] = {
        "config_json": json.dumps(crystal.config.to_dict()),
        "attached": crystal.attached,
        "crystal_mass": crystal.crystal_mass,
        "attach_step": crystal.attach_step,
        "vapor": crystal.vapor,
        "boundary_mass": crystal.boundary_mass,
        "steps": crystal.steps,
        "tip_radius": crystal.tip_radius,
    }
    if crystal.provenance is not None:
        arrays["provenance_json"] = json.dumps(crystal.provenance)
    np.savez_compressed(path, **arrays)


def load_crystal(path: Path) -> Crystal:
    """Read a crystal written by ``save_crystal``."""
    with np.load(path) as archive:
        return Crystal(
            config=growth_config_from_dict(json.loads(str(archive["config_json"]))),
            attached=archive["attached"],
            crystal_mass=archive["crystal_mass"],
            attach_step=archive["attach_step"],
            vapor=archive["vapor"],
            boundary_mass=archive["boundary_mass"],
            steps=int(archive["steps"]),
            tip_radius=int(archive["tip_radius"]),
            provenance=(
                json.loads(str(archive["provenance_json"]))
                if "provenance_json" in archive
                else None
            ),
        )
