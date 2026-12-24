from __future__ import annotations

import numpy as np

from app.color.conversion import D65_WHITE_XYZ, LAB_DELTA, LINEAR_RGB_TO_XYZ
from app.formulation.models.kubelka_munk import _ks_to_reflectance

# Lab = A @ f + offset, with f the CIE nonlinear-compressed XYZ ratios.
_LAB_FROM_F = np.array([[0.0, 116.0, 0.0], [500.0, -500.0, 0.0], [0.0, 200.0, -200.0]])
_LAB_OFFSET = np.array([-16.0, 0.0, 0.0])
_KS_GRADIENT_FLOOR = 1e-9


def _project_capped_simplex(values: np.ndarray, caps: np.ndarray, total: float = 1.0) -> np.ndarray:
    """Project values onto sum(x)=1 with 0<=x<=caps using bisection."""
    if caps.sum() < total - 1e-9:
        raise ValueError("Available ingredient mass is insufficient for this batch")
    low = float(np.min(values - caps))
    high = float(np.max(values))
    for _ in range(80):
        midpoint = (low + high) / 2
        projected = np.clip(values - midpoint, 0, caps)
        if projected.sum() > total:
            low = midpoint
        else:
            high = midpoint
    result = np.clip(values - high, 0, caps)
    # Correct tiny floating point residual on a component with headroom.
    residual = total - result.sum()
    if abs(residual) > 1e-10:
        candidates = np.where((result > 0) & (result < caps))[0]
        if len(candidates) == 0:
            candidates = np.where(result < caps)[0]
        if len(candidates) == 0:
            raise ValueError("Available ingredient mass is insufficient for this batch")
        result[candidates[0]] += residual
    return result


def _color_loss_and_gradient(
    fractions: np.ndarray,
    ingredient_ks: np.ndarray,
    target_lab: np.ndarray,
) -> tuple[float, np.ndarray]:
    """Squared CIE76 Lab distance to the target and its gradient in the fractions.

    The search minimizes this smooth surrogate; every candidate is then
    rescored with CIEDE2000 on the dispensed doses, so the reported metric is
    unchanged. Searching on squared CIEDE2000 directly stalled SLSQP at
    single-material vertices (for example ΔE00 8.9 instead of 0.0 for the
    default target color), because its weighting terms are not smooth.

    The chain is fractions -> K/S -> reflectance -> XYZ -> Lab; every step is
    elementwise except the two 3x3 matrices, so the gradient is analytic.
    """
    ks = np.maximum(fractions @ ingredient_ks, 0.0)
    reflectance = _ks_to_reflectance(ks)
    # d(reflectance)/d(K/S) is singular at K/S = 0, where a material is a
    # perfect reflector; hold the slope finite just below that point.
    guarded = np.maximum(ks, _KS_GRADIENT_FLOOR)
    root = np.sqrt(guarded * guarded + 2.0 * guarded)
    d_reflectance_d_ks = -reflectance * reflectance * (1.0 + (guarded + 1.0) / root)

    scaled = LINEAR_RGB_TO_XYZ / D65_WHITE_XYZ
    xyz = reflectance @ scaled
    above = xyz > LAB_DELTA**3
    f = np.where(above, np.cbrt(xyz), xyz / (3 * LAB_DELTA**2) + 4 / 29)
    d_f_d_xyz = np.where(
        above,
        1.0 / (3.0 * np.cbrt(np.maximum(xyz, _KS_GRADIENT_FLOOR) ** 2)),
        1.0 / (3 * LAB_DELTA**2),
    )

    difference = _LAB_FROM_F @ f + _LAB_OFFSET - target_lab
    gradient_xyz = (_LAB_FROM_F.T @ (2.0 * difference)) * d_f_d_xyz
    gradient_ks = (scaled @ gradient_xyz) * d_reflectance_d_ks
    return float(difference @ difference), ingredient_ks @ gradient_ks
