from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from app.color.spectrum import (
    MeasurementMetadata,
    SpectralGrid,
    Spectrum,
    reflectance_to_ks,
)


@dataclass(frozen=True)
class ConcentrationSample:
    sample_id: str
    concentration: float
    reflectance: Spectrum
    scattering: Spectrum
    metadata: MeasurementMetadata

    def __post_init__(self) -> None:
        if not self.sample_id.strip() or not math.isfinite(self.concentration) or self.concentration < 0:
            raise ValueError("Concentration samples need an ID and nonnegative finite concentration")
        if self.reflectance.grid != self.scattering.grid:
            raise ValueError("Reflectance and scattering spectra must share a grid")
        if self.reflectance.kind != "reflectance" or self.scattering.kind != "s":
            raise ValueError("Concentration samples need reflectance and scattering spectra")
        if np.any(self.scattering.array() <= 0):
            raise ValueError("Scattering coefficients must be positive")


@dataclass(frozen=True)
class KSModel:
    grid: SpectralGrid
    k_intercept: Spectrum
    k_slope: Spectrum
    s_intercept: Spectrum
    s_slope: Spectrum
    version: str
    concentration_min: float
    concentration_max: float

    def __post_init__(self) -> None:
        if self.k_intercept.kind != "k" or self.s_intercept.kind != "s":
            raise ValueError("K/S model intercepts must be K and S spectra")
        if self.k_slope.kind != "k_slope" or self.s_slope.kind != "s_slope":
            raise ValueError("K/S model slopes must be signed slope spectra")
        if (
            not math.isfinite(self.concentration_min)
            or not math.isfinite(self.concentration_max)
            or self.concentration_min < 0
            or self.concentration_min >= self.concentration_max
        ):
            raise ValueError("K/S model concentration bounds are invalid")

    def at_concentration(self, concentration: float) -> tuple[Spectrum, Spectrum]:
        if not math.isfinite(concentration) or concentration < 0:
            raise ValueError("Concentration must be nonnegative and finite")
        if not self.concentration_min <= concentration <= self.concentration_max:
            raise ValueError("Concentration is outside the calibrated concentration domain")
        k = self.k_intercept.array() + concentration * self.k_slope.array()
        s = self.s_intercept.array() + concentration * self.s_slope.array()
        if np.any(k < 0) or np.any(s <= 0):
            raise ValueError("Concentration is outside the calibrated K/S domain")
        return Spectrum.from_array(self.grid, k, "k"), Spectrum.from_array(self.grid, s, "s")


def fit_ks_ladder(samples: tuple[ConcentrationSample, ...], version: str = "ks-ladder-v1") -> KSModel:
    """Fit wavelength-dependent linear K and S coefficients from a ladder.

    Scattering must be measured or supplied by a validated material model; it
    is not inferred from an RGB swatch. At least three distinct
    concentrations are required for every wavelength.
    """
    if len(samples) < 3:
        raise ValueError("A K/S ladder needs at least three concentration samples")
    grid = samples[0].reflectance.grid
    if len({sample.concentration for sample in samples}) < 2:
        raise ValueError("A K/S ladder needs distinct concentrations")
    if any(sample.reflectance.grid != grid for sample in samples):
        raise ValueError("All K/S ladder samples must share a grid")
    first_metadata = samples[0].metadata
    context_fields = ("instrument", "illuminant", "observer", "geometry", "sci_sce", "thickness_mm", "substrate", "backing")
    if any(
        any(getattr(sample.metadata, field) != getattr(first_metadata, field) for field in context_fields)
        for sample in samples[1:]
    ):
        raise ValueError("All K/S ladder samples must share measurement and optical context")
    concentrations = np.asarray([sample.concentration for sample in samples], dtype=float)
    design = np.column_stack([np.ones(len(samples)), concentrations])
    ks = np.stack([reflectance_to_ks(sample.reflectance).array() for sample in samples])
    scattering = np.stack([sample.scattering.array() for sample in samples])
    k = ks * scattering
    k_coefficients = np.linalg.lstsq(design, k, rcond=None)[0]
    s_coefficients = np.linalg.lstsq(design, scattering, rcond=None)[0]
    return KSModel(
        grid,
        Spectrum.from_array(grid, k_coefficients[0], "k"),
        Spectrum.from_array(grid, k_coefficients[1], "k_slope"),
        Spectrum.from_array(grid, s_coefficients[0], "s"),
        Spectrum.from_array(grid, s_coefficients[1], "s_slope"),
        version,
        float(concentrations.min()),
        float(concentrations.max()),
    )
