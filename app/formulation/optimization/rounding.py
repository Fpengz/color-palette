"""Put a solved mix on the scale without losing what the solve gained."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from app.color.difference import delta_e_2000
from app.formulation.models.kubelka_munk import _mixed_lab
from app.formulation.optimization.objective import fill_batch
from app.formulation.policy import MaterialLike, PreparedRecipePolicy

# A dose needs settling only when rounding it moves the color more than this.
SMALLEST_SHIFT_DELTA_E = 1e-4
MAX_SETTLING_SOLVES = 40
MAX_ROUNDING_MOVES = 12

Score = Callable[[np.ndarray], float]


@dataclass(frozen=True)
class Goal:
    """What a recipe should be: close in color, or cheap within a tolerance. Lower scores win."""

    solve: Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray | None]
    score_mix: Score
    score_doses: Score
    close_enough: float


@dataclass(frozen=True)
class DosingScale:
    """The scale a batch is weighed on, with the stock and shop rules its doses must respect."""

    policy: PreparedRecipePolicy
    ingredients: list[MaterialLike]
    ingredient_ks: np.ndarray
    batch_kg: float
    most_materials: int | None

    @property
    def step(self) -> float:
        """One scale step as a share of the batch."""
        return self.policy.scale / self.batch_kg

    def weigh(self, mix: np.ndarray) -> np.ndarray | None:
        """Round every dose, or return None when the rounded recipe breaks a rule."""
        available_kg = np.array([item.available_kg for item in self.ingredients], dtype=float)
        try:
            masses = self.policy.round_masses(mix * self.batch_kg, available_kg, self.batch_kg)
            self.policy.validate_masses(masses, self.ingredients, self.batch_kg, self.most_materials)
        except ValueError:
            return None
        return masses

    def own_materials(self, mix: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> np.ndarray:
        """Upper bounds that keep a recipe to the materials already in the mix."""
        own = np.where(mix >= self.step / 2, upper, lower)
        return own if own.sum() >= 1 - 1e-9 else upper

    def improve(self, masses: np.ndarray, movable: np.ndarray, score: Score, gain: float = 0.0) -> np.ndarray:
        """Move single scale steps between doses while each move gains more than ``gain``."""
        for _ in range(MAX_ROUNDING_MOVES):
            moved = min(self._moves(masses, movable), key=score, default=masses)
            if score(masses) - score(moved) <= gain:
                break
            masses = moved
        return masses

    def settle(
        self, mix: np.ndarray, lower: np.ndarray, upper: np.ndarray, goal: Goal, to_beat: float = math.inf
    ) -> np.ndarray | None:
        """Find the best recipe near a solved mix, or None when none scores below ``to_beat``.

        One scale step of a strong pigment can change the color visibly, so rounding every
        dose at once can lose what the solve gained. Instead, put the dose that rounding
        hurts most on the step below or above, solve the rest again so the other materials
        make up for it, and go on until rounding no longer matters.
        """
        best = None
        pending = [(fill_batch(mix, lower, upper), lower, upper)]
        for _ in range(MAX_SETTLING_SOLVES):
            if not pending:
                break
            start, lower, upper = pending.pop()
            mix = goal.solve(start, lower, upper)
            if mix is None or goal.score_mix(mix) + goal.close_enough >= to_beat:
                continue
            free = upper > lower
            sensitive = self._most_sensitive_dose(mix, free)
            masses = self.weigh(mix)
            if masses is not None and sensitive is None:
                masses = self.improve(masses, free & (masses > 0), goal.score_doses)
            if masses is not None and goal.score_doses(masses) < to_beat:
                best, to_beat = masses, goal.score_doses(masses)
            if sensitive is not None and to_beat > goal.score_mix(mix) + goal.close_enough:
                pending.extend(self._steps_around(mix, lower, upper, sensitive))
        return best

    def _most_sensitive_dose(self, mix: np.ndarray, free: np.ndarray) -> int | None:
        """The free dose whose rounding moves the color most, or None when none matters."""
        color = _mixed_lab(mix, self.ingredient_ks)
        worst, sensitive = SMALLEST_SHIFT_DELTA_E, None
        for index in np.flatnonzero(free & (mix > 0)):
            rounded = mix.copy()
            rounded[index] = np.rint(mix[index] / self.step) * self.step
            shift = delta_e_2000(color, _mixed_lab(rounded, self.ingredient_ks))
            if shift > worst:
                worst, sensitive = shift, int(index)
        return sensitive

    def _steps_around(
        self, mix: np.ndarray, lower: np.ndarray, upper: np.ndarray, index: int
    ) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """Hold one dose on the step below or above. The nearer step comes last, to be tried first."""
        below = math.floor(mix[index] / self.step) * self.step
        for dose in sorted((below, below + self.step), key=lambda dose: -abs(dose - mix[index])):
            low, high = lower.copy(), upper.copy()
            low[index] = high[index] = dose
            allowed = lower[index] - self.step / 1000 <= dose <= upper[index] + self.step / 1000
            if allowed and low.sum() <= 1 + 1e-9 and high.sum() >= 1 - 1e-9:
                yield fill_batch(mix, low, high), low, high

    def _moves(self, masses: np.ndarray, movable: np.ndarray) -> Iterator[np.ndarray]:
        """Every valid recipe that is one scale step from this one."""
        for giver in np.flatnonzero(movable & (masses > 0)):
            for taker in np.flatnonzero(movable):
                if giver == taker:
                    continue
                moved = masses.copy()
                moved[giver] = max(0.0, moved[giver] - self.policy.scale)
                moved[taker] += self.policy.scale
                try:
                    self.policy.validate_masses(moved, self.ingredients, self.batch_kg, self.most_materials)
                except ValueError:
                    continue
                yield moved
