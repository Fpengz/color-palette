"""Numerical invariants the optimizer and color pipeline depend on."""

from __future__ import annotations

import time
from decimal import Decimal, getcontext

import numpy as np
import pytest
from scipy.optimize import linprog

from app.color import delta_e_2000, linear_to_lab, parse_hex, rgb_to_lab, srgb_to_linear
from app.color.conversion import D65_WHITE_XYZ, LINEAR_RGB_TO_XYZ
from app.formulation import Ingredient, RecipeConstraints, optimize_recipe
from app.formulation.models.kubelka_munk import (
    _cached_ingredient_ks,
    _ks_to_reflectance,
    _mixed_lab,
    _mixed_rgb,
    _reflectance_to_ks,
)
from app.formulation.optimization.backends import cheapest_within_tolerance, simple_mix
from app.formulation.optimization.objective import (
    difference_and_gradient,
    fill_batch,
    share_units,
)

PALETTE = ["#EFE9DB", "#121416", "#D92F26", "#F2B92F", "#214E9C", "#FFFFFF", "#000000", "#2F8F5B"]


def _exact_reflectance(ks: float) -> float:
    getcontext().prec = 60
    value = Decimal(ks)
    return float(1 + value - (value * value + 2 * value).sqrt())


@pytest.mark.parametrize("ks", [0.0, 1e-3, 1.0, 1e2, 1e4, 5e5, 1e7])
def test_reflectance_stays_exact_for_large_ks(ks: float) -> None:
    """1 + k - sqrt(k^2 + 2k) cancels catastrophically; the reciprocal form does not.

    A black pigment at strength 10 reaches K/S ~ 5e5, so this is a routine
    operating point rather than a corner case.
    """
    computed = float(_ks_to_reflectance(np.array([ks]))[0])
    exact = _exact_reflectance(ks)

    assert computed == pytest.approx(exact, rel=1e-12)
    assert 0.0 < computed <= 1.0


def test_analytic_gradient_matches_central_differences() -> None:
    """The optimizer supplies this Jacobian to SLSQP instead of finite differences."""
    rng = np.random.default_rng(5)
    target_lab = rgb_to_lab(np.array(parse_hex("#7A5544").rgb))
    worst = 0.0

    for _ in range(120):
        count = int(rng.integers(2, 8))
        chosen = rng.choice(len(PALETTE), count, replace=False)
        ks = np.asarray([
            _cached_ingredient_ks(parse_hex(PALETTE[index]).rgb, float(rng.choice([1, 8, 10])))
            for index in chosen
        ])
        # Less of each stronger pigment, as in a real mix. Equal shares would all be black.
        fractions = rng.random(count) * share_units(ks, target_lab)
        fractions /= fractions.sum()

        value, gradient = difference_and_gradient(fractions, ks, target_lab)

        def squared_distance(values: np.ndarray, ks: np.ndarray = ks) -> float:
            return delta_e_2000(target_lab, _mixed_lab(np.maximum(values, 0.0), ks)) ** 2

        assert value == pytest.approx(squared_distance(fractions), rel=1e-9)
        steps = np.diag(1e-5 * fractions)
        numeric = np.array([
            (squared_distance(fractions + step) - squared_distance(fractions - step)) / (2 * step.sum())
            for step in steps
        ])
        scale = max(1.0, float(np.max(np.abs(numeric))))
        worst = max(worst, float(np.max(np.abs(gradient - numeric))) / scale)

    assert worst < 1e-4


def test_the_gradient_vanishes_at_the_target() -> None:
    """CIEDE2000 itself has a kink there, which its square must not pass on to SLSQP."""
    ks = np.asarray([_cached_ingredient_ks(parse_hex(color).rgb, 4.0) for color in PALETTE[:5]])
    mix = np.array([0.6, 0.1, 0.1, 0.1, 0.1])

    value, gradient = difference_and_gradient(mix, ks, _mixed_lab(mix, ks))

    assert value == pytest.approx(0, abs=1e-18)
    assert np.abs(gradient).max() < 1e-6


def test_filling_a_batch_keeps_proportions_inside_the_bounds() -> None:
    lower, upper = np.array([0.0, 0.1, 0.0, 0.0]), np.array([1.0, 1.0, 0.2, 0.0])

    # The third material stops at its stock limit and the second at its minimum dose.
    assert fill_batch(np.array([4.0, 0.2, 9.0, 5.0]), lower, upper) == pytest.approx([0.7, 0.1, 0.2, 0.0])
    # A batch that only just fits uses everything there is.
    assert fill_batch(np.array([1.0, 1e-9]), np.zeros(2), np.array([0.4, 0.6])) == pytest.approx([0.4, 0.6])


def test_simple_mixes_keep_the_color_with_four_materials() -> None:
    ks = np.asarray([_cached_ingredient_ks(parse_hex(color).rgb, 4.0) for color in PALETTE])
    mix = np.array([0.5, 0.02, 0.03, 0.05, 0.02, 0.3, 0.01, 0.07])
    target_lab = _mixed_lab(mix, ks)
    units = share_units(ks, target_lab)

    materials = set()
    for weights in np.random.default_rng(1).normal(size=(12, 8)):
        simple = simple_mix(mix, np.zeros(8), np.ones(8), units, ks, weights)
        assert simple.sum() == pytest.approx(1)
        assert delta_e_2000(target_lab, _mixed_lab(simple, ks)) < 1e-4
        materials.add(tuple(np.flatnonzero(simple > 1e-9)))

    assert max(len(used) for used in materials) <= 4
    # Other weights lead to other recipes, in case one does not survive rounding.
    assert len(materials) >= 3


def test_no_mix_on_the_edge_of_the_tolerance_is_cheaper() -> None:
    """Check the cost solve with a method that shares none of its steps.

    K/S mixes linearly, so the cheapest mix of any one color is a linear program. Solve one
    for many colors on the edge of the tolerance.
    """
    materials = [("#EDE6D6", 1, 1.4), ("#FAFAF7", 6, 4.5), ("#141516", 10, 5.2), ("#C8281E", 10, 7.1),
                 ("#F0B428", 8, 6.8), ("#1F4A9A", 12, 7.5), ("#23804E", 11, 6.5)]
    ks = np.asarray([_cached_ingredient_ks(parse_hex(color).rgb, strength) for color, _, strength in materials])
    prices = np.array([price for _, price, _ in materials], dtype=float)
    lower, upper = np.zeros(7), np.array([1.0, 0.3, 0.05, 0.05, 0.05, 0.05, 0.05])
    start = np.array([0.93, 0.02, 0.01, 0.005, 0.02, 0.01, 0.005])
    target_lab = _mixed_lab(start, ks)

    mix = cheapest_within_tolerance(
        start, lower, upper, 350, share_units(ks, target_lab), ks, target_lab, prices, tolerance=1.0)

    assert delta_e_2000(target_lab, _mixed_lab(mix, ks)) <= 1.0 + 1e-6
    cheapest = np.inf
    for direction in np.random.default_rng(3).normal(size=(150, 3)):
        near, far = 0.0, 60.0 / np.linalg.norm(direction)
        for _ in range(40):
            middle = (near + far) / 2
            inside = delta_e_2000(target_lab, target_lab + middle * direction) < 1.0
            near, far = (middle, far) if inside else (near, middle)
        lab = target_lab + near * direction
        f = (lab[0] + 16) / 116 + np.array([lab[1] / 500, 0, -lab[2] / 200])
        reflectance = f**3 * D65_WHITE_XYZ @ np.linalg.inv(LINEAR_RGB_TO_XYZ)
        color = _reflectance_to_ks(reflectance)
        found = linprog(prices, A_eq=np.vstack([(ks / color).T, np.ones(7)]), b_eq=np.ones(4),
                        bounds=np.column_stack([lower, upper]))
        cheapest = min(cheapest, found.fun if found.success else np.inf)
    # Sampled colors come close to the best one and cannot beat it.
    assert cheapest * 0.98 < mix @ prices <= cheapest + 1e-6


def test_mixed_lab_matches_the_srgb_round_trip() -> None:
    """The hot path skips an sRGB encode/decode pair that is an identity."""
    rng = np.random.default_rng(11)
    for _ in range(200):
        count = int(rng.integers(2, 6))
        chosen = rng.choice(len(PALETTE), count, replace=False)
        ks = np.asarray([_cached_ingredient_ks(parse_hex(PALETTE[i]).rgb, 8.0) for i in chosen])
        fractions = rng.random(count)
        fractions /= fractions.sum()

        assert _mixed_lab(fractions, ks) == pytest.approx(
            rgb_to_lab(_mixed_rgb(fractions, ks)), abs=1e-9
        )


def test_linear_to_lab_agrees_with_the_srgb_entry_point() -> None:
    colors = np.array([[0, 0, 0], [255, 255, 255], [216, 80, 63], [33, 78, 156]], dtype=float)

    assert linear_to_lab(srgb_to_linear(colors)) == pytest.approx(rgb_to_lab(colors), abs=1e-12)


def test_large_constrained_palette_solves_promptly() -> None:
    """A twelve-material minimum-dose solve used to enumerate ~15,000 sub-solves.

    The bound is loose enough not to be flaky on a busy machine, but tight
    enough to catch a return to the exponential search.
    """
    palette = ["#EFE9DB", "#121416", "#D92F26", "#F2B92F", "#214E9C", "#2F8F5B",
               "#8B5A3C", "#7A3E9D", "#00A6A6", "#E86A33", "#404040", "#FFFFFF"]
    ingredients = [Ingredient(f"M{i}", parse_hex(c), 100) for i, c in enumerate(palette)]

    started = time.perf_counter()
    result = optimize_recipe(
        "#7A5544", 100, ingredients, RecipeConstraints(minimum_dose_kg=0.5, scale_increment_kg=0.1)
    )
    elapsed = time.perf_counter() - started

    assert elapsed < 30
    assert result["search_strategy"] == "screened"
    assert result["candidate_sets_refined"] <= result["candidate_sets_considered"]
    assert sum(row["mass_kg"] for row in result["recipe"]) == pytest.approx(100, abs=1e-9)
