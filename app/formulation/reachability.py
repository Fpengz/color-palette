from __future__ import annotations

import math

import numpy as np

from app.color import delta_e_2000, linear_to_lab, rgb_to_lab
from app.formulation.models.kubelka_munk import _ks_to_reflectance, _mixed_lab
from app.formulation.optimization.backends import optimize_starts
from app.formulation.optimization.objective import (
    difference_and_gradient,
    fill_batch,
    share_units,
    starting_mixes,
)
from app.formulation.policy import PreparedRecipePolicy, RecipeConstraints
from app.formulation.types import Ingredient

# Above this the response explains why the target was not matched.
REACHABILITY_DELTA_E = 2.0
UNREACHABLE_DELTA_E = 5.0
# A cause is only reported when it costs at least this much color accuracy.
SIGNIFICANT_PENALTY_DELTA_E = 0.5
LIGHTNESS_TOLERANCE = 1.0
CHROMA_TOLERANCE = 2.0
HUE_TOLERANCE = 5.0
# Constraint identifiers travel as codes so an interface can localize them; the
# English labels below are only for the message an API client reads directly.
CONSTRAINT_LABELS = {
    "minimum_dose": "minimum dose",
    "ingredient_count": "ingredient count limit",
    "mutual_exclusivity": "mutually exclusive materials",
    "locked_materials": "locked materials",
    "correction_doses": "fixed correction doses",
}


def _chroma_hue(lab: np.ndarray) -> tuple[float, float]:
    """Return CIELAB chroma and hue angle in degrees."""
    chroma = math.hypot(float(lab[1]), float(lab[2]))
    hue = math.degrees(math.atan2(float(lab[2]), float(lab[1]))) % 360
    return chroma, hue


def _hue_separation(first: float, second: float) -> float:
    """Smallest absolute angle between two hues, in degrees."""
    difference = abs(first - second) % 360
    return min(difference, 360 - difference)


def _lightness_envelope(ingredient_ks: np.ndarray) -> tuple[float, float]:
    """Bound the L* any mixture of these materials can reach.

    A mixture's K/S is a convex combination of the material K/S values in every
    channel, and reflectance decreases monotonically with K/S. The per-channel
    minimum and maximum therefore bracket every reachable color, so the L* of
    those two envelope colors bracket every reachable lightness.
    """
    lightest = float(linear_to_lab(_ks_to_reflectance(ingredient_ks.min(axis=0)))[0])
    darkest = float(linear_to_lab(_ks_to_reflectance(ingredient_ks.max(axis=0)))[0])
    return lightest, darkest


def _best_continuous_mixture(
    ingredient_ks: np.ndarray,
    target_lab: np.ndarray,
    lower: np.ndarray,
    caps: np.ndarray,
    starts: int = 16,
) -> tuple[float, np.ndarray] | None:
    """Best CIEDE2000 a continuous mixture can reach between `lower` and `caps` alone.

    This ignores dispensing precision and every other shop-floor constraint, so it
    isolates how much of the color gap comes from the materials or the resin share.
    Eight starts missed the closest mix for a few saturated colors.
    """
    if float(caps.sum()) < 1 - 1e-9:
        return None
    units = share_units(ingredient_ks, target_lab)

    best: tuple[float, np.ndarray] | None = None
    for solved, _ in optimize_starts(
        starting_mixes(units, lower, caps, starts, np.random.default_rng(73)),
        lower,
        caps,
        200,
        lambda mix: difference_and_gradient(mix, ingredient_ks, target_lab),
        units,
    ):
        if not np.all(np.isfinite(solved)):
            continue
        fractions = fill_batch(solved, lower, caps)
        distance = delta_e_2000(target_lab, _mixed_lab(fractions, ingredient_ks))
        if best is None or distance < best[0]:
            best = (distance, fractions)
    return best


def _explain_reachability(
    target_lab: np.ndarray,
    predicted_lab: np.ndarray,
    delta_e: float,
    continuous_delta_e: float,
    ingredient_ks: np.ndarray,
    ingredients: list[Ingredient],
    caps: np.ndarray,
    constraints: RecipeConstraints,
    prepared_constraints: PreparedRecipePolicy,
    batch_kg: float,
) -> dict:
    """Explain how close the target is and, when it is not, what is blocking it.

    The color gap is attributed to five independent causes by re-solving the
    same target under progressively fewer restrictions: the material set itself,
    the minimum resin share, the quantities in stock, the other shop-floor
    constraints, and scale rounding.
    """
    target_chroma, target_hue = _chroma_hue(target_lab)
    predicted_chroma, predicted_hue = _chroma_hue(predicted_lab)
    lightest, darkest = _lightness_envelope(ingredient_ks)
    limits: dict = {
        "lightness": {
            "target": round(float(target_lab[0]), 2),
            "predicted": round(float(predicted_lab[0]), 2),
            "inventory_max": round(lightest, 2),
            "inventory_min": round(darkest, 2),
        },
        "chroma": {"target": round(target_chroma, 2), "predicted": round(predicted_chroma, 2)},
        "hue_deg": {"target": round(target_hue, 1), "predicted": round(predicted_hue, 1)},
    }
    if delta_e < REACHABILITY_DELTA_E:
        return {
            "status": "reachable",
            "delta_e": round(delta_e, 2),
            "summary": "The inventory can reproduce this target within the model's tolerance.",
            "reasons": [],
            "suggestions": [],
            "attribution": {},
            "limits": limits,
        }

    reasons: list[dict] = []
    suggestions: list[dict] = []

    def add(collection: list[dict], code: str, message: str, **params: object) -> None:
        collection.append({"code": code, "message": message, "params": params})

    # Attribute the gap by relaxing one restriction at a time. Each reference
    # solve is an independent multistart, so clamp the chain to stay monotone:
    # a wider feasible region can never honestly score worse than a narrower one.
    # The resin share counts before the stock, because it belongs to the product:
    # restocking is only worth suggesting where that share leaves room for more.
    lower = np.zeros(len(ingredients))
    unlimited = np.ones(len(ingredients))
    gamut = held = _best_continuous_mixture(ingredient_ks, target_lab, lower, unlimited)
    if prepared_constraints.resin is not None:
        lower[prepared_constraints.resin] = prepared_constraints.resin_minimum / batch_kg
        held = _best_continuous_mixture(ingredient_ks, target_lab, lower, unlimited)
    stocked = _best_continuous_mixture(ingredient_ks, target_lab, lower, caps)
    stocked_delta_e = min(stocked[0], delta_e) if stocked else delta_e
    held_delta_e = min(held[0], stocked_delta_e) if held else stocked_delta_e
    gamut_delta_e = min(gamut[0], held_delta_e) if gamut else held_delta_e
    gamut_lab = _mixed_lab(gamut[1], ingredient_ks) if gamut else predicted_lab
    gamut_chroma, gamut_hue = _chroma_hue(gamut_lab)
    limits["chroma"]["material_best"] = round(gamut_chroma, 2)
    limits["hue_deg"]["material_best"] = round(gamut_hue, 1)
    resin_penalty = held_delta_e - gamut_delta_e
    inventory_penalty = stocked_delta_e - held_delta_e
    constraint_penalty = (
        max(0.0, continuous_delta_e - stocked_delta_e) if constraints.has_operational_constraints else 0.0
    )
    rounding_penalty = max(0.0, delta_e - continuous_delta_e)
    attribution = {
        "material_gamut_delta_e": round(gamut_delta_e, 2),
        "resin_penalty_delta_e": round(resin_penalty, 2),
        "inventory_penalty_delta_e": round(inventory_penalty, 2),
        "constraint_penalty_delta_e": round(constraint_penalty, 2),
        "dispensing_penalty_delta_e": round(rounding_penalty, 2),
    }

    # 1. The materials themselves cannot reach the target color.
    if gamut_delta_e >= REACHABILITY_DELTA_E:
        if target_lab[0] > lightest + LIGHTNESS_TOLERANCE:
            add(
                reasons,
                "target_lighter_than_inventory",
                f"No mixture of these materials can be this light: the target is L* {target_lab[0]:.1f} "
                f"but the lightest reachable color is L* {lightest:.1f}.",
                target_lightness=round(float(target_lab[0]), 1),
                inventory_max_lightness=round(lightest, 1),
            )
            add(
                suggestions,
                "add_lighter_base",
                f"Add a white or opaque base lighter than L* {target_lab[0]:.1f}.",
                required_lightness=round(float(target_lab[0]), 1),
            )
        elif target_lab[0] < darkest - LIGHTNESS_TOLERANCE:
            add(
                reasons,
                "target_darker_than_inventory",
                f"No mixture of these materials can be this dark: the target is L* {target_lab[0]:.1f} "
                f"but the darkest reachable color is L* {darkest:.1f}.",
                target_lightness=round(float(target_lab[0]), 1),
                inventory_min_lightness=round(darkest, 1),
            )
            add(
                suggestions,
                "add_darker_material",
                "Add a black or deep tinting material to the inventory.",
            )
        hue_covered = not (
            _hue_separation(target_hue, gamut_hue) > HUE_TOLERANCE
            and target_chroma > CHROMA_TOLERANCE
            and gamut_chroma > CHROMA_TOLERANCE
        )
        if target_chroma - gamut_chroma > CHROMA_TOLERANCE:
            add(
                reasons,
                "target_more_saturated_than_inventory",
                f"The target is more saturated than these materials can mix to: chroma {target_chroma:.1f} "
                f"requested against {gamut_chroma:.1f} reachable.",
                target_chroma=round(target_chroma, 1),
                reachable_chroma=round(gamut_chroma, 1),
            )
            # A hue gap gets its own, more specific suggestion below.
            if hue_covered:
                add(
                    suggestions,
                    "add_saturated_pigment",
                    f"Add a stronger pigment near hue {target_hue:.0f}°.",
                    target_hue=round(target_hue, 1),
                )
        if not hue_covered:
            nearest = sorted(
                (
                    (_hue_separation(target_hue, _chroma_hue(rgb_to_lab(np.array(item.color.rgb)))[1]), item.name)
                    for item in ingredients
                ),
                key=lambda entry: entry[0],
            )
            add(
                reasons,
                "target_hue_not_covered",
                f"No material sits close enough to the target hue: the target is at {target_hue:.0f}° "
                f"and the closest mix reaches {gamut_hue:.0f}°.",
                target_hue=round(target_hue, 1),
                reachable_hue=round(gamut_hue, 1),
                nearest_materials=[name for _, name in nearest[:2]],
            )
            add(
                suggestions,
                "add_hue_pigment",
                f"Add a pigment near hue {target_hue:.0f}°.",
                target_hue=round(target_hue, 1),
            )
        if not reasons:
            add(
                reasons,
                "outside_material_gamut",
                f"Even with unlimited stock these materials only reach {gamut_delta_e:.1f} Delta E "
                "from the target; the color range itself is the limit.",
                material_gamut_delta_e=round(gamut_delta_e, 2),
            )
            add(suggestions, "add_material", "Add a material closer to the target color.")

    # 2. The resin takes up the share that the pigments would need.
    if resin_penalty >= SIGNIFICANT_PENALTY_DELTA_E:
        percent = constraints.minimum_resin_percent
        others = 100 - prepared_constraints.resin_minimum / batch_kg * 100
        add(
            reasons,
            "resin_share_limited",
            f"Keeping at least {percent:g}% resin leaves at most {others:.4g}% for the other materials, "
            f"which costs {resin_penalty:.1f} Delta E.",
            minimum_resin_percent=percent,
            other_percent=round(others, 4),
            penalty_delta_e=round(resin_penalty, 2),
        )
        # Too dark means that the resin's own color is the limit, and stronger pigments cannot help.
        held_lab = _mixed_lab(held[1], ingredient_ks) if held else predicted_lab
        if target_lab[0] - held_lab[0] > 0.05:
            add(
                suggestions,
                "use_lighter_resin",
                "Make a small trial first, because a real white pigment covers better than this estimate. "
                "If the color stays too dark, use a resin with a lighter color.",
            )
        else:
            add(
                suggestions,
                "use_stronger_pigments",
                "Use stronger pigments. Lower the minimum resin share only if the product allows it.",
            )

    # 3. The right materials are stocked, but not in sufficient quantity.
    if inventory_penalty >= SIGNIFICANT_PENALTY_DELTA_E:
        exhausted = [
            item.name
            for item, fraction, cap in zip(ingredients, stocked[1], caps, strict=True)
            if cap < 1.0 and fraction >= cap - 1e-6
        ]
        add(
            reasons,
            "inventory_limited",
            "The closest recipe needs more material than is in stock; running out costs "
            f"{inventory_penalty:.1f} Delta E." + (f" Fully consumed: {', '.join(exhausted)}." if exhausted else ""),
            penalty_delta_e=round(inventory_penalty, 2),
            exhausted_materials=exhausted,
        )
        if exhausted:
            add(suggestions, "restock_materials", f"Restock {', '.join(exhausted)}.", materials=exhausted)
        else:
            add(suggestions, "restock_generic", "Increase the available material quantities.")

    # 4. Shop-floor constraints, not color science, are blocking the fit. Without
    # any operational constraint this residual is just multistart noise between
    # two independent solves, so there is nothing to report.
    if constraint_penalty >= SIGNIFICANT_PENALTY_DELTA_E and constraints.has_operational_constraints:
        active = []
        if prepared_constraints.minimum > 0:
            active.append("minimum_dose")
        if constraints.preferred_ingredient_count is not None:
            active.append("ingredient_count")
        if prepared_constraints.groups:
            active.append("mutual_exclusivity")
        if prepared_constraints.locked:
            active.append("locked_materials")
        if prepared_constraints.fixed:
            active.append("correction_doses")
        english = ", ".join(CONSTRAINT_LABELS[code] for code in active)
        add(
            reasons,
            "constraints_limited",
            f"The recipe constraints cost {constraint_penalty:.1f} Delta E against an unconstrained mix"
            + (f" ({english})." if active else "."),
            penalty_delta_e=round(constraint_penalty, 2),
            active_constraints=active,
        )
        add(
            suggestions,
            "relax_constraints",
            f"Relax the {CONSTRAINT_LABELS[active[0]]} to let the optimizer use a closer mix."
            if active
            else "Relax the recipe constraints.",
            constraint=active[0] if active else None,
        )

    # 5. The scale cannot dispense the doses the fit needs.
    if rounding_penalty >= SIGNIFICANT_PENALTY_DELTA_E:
        scale = prepared_constraints.scale
        add(
            reasons,
            "dispensing_granularity",
            f"Rounding to the {scale:g} kg scale increment costs {rounding_penalty:.1f} Delta E.",
            penalty_delta_e=round(rounding_penalty, 2),
            scale_increment_kg=scale,
            increment_share_percent=round(scale / batch_kg * 100, 4),
        )
        add(
            suggestions,
            "finer_scale",
            f"Use a finer scale increment than {scale:g} kg, or mix a larger batch.",
            scale_increment_kg=scale,
        )

    if not reasons:
        add(
            reasons,
            "model_fit_limit",
            f"The closest mix is {delta_e:.1f} Delta E from the target; no single restriction explains the gap.",
            delta_e=round(delta_e, 2),
        )

    status = "unreachable" if delta_e >= UNREACHABLE_DELTA_E else "approximate"
    summary = (
        f"This target is out of reach for the current inventory; the closest mix is {delta_e:.1f} Delta E away."
        if status == "unreachable"
        else f"This target is approximated to within {delta_e:.1f} Delta E rather than matched."
    )
    return {
        "status": status,
        "delta_e": round(delta_e, 2),
        "summary": summary,
        "reasons": reasons,
        "suggestions": suggestions,
        "attribution": attribution,
        "limits": limits,
    }
