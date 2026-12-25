from __future__ import annotations

import math
from collections.abc import Collection, Iterable
from dataclasses import dataclass

import numpy as np

from app.color import (
    Color,
    color_payload,
    delta_e_2000,
    parse_hex,
    quality_label,
    rgb_to_lab,
)
from app.errors import CodedError
from app.formulation.models.kubelka_munk import (
    _cached_ingredient_ks,
    _mixed_lab,
    _mixed_rgb,
)
from app.formulation.optimization.backends import (
    FULL_PRECISION,
    cheapest_within_tolerance,
    optimize_starts,
    simple_mix,
)
from app.formulation.optimization.objective import (
    difference_and_gradient,
    fill_batch,
    share_units,
    starting_mixes,
)
from app.formulation.optimization.rounding import DosingScale, Goal
from app.formulation.policy import (
    PreparedRecipePolicy,
    RecipeConstraints,
    _decimal_places,
    minimum_material_count,
)
from app.formulation.reachability import _explain_reachability
from app.formulation.types import Ingredient

MODEL_VERSION = "digital-km-prototype-v1"
CALIBRATION_STATUS = "uncalibrated"
OPTIMIZER_VERSION = "slsqp-v10"
MAX_RANDOM_STARTS = 18
# Nobody sees a color difference this small, so fewer materials win over a closer fit.
EQUAL_FIT_DELTA_E = 0.05
MAX_ALTERNATIVES = 3
# Simple mixes of the closest color to try before mixes with more materials.
SIMPLE_MIXES = 16
# A recipe is settled once rounding costs no more than this much color, or this share of the cost.
SETTLED_DELTA_E = 0.005
SETTLED_COST = 1e-4
FULL_SEARCH_MAXITER = 350
# Screening only has to rank active sets, so it converges loosely.
SCREEN_MAXITER = 60
SCREEN_PRECISION = 1e-7
# (extra random starts, sets kept) per screening round. A cheap probe of every set
# shortlists before a more careful one. For 40 recipes from eight materials this gave
# the same cost as solving every set in full, and a color within Delta E 0.03 of it.
SCREEN_CASCADE = ((0, 40), (4, 12))
# Small palettes stay exhaustive; five materials produce 31 sets.
EXHAUSTIVE_SET_LIMIT = 40


@dataclass(frozen=True)
class Candidate:
    """A recipe the scale can weigh, scored on the doses that would be dispensed."""

    masses: np.ndarray
    delta_e: float
    # Relative to the highest price, so the choice does not depend on the currency.
    cost: float
    status: str
    # The fit before rounding, to tell the cost of rounding from that of the constraints.
    continuous_delta_e: float


def optimize_recipe(
    target_hex: str,
    batch_kg: float,
    ingredients: list[Ingredient],
    constraints: RecipeConstraints | None = None,
) -> dict:
    if not (math.isfinite(batch_kg) and 0 < batch_kg <= 1_000_000):
        raise CodedError("Batch mass must be greater than 0 and no more than 1,000,000 kg", code="batch_out_of_range")
    if len(ingredients) < 2:
        raise CodedError("Add at least two available materials", code="too_few_materials")
    if any(
        not all(math.isfinite(value) for value in (item.available_kg, item.cost_per_kg, item.strength))
        or item.available_kg < 0
        or item.cost_per_kg < 0
        or item.strength <= 0
        for item in ingredients
    ):
        raise CodedError("Mass and cost cannot be negative, and tint strength must be positive", code="invalid_material_values")

    constraints = constraints or RecipeConstraints()
    prepared_constraints = PreparedRecipePolicy.from_constraints(ingredients, constraints, batch_kg)
    target = parse_hex(target_hex)
    caps = np.array([item.available_kg / batch_kg for item in ingredients], dtype=float)
    if caps.sum() < 1 - 1e-9:
        raise CodedError(
            f"Only {sum(i.available_kg for i in ingredients):.3f} kg is available for a {batch_kg:.3f} kg batch",
            code="insufficient_inventory",
            available_kg=round(sum(i.available_kg for i in ingredients), 3),
            batch_kg=batch_kg,
        )
    prepared_constraints.assert_satisfiable(ingredients, constraints, batch_kg)

    ingredient_ks = np.asarray(
        [_cached_ingredient_ks(item.color.rgb, item.strength) for item in ingredients],
        dtype=float,
    )
    target_lab = rgb_to_lab(np.array(target.rgb))
    units = share_units(ingredient_ks, target_lab)
    scale = DosingScale(
        prepared_constraints, ingredients, ingredient_ks, batch_kg, constraints.preferred_ingredient_count)
    tolerance = constraints.color_tolerance_delta_e
    prices = np.array([item.cost_per_kg for item in ingredients], dtype=float)
    prices /= prices.max() or 1.0

    def loss_and_gradient(mix: np.ndarray) -> tuple[float, np.ndarray]:
        return difference_and_gradient(mix, ingredient_ks, target_lab)

    def color_miss(mix: np.ndarray) -> float:
        return delta_e_2000(target_lab, _mixed_lab(mix, ingredient_ks))

    def dispensed_miss(masses: np.ndarray) -> float:
        return color_miss(masses / batch_kg)

    def recipe_rank(masses: np.ndarray) -> float:
        """What the search lowers: the color miss, or the cost once inside the tolerance."""
        miss = dispensed_miss(masses)
        if tolerance is None:
            return miss
        # No recipe costs more than the batch at the highest price, so every one outside ranks last.
        return float(masses @ prices) if miss <= tolerance else batch_kg * (1.0 + miss)

    def match(mix: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> np.ndarray | None:
        """Solve for the closest color from one mix."""
        solved, accepted = optimize_starts(
            mix[None], lower, upper, FULL_SEARCH_MAXITER, loss_and_gradient, units)[0]
        return fill_batch(solved, lower, upper) if accepted and np.all(np.isfinite(solved)) else None

    def cheapen(mix: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> np.ndarray | None:
        """Solve for the lowest cost within the tolerance from one mix."""
        return cheapest_within_tolerance(
            mix, lower, upper, FULL_SEARCH_MAXITER, units, ingredient_ks, target_lab, prices, tolerance)

    close_color = Goal(match, color_miss, dispensed_miss, SETTLED_DELTA_E)
    candidates: list[Candidate] = []
    successful_attempts = 0
    feasible_iterate_attempts = 0
    candidate_sets = (
        [tuple(range(len(ingredients)))]
        if not constraints.has_operational_constraints
        else prepared_constraints.candidate_active_sets(
            len(ingredients),
            constraints.preferred_ingredient_count,
            minimum_material_count(ingredients, batch_kg),
        )
    )
    rng = np.random.default_rng(73)
    candidate_attempts = 0

    def add_candidate(masses: np.ndarray, status: str, mix: np.ndarray) -> None:
        candidates.append(Candidate(
            masses, dispensed_miss(masses), float(masses @ prices), status, color_miss(mix)))

    def rounded_miss(mix: np.ndarray) -> float:
        masses = scale.weigh(mix)
        return math.inf if masses is None else dispensed_miss(masses)

    def closest_so_far() -> float:
        return min((candidate.delta_e for candidate in candidates), default=math.inf)

    def share_limits(active: Collection[int]) -> tuple[np.ndarray, np.ndarray] | None:
        """Lowest and highest share of each material, or None when the set cannot fill the batch."""
        lower = np.zeros(len(ingredients), dtype=float)
        upper = caps.copy()
        for index in range(len(ingredients)):
            if index not in active:
                upper[index] = 0.0
        for index, mass in prepared_constraints.fixed.items():
            fraction = mass / batch_kg
            lower[index] = fraction
            upper[index] = fraction
        locked_lower = prepared_constraints.minimum or prepared_constraints.scale
        for index in prepared_constraints.locked:
            if index not in prepared_constraints.fixed:
                lower[index] = locked_lower / batch_kg
        for index in active:
            if index not in prepared_constraints.fixed and index not in prepared_constraints.locked:
                lower[index] = prepared_constraints.minimum / batch_kg
        if np.any(lower > upper + 1e-9) or lower.sum() > 1 + 1e-9 or upper.sum() < 1 - 1e-9:
            return None
        return lower, upper

    def settle_color(
        mixes: Iterable[tuple[np.ndarray, np.ndarray, np.ndarray]], to_beat: float, enough: float
    ) -> float:
        """Put mixes on the scale until one is close enough. Return the closest miss, or ``to_beat``.

        Each comes with its share limits. Mixes that round to the same doses are tried once.
        """
        tried = set()
        remaining = iter(mixes)
        while to_beat > enough and (option := next(remaining, None)) is not None:
            mix, lower, upper = option
            doses = tuple(np.rint(mix / scale.step))
            if doses in tried:
                continue
            tried.add(doses)
            masses = scale.settle(mix, lower, upper, close_color, to_beat)
            if masses is not None:
                add_candidate(masses, "success", mix)
                to_beat = dispensed_miss(masses)
        return to_beat

    def settle_cost(closest: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> bool:
        """Add the cheapest recipe within the tolerance, if there is one."""
        mix = cheapen(closest, lower, upper)
        if mix is None:
            return False
        cost = float(mix @ prices) * batch_kg
        low_cost = Goal(cheapen, lambda mix: float(mix @ prices) * batch_kg, recipe_rank, SETTLED_COST * cost)
        masses = scale.settle(mix, lower, scale.own_materials(mix, lower, upper), low_cost)
        rank = math.inf if masses is None else recipe_rank(masses)
        if rank > cost * (1 + SETTLED_COST):
            # On a coarse scale, one more material can make a cheaper recipe possible.
            cheaper = scale.settle(mix, lower, upper, low_cost, rank)
            masses = masses if cheaper is None else cheaper
        if masses is None or dispensed_miss(masses) > tolerance:
            return False
        add_candidate(masses, "cost_optimized", mix)
        return True

    def solve_active_set(
        active_tuple: tuple[int, ...],
        random_starts: int,
        maxiter: int,
        collect_candidates: bool = True,
    ) -> float | None:
        """Solve one active set and collect its candidates.

        Return the closest color so far or, when screening, the best rank in this set.
        """
        nonlocal successful_attempts, feasible_iterate_attempts, candidate_attempts
        limits = share_limits(active_tuple)
        if limits is None:
            return None
        lower, upper = limits

        to_beat = closest_so_far()
        mixes: list[np.ndarray] = []
        ranks: list[float] = []
        for solved, accepted in optimize_starts(
            starting_mixes(units, lower, upper, random_starts, rng),
            lower,
            upper,
            maxiter,
            loss_and_gradient,
            units,
            FULL_PRECISION if collect_candidates else SCREEN_PRECISION,
        ):
            candidate_attempts += 1
            if not accepted or not np.all(np.isfinite(solved)):
                continue
            mix = fill_batch(solved, lower, upper)
            mixes.append(mix)
            masses = scale.weigh(mix)
            if masses is None:
                # This start rounds to an infeasible dose vector; other starts
                # and active sets may still yield a dispensable recipe.
                continue
            if not collect_candidates:
                ranks.append(recipe_rank(masses))
            elif accepted == "converged":
                successful_attempts += 1
                add_candidate(masses, "success", mix)
            else:
                feasible_iterate_attempts += 1
                add_candidate(masses, "feasible_iterate", mix)
        if not collect_candidates:
            return min(ranks, default=None)
        if not mixes:
            return None

        closest = min(mixes, key=color_miss)
        if tolerance is not None and color_miss(closest) <= tolerance and prices.any():
            candidate_attempts += 1
            if settle_cost(closest, lower, upper):
                successful_attempts += 1
                return closest_so_far()

        # Many mixes share the closest color. Settle simple ones, with no other materials,
        # until one keeps its match on the scale. Others must then be visibly closer.
        enough = color_miss(closest) + SETTLED_DELTA_E
        weights = [np.ones(len(ingredients)), *rng.normal(size=(SIMPLE_MIXES - 1, len(ingredients)))]
        simple = (simple_mix(closest, lower, upper, units, ingredient_ks, weight) for weight in weights)
        best = settle_color(
            ((mix, lower, scale.own_materials(mix, lower, upper)) for mix in simple),
            to_beat + EQUAL_FIT_DELTA_E, enough)
        settle_color(
            ((mix, lower, upper) for mix in sorted(mixes, key=rounded_miss)),
            min(best - EQUAL_FIT_DELTA_E, to_beat), enough)
        return closest_so_far()

    def good_enough(closest: float | None) -> bool:
        """An excellent fit ends the search unless cost still has to be compared."""
        return closest is not None and closest <= EQUAL_FIT_DELTA_E and tolerance is None

    # Solving every active set from every random start is exponential in the
    # material count. Beyond a small palette, cascade instead: one cheap probe
    # over every set, then more starts over progressively fewer survivors, then
    # the full multistart on the finalists.
    refined_sets = len(candidate_sets)
    search_strategy = "exhaustive"
    if len(candidate_sets) <= EXHAUSTIVE_SET_LIMIT:
        for active_tuple in candidate_sets:
            if good_enough(solve_active_set(active_tuple, MAX_RANDOM_STARTS, FULL_SEARCH_MAXITER)):
                break
    else:
        search_strategy = "screened"
        shortlist = list(candidate_sets)
        for random_starts, keep in SCREEN_CASCADE:
            ranked: list[tuple[float, tuple[int, ...]]] = []
            for active_tuple in shortlist:
                probe = solve_active_set(
                    active_tuple,
                    random_starts,
                    SCREEN_MAXITER,
                    collect_candidates=False,
                )
                if probe is not None:
                    ranked.append((probe, active_tuple))
            # Screening only ranks sets. Every recipe comes from the full solve below.
            shortlist = [active_tuple for _, active_tuple in sorted(ranked)[:keep]]
        refined_sets = len(shortlist)
        for active_tuple in shortlist:
            if good_enough(solve_active_set(active_tuple, MAX_RANDOM_STARTS, FULL_SEARCH_MAXITER)):
                break

    if not candidates:
        raise CodedError("The formulation optimizer could not find a feasible recipe", code="no_feasible_recipe")

    # Rank on the dispensed CIEDE2000. Among fits that look the same, prefer fewer materials.
    looks_the_same = closest_so_far() + EQUAL_FIT_DELTA_E

    def color_rank(candidate: Candidate) -> tuple[float, int, float]:
        return (
            max(candidate.delta_e, looks_the_same), np.count_nonzero(candidate.masses), candidate.delta_e)

    def cost_rank(candidate: Candidate) -> tuple[float, ...]:
        # Costs that differ only by floating-point noise are equal.
        return round(candidate.cost / batch_kg, 9), *color_rank(candidate)

    def leave_out_materials(recipe: Candidate) -> Candidate:
        """Drop materials, the least important first, while the color still looks the same."""
        required = prepared_constraints.locked | set(prepared_constraints.fixed)
        used = np.flatnonzero(recipe.masses)
        for index in sorted(set(used.tolist()) - required, key=lambda index: recipe.masses[index] / units[index]):
            limits = share_limits(set(used.tolist()) - {index})
            if limits is None:
                continue
            mix = fill_batch(recipe.masses / batch_kg, *limits)
            if settle_color([(mix, *limits)], looks_the_same, 0.0) < looks_the_same:
                return leave_out_materials(candidates[-1])
        return recipe

    within_tolerance = [
        candidate for candidate in candidates if tolerance is not None and candidate.delta_e <= tolerance]
    if within_tolerance:
        best = min(within_tolerance, key=cost_rank)
        masses = best.masses
        optimization_objective = "lowest_cost_within_color_tolerance"
    else:
        best = leave_out_materials(min(candidates, key=color_rank))
        masses = scale.improve(best.masses, best.masses > 0, dispensed_miss, SETTLED_DELTA_E)
        # One more material has to make a visible difference.
        masses = scale.improve(masses, np.ones(len(ingredients), dtype=bool), dispensed_miss, EQUAL_FIT_DELTA_E)
        optimization_objective = (
            "color_fit" if tolerance is None else "color_fit_no_candidate_within_tolerance")

    predicted_rgb = _mixed_rgb(masses / batch_kg, ingredient_ks)
    predicted = Color(*np.rint(predicted_rgb).astype(int).tolist())
    predicted_lab = rgb_to_lab(predicted_rgb)
    distance = delta_e_2000(target_lab, predicted_lab)
    reachability = _explain_reachability(
        target_lab,
        predicted_lab,
        distance,
        best.continuous_delta_e,
        ingredient_ks,
        ingredients,
        caps,
        constraints,
        prepared_constraints,
        batch_kg,
    )
    precision = _decimal_places(prepared_constraints.scale)

    def recipe_rows(dispensed: np.ndarray) -> list[dict]:
        return [
            {
                "name": ingredient.name,
                "color": ingredient.color.hex,
                "mass_kg": round(float(mass), precision),
                "percentage": round(float(mass / batch_kg * 100), 3),
                "available_kg": ingredient.available_kg,
                "cost": round(float(mass) * ingredient.cost_per_kg, 2),
                "strength": ingredient.strength,
            }
            for ingredient, mass in zip(ingredients, dispensed, strict=True)
        ]

    rows = recipe_rows(masses)
    alternatives = []
    # Other recipes the scale can weigh, cheapest first. The chosen one is not repeated.
    seen = {tuple(np.rint(masses / prepared_constraints.scale).astype(int))}
    for candidate in sorted(within_tolerance, key=cost_rank):
        steps = tuple(np.rint(candidate.masses / prepared_constraints.scale).astype(int))
        if steps in seen:
            continue
        seen.add(steps)
        option = recipe_rows(candidate.masses)
        alternatives.append({
            "delta_e": round(candidate.delta_e, 2),
            "total_cost": round(sum(row["cost"] for row in option), 2),
            "recipe": option,
        })
        if len(alternatives) == MAX_ALTERNATIVES:
            break

    return {
        "target": color_payload(target),
        "predicted": color_payload(predicted),
        # Display hexes are rounded to 8 bits. Preserve the solver values for follow-up tools.
        "comparison_lab": {
            "target": target_lab.tolist(),
            "predicted": predicted_lab.tolist(),
        },
        "batch_kg": batch_kg,
        "delta_e": round(distance, 2),
        "delta_e_metric": "CIEDE2000",
        "quality": quality_label(distance),
        "target_reachability": reachability,
        "optimization_objective": optimization_objective,
        "optimizer_status": best.status,
        "successful_attempts": successful_attempts,
        "feasible_iterate_attempts": feasible_iterate_attempts,
        "candidate_attempts": candidate_attempts,
        "search_strategy": search_strategy,
        "candidate_sets_considered": len(candidate_sets),
        "candidate_sets_refined": refined_sets,
        "dispensing_unit_kg": prepared_constraints.scale,
        "total_mass_kg": round(sum(row["mass_kg"] for row in rows), precision),
        "total_cost": round(sum(row["cost"] for row in rows), 2),
        "recipe": rows,
        "alternatives": alternatives,
        "model": "RGB visual interpolation prototype",
        "model_version": MODEL_VERSION,
        "model_semantics": "visual_interpolation_demo",
        "physical_formulation_claim": False,
        "model_limitations": [
            "rgb_channels_are_not_measured_spectra",
            "material_strength_is_relative_not_calibrated_concentration",
            "finite_thickness_and_substrate_are_not_modeled",
        ],
        "residual_model_version": None,
        "calibration_version": None,
        "optimizer_version": OPTIMIZER_VERSION,
        "calibration_status": CALIBRATION_STATUS,
        "uncertainty": {
            "status": "unavailable",
            "reason": "No measured spectral calibration dataset is configured",
        },
        "input_provenance": {
            "target": "user_supplied_hex",
            "target_semantics": "digital_model_fit",
            "materials": "user_supplied_inventory",
            "material_lots": "not_provided",
            "process_conditions": "not_provided",
        },
        "disclaimer": "Estimated digital match. Calibrate with measured production samples before manufacturing.",
    }
