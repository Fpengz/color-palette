from __future__ import annotations

import math

import numpy as np
from scipy.optimize import minimize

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
    SPARSITY_WEIGHT,
    optimize_starts,
    select_optimizer_backend,
)
from app.formulation.optimization.objective import (
    _color_loss_and_gradient,
    _project_capped_simplex,
)
from app.formulation.policy import (
    PreparedRecipePolicy,
    RecipeConstraints,
    _decimal_places,
    minimum_material_count,
)
from app.formulation.reachability import _explain_reachability
from app.formulation.types import Ingredient
from app.native import load_solver

MODEL_VERSION = "digital-km-prototype-v1"
CALIBRATION_STATUS = "uncalibrated"
OPTIMIZER_VERSION = "slsqp-refine-rust-screen-v8"
MAX_RANDOM_STARTS = 18
EARLY_STOP_DELTA_E = 0.05
MAX_ALTERNATIVES = 3
# Moving one scale step must gain at least this much, or the simpler recipe stays.
ROUNDING_GAIN_DELTA_E = 0.02
MAX_ROUNDING_MOVES = 12
FULL_SEARCH_MAXITER = 350
# Screening only has to rank active sets, so it converges loosely.
SCREEN_MAXITER = 60
# (extra random starts, sets kept) per screening round. Ranking active sets from
# a single probe shortlists badly (~1.3 Delta E behind an exhaustive search on a
# 6-material benchmark); probing every set four times ranks well but does not
# scale, so a cheap pass shortlists before the more careful one (~0.6 behind).
# That residual is close to the multistart's own run-to-run spread: on the same
# benchmark, 18 / 12 / 8 / 4 random starts scored 10.15 / 10.88 / 10.85 / 10.43,
# so this problem is multimodal enough that budget and luck are hard to separate.
SCREEN_CASCADE = ((0, 40), (4, 12))
# Small palettes stay exhaustive; five materials produce 31 sets.
EXHAUSTIVE_SET_LIMIT = 40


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

    def loss_and_gradient(fractions: np.ndarray) -> tuple[float, np.ndarray]:
        safe_fractions = np.maximum(fractions, 0.0)
        color, gradient = _color_loss_and_gradient(safe_fractions, ingredient_ks, target_lab)
        # Very small sparsity pressure makes shop-floor recipes easier without masking color fit.
        root = np.sqrt(safe_fractions + 1e-8)
        gradient = np.where(fractions < 0.0, 0.0, gradient + SPARSITY_WEIGHT * 0.5 / root)
        return color + SPARSITY_WEIGHT * float(root.sum()), gradient

    def loss(fractions: np.ndarray) -> float:
        return loss_and_gradient(fractions)[0]

    # Every candidate is scored on the dose vector that would actually be
    # dispensed, so ranking and the reported Delta E describe the same recipe.
    candidates: list[tuple[np.ndarray, float, float, float, str, float]] = []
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
    solver = load_solver()
    reference_backend = select_optimizer_backend()
    screening_backend = select_optimizer_backend(solver)
    available_kg = np.array([item.available_kg for item in ingredients], dtype=float)
    costs = np.array([item.cost_per_kg for item in ingredients], dtype=float)
    candidate_attempts = 0

    def solve_active_set(
        active_tuple: tuple[int, ...],
        random_starts: int,
        maxiter: int,
        accelerated: bool = False,
        collect_candidates: bool = True,
    ) -> float | None:
        """Solve one active set, collect its candidates, return its best Delta E.

        ``accelerated`` picks the Rust backend, which is ~3x faster but is a
        first-order method: on high-contrast material sets it settles for a
        worse stationary point than SLSQP. Screening only has to rank active
        sets, so it takes that trade; refinement, which decides the recipe
        actually shipped, does not.
        """
        nonlocal successful_attempts, feasible_iterate_attempts, candidate_attempts
        active = set(active_tuple)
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

        residual_total = 1.0 - float(lower.sum())
        residual_caps = upper - lower
        if residual_total < 1e-9:
            starts = [lower]
        else:
            try:
                starts = [
                    lower + _project_capped_simplex(
                        np.ones(len(ingredients)) / len(ingredients) - lower,
                        residual_caps,
                        total=residual_total,
                    )
                ]
                for _ in range(random_starts):
                    starts.append(
                        lower + _project_capped_simplex(
                            rng.random(len(ingredients)) - lower,
                            residual_caps,
                            total=residual_total,
                        )
                    )
            except ValueError:
                return None

        best_delta_e: float | None = None
        for solved, accepted in optimize_starts(
            np.asarray(starts, dtype=float),
            lower,
            upper,
            ingredient_ks,
            target_lab,
            maxiter,
            loss_and_gradient,
            screening_backend if accelerated else reference_backend,
        ):
            candidate_attempts += 1
            if not accepted or not np.all(np.isfinite(solved)):
                continue
            current = (
                lower
                if residual_total < 1e-9
                else lower + _project_capped_simplex(solved - lower, residual_caps, total=residual_total)
            )
            if (
                not np.all(np.isfinite(current))
                or abs(float(current.sum()) - 1.0) > 1e-7
                or np.any(current < lower - 1e-8)
                or np.any(current > upper + 1e-8)
            ):
                continue
            try:
                current_masses = prepared_constraints.round_masses(
                    current * batch_kg,
                    available_kg,
                    batch_kg,
                )
                prepared_constraints.validate_masses(
                    current_masses,
                    ingredients,
                    batch_kg,
                    constraints.preferred_ingredient_count,
                )
            except ValueError:
                # This start rounds to an infeasible dose vector; other starts
                # and active sets may still yield a dispensable recipe.
                continue
            if accepted == "converged" and collect_candidates:
                successful_attempts += 1
            elif collect_candidates:
                feasible_iterate_attempts += 1
            current_fractions = current_masses / batch_kg
            current_delta_e = delta_e_2000(target_lab, _mixed_lab(current_fractions, ingredient_ks))
            current_status = "success" if accepted == "converged" else "feasible_iterate"
            if collect_candidates:
                # Keep the pre-rounding fit so the response can separate the
                # cost of scale rounding from the cost of the constraints.
                candidates.append((
                    current_masses,
                    loss(current_fractions),
                    current_delta_e,
                    float(current_masses @ costs),
                    current_status,
                    delta_e_2000(target_lab, _mixed_lab(current, ingredient_ks)),
                ))
            if best_delta_e is None or current_delta_e < best_delta_e:
                best_delta_e = current_delta_e

        if collect_candidates and constraints.color_tolerance_delta_e is not None:
            tolerance = constraints.color_tolerance_delta_e
            equality = {
                "type": "eq",
                "fun": lambda values: float(values.sum() - 1.0),
                "jac": lambda values: np.ones_like(values),
            }
            color_constraint = {
                "type": "ineq",
                "fun": lambda values: float(
                    tolerance - delta_e_2000(target_lab, _mixed_lab(values, ingredient_ks))
                ),
            }
            bounds = [(float(low), float(high)) for low, high in zip(lower, upper, strict=True)]
            for start in starts:
                result = minimize(
                    lambda values: float(values @ costs),
                    start,
                    jac=lambda values: costs,
                    method="SLSQP",
                    bounds=bounds,
                    constraints=(equality, color_constraint),
                    options={"maxiter": maxiter, "ftol": 1e-11, "disp": False},
                )
                if not np.all(np.isfinite(result.x)):
                    continue
                current = lower + _project_capped_simplex(
                    result.x - lower,
                    residual_caps,
                    total=residual_total,
                )
                continuous_delta_e = delta_e_2000(
                    target_lab,
                    _mixed_lab(current, ingredient_ks),
                )
                if continuous_delta_e > tolerance + 1e-7:
                    continue
                try:
                    current_masses = prepared_constraints.round_masses(
                        current * batch_kg,
                        available_kg,
                        batch_kg,
                    )
                    prepared_constraints.validate_masses(
                        current_masses,
                        ingredients,
                        batch_kg,
                        constraints.preferred_ingredient_count,
                    )
                except ValueError:
                    continue
                current_fractions = current_masses / batch_kg
                dispensed_delta_e = delta_e_2000(
                    target_lab,
                    _mixed_lab(current_fractions, ingredient_ks),
                )
                if dispensed_delta_e > tolerance + 1e-7:
                    continue
                candidates.append((
                    current_masses,
                    loss(current_fractions),
                    dispensed_delta_e,
                    float(current_masses @ costs),
                    "cost_optimized",
                    continuous_delta_e,
                ))
                successful_attempts += 1
                candidate_attempts += 1
        return best_delta_e

    def good_enough(best_delta_e: float | None) -> bool:
        """An excellent fit ends the search unless cost still has to be compared."""
        return (
            best_delta_e is not None
            and best_delta_e <= EARLY_STOP_DELTA_E
            and constraints.color_tolerance_delta_e is None
        )

    # Solving every active set from every random start is exponential in the
    # material count. Beyond a small palette, cascade instead: one cheap probe
    # over every set, then more starts over progressively fewer survivors, then
    # the full multistart on the finalists. One probe alone ranks sets too
    # poorly to shortlist on, and probing everything four times does not scale.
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
                    accelerated=True,
                    collect_candidates=False,
                )
                if probe is not None:
                    ranked.append((probe, active_tuple))
            # Screening is never allowed to finish a solve. Its candidates are
            # only rankings; every shipped recipe comes from reference refine.
            shortlist = [active_tuple for _, active_tuple in sorted(ranked)[:keep]]
        refined_sets = len(shortlist)
        for active_tuple in shortlist:
            if good_enough(solve_active_set(active_tuple, MAX_RANDOM_STARTS, FULL_SEARCH_MAXITER)):
                break

    if not candidates:
        raise CodedError("The formulation optimizer could not find a feasible recipe", code="no_feasible_recipe")

    # Rank on the dispensed CIEDE2000 first; the sparsity-aware loss only breaks
    # ties between fits that are indistinguishable at the reported precision.
    def color_rank(candidate: tuple[np.ndarray, float, float, float, str, float]) -> tuple[float, float]:
        return round(candidate[2], 3), candidate[1]

    optimization_objective = "color_fit"
    if constraints.color_tolerance_delta_e is not None:
        within_tolerance = [candidate for candidate in candidates if candidate[2] <= constraints.color_tolerance_delta_e]
        if within_tolerance:
            best = min(within_tolerance, key=lambda candidate: (candidate[3], *color_rank(candidate)))
            optimization_objective = "lowest_cost_within_color_tolerance"
        else:
            best = min(candidates, key=color_rank)
            optimization_objective = "color_fit_no_candidate_within_tolerance"
    else:
        best = min(candidates, key=color_rank)
    masses, _, _, _, best_status, best_continuous_delta_e = best

    def improve_rounding(start: np.ndarray) -> np.ndarray:
        """Move single scale steps between materials while the match gets clearly better.

        A strong pigment in a small batch may need only a few steps, so rounding each
        dose to the nearest step can cost more color than the solver gained.
        """
        current = start
        distance = delta_e_2000(target_lab, _mixed_lab(current / batch_kg, ingredient_ks))
        for _ in range(MAX_ROUNDING_MOVES):
            choices = []
            for giver in range(len(ingredients)):
                for taker in range(len(ingredients)):
                    if giver == taker or current[giver] <= 0:
                        continue
                    moved = current.copy()
                    moved[giver] = max(0.0, moved[giver] - prepared_constraints.scale)
                    moved[taker] += prepared_constraints.scale
                    if moved[taker] > available_kg[taker] + 1e-9:
                        continue
                    try:
                        prepared_constraints.validate_masses(
                            moved, ingredients, batch_kg, constraints.preferred_ingredient_count)
                    except ValueError:
                        continue
                    choices.append((delta_e_2000(target_lab, _mixed_lab(moved / batch_kg, ingredient_ks)), moved))
            if not choices:
                break
            closest, moved = min(choices, key=lambda choice: choice[0])
            if closest > distance - ROUNDING_GAIN_DELTA_E:
                break
            current, distance = moved, closest
        return current

    # A cheaper recipe within the tolerance was asked for, so do not trade cost for color.
    if optimization_objective != "lowest_cost_within_color_tolerance":
        masses = improve_rounding(masses)

    predicted_rgb = _mixed_rgb(masses / batch_kg, ingredient_ks)
    predicted = Color(*np.rint(predicted_rgb).astype(int).tolist())
    predicted_lab = rgb_to_lab(predicted_rgb)
    distance = delta_e_2000(target_lab, predicted_lab)
    reachability = _explain_reachability(
        target_lab,
        predicted_lab,
        distance,
        best_continuous_delta_e,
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
    if constraints.color_tolerance_delta_e is not None:
        # Other recipes the scale can weigh, cheapest first. The chosen one is not repeated.
        seen = {tuple(np.rint(masses / prepared_constraints.scale).astype(int))}
        for candidate in sorted(within_tolerance, key=lambda item: (item[3], *color_rank(item))):
            units = tuple(np.rint(candidate[0] / prepared_constraints.scale).astype(int))
            if units in seen:
                continue
            seen.add(units)
            option = recipe_rows(candidate[0])
            alternatives.append({
                "delta_e": round(candidate[2], 2),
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
        "optimizer_status": best_status,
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
