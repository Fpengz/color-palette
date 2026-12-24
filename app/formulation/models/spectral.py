from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize

from app.calibration.registry import CalibrationRegistry
from app.color import delta_e_2000
from app.color.spectrum import (
    Illuminant,
    Observer,
    Spectrum,
    mix_k_s,
    spectrum_to_lab,
    standard_illuminant_d65,
)


@dataclass(frozen=True)
class SpectralMaterial:
    material_id: str
    k: Spectrum
    s: Spectrum
    available_kg: float
    cost_per_kg: float = 0.0

    def __post_init__(self) -> None:
        if not self.material_id.strip() or self.k.kind != "k" or self.s.kind != "s" or self.k.grid != self.s.grid:
            raise ValueError("Spectral materials need an ID and matching K/S spectra")
        if not all(math.isfinite(value) and value >= 0 for value in (self.available_kg, self.cost_per_kg)):
            raise ValueError("Spectral material inventory and cost must be finite and nonnegative")


@dataclass(frozen=True)
class SpectralRecipeResult:
    fractions: tuple[float, ...]
    predicted: Spectrum
    target_lab: tuple[float, float, float]
    predicted_lab: tuple[float, float, float]
    delta_e_00: float
    total_cost: float
    optimizer_status: str
    calibration_version: str


def _project_fractions(values: np.ndarray, caps: np.ndarray) -> np.ndarray:
    if caps.sum() < 1 - 1e-9:
        raise ValueError("Spectral inventory is insufficient for the requested batch")
    low = float(np.min(values - caps))
    high = float(np.max(values))
    for _ in range(80):
        midpoint = (low + high) / 2
        projected = np.clip(values - midpoint, 0, caps)
        if projected.sum() > 1:
            low = midpoint
        else:
            high = midpoint
    return np.clip(values - high, 0, caps)


def optimize_spectral_recipe(
    target: Spectrum,
    materials: tuple[SpectralMaterial, ...],
    batch_kg: float,
    illuminant: Illuminant | None = None,
    observer: Observer | None = None,
    calibration_version: str = "uncalibrated",
    thickness_mm: float | None = None,
    substrate: Spectrum | None = None,
    calibration_registry: CalibrationRegistry | None = None,
) -> SpectralRecipeResult:
    """Optimize a recipe against a measured spectrum and CIEDE2000.

    A finite-layer calibration must pass the measured substrate and sample
    thickness explicitly. The opaque-material baseline remains available only
    through the lower-level conversion helpers for historical analysis.
    """
    if len(materials) < 2 or not math.isfinite(batch_kg) or batch_kg <= 0:
        raise ValueError("A spectral recipe needs at least two materials and a positive batch")
    if thickness_mm is None or substrate is None:
        raise ValueError("Calibrated spectral formulation requires finite thickness and substrate reflectance")
    if calibration_registry is not None:
        requested_illuminant = (illuminant or standard_illuminant_d65()).name
        calibration_registry.require_active(calibration_version, requested_illuminant)
    if any(material.k.grid != target.grid for material in materials):
        raise ValueError("Spectral target and materials must share a grid")
    caps = np.asarray([material.available_kg / batch_kg for material in materials], dtype=float)
    target_lab = spectrum_to_lab(target, illuminant, observer)

    def loss(fractions: np.ndarray) -> float:
        safe_fractions = _project_fractions(np.clip(fractions, 0, None), caps)
        predicted = mix_k_s(
            tuple((material.k, material.s) for material in materials),
            safe_fractions,
            thickness_mm=thickness_mm,
            substrate=substrate,
        )
        predicted_lab = spectrum_to_lab(predicted, illuminant, observer)
        difference = delta_e_2000(target_lab, predicted_lab)
        return float(difference**2)

    rng = np.random.default_rng(73)
    starts = [_project_fractions(np.ones(len(materials)) / len(materials), caps)]
    starts.extend(
        _project_fractions(rng.random(len(materials)), caps)
        for _ in range(min(12, 3 * len(materials)))
    )
    best = None
    best_loss = float("inf")
    for start in starts:
        result = minimize(
            loss,
            start,
            method="SLSQP",
            bounds=[(0.0, float(cap)) for cap in caps],
            constraints={"type": "eq", "fun": lambda values: float(values.sum() - 1)},
            options={"maxiter": 300, "ftol": 1e-10, "disp": False},
        )
        current = _project_fractions(result.x, caps) if np.all(np.isfinite(result.x)) else None
        if current is None or abs(float(current.sum()) - 1) > 1e-7 or not result.success:
            continue
        current_loss = loss(current)
        if current_loss < best_loss:
            best, best_loss = current, current_loss
    if best is None:
        raise ValueError("The spectral optimizer could not find a feasible recipe")
    predicted = mix_k_s(
        tuple((material.k, material.s) for material in materials),
        best,
        thickness_mm=thickness_mm,
        substrate=substrate,
    )
    predicted_lab = spectrum_to_lab(predicted, illuminant, observer)
    return SpectralRecipeResult(
        tuple(float(value) for value in best),
        predicted,
        tuple(float(value) for value in target_lab),
        tuple(float(value) for value in predicted_lab),
        delta_e_2000(target_lab, predicted_lab),
        float(sum(fraction * batch_kg * material.cost_per_kg for fraction, material in zip(best, materials, strict=True))),
        "success",
        calibration_version,
    )
