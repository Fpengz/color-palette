from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from app.color import delta_e_2000, parse_hex, rgb_to_lab
from app.errors import CodedError
from app.formulation import Ingredient, RecipeConstraints, optimize_recipe
from app.formulation.digital import SCREEN_MAXITER
from app.formulation.models.kubelka_munk import (
    _cached_ingredient_ks,
    _mixed_rgb,
)
from app.formulation.policy import PreparedRecipePolicy

DEMO_INVENTORY = [
    Ingredient("Natural resin", parse_hex("#EFE9DB"), 230, 1.45, 1),
    Ingredient("Carbon black", parse_hex("#121416"), 12, 5.2, 10),
    Ingredient("Signal red", parse_hex("#D92F26"), 18, 7.1, 10),
    Ingredient("Warm yellow", parse_hex("#F2B92F"), 15, 6.85, 8),
    Ingredient("Ultramarine", parse_hex("#214E9C"), 15, 7.4, 8),
]


def test_recipe_respects_batch_mass_and_inventory() -> None:
    ingredients = [
        Ingredient("Dark gray", parse_hex("#404040"), 100),
        Ingredient("White", parse_hex("#FFFFFF"), 100),
    ]
    result = optimize_recipe("#BCBCBC", 100, ingredients)

    assert sum(row["mass_kg"] for row in result["recipe"]) == pytest.approx(100, abs=0.001)
    assert all(row["mass_kg"] <= row["available_kg"] for row in result["recipe"])
    assert result["delta_e"] < 1
    assert result["delta_e_metric"] == "CIEDE2000"


def test_insufficient_inventory_is_rejected() -> None:
    ingredients = [
        Ingredient("A", parse_hex("#000000"), 10),
        Ingredient("B", parse_hex("#FFFFFF"), 10),
    ]
    with pytest.raises(ValueError, match=r"Only 20\.000 kg"):
        optimize_recipe("#888888", 100, ingredients)


def test_rounded_recipe_conserves_mass_and_costs_use_displayed_masses() -> None:
    ingredients = [
        Ingredient("Dark gray", parse_hex("#404040"), 100, cost_per_kg=1.23),
        Ingredient("White", parse_hex("#FFFFFF"), 100, cost_per_kg=2.34),
    ]

    result = optimize_recipe("#B7B7B7", 100, ingredients)

    assert result["optimizer_status"] == "success"
    assert result["total_mass_kg"] == pytest.approx(100.0, abs=1e-9)
    assert sum(row["mass_kg"] for row in result["recipe"]) == pytest.approx(100.0, abs=1e-9)
    assert all(row["mass_kg"] <= row["available_kg"] for row in result["recipe"])
    assert all(row["mass_kg"] * 10_000 == pytest.approx(round(row["mass_kg"] * 10_000)) for row in result["recipe"])
    assert result["total_cost"] == round(sum(row["cost"] for row in result["recipe"]), 2)
    assert result["recipe"][0]["cost"] == round(result["recipe"][0]["mass_kg"] * 1.23, 2)


def test_optimizer_failure_is_not_returned_as_a_recipe(monkeypatch: pytest.MonkeyPatch) -> None:
    def failed_minimize(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(success=False, x=np.array([0.5, 0.5]))

    monkeypatch.setattr("app.formulation.optimization.backends.minimize", failed_minimize)
    ingredients = [
        Ingredient("Dark gray", parse_hex("#404040"), 100),
        Ingredient("White", parse_hex("#FFFFFF"), 100),
    ]

    with pytest.raises(ValueError, match="could not find a feasible recipe"):
        optimize_recipe("#888888", 100, ingredients)


def test_randomized_recipes_preserve_mass_and_inventory() -> None:
    ingredients = [
        Ingredient("Resin", parse_hex("#EFE9DB"), 100),
        Ingredient("Black", parse_hex("#121416"), 30, strength=10),
        Ingredient("Red", parse_hex("#D92F26"), 30, strength=10),
        Ingredient("Blue", parse_hex("#214E9C"), 30, strength=8),
    ]
    rng = np.random.default_rng(41)

    for _ in range(6):
        target = "#" + "".join(f"{value:02X}" for value in rng.integers(0, 256, size=3))
        result = optimize_recipe(target, 25, ingredients)

        assert sum(row["mass_kg"] for row in result["recipe"]) == pytest.approx(25, abs=1e-9)
        assert all(row["mass_kg"] >= 0 for row in result["recipe"])
        assert all(row["mass_kg"] <= row["available_kg"] for row in result["recipe"])


def test_operational_constraints_control_doses_and_exclusivity() -> None:
    ingredients = [
        Ingredient("Resin", parse_hex("#EFE9DB"), 10),
        Ingredient("Black", parse_hex("#121416"), 10, strength=10),
        Ingredient("Red", parse_hex("#D92F26"), 10, strength=10),
        Ingredient("Blue", parse_hex("#214E9C"), 10, strength=8),
    ]
    constraints = RecipeConstraints(
        minimum_dose_kg=0.1,
        scale_increment_kg=0.1,
        locked_materials=("Red",),
        mutually_exclusive=(("Black", "Blue"),),
        preferred_ingredient_count=2,
    )

    result = optimize_recipe("#AA4444", 1, ingredients, constraints)
    masses = {row["name"]: row["mass_kg"] for row in result["recipe"]}
    active = {name for name, mass in masses.items() if mass > 0}

    assert "Red" in active
    assert len(active) <= 2
    assert not ({"Black", "Blue"} <= active)
    assert all(mass == pytest.approx(round(mass / 0.1) * 0.1) for mass in masses.values())
    assert all(mass == 0 or mass >= 0.1 for mass in masses.values())


def test_correction_recipe_locks_a_measurable_mass() -> None:
    ingredients = [
        Ingredient("Resin", parse_hex("#EFE9DB"), 10),
        Ingredient("Red", parse_hex("#D92F26"), 10, strength=10),
        Ingredient("Blue", parse_hex("#214E9C"), 10, strength=8),
    ]
    result = optimize_recipe(
        "#AA4444",
        1,
        ingredients,
        RecipeConstraints(scale_increment_kg=0.1, correction_recipe=(("Red", 0.2),)),
    )

    row = next(row for row in result["recipe"] if row["name"] == "Red")
    assert row["mass_kg"] == pytest.approx(0.2)


def test_cost_is_secondary_to_a_declared_color_tolerance() -> None:
    ingredients = [
        Ingredient("Expensive black", parse_hex("#202020"), 1, cost_per_kg=10),
        Ingredient("Cheap white", parse_hex("#FFFFFF"), 1, cost_per_kg=1),
    ]

    result = optimize_recipe(
        "#888888",
        1,
        ingredients,
        RecipeConstraints(color_tolerance_delta_e=100),
    )

    assert result["optimization_objective"] == "lowest_cost_within_color_tolerance"
    assert result["total_cost"] == pytest.approx(1.0)
    assert result["alternatives"]
    assert all(option["delta_e"] <= 100 for option in result["alternatives"])
    assert all(option["recipe"] != result["recipe"] for option in result["alternatives"])


def test_recipes_without_a_declared_tolerance_do_not_claim_alternatives() -> None:
    result = optimize_recipe(
        "#888888",
        1,
        [
            Ingredient("Black", parse_hex("#000000"), 1),
            Ingredient("White", parse_hex("#FFFFFF"), 1),
        ],
    )

    assert result["alternatives"] == []


DEFAULT_MATERIALS = [
    Ingredient("Natural resin", parse_hex("#EFE9DB"), 230, 1.45, 1),
    Ingredient("Carbon black", parse_hex("#121416"), 12, 5.20, 10),
    Ingredient("Signal red", parse_hex("#D92F26"), 18, 7.10, 10),
    Ingredient("Warm yellow", parse_hex("#F2B92F"), 15, 6.85, 8),
    Ingredient("Ultramarine", parse_hex("#214E9C"), 15, 7.40, 8),
]


@pytest.mark.parametrize("target", ["#D8503F", "#C0B090", "#7A5544", "#3A6B8C"])
def test_default_interface_materials_match_reachable_targets(target: str) -> None:
    """The interface defaults reach these targets; a stalled search does not."""
    result = optimize_recipe(target, 100, DEFAULT_MATERIALS)

    assert result["delta_e_metric"] == "CIEDE2000"
    assert result["delta_e"] < 0.5


FULL_PALETTE = [
    Ingredient(f"M{index}", parse_hex(color), 100, 2, 4)
    for index, color in enumerate([
        "#EFE9DB", "#121416", "#D92F26", "#F2B92F", "#214E9C", "#FFFFFF",
        "#2F8F5B", "#8A2BE2", "#FF8C00", "#00CED1", "#A0522D", "#708090",
    ])
]


# Name, color, stock in kg, price per kg, strength.
PRICED_STOCK = [
    Ingredient(name, parse_hex(color), kg, price, strength)
    for name, color, kg, price, strength in [
        ("Resin", "#EDE6D6", 400, 1, 1.4), ("White", "#FAFAF7", 60, 6, 4.5), ("Black", "#141516", 12, 10, 5.2),
        ("Red", "#C8281E", 9, 10, 7.1), ("Yellow", "#F0B428", 15, 8, 6.8), ("Blue", "#1F4A9A", 8, 12, 7.5),
        ("Green", "#23804E", 6, 11, 6.5), ("Orange", "#EE7F1A", 7, 9, 6.0), ("Brown", "#7C4425", 10, 7, 5.0),
        ("Violet", "#5B3A8C", 5, 14, 7.0),
    ]
]


@pytest.mark.parametrize("target", ["#C79468", "#A087A4", "#FAF6E5"])
def test_rounding_keeps_a_match_that_needs_very_strong_pigments(target: str) -> None:
    """One 0.1 g step of M8 or M9 shifts these colors, and rounding cost ΔE00 2.19, 1.61 and 5.64."""
    assert optimize_recipe(target, 100, FULL_PALETTE)["delta_e"] <= 0.02


@pytest.mark.parametrize("target", ["#597889", "#53D25A", "#3D7488", "#61D6D5"])
def test_a_recipe_uses_no_more_materials_than_it_needs(target: str) -> None:
    """Workers weigh every one of them. Four are enough for any color this stock can match."""
    result = optimize_recipe(target, 100, FULL_PALETTE)

    assert result["delta_e"] <= 0.05
    assert sum(row["mass_kg"] > 0 for row in result["recipe"]) <= 4


@pytest.mark.parametrize(("target", "closest"), [("#D15473", 1.76), ("#E73480", 6.68), ("#F30824", 3.50)])
def test_a_color_that_no_mix_matches_gets_the_closest_one(target: str, closest: float) -> None:
    """Stalled solves stopped at ΔE00 15.51, 22.22 and 5.44.

    With this much stock the closest mix needs at most three materials. The expected
    values come from solving every set of three with a different method.
    """
    assert optimize_recipe(target, 100, FULL_PALETTE)["delta_e"] == pytest.approx(closest, abs=0.015)


@pytest.mark.parametrize("target", ["#7A5544", "#8B5A3C", "#808080"])
def test_minimum_dose_search_stays_accurate_on_a_full_palette(target: str) -> None:
    """With an unscaled objective these scored ΔE00 6.30, 6.27 and 4.00."""
    result = optimize_recipe(
        target, 100, FULL_PALETTE, RecipeConstraints(minimum_dose_kg=0.5, scale_increment_kg=0.1)
    )

    assert result["delta_e"] < 0.5
    assert sum(row["mass_kg"] > 0 for row in result["recipe"]) <= 4


def test_screening_keeps_the_set_that_matches() -> None:
    """A faster screening method dropped it, so the recipe missed by ΔE00 6.96."""
    stock = [FULL_PALETTE[index] for index in (0, 1, 3, 5, 7, 8, 10)]

    result = optimize_recipe("#B0816F", 100, stock, RecipeConstraints(preferred_ingredient_count=4))

    assert result["search_strategy"] == "screened"
    assert result["delta_e"] < 0.2


def test_cost_optimization_searches_for_the_cheapest_feasible_recipe() -> None:
    result = optimize_recipe(
        "#000000",
        1,
        [
            Ingredient("Expensive exact match", parse_hex("#000000"), 1, cost_per_kg=100),
            Ingredient("Cheap near match", parse_hex("#101010"), 1, cost_per_kg=1),
        ],
        RecipeConstraints(color_tolerance_delta_e=3),
    )

    assert result["optimization_objective"] == "lowest_cost_within_color_tolerance"
    assert result["total_cost"] == pytest.approx(1.0)
    assert result["delta_e"] <= 3


@pytest.mark.parametrize(("target", "cheapest"), [
    ("#5A7771", 262.35), ("#407C9D", 294.02), ("#689533", 326.69),
    ("#A9763C", 285.49), ("#BB9041", 274.12), ("#E67E46", 269.95),
])
def test_the_lowest_cost_option_finds_the_cheapest_recipe(target: str, cheapest: float) -> None:
    """The cheapest mix lies on the edge of the tolerance, where rounding tipped it over.

    The search then fell back to an exact match that cost up to 58% more. The expected
    costs come from linear programs over the edge of the tolerance.
    """
    result = optimize_recipe(target, 230, PRICED_STOCK, RecipeConstraints(color_tolerance_delta_e=1.0))

    assert result["optimization_objective"] == "lowest_cost_within_color_tolerance"
    assert result["delta_e"] <= 1
    assert result["total_cost"] == pytest.approx(cheapest, abs=0.02)
    # Four materials are enough, besides those that are used up.
    assert sum(0 < row["mass_kg"] < row["available_kg"] for row in result["recipe"]) <= 4


@pytest.mark.parametrize("target", ["#5A7771", "#A9763C"])
def test_the_recipe_does_not_depend_on_the_currency(target: str) -> None:
    recipes = []
    for rate in (1, 100, 0.0071):
        stock = [replace(item, cost_per_kg=item.cost_per_kg * rate) for item in PRICED_STOCK]
        result = optimize_recipe(target, 230, stock, RecipeConstraints(color_tolerance_delta_e=1.0))
        recipes.append([row["mass_kg"] for row in result["recipe"]])

    assert recipes[0] == recipes[1] == recipes[2]


def test_a_coarse_scale_still_gets_a_cheap_recipe() -> None:
    """A dose may have to go to the step below or above. This cost 517.60 before."""
    result = optimize_recipe(
        "#C8D3C6", 230, PRICED_STOCK, RecipeConstraints(color_tolerance_delta_e=1.0, scale_increment_kg=0.1)
    )

    assert result["delta_e"] <= 1
    assert result["total_cost"] < 235


def test_screening_keeps_a_cheap_set() -> None:
    """Ranking the sets by color alone dropped this one, and the recipe cost 252.60."""
    result = optimize_recipe("#929F70", 230, PRICED_STOCK, RecipeConstraints(
        minimum_dose_kg=0.5, scale_increment_kg=0.1, color_tolerance_delta_e=2.0))

    assert result["search_strategy"] == "screened"
    assert result["delta_e"] <= 2
    assert result["total_cost"] < 249


def test_equal_prices_leave_the_choice_to_the_color() -> None:
    stock = [replace(item, cost_per_kg=3) for item in PRICED_STOCK]

    result = optimize_recipe("#5A7771", 230, stock, RecipeConstraints(color_tolerance_delta_e=1.0))

    assert result["delta_e"] <= 0.01


def test_rounding_to_the_scale_keeps_a_small_batch_close() -> None:
    """The solver wants less black than one scale step, but none at all is worse."""
    result = optimize_recipe("#888888", 1, [
        Ingredient("Black", parse_hex("#000000"), 1), Ingredient("White", parse_hex("#FFFFFF"), 1),
    ])

    assert result["recipe"][0]["mass_kg"] == pytest.approx(0.0001)
    assert result["total_mass_kg"] == pytest.approx(1)


def test_rounding_never_drops_a_locked_material() -> None:
    """Moving its last scale step away would match better but break the rule."""
    result = optimize_recipe("#FFFFFF", 1, [
        Ingredient("Black", parse_hex("#000000"), 1), Ingredient("White", parse_hex("#FFFFFF"), 1),
    ], RecipeConstraints(locked_materials=("Black",)))

    assert result["recipe"][0]["mass_kg"] == pytest.approx(0.0001)


def test_minimum_dose_does_not_hide_a_valid_five_material_recipe() -> None:
    ingredients = [
        Ingredient(f"M{index}", parse_hex("#808080"), 1)
        for index in range(5)
    ]

    result = optimize_recipe(
        "#808080",
        5,
        ingredients,
        RecipeConstraints(minimum_dose_kg=0.1, scale_increment_kg=0.1),
    )

    assert result["total_mass_kg"] == pytest.approx(5)
    assert sum(row["mass_kg"] > 0 for row in result["recipe"]) == 5


def test_zero_correction_dose_does_not_activate_a_mutually_exclusive_material() -> None:
    result = optimize_recipe(
        "#FFFFFF",
        1,
        [
            Ingredient("Black", parse_hex("#000000"), 1),
            Ingredient("White", parse_hex("#FFFFFF"), 1),
        ],
        RecipeConstraints(
            scale_increment_kg=0.1,
            correction_recipe=(("Black", 0.0),),
            mutually_exclusive=(("Black", "White"),),
        ),
    )

    masses = {row["name"]: row["mass_kg"] for row in result["recipe"]}
    assert masses["Black"] == pytest.approx(0)
    assert masses["White"] == pytest.approx(1)


def test_screening_never_ships_a_screen_only_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    ingredients = [Ingredient(f"M{index}", parse_hex("#808080"), 1) for index in range(8)]

    def fake_optimizer(starts: np.ndarray, *args: object) -> list[tuple[np.ndarray, str]]:
        # Screening returns the uniform point and the full solve its last random
        # start, so a screening candidate in the recipe would be visible.
        screening = args[2] == SCREEN_MAXITER
        return [(starts[0] if screening else starts[-1], "converged")]

    monkeypatch.setattr("app.formulation.digital.optimize_starts", fake_optimizer)

    result = optimize_recipe(
        "#808080",
        1,
        ingredients,
        RecipeConstraints(
            minimum_dose_kg=0.1,
            scale_increment_kg=0.01,
            preferred_ingredient_count=4,
        ),
    )

    masses = [row["mass_kg"] for row in result["recipe"]]
    assert result["search_strategy"] == "screened"
    assert masses != [0.25, 0.25, 0.25, 0.25, 0, 0, 0, 0]


def test_dispensing_rounding_spreads_leftover_units_across_materials() -> None:
    policy = PreparedRecipePolicy({}, frozenset(), (), {}, 0.0, 1.0)
    masses = policy.round_masses(np.full(8, 0.5), np.full(8, 10.0), 4.0)

    # Largest-remainder apportionment gives one unit each to the four biggest
    # shortfalls; handing every leftover unit to a single material would
    # produce [4, 0, 0, 0, 0, 0, 0, 0] and destroy the recipe.
    assert sorted(masses.tolist()) == [0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0]
    assert masses.sum() == pytest.approx(4.0)


def test_dispensing_rounding_stays_close_to_the_continuous_recipe() -> None:
    continuous = np.array([2.6, 2.6, 2.6, 1.6, 0.6])
    policy = PreparedRecipePolicy({}, frozenset(), (), {}, 0.0, 1.0)
    masses = policy.round_masses(continuous, np.full(5, 10.0), 10.0)

    assert masses.sum() == pytest.approx(10.0)
    assert np.max(np.abs(masses - continuous)) <= 1.0


def test_locked_materials_beyond_the_sparse_search_cap_stay_feasible() -> None:
    constraints = RecipeConstraints(
        minimum_dose_kg=1.0,
        locked_materials=tuple(item.name for item in DEMO_INVENTORY),
    )

    result = optimize_recipe("#EE4C3A", 230, DEMO_INVENTORY, constraints)
    masses = {row["name"]: row["mass_kg"] for row in result["recipe"]}

    assert all(mass >= 1.0 for mass in masses.values())
    assert sum(masses.values()) == pytest.approx(230, abs=1e-9)


def test_reported_delta_e_describes_the_dispensed_recipe() -> None:
    constraints = RecipeConstraints(scale_increment_kg=0.1, minimum_dose_kg=0.3)
    result = optimize_recipe("#462059", 230, DEMO_INVENTORY, constraints)

    ingredient_ks = np.asarray(
        [_cached_ingredient_ks(item.color.rgb, item.strength) for item in DEMO_INVENTORY],
        dtype=float,
    )
    fractions = np.array([row["mass_kg"] for row in result["recipe"]]) / 230
    dispensed = delta_e_2000(
        rgb_to_lab(np.array(parse_hex("#462059").rgb)),
        rgb_to_lab(_mixed_rgb(fractions, ingredient_ks)),
    )

    assert result["delta_e"] == pytest.approx(round(dispensed, 2), abs=0.01)
    # Ranking candidates by their continuous pre-rounding loss used to ship a
    # recipe ~10 Delta E worse than one the optimizer had already computed.
    assert result["delta_e"] < 20


def _codes(entries: list[dict]) -> set[str]:
    return {entry["code"] for entry in entries}


def test_a_reachable_target_carries_no_explanation() -> None:
    ingredients = [
        Ingredient("Dark gray", parse_hex("#404040"), 100),
        Ingredient("White", parse_hex("#FFFFFF"), 100),
    ]

    reachability = optimize_recipe("#BCBCBC", 100, ingredients)["target_reachability"]

    assert reachability["status"] == "reachable"
    assert reachability["reasons"] == []
    assert reachability["suggestions"] == []


def test_target_lighter_than_every_material_is_explained() -> None:
    ingredients = [
        Ingredient("Charcoal", parse_hex("#404040"), 100),
        Ingredient("Ink", parse_hex("#121416"), 100, strength=10),
    ]

    result = optimize_recipe("#FFFFFF", 100, ingredients)
    reachability = result["target_reachability"]

    assert reachability["status"] == "unreachable"
    assert "target_lighter_than_inventory" in _codes(reachability["reasons"])
    assert "add_lighter_base" in _codes(reachability["suggestions"])
    # The lightness envelope is a hard bound, not an observation of one mix.
    assert reachability["limits"]["lightness"]["inventory_max"] < 100
    assert reachability["limits"]["lightness"]["target"] == pytest.approx(100, abs=0.01)


def test_inventory_shortage_is_explained_and_names_exhausted_materials() -> None:
    result = optimize_recipe("#000000", 230, DEMO_INVENTORY)
    reachability = result["target_reachability"]
    inventory = next(
        entry for entry in reachability["reasons"] if entry["code"] == "inventory_limited"
    )

    assert "Carbon black" in inventory["params"]["exhausted_materials"]
    # Unlimited stock of the same materials would essentially hit the target, so
    # the gap belongs to the quantities rather than to the material set.
    assert reachability["attribution"]["material_gamut_delta_e"] < 1
    assert reachability["attribution"]["inventory_penalty_delta_e"] > 1


def test_a_shortage_is_not_blamed_on_the_materials() -> None:
    """More of the same white makes this green, so no new pigment is needed."""
    reachability = optimize_recipe("#78D25C", 230, PRICED_STOCK)["target_reachability"]

    assert _codes(reachability["reasons"]) == {"inventory_limited"}
    assert reachability["suggestions"][0]["params"]["materials"] == ["White"]


def test_constraint_cost_is_attributed_to_the_constraints() -> None:
    constraints = RecipeConstraints(
        minimum_dose_kg=20.0,
        scale_increment_kg=5.0,
        preferred_ingredient_count=2,
    )

    reachability = optimize_recipe("#8B5A3C", 230, DEMO_INVENTORY, constraints)["target_reachability"]
    blocked = next(entry for entry in reachability["reasons"] if entry["code"] == "constraints_limited")

    # Codes for the interface to localize; the English message spells them out.
    assert "minimum_dose" in blocked["params"]["active_constraints"]
    assert "minimum dose" in blocked["message"]
    assert reachability["attribution"]["constraint_penalty_delta_e"] > 1
    assert reachability["attribution"]["material_gamut_delta_e"] < 1


def test_unconstrained_solves_never_blame_constraints() -> None:
    reachability = optimize_recipe("#E338D7", 230, DEMO_INVENTORY)["target_reachability"]

    assert reachability["attribution"]["constraint_penalty_delta_e"] == 0
    assert "constraints_limited" not in _codes(reachability["reasons"])


@pytest.mark.parametrize("target", ["#EE4C3A", "#FFFFFF", "#E338D7", "#000000", "#4C1F7A"])
def test_reachability_attribution_stays_consistent(target: str) -> None:
    result = optimize_recipe(target, 230, DEMO_INVENTORY)
    reachability = result["target_reachability"]
    attribution = reachability["attribution"]

    assert reachability["delta_e"] == result["delta_e"]
    if reachability["status"] == "reachable":
        assert attribution == {}
        return
    assert all(value >= 0 for value in attribution.values())
    # Relaxing every restriction can never score worse than the real solve.
    assert attribution["material_gamut_delta_e"] <= result["delta_e"] + 1e-9


def test_ingredient_count_limit_that_cannot_hold_the_batch_explains_itself() -> None:
    ingredients = [Ingredient(f"M{index}", parse_hex("#808080"), 3) for index in range(4)]

    with pytest.raises(ValueError, match="needs at least 4 materials, but the recipe is limited to 2"):
        optimize_recipe("#7A5544", 10, ingredients, RecipeConstraints(preferred_ingredient_count=2))


def test_minimum_dose_that_strands_materials_explains_itself() -> None:
    ingredients = [
        Ingredient("Base", parse_hex("#EFE9DB"), 6),
        Ingredient("Black", parse_hex("#121416"), 2, strength=10),
        Ingredient("Red", parse_hex("#D92F26"), 2, strength=10),
    ]

    with pytest.raises(ValueError, match="leaves only 1 of 3 materials usable"):
        optimize_recipe("#5E4A3C", 10, ingredients, RecipeConstraints(minimum_dose_kg=3.0, scale_increment_kg=1.0))


def test_mutually_exclusive_groups_that_starve_the_batch_explain_themselves() -> None:
    ingredients = [
        Ingredient("Base", parse_hex("#EFE9DB"), 4),
        Ingredient("RedA", parse_hex("#D92F26"), 3, strength=10),
        Ingredient("RedB", parse_hex("#EE4C3A"), 3, strength=10),
        Ingredient("Blue", parse_hex("#214E9C"), 1, strength=8),
    ]

    with pytest.raises(ValueError, match=r"mutually exclusive groups leave only 8\.000 kg"):
        optimize_recipe("#8B3A2F", 10, ingredients, RecipeConstraints(mutually_exclusive=(("RedA", "RedB"),)))


def test_infeasible_operational_constraints_are_rejected() -> None:
    ingredients = [
        Ingredient("A", parse_hex("#000000"), 1),
        Ingredient("B", parse_hex("#FFFFFF"), 1),
    ]

    with pytest.raises(ValueError, match="could not find a feasible recipe"):
        optimize_recipe(
            "#888888",
            1,
            ingredients,
            RecipeConstraints(locked_materials=("B",), correction_recipe=(("A", 1.0),)),
        )


# The same stock with a white pigment, which used to replace the resin in light colors.
RESIN_STOCK = [
    replace(DEFAULT_MATERIALS[0], resin=True), *DEFAULT_MATERIALS[1:],
    Ingredient("White", parse_hex("#FAFAF7"), 25, 4.50, 6),
]


def _mass(result: dict, name: str) -> float:
    return next(row["mass_kg"] for row in result["recipe"] if row["name"] == name)


@pytest.mark.parametrize(("target", "farthest"), [
    ("#D8503F", 0.2), ("#8B5A3C", 0.2), ("#7A5544", 0.2), ("#ECE1D8", 1.6), ("#214E9C", 2.4),
])
def test_every_recipe_keeps_the_minimum_resin_share(target: str, farthest: float) -> None:
    free = optimize_recipe(target, 5, RESIN_STOCK)
    kept = optimize_recipe(target, 5, RESIN_STOCK, RecipeConstraints(minimum_resin_percent=90))

    assert _mass(free, "Natural resin") < 4.5 <= _mass(kept, "Natural resin")
    assert kept["delta_e"] < farthest


def test_the_lowest_cost_recipe_keeps_the_resin_even_when_it_is_the_dearest_material() -> None:
    stock = [replace(item, cost_per_kg=10 if item.resin else 1) for item in RESIN_STOCK]
    result = optimize_recipe("#D8503F", 5, stock, RecipeConstraints(minimum_resin_percent=90, color_tolerance_delta_e=1.0))

    assert result["optimization_objective"] == "lowest_cost_within_color_tolerance"
    assert _mass(result, "Natural resin") == pytest.approx(4.5)
    for option in result["alternatives"]:
        assert next(row["mass_kg"] for row in option["recipe"] if row["name"] == "Natural resin") >= 4.5


def test_the_resin_share_is_rounded_up_to_the_scale() -> None:
    result = optimize_recipe(
        "#D8503F", 5, RESIN_STOCK, RecipeConstraints(minimum_resin_percent=90, scale_increment_kg=0.2))

    # 4.5 kg is not a step on this scale, so the least is 4.6 kg.
    assert _mass(result, "Natural resin") in (pytest.approx(4.6), pytest.approx(4.8))
    assert result["total_mass_kg"] == 5


@pytest.mark.parametrize(("stock", "constraints", "code"), [
    (DEFAULT_MATERIALS, {"minimum_resin_percent": 90}, "resin_not_marked"),
    ([replace(item, resin=True) for item in RESIN_STOCK], {"minimum_resin_percent": 90}, "several_resins"),
    ([replace(RESIN_STOCK[0], available_kg=4), *RESIN_STOCK[1:]], {"minimum_resin_percent": 90}, "insufficient_resin"),
    (RESIN_STOCK, {"minimum_resin_percent": 90, "correction_recipe": (("Signal red", 0.6),)}, "resin_share_blocked"),
    (RESIN_STOCK, {"minimum_resin_percent": 100, "locked_materials": ("Signal red",)}, "resin_share_blocked"),
    (RESIN_STOCK, {"minimum_resin_percent": 101}, "invalid_resin_share"),
])
def test_a_resin_share_that_cannot_be_kept_says_why(stock: list[Ingredient], constraints: dict, code: str) -> None:
    with pytest.raises(CodedError) as caught:
        optimize_recipe("#D8503F", 5, stock, RecipeConstraints(**constraints))
    assert caught.value.code == code


def test_without_a_minimum_share_no_material_needs_a_mark() -> None:
    assert optimize_recipe("#D8503F", 5, DEFAULT_MATERIALS)["delta_e"] < 0.2


def test_the_resin_counts_towards_the_materials_a_batch_needs() -> None:
    """2 kg of resin and 25 kg of each pigment need five materials for 100 kg."""
    stock = [replace(DEFAULT_MATERIALS[0], available_kg=2, resin=True), *(
        Ingredient(f"M{index}", parse_hex(color), 25, 1, 4)
        for index, color in enumerate(["#121416", "#D92F26", "#F2B92F", "#214E9C", "#FFFFFF"]))]

    result = optimize_recipe("#8B5A3C", 100, stock, RecipeConstraints(minimum_resin_percent=1, minimum_dose_kg=0.1))
    assert _mass(result, "Natural resin") >= 1
    with pytest.raises(CodedError) as caught:
        optimize_recipe("#8B5A3C", 100, stock, RecipeConstraints(minimum_resin_percent=1, preferred_ingredient_count=4))
    assert caught.value.params["minimum_materials"] == 5


def test_the_resin_share_is_named_when_it_costs_color() -> None:
    reachability = optimize_recipe(
        "#000000", 5, RESIN_STOCK, RecipeConstraints(minimum_resin_percent=90))["target_reachability"]

    # The pigments could match it, so neither the materials nor other rules are to blame.
    assert _codes(reachability["reasons"]) == {"resin_share_limited"}
    assert reachability["reasons"][0]["params"]["other_percent"] == 10
    assert _codes(reachability["suggestions"]) == {"use_stronger_pigments"}
    assert reachability["attribution"]["resin_penalty_delta_e"] > 3
    assert reachability["attribution"]["constraint_penalty_delta_e"] == 0


@pytest.mark.parametrize(("target", "advice"), [
    ("#000000", "use_stronger_pigments"), ("#214E9C", "use_stronger_pigments"),
    ("#F5F5F0", "use_lighter_resin"), ("#CFE8FF", "use_lighter_resin"),
])
def test_the_advice_about_the_resin_share_is_the_one_that_helps(target: str, advice: str) -> None:
    rule = RecipeConstraints(minimum_resin_percent=90)
    resin, *pigments = RESIN_STOCK
    followed = {
        "use_stronger_pigments": [resin, *(replace(item, strength=2 * item.strength) for item in pigments)],
        "use_lighter_resin": [replace(resin, color=parse_hex("#F8F5EE")), *pigments],
    }
    result = optimize_recipe(target, 5, RESIN_STOCK, rule)
    gains = {code: result["delta_e"] - optimize_recipe(target, 5, stock, rule)["delta_e"] for code, stock in followed.items()}

    assert _codes(result["target_reachability"]["suggestions"]) & followed.keys() == {advice}
    assert gains.pop(advice) > 1
    assert max(gains.values()) < 0.1


@pytest.mark.parametrize(("target", "helps"), [("#043B3C", False), ("#462059", False), ("#000000", True)])
def test_restocking_is_suggested_only_where_the_resin_share_leaves_room(target: str, helps: bool) -> None:
    stock = RESIN_STOCK[:-1]
    rule = RecipeConstraints(minimum_resin_percent=90)
    result = optimize_recipe(target, 230, stock, rule)
    restocked = optimize_recipe(target, 230, [replace(item, available_kg=1000) for item in stock], rule)
    explained = result["target_reachability"]

    assert explained["attribution"]["inventory_penalty_delta_e"] == pytest.approx(
        result["delta_e"] - restocked["delta_e"], abs=0.1)
    assert "resin_share_limited" in _codes(explained["reasons"])
    assert ("inventory_limited" in _codes(explained["reasons"])) is helps
