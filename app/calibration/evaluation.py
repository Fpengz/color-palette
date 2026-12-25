"""Held-out evaluation and leakage-resistant split utilities."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from app.color import delta_e_2000


@dataclass(frozen=True)
class EvaluationObservation:
    sample_id: str
    measured_lab: tuple[float, float, float]
    predicted_lab: tuple[float, float, float]
    timestamp: str
    material_lot: str
    recipe_family: str
    product_family: str
    tolerance_delta_e: float
    first_shot: bool
    correction_rounds: int
    recipe_cost: float
    ingredient_count: int
    constraint_violations: int
    interval_radius: float | None = None
    interval_error: float | None = None
    is_ood: bool = False
    ood_flag: bool = False

    def __post_init__(self) -> None:
        if not self.sample_id.strip() or not self.material_lot.strip() or not self.recipe_family.strip() or not self.product_family.strip():
            raise ValueError("Evaluation observations need nonblank identifiers")
        try:
            parsed = datetime.fromisoformat(self.timestamp.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Evaluation timestamp must be ISO-8601") from exc
        if parsed.tzinfo is None:
            raise ValueError("Evaluation timestamp must include a timezone")
        if len(self.measured_lab) != 3 or len(self.predicted_lab) != 3:
            raise ValueError("Evaluation Lab values must contain three components")
        if any(not math.isfinite(value) for value in (*self.measured_lab, *self.predicted_lab)):
            raise ValueError("Evaluation Lab values must be finite")
        if not math.isfinite(self.tolerance_delta_e) or self.tolerance_delta_e < 0:
            raise ValueError("Evaluation tolerance must be finite and nonnegative")
        if self.correction_rounds < 0 or self.recipe_cost < 0 or self.ingredient_count < 0 or self.constraint_violations < 0:
            raise ValueError("Evaluation metrics cannot be negative")
        if self.interval_radius is not None and (not math.isfinite(self.interval_radius) or self.interval_radius < 0):
            raise ValueError("Evaluation interval radius must be finite and nonnegative")
        if self.interval_error is not None and (not math.isfinite(self.interval_error) or self.interval_error < 0):
            raise ValueError("Evaluation interval error must be finite and nonnegative")

    @property
    def delta_e_00(self) -> float:
        return delta_e_2000(np.asarray(self.measured_lab), np.asarray(self.predicted_lab))

    @property
    def passed(self) -> bool:
        return self.delta_e_00 <= self.tolerance_delta_e


@dataclass(frozen=True)
class DatasetSplit:
    train: tuple[EvaluationObservation, ...]
    validation: tuple[EvaluationObservation, ...]
    test: tuple[EvaluationObservation, ...]


@dataclass(frozen=True)
class EvaluationReport:
    sample_count: int
    median_delta_e_00: float
    p90_delta_e_00: float
    worst_delta_e_00: float
    first_shot_pass_rate: float | None
    correction_rounds_mean: float
    recipe_cost_mean: float
    ingredient_count_mean: float
    constraint_violations: int
    interval_coverage: float | None
    ood_recall: float | None
    confidence_intervals: dict[str, tuple[float, float]]
    first_shot_sample_count: int = 0
    first_shot_pass_rate_by_tolerance: dict[str, float] = field(default_factory=dict)


def split_by_time_lot_family(
    observations: tuple[EvaluationObservation, ...],
    test_fraction: float = 0.2,
    validation_fraction: float = 0.2,
) -> DatasetSplit:
    """Create chronological splits with each material lot kept together.

    Recipe families are retained as metadata for reporting, but a lot can be
    used by several families. Grouping by the composite lot/family key would
    leak those cross-family replicates into different partitions.
    """
    if not observations:
        raise ValueError("At least one observation is required")
    if not 0 < test_fraction < 1 or not 0 <= validation_fraction < 1 or test_fraction + validation_fraction >= 1:
        raise ValueError("Evaluation split fractions are invalid")
    groups: dict[str, list[EvaluationObservation]] = {}
    for observation in observations:
        if not observation.material_lot.strip():
            raise ValueError("Every evaluation observation needs a material lot")
        groups.setdefault(observation.material_lot, []).append(observation)

    def timestamp_instant(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Evaluation timestamps must be ISO-8601 values") from exc
        if parsed.tzinfo is None:
            raise ValueError("Evaluation timestamps must include a timezone")
        return parsed.astimezone(timezone.utc)

    ordered_groups = sorted(
        groups.values(),
        key=lambda group: max(timestamp_instant(item.timestamp) for item in group),
    )
    total = len(observations)
    test_target = max(1, math.ceil(total * test_fraction))
    validation_target = max(1, math.ceil(total * validation_fraction)) if validation_fraction else 0
    test: list[EvaluationObservation] = []
    validation: list[EvaluationObservation] = []
    train: list[EvaluationObservation] = []
    for group in reversed(ordered_groups):
        if len(test) < test_target:
            test.extend(group)
        elif len(validation) < validation_target:
            validation.extend(group)
        else:
            train.extend(group)
    if not train:
        raise ValueError("Grouped split leaves no training observations")
    return DatasetSplit(tuple(train), tuple(validation), tuple(test))


def _bootstrap_interval(values: np.ndarray, rng: np.random.Generator, rounds: int = 400) -> tuple[float, float]:
    if len(values) == 0:
        return (float("nan"), float("nan"))
    samples = rng.choice(values, size=(rounds, len(values)), replace=True).mean(axis=1)
    return float(np.quantile(samples, 0.025)), float(np.quantile(samples, 0.975))


def evaluate_observations(
    observations: tuple[EvaluationObservation, ...],
    seed: int = 73,
) -> EvaluationReport:
    if not observations:
        raise ValueError("At least one observation is required")
    if any(
        not math.isfinite(observation.tolerance_delta_e)
        or observation.tolerance_delta_e < 0
        or observation.correction_rounds < 0
        or observation.recipe_cost < 0
        or observation.ingredient_count < 0
        or observation.constraint_violations < 0
        for observation in observations
    ):
        raise ValueError("Evaluation observations contain negative metrics")
    delta_e = np.asarray([observation.delta_e_00 for observation in observations])
    first_shot_observations = [observation for observation in observations if observation.first_shot]
    first_shot = np.asarray([observation.passed for observation in first_shot_observations], dtype=float)
    rounds = np.asarray([observation.correction_rounds for observation in observations], dtype=float)
    costs = np.asarray([observation.recipe_cost for observation in observations], dtype=float)
    ingredient_counts = np.asarray([observation.ingredient_count for observation in observations], dtype=float)
    interval_values = [
        observation.interval_error <= observation.interval_radius
        for observation in observations
        if observation.interval_error is not None and observation.interval_radius is not None
    ]
    known_ood = [observation for observation in observations if observation.is_ood]
    ood_recall = (
        sum(observation.ood_flag for observation in known_ood) / len(known_ood)
        if known_ood
        else None
    )
    rng = np.random.default_rng(seed)
    rates_by_tolerance: dict[str, float] = {}
    for tolerance in sorted({observation.tolerance_delta_e for observation in first_shot_observations}):
        bucket = [observation for observation in first_shot_observations if observation.tolerance_delta_e == tolerance]
        rates_by_tolerance[f"{tolerance:g}"] = float(np.mean([observation.passed for observation in bucket]))
    return EvaluationReport(
        sample_count=len(observations),
        median_delta_e_00=float(np.median(delta_e)),
        p90_delta_e_00=float(np.quantile(delta_e, 0.90)),
        worst_delta_e_00=float(np.max(delta_e)),
        first_shot_pass_rate=float(first_shot.mean()) if len(first_shot) else None,
        correction_rounds_mean=float(rounds.mean()),
        recipe_cost_mean=float(costs.mean()),
        ingredient_count_mean=float(ingredient_counts.mean()),
        constraint_violations=int(sum(observation.constraint_violations for observation in observations)),
        interval_coverage=float(sum(interval_values) / len(interval_values)) if interval_values else None,
        ood_recall=float(ood_recall) if ood_recall is not None else None,
        confidence_intervals={
            "delta_e_00_mean": _bootstrap_interval(delta_e, rng),
            "first_shot_pass_rate": _bootstrap_interval(first_shot, rng),
        },
        first_shot_sample_count=len(first_shot_observations),
        first_shot_pass_rate_by_tolerance=rates_by_tolerance,
    )
