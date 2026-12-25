from __future__ import annotations

import numpy as np

from app.color.conversion import D65_WHITE_XYZ, LAB_DELTA, LINEAR_RGB_TO_XYZ
from app.color.difference import delta_e_2000
from app.formulation.models.kubelka_munk import _ks_to_reflectance, _reflectance_to_ks

# Lab = A @ f + offset, with f the CIE nonlinear-compressed XYZ ratios.
_LAB_FROM_F = np.array([[0.0, 116.0, 0.0], [500.0, -500.0, 0.0], [0.0, 200.0, -200.0]])
_LAB_OFFSET = np.array([-16.0, 0.0, 0.0])
_KS_GRADIENT_FLOOR = 1e-9
# Small, because CIEDE2000 has a kink at colors without a hue, and dark mixes come close to it.
_LAB_STEPS = 1e-6 * np.eye(3)
# A white target has almost no K/S of its own to measure the materials against.
_SMALLEST_TARGET_KS = 0.02


def share_units(ingredient_ks: np.ndarray, target_lab: np.ndarray) -> np.ndarray:
    """Size one unit of each material so that all of them move the color about as much.

    A strong pigment acts at a millionth of the share a resin needs. Counted in plain
    shares, most solves stalled and random starts were nearly black.
    """
    luminance = ((target_lab[0] + 16.0) / 116.0) ** 3
    target_ks = max(float(_reflectance_to_ks(luminance)), _SMALLEST_TARGET_KS)
    return 1.0 / np.maximum(1.0, ingredient_ks.mean(axis=1) / target_ks)


def fill_batch(weights: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> np.ndarray:
    """Shares in proportion to the weights that add up to one and respect the bounds."""
    weights = np.maximum(weights, 1e-15)
    # The total grows in straight lines between the points where a share meets a bound.
    edges = np.unique(np.concatenate([lower / weights, upper / weights]))
    totals = np.clip(edges[:, None] * weights, lower, upper).sum(axis=1)
    return np.clip(np.interp(1.0, totals, edges) * weights, lower, upper)


def starting_mixes(
    units: np.ndarray, lower: np.ndarray, upper: np.ndarray, count: int, rng: np.random.Generator
) -> np.ndarray:
    """One even mix and ``count`` random ones, with less of each stronger pigment.

    The fourth power lets a few materials lead each mix. Even draws resemble each other,
    and for some colors that no mix matches they all missed the closest one.
    """
    draws = [np.ones(len(units)), *(rng.random(len(units)) ** 4 for _ in range(count))]
    return np.asarray([fill_batch(units * draw, lower, upper) for draw in draws])


def difference_and_gradient(
    fractions: np.ndarray, ingredient_ks: np.ndarray, target_lab: np.ndarray
) -> tuple[float, np.ndarray]:
    """Squared CIEDE2000 distance to the target and its gradient in the fractions.

    The search, the ranking and the color tolerance all use this one formula. The square
    is smooth at the target, where the distance itself has a kink.

    The chain is fractions -> K/S -> reflectance -> XYZ -> Lab -> CIEDE2000. Every step up
    to Lab is elementwise except the two 3x3 matrices, so its gradient is analytic.
    CIEDE2000 depends on three Lab values, so central differences there cost the same for
    any number of materials.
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

    lab = _LAB_FROM_F @ f + _LAB_OFFSET
    gradient_lab = np.array([
        (delta_e_2000(target_lab, lab + step) ** 2 - delta_e_2000(target_lab, lab - step) ** 2) / (2.0 * step.sum())
        for step in _LAB_STEPS
    ])
    gradient_xyz = (_LAB_FROM_F.T @ gradient_lab) * d_f_d_xyz
    gradient_ks = (scaled @ gradient_xyz) * d_reflectance_d_ks
    return delta_e_2000(target_lab, lab) ** 2, ingredient_ks @ gradient_ks
