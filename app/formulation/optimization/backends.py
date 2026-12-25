"""The SLSQP search that every recipe comes from."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.optimize import OptimizeResult, linprog, minimize

from app.color.difference import delta_e_2000
from app.formulation.models.kubelka_munk import _mixed_lab
from app.formulation.optimization.objective import difference_and_gradient, fill_batch

LossAndGradient = Callable[[np.ndarray], tuple[float, np.ndarray]]
Attempt = tuple[np.ndarray, str | None]
# SLSQP expects an objective near 1. Squared color differences run into the thousands,
# and unscaled most solves stopped at a poor point (mean Delta E 4.2 instead of 0.2
# over eight targets with twelve materials).
OBJECTIVE_SCALE = 1e-3
FULL_PRECISION = 1e-11
# Keeps the color limit finite when a tolerance allows no difference at all.
SMALLEST_TOLERANCE = 0.01


def _solve(
    objective: LossAndGradient,
    start: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    max_iter: int,
    units: np.ndarray,
    precision: float,
    *limits: dict,
) -> OptimizeResult:
    """Run SLSQP over shares that add up to one. It counts each share in its own unit."""
    whole_batch = {
        "type": "eq",
        "fun": lambda values: float(values @ units - 1.0),
        "jac": lambda values: units,
    }
    result = minimize(
        objective,
        start / units,
        method="SLSQP",
        jac=True,
        bounds=list(zip((lower / units).tolist(), (upper / units).tolist(), strict=True)),
        constraints=[whole_batch, *limits],
        options={"maxiter": max_iter, "ftol": precision, "disp": False},
    )
    result.x = result.x * units
    return result


def optimize_starts(
    starts: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    max_iter: int,
    loss_and_gradient: LossAndGradient,
    units: np.ndarray,
    precision: float = FULL_PRECISION,
) -> list[Attempt]:
    """Solve from every start. The outcome is "converged", "iterate" (usable) or None (failed)."""

    def scaled(values: np.ndarray) -> tuple[float, np.ndarray]:
        loss, gradient = loss_and_gradient(values * units)
        return loss * OBJECTIVE_SCALE, gradient * units * OBJECTIVE_SCALE

    results: list[Attempt] = []
    for start in starts:
        result = _solve(scaled, start, lower, upper, max_iter, units, precision)
        if result.success:
            results.append((result.x, "converged"))
            continue
        # Status 8 is a line-search stall: the iterate is often still usable.
        usable = (
            getattr(result, "status", None) == 8
            and np.all(np.isfinite(result.x))
            and abs(float(result.x.sum()) - 1.0) <= 1e-3
            and np.all(result.x >= lower - 1e-6)
            and np.all(result.x <= upper + 1e-6)
        )
        results.append((result.x, "iterate") if usable else (result.x, None))
    return results


def cheapest_within_tolerance(
    start: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    max_iter: int,
    units: np.ndarray,
    ingredient_ks: np.ndarray,
    target_lab: np.ndarray,
    prices: np.ndarray,
    tolerance: float,
) -> np.ndarray | None:
    """Cheapest mix whose CIEDE2000 distance to the target stays within the tolerance.

    Start from a mix that matches, so the solve only has to trade color for cost.
    """
    def distance(shares: np.ndarray) -> float:
        return delta_e_2000(target_lab, _mixed_lab(shares, ingredient_ks))

    # The cost relative to the start stays near 1 in every currency.
    relative = prices * units / max(float(start @ prices), 1e-12)
    room = max(tolerance, SMALLEST_TOLERANCE) ** 2
    color_limit = {
        "type": "ineq",
        "fun": lambda values: (tolerance**2 - distance(values * units) ** 2) / room,
        "jac": lambda values: -difference_and_gradient(values * units, ingredient_ks, target_lab)[1] * units / room,
    }
    result = _solve(
        lambda values: (float(values @ relative), relative),
        start, lower, upper, max_iter, units, FULL_PRECISION, color_limit,
    )
    if not np.all(np.isfinite(result.x)):
        return None
    mix = fill_batch(result.x, lower, upper)
    return mix if distance(mix) <= tolerance + 1e-6 else None


def simple_mix(
    mix: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    units: np.ndarray,
    ingredient_ks: np.ndarray,
    weights: np.ndarray,
) -> np.ndarray:
    """The same color from as few materials as it takes.

    K/S mixes linearly, so this is a linear program. Its solution needs at most four
    materials, besides those at a stock limit or a required dose. The weights decide which
    of the possible simple mixes it finds.
    """
    color = mix @ ingredient_ks
    scale = np.maximum(color, 1e-6)
    found = linprog(
        weights,
        A_eq=np.vstack([(ingredient_ks * units[:, None] / scale).T, units]),
        b_eq=np.append(color / scale, 1.0),
        bounds=np.column_stack([lower / units, upper / units]),
    )
    return fill_batch(found.x * units, lower, upper) if found.success else mix
