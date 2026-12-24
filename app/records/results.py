"""Compare a sample's readings with its job target."""

from __future__ import annotations

import numpy as np

from app.color import delta_e_2000
from app.color.spectrum import (
    SpectralGrid,
    Spectrum,
    spectrum_to_lab,
    standard_illuminant_a,
    standard_illuminant_d65,
    standard_observer_2deg,
    standard_observer_10deg,
)
from app.records.models import Conditions, JobInput, Reading, SampleInput

ILLUMINANTS = {"D65": standard_illuminant_d65(), "A": standard_illuminant_a()}
OBSERVERS = {"2": standard_observer_2deg(), "10": standard_observer_10deg()}
GRID = SpectralGrid.standard()
RECOMMENDED_READINGS = 3


def reading_lab(reading: Reading, conditions: Conditions, illuminant: str | None = None) -> np.ndarray:
    if reading.lab is not None:
        return np.asarray(reading.lab, dtype=float)
    measured = reading.spectrum
    spectrum = Spectrum(
        SpectralGrid(tuple(measured.wavelengths_nm)), tuple(measured.reflectance)
    ).resample(GRID)
    return spectrum_to_lab(
        spectrum, ILLUMINANTS[illuminant or conditions.illuminant], OBSERVERS[conditions.observer]
    )


def difference(formula: str, first: np.ndarray, second: np.ndarray) -> float:
    if formula == "de76":
        return float(np.linalg.norm(second - first))
    return delta_e_2000(first, second)


def _rounded(values: np.ndarray) -> list[float]:
    return [round(float(value), 4) for value in values]


def missing_information(job: JobInput, sample: SampleInput, number: int) -> list[str]:
    """Name what a reviewer would need, as codes the interface translates."""
    process = sample.process
    readings = sample.readings
    checks = {
        "materials": not sample.materials,
        "lots": any(not item.lot for item in sample.materials),
        "machine": not process.machine,
        "temperatures": not process.zone_temperatures,
        "screw_speed": process.screw_rpm is None,
        "thickness": process.thickness_mm is None,
        "cooling": not process.cooling,
        "operator": not sample.operator,
        "adjustment": number > 1 and not sample.adjustment,
        "readings": not readings,
        "repeat_readings": 0 < len(readings) < RECOMMENDED_READINGS,
        "instrument": not job.conditions.instrument,
        "same_source": any((item.lab is None) != (job.target.lab is None) for item in readings),
    }
    return [code for code, missing in checks.items() if missing]


def evaluate(job: JobInput, sample: SampleInput) -> dict | None:
    """Average the readings and compare them with the target. None without readings."""
    if not sample.readings:
        return None

    def compare(illuminant: str | None = None) -> tuple[np.ndarray, list[np.ndarray], np.ndarray]:
        labs = [reading_lab(item, job.conditions, illuminant) for item in sample.readings]
        return reading_lab(job.target, job.conditions, illuminant), labs, np.mean(labs, axis=0)

    target, labs, mean = compare()
    distance = difference(job.formula, target, mean)
    result = {
        "target_lab": _rounded(target),
        "reading_labs": [_rounded(lab) for lab in labs],
        "mean_lab": _rounded(mean),
        "delta_lab": _rounded(mean - target),
        "delta_e": round(distance, 4),
        "formula": job.formula,
        "tolerance": job.tolerance,
        "within_tolerance": distance <= job.tolerance,
        "spread": round(max(difference(job.formula, mean, lab) for lab in labs), 4) if len(labs) > 1 else None,
        "other_illuminant": None,
    }
    if job.target.spectrum and all(item.spectrum for item in sample.readings):
        other = "A" if job.conditions.illuminant == "D65" else "D65"
        other_target, _, other_mean = compare(other)
        result["other_illuminant"] = {
            "name": other,
            "delta_e": round(difference(job.formula, other_target, other_mean), 4),
        }
    return result
