"""Operational recipe policy: constraints, active sets, and dispensing."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property
from itertools import combinations, product
from typing import Protocol

import numpy as np

from app.errors import CodedError

DISPENSING_UNIT_KG = 0.0001


class MaterialLike(Protocol):
    name: str
    available_kg: float
    resin: bool


@dataclass(frozen=True)
class RecipeConstraints:
    """Shop-floor rules applied to a recipe formulation."""

    minimum_dose_kg: float = 0.0
    scale_increment_kg: float = DISPENSING_UNIT_KG
    locked_materials: tuple[str, ...] = ()
    mutually_exclusive: tuple[tuple[str, ...], ...] = ()
    preferred_ingredient_count: int | None = None
    correction_recipe: tuple[tuple[str, float], ...] = ()
    color_tolerance_delta_e: float | None = None
    minimum_resin_percent: float = 0.0

    @property
    def has_operational_constraints(self) -> bool:
        return any((
            self.minimum_dose_kg > 0,
            not math.isclose(self.scale_increment_kg, DISPENSING_UNIT_KG),
            self.locked_materials,
            self.mutually_exclusive,
            self.preferred_ingredient_count is not None,
            self.correction_recipe,
            self.color_tolerance_delta_e is not None,
        ))


def _largest_stocks(ingredients: list[MaterialLike], resin: int | None = None) -> list[float]:
    """Stocks in kg, largest first. The resin comes first, because every recipe contains it."""
    stocks = [item.available_kg for item in ingredients]
    first = [stocks.pop(resin)] if resin is not None else []
    return first + sorted(stocks, reverse=True)


def minimum_material_count(ingredients: list[MaterialLike], batch_kg: float, resin: int | None = None) -> int:
    """Fewest materials whose combined stock can fill the batch, with the resin among them."""
    stocks = _largest_stocks(ingredients, resin)
    running = 0.0
    for position, stock in enumerate(stocks, start=1):
        running += stock
        if running >= batch_kg - 1e-9:
            return position
    return len(stocks)


@dataclass(frozen=True)
class PreparedRecipePolicy:
    """Resolved recipe policy used by every search and dispensing stage."""

    index_by_name: dict[str, int]
    locked: frozenset[int]
    groups: tuple[frozenset[int], ...]
    fixed: dict[int, float]
    minimum: float
    scale: float
    resin: int | None = None
    resin_minimum: float = 0.0

    @classmethod
    def from_constraints(
        cls,
        ingredients: list[MaterialLike],
        constraints: RecipeConstraints,
        batch_kg: float,
    ) -> PreparedRecipePolicy:
        names = [item.name.casefold() for item in ingredients]
        if len(names) != len(set(names)):
            raise CodedError("Material names must be unique", code="duplicate_material_names")
        index_by_name = {name: index for index, name in enumerate(names)}
        scale = constraints.scale_increment_kg
        if not math.isfinite(scale) or scale <= 0 or scale > batch_kg:
            raise CodedError("Scale increment must be positive, finite, and no greater than the batch", code="invalid_scale_increment")
        minimum = constraints.minimum_dose_kg
        if not math.isfinite(minimum) or minimum < 0:
            raise CodedError("Minimum dose must be finite and nonnegative", code="invalid_minimum_dose")
        if constraints.preferred_ingredient_count is not None and not 1 <= constraints.preferred_ingredient_count <= len(ingredients):
            raise CodedError("Preferred ingredient count is outside the available material range", code="invalid_ingredient_count")
        if constraints.color_tolerance_delta_e is not None and (
            not math.isfinite(constraints.color_tolerance_delta_e) or constraints.color_tolerance_delta_e < 0
        ):
            raise CodedError("Color tolerance must be finite and nonnegative", code="invalid_color_tolerance")
        resin, resin_minimum = _resin_rule(ingredients, constraints.minimum_resin_percent, batch_kg, scale)

        def resolve_name(name: str) -> int:
            index = index_by_name.get(name.strip().casefold())
            if index is None:
                raise CodedError(f"Constraint references unknown material {name!r}", code="unknown_constraint_material", material=name)
            return index

        locked = frozenset(resolve_name(name) for name in constraints.locked_materials)
        groups: list[frozenset[int]] = []
        for group in constraints.mutually_exclusive:
            resolved = frozenset(resolve_name(name) for name in group)
            if len(resolved) < 2:
                raise CodedError("Mutually exclusive groups need at least two distinct materials", code="exclusive_group_too_small")
            if any(resolved & existing for existing in groups):
                raise CodedError("Mutually exclusive groups cannot overlap", code="exclusive_groups_overlap")
            if len(resolved & locked) > 1:
                raise CodedError("Locked materials cannot be mutually exclusive", code="locked_materials_exclusive")
            groups.append(resolved)

        fixed: dict[int, float] = {}
        for name, mass in constraints.correction_recipe:
            index = resolve_name(name)
            if index in fixed:
                raise CodedError("Correction recipe cannot repeat a material", code="correction_repeats_material")
            if not math.isfinite(mass) or mass < 0:
                raise CodedError("Correction recipe masses must be finite and nonnegative", code="invalid_correction_mass")
            if not math.isclose(mass / scale, round(mass / scale), rel_tol=0.0, abs_tol=1e-8):
                raise CodedError("Correction recipe masses must use the configured scale increment", code="correction_not_on_scale")
            if mass > ingredients[index].available_kg + 1e-9:
                raise CodedError(f"Correction recipe exceeds inventory for {ingredients[index].name}", code="correction_exceeds_inventory", material=ingredients[index].name)
            # A zero correction is an explicit no-op, not an active material.
            # Keeping it in `fixed` would make it win mutual-exclusion choices
            # while also forcing its optimizer upper bound to zero.
            if index in locked and mass <= 0:
                raise CodedError(f"Locked material {ingredients[index].name} needs a positive correction dose", code="locked_material_needs_dose", material=ingredients[index].name)
            if mass > 0:
                fixed[index] = mass
        if sum(fixed.values()) > batch_kg + 1e-9:
            raise CodedError("Correction recipe exceeds the requested batch mass", code="correction_exceeds_batch")

        minimum = math.ceil((max(minimum, scale) / scale) - 1e-10) * scale if minimum > 0 else 0.0
        for index, mass in fixed.items():
            if mass < max(minimum, resin_minimum if index == resin else 0.0) - scale / 1000:
                raise CodedError(f"Correction recipe is below the minimum dose for {ingredients[index].name}", code="correction_below_minimum", material=ingredients[index].name)
        return cls(index_by_name, locked, tuple(groups), fixed, minimum, scale, resin, resin_minimum)

    @cached_property
    def required(self) -> frozenset[int]:
        """Materials that every recipe contains."""
        return self.locked | self.fixed.keys() | ({self.resin} if self.resin is not None else set())

    def lowest_dose(self, index: int) -> float:
        """The least a recipe may contain of a material that it uses."""
        if index in self.fixed:
            return self.fixed[index]
        lowest = max(self.minimum, self.scale) if index in self.locked else self.minimum
        return max(lowest, self.resin_minimum) if index == self.resin else lowest

    def assert_satisfiable(
        self,
        ingredients: list[MaterialLike],
        constraints: RecipeConstraints,
        batch_kg: float,
    ) -> None:
        """Reject policy combinations no recipe can satisfy."""
        stocks = _largest_stocks(ingredients, self.resin)
        minimum_materials = minimum_material_count(ingredients, batch_kg, self.resin)

        count = constraints.preferred_ingredient_count
        if count is not None and count < minimum_materials:
            held = sum(stocks[:count])
            raise CodedError(
                f"A {batch_kg:g} kg batch needs at least {minimum_materials} materials, but the recipe is limited to {count}, which can hold at most {held:.3f} kg. Raise the ingredient count limit or restock.",
                code="ingredient_count_below_minimum",
                batch_kg=batch_kg,
                minimum_materials=minimum_materials,
                count=count,
                held_kg=round(held, 3),
            )

        if self.minimum > 0:
            dosable = [item for item in ingredients if item.available_kg >= self.minimum - 1e-9]
            usable = sum(item.available_kg for item in dosable)
            if usable < batch_kg - 1e-9:
                raise CodedError(
                    f"A {self.minimum:g} kg minimum dose leaves only {len(dosable)} of {len(ingredients)} materials usable, holding {usable:.3f} kg for a {batch_kg:g} kg batch. Lower the minimum dose or restock.",
                    code="minimum_dose_strands_materials",
                    minimum_dose_kg=self.minimum,
                    dosable=len(dosable),
                    total=len(ingredients),
                    usable_kg=round(usable, 3),
                    batch_kg=batch_kg,
                )
        if self.minimum > 0 and self.minimum * minimum_materials > batch_kg + 1e-9:
            raise CodedError(
                f"A {self.minimum:g} kg minimum dose cannot fit a {batch_kg:g} kg batch: it needs at least {minimum_materials} materials, or {self.minimum * minimum_materials:g} kg of minimum doses. Lower the minimum dose or mix a larger batch.",
                code="minimum_dose_exceeds_batch",
                minimum_dose_kg=self.minimum,
                minimum_materials=minimum_materials,
                required_kg=round(self.minimum * minimum_materials, 3),
                batch_kg=batch_kg,
            )

        required = self.locked | set(self.fixed)
        if self.minimum > 0 and len(required) * self.minimum > batch_kg + 1e-9:
            raise CodedError(
                f"The {len(required)} locked or correction materials each need at least {self.minimum:g} kg, which exceeds the {batch_kg:g} kg batch. Unlock a material or lower the minimum dose.",
                code="locked_minimum_exceeds_batch",
                locked=len(required),
                minimum_dose_kg=self.minimum,
                batch_kg=batch_kg,
            )

        if self.resin is not None:
            resin = ingredients[self.resin]
            others = self.required - {self.resin}
            # Materials that nobody asked for may still be needed to fill the batch.
            fillers = max(0, minimum_materials - 1 - len(others))
            other_doses = sum(self.lowest_dose(index) for index in others) + fillers * self.minimum
            resin_dose = self.lowest_dose(self.resin)
            if other_doses + resin_dose > batch_kg + 1e-9:
                raise CodedError(
                    f"The other doses take at least {other_doses:g} kg of the {batch_kg:g} kg batch, but a recipe needs at least {resin_dose:g} kg of {resin.name} to keep {constraints.minimum_resin_percent:g}% resin. Lower the other doses or the minimum resin share.",
                    code="resin_share_blocked",
                    other_doses_kg=round(other_doses, 4),
                    batch_kg=batch_kg,
                    minimum_resin_percent=constraints.minimum_resin_percent,
                    required_kg=round(resin_dose, 4),
                    material=resin.name,
                )

        if self.groups:
            grouped = set().union(*self.groups)
            reachable = sum(item.available_kg for index, item in enumerate(ingredients) if index not in grouped)
            reachable += sum(max(ingredients[index].available_kg for index in group) for group in self.groups)
            if reachable < batch_kg - 1e-9:
                raise CodedError(
                    f"The mutually exclusive groups leave only {reachable:.3f} kg usable for a {batch_kg:g} kg batch, because only one material per group may be dosed.",
                    code="exclusive_groups_starve_batch",
                    usable_kg=round(reachable, 3),
                    batch_kg=batch_kg,
                )

    def candidate_active_sets(
        self,
        ingredient_count: int,
        preferred_count: int | None,
        minimum_count: int = 1,
    ) -> list[tuple[int, ...]]:
        """List active sets to search. ``minimum_count`` is the fewest
        materials whose stock can fill the batch."""
        grouped = set().union(*self.groups) if self.groups else set()
        ungrouped = [index for index in range(ingredient_count) if index not in grouped]
        group_options: list[list[int | None]] = []
        required = self.required
        for group in self.groups:
            locked = sorted(group & required)
            group_options.append(locked if locked else [None, *sorted(group)])

        max_count = preferred_count
        if max_count is None and self.minimum > 0:
            # Every active material must carry the minimum dose, so large sets
            # cost color accuracy, and enumerating all 2^n subsets swamps the
            # screening cascade (ΔE00 4.4 instead of 0.04 on 12 materials).
            max_count = min(max(4, len(required), minimum_count), ingredient_count)
        candidates: set[tuple[int, ...]] = set()
        for choices in product(*group_options) if group_options else [()]:
            selected = set(required)
            selected.update(choice for choice in choices if choice is not None)
            if any(len(selected & group) > 1 for group in self.groups):
                continue
            optional = [index for index in ungrouped if index not in selected]
            if max_count is None:
                candidates.add(tuple(sorted(selected | set(optional))))
                continue
            remaining = max_count - len(selected)
            if remaining < 0:
                continue
            for size in range(remaining + 1):
                for additions in combinations(optional, size):
                    candidates.add(tuple(sorted(selected | set(additions))))
        if not candidates:
            raise CodedError("No ingredient combination satisfies the requested constraints", code="no_feasible_combination")
        return sorted(candidates, key=lambda item: (-len(item), item))

    def round_masses(
        self,
        masses: np.ndarray,
        available: np.ndarray,
        batch_kg: float,
    ) -> np.ndarray:
        """Round a continuous recipe to a feasible, mass-conserving dose vector."""
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("Dispensing precision must be positive and finite")
        precision = _decimal_places(self.scale)
        rounded_batch = round(batch_kg, precision)
        if not math.isclose(batch_kg, rounded_batch, rel_tol=0.0, abs_tol=self.scale / 1000):
            raise ValueError(f"Batch mass must be representable to the {self.scale:g} kg dispensing precision")
        target_units = round(rounded_batch / self.scale)
        cap_units = np.floor(available / self.scale + 1e-9).astype(np.int64)
        if int(cap_units.sum()) < target_units:
            raise ValueError(f"Inventory cannot satisfy the {self.scale:g} kg dispensing precision")
        raw_units = np.clip(masses / self.scale, 0.0, None)
        units = np.minimum(np.floor(raw_units + 1e-9).astype(np.int64), cap_units)
        remaining = target_units - int(units.sum())
        while remaining > 0:
            eligible = np.flatnonzero(cap_units - units > 0)
            if eligible.size == 0:
                raise ValueError(f"Inventory cannot satisfy the {self.scale:g} kg dispensing precision")
            shortfall = raw_units[eligible] - units[eligible]
            order = eligible[np.lexsort((eligible, -shortfall))]
            chosen = order[: min(remaining, eligible.size)]
            units[chosen] += 1
            remaining -= len(chosen)
        while remaining < 0:
            eligible = np.flatnonzero(units > 0)
            if eligible.size == 0:
                raise ValueError("Unable to conserve batch mass after dispensing rounding")
            excess = units[eligible] - raw_units[eligible]
            order = eligible[np.lexsort((eligible, -excess))]
            chosen = order[: min(-remaining, eligible.size)]
            units[chosen] -= 1
            remaining += len(chosen)
        result = units.astype(float) * self.scale
        if not math.isclose(float(result.sum()), rounded_batch, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError("Unable to conserve batch mass after dispensing rounding")
        if np.any(result > available + 1e-9):
            raise ValueError("Rounded recipe exceeds available inventory")
        return result

    def validate_masses(
        self,
        masses: np.ndarray,
        ingredients: list[MaterialLike],
        batch_kg: float,
        preferred_ingredient_count: int | None,
    ) -> None:
        """Recheck every shop-floor rule against the actual dose vector."""
        if not math.isclose(float(masses.sum()), batch_kg, rel_tol=0.0, abs_tol=self.scale / 1000):
            raise ValueError("Dispensed recipe does not conserve the requested batch mass")
        if any(not math.isclose(mass / self.scale, round(mass / self.scale), rel_tol=0.0, abs_tol=1e-8) for mass in masses):
            raise ValueError("Dispensed recipe is not representable on the configured scale")
        if np.any(masses > np.asarray([item.available_kg for item in ingredients]) + 1e-9):
            raise ValueError("Rounded recipe exceeds available inventory")
        active = {index for index, mass in enumerate(masses) if mass > self.scale / 1000}
        if self.required - active:
            raise ValueError("Rounded recipe drops a required material")
        if any(masses[index] + self.scale / 1000 < self.lowest_dose(index) for index in active):
            raise ValueError("Rounded recipe violates a minimum material dose")
        for index, mass in self.fixed.items():
            if not math.isclose(masses[index], mass, rel_tol=0.0, abs_tol=self.scale / 1000):
                raise ValueError("Rounded recipe changes a fixed correction dose")
        for group in self.groups:
            if len(active & group) > 1:
                raise ValueError("Rounded recipe violates mutually exclusive materials")
        if preferred_ingredient_count is not None and len(active) > preferred_ingredient_count:
            raise ValueError("Rounded recipe exceeds the preferred ingredient count")


def _resin_rule(
    ingredients: list[MaterialLike], percent: float, batch_kg: float, scale: float
) -> tuple[int | None, float]:
    """Which material is the resin, and the least a batch contains of it in kg."""
    if not 0 <= percent <= 100:
        raise CodedError("Minimum resin share must be between 0 and 100%", code="invalid_resin_share")
    if percent == 0:
        return None, 0.0
    marked = [index for index, item in enumerate(ingredients) if item.resin]
    if not marked:
        raise CodedError("Mark which material is the resin, or set the minimum resin share to 0%", code="resin_not_marked")
    if len(marked) > 1:
        raise CodedError("Mark only one material as the resin", code="several_resins")
    resin = ingredients[marked[0]]
    # Rounded up to the scale, without a step too many for a share that is already on it.
    least = math.ceil(percent / 100 * batch_kg / scale * (1 - 1e-12)) * scale
    if least > math.floor(resin.available_kg / scale + 1e-9) * scale + 1e-9:
        raise CodedError(
            f"A {batch_kg:g} kg batch with at least {percent:g}% resin needs {least:g} kg of {resin.name}, but only {resin.available_kg:g} kg is in stock. Restock it or mix a smaller batch.",
            code="insufficient_resin",
            batch_kg=batch_kg,
            minimum_resin_percent=percent,
            required_kg=round(least, 4),
            material=resin.name,
            available_kg=round(resin.available_kg, 4),
        )
    return marked[0], least


def _decimal_places(value: float) -> int:
    exponent = Decimal(str(value)).as_tuple().exponent
    return max(0, -exponent)
