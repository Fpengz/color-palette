"""The SLSQP search that every recipe comes from."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from scipy.optimize import minimize

LossAndGradient = Callable[[np.ndarray], tuple[float, np.ndarray]]
Attempt = tuple[np.ndarray, str | None]
SPARSITY_WEIGHT = 0.002
# SLSQP expects an objective near 1. Squared Lab distances run into the thousands,
# and unscaled most solves stopped at a poor point (mean Delta E 4.2 instead of 0.2
# over eight targets with twelve materials).
OBJECTIVE_SCALE = 1e-3


def optimize_starts(
    starts: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    max_iter: int,
    loss_and_gradient: LossAndGradient,
) -> list[Attempt]:
    """Solve from every start. The outcome is "converged", "iterate" (usable) or None (failed)."""
    bounds = [(float(low), float(high)) for low, high in zip(lower, upper, strict=True)]
    ones = np.ones(starts.shape[1])
    equality = {
        "type": "eq",
        "fun": lambda values: float(values.sum() - 1.0),
        "jac": lambda values: ones,
    }

    def scaled(values: np.ndarray) -> tuple[float, np.ndarray]:
        loss, gradient = loss_and_gradient(values)
        return loss * OBJECTIVE_SCALE, gradient * OBJECTIVE_SCALE

    results: list[Attempt] = []
    for start in starts:
        result = minimize(
            scaled,
            start,
            method="SLSQP",
            jac=True,
            bounds=bounds,
            constraints=equality,
            options={"maxiter": max_iter, "ftol": 1e-11, "disp": False},
        )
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
