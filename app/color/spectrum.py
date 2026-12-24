"""Measured-spectrum primitives for the calibrated formulation path.

The browser demo still uses the RGB prototype in :mod:`app.formulation.digital`. This module
provides the explicit wavelength, measurement, K/S, and metamerism contracts
needed before a measured model can be enabled in production.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from app.color import delta_e_2000

WAVELENGTHS_400_700_10NM = tuple(range(400, 701, 10))
_CMF_X = (
    0.01431, 0.04351, 0.13438, 0.28390, 0.34828, 0.33620, 0.29080, 0.19536,
    0.09564, 0.03201, 0.00490, 0.00930, 0.06327, 0.16550, 0.29040, 0.43345,
    0.59450, 0.76210, 0.91630, 1.02630, 1.06220, 1.00260, 0.85445, 0.64240,
    0.44790, 0.28350, 0.16490, 0.08740, 0.04677, 0.02270, 0.01136,
)
_CMF_Y = (
    0.00040, 0.00121, 0.00400, 0.01160, 0.02300, 0.03800, 0.06000, 0.09100,
    0.13902, 0.20802, 0.32300, 0.50300, 0.71000, 0.86200, 0.95400, 0.99495,
    0.99500, 0.95200, 0.87000, 0.75700, 0.63100, 0.50300, 0.38100, 0.26500,
    0.17500, 0.10700, 0.06100, 0.03200, 0.01700, 0.00821, 0.00410,
)
_CMF_Z = (
    0.06785, 0.20740, 0.64560, 1.38560, 1.74706, 1.77211, 1.66920, 1.28764,
    0.81295, 0.46518, 0.27200, 0.15820, 0.07825, 0.04216, 0.02030, 0.00875,
    0.00390, 0.00210, 0.00165, 0.00110, 0.00080, 0.00034, 0.00019, 0.00005,
    0.00002, 0.00000, 0.00000, 0.00000, 0.00000, 0.00000, 0.00000,
)
_CMF_X_10 = (
    0.019110, 0.084736, 0.204492, 0.314679, 0.383734, 0.370702, 0.302273, 0.195618,
    0.080507, 0.016172, 0.003816, 0.037465, 0.117749, 0.236491, 0.376772, 0.529826,
    0.705224, 0.878655, 1.014160, 1.118520, 1.123990, 1.030480, 0.856297, 0.647467,
    0.431567, 0.268329, 0.152568, 0.081261, 0.040851, 0.019941, 0.009577,
)
_CMF_Y_10 = (
    0.002004, 0.008756, 0.021391, 0.038676, 0.062077, 0.089456, 0.128201, 0.185190,
    0.253589, 0.339133, 0.460777, 0.606741, 0.761757, 0.875211, 0.961988, 0.991761,
    0.997340, 0.955552, 0.868934, 0.777405, 0.658341, 0.527963, 0.398057, 0.283493,
    0.179828, 0.107633, 0.060281, 0.031800, 0.015905, 0.007749, 0.003718,
)
_CMF_Z_10 = (
    0.086011, 0.389366, 0.972542, 1.553480, 1.967280, 1.994800, 1.745370, 1.317560,
    0.772125, 0.415254, 0.218502, 0.112044, 0.060709, 0.030451, 0.013676, 0.003988,
    0.000000, 0.000000, 0.000000, 0.000000, 0.000000, 0.000000, 0.000000, 0.000000,
    0.000000, 0.000000, 0.000000, 0.000000, 0.000000, 0.000000, 0.000000,
)
_D65_SPD = (
    82.755, 91.486, 93.432, 86.682, 104.865, 117.008, 117.812, 114.861,
    115.923, 108.811, 109.354, 107.802, 104.790, 107.689, 104.405, 104.046,
    100.000, 96.334, 95.788, 88.686, 90.006, 89.599, 87.699, 83.289,
    83.699, 80.027, 80.215, 82.278, 78.284, 69.721, 71.609,
)


@dataclass(frozen=True)
class SpectralGrid:
    wavelengths_nm: tuple[float, ...]

    def __post_init__(self) -> None:
        values = np.asarray(self.wavelengths_nm, dtype=float)
        if values.ndim != 1 or len(values) < 2 or not np.all(np.isfinite(values)):
            raise ValueError("A spectral grid needs at least two finite wavelengths")
        if not np.all(np.diff(values) > 0):
            raise ValueError("Spectral wavelengths must be strictly increasing")

    @classmethod
    def standard(cls) -> SpectralGrid:
        return cls(WAVELENGTHS_400_700_10NM)

    @classmethod
    def regular(cls, start_nm: float, end_nm: float, step_nm: float) -> SpectralGrid:
        if not all(math.isfinite(value) for value in (start_nm, end_nm, step_nm)) or step_nm <= 0:
            raise ValueError("A regular spectral grid needs finite bounds and a positive step")
        count = round((end_nm - start_nm) / step_nm)
        if count < 1 or not math.isclose(start_nm + count * step_nm, end_nm, abs_tol=1e-8):
            raise ValueError("Spectral grid bounds must be divisible by the step")
        return cls(tuple(start_nm + index * step_nm for index in range(count + 1)))

    @property
    def size(self) -> int:
        return len(self.wavelengths_nm)

    def array(self) -> np.ndarray:
        return np.asarray(self.wavelengths_nm, dtype=float)


@dataclass(frozen=True)
class Spectrum:
    grid: SpectralGrid
    values: tuple[float, ...]
    kind: str = "reflectance"

    def __post_init__(self) -> None:
        values = np.asarray(self.values, dtype=float)
        if values.shape != (self.grid.size,) or not np.all(np.isfinite(values)):
            raise ValueError("Spectrum values must match the grid and be finite")
        if self.kind == "reflectance" and np.any((values < 0) | (values > 1)):
            raise ValueError("Reflectance values must be between 0 and 1")
        if self.kind in {"k", "s", "ks"} and np.any(values < 0):
            raise ValueError("K/S coefficient values cannot be negative")

    @classmethod
    def from_array(cls, grid: SpectralGrid, values: np.ndarray, kind: str = "reflectance") -> Spectrum:
        return cls(grid, tuple(float(value) for value in np.asarray(values, dtype=float)), kind)

    def array(self) -> np.ndarray:
        return np.asarray(self.values, dtype=float)

    def resample(self, grid: SpectralGrid) -> Spectrum:
        values = np.interp(grid.array(), self.grid.array(), self.array())
        return Spectrum.from_array(grid, values, self.kind)


@dataclass(frozen=True)
class Illuminant:
    name: str
    spectrum: Spectrum

    def __post_init__(self) -> None:
        if self.spectrum.kind != "illuminant":
            raise ValueError("Illuminant spectra must use kind='illuminant'")
        if np.any(self.spectrum.array() <= 0):
            raise ValueError("Illuminant power must be positive")


@dataclass(frozen=True)
class Observer:
    name: str
    grid: SpectralGrid
    x_bar: tuple[float, ...]
    y_bar: tuple[float, ...]
    z_bar: tuple[float, ...]

    def __post_init__(self) -> None:
        values = [np.asarray(item, dtype=float) for item in (self.x_bar, self.y_bar, self.z_bar)]
        if any(item.shape != (self.grid.size,) or not np.all(np.isfinite(item)) for item in values):
            raise ValueError("Observer functions must match the spectral grid")

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        return tuple(np.asarray(item, dtype=float) for item in (self.x_bar, self.y_bar, self.z_bar))  # type: ignore[return-value]


@dataclass(frozen=True)
class MeasurementMetadata:
    instrument: str
    illuminant: str
    observer: str
    geometry: str
    sci_sce: str
    wavelength_start_nm: float
    wavelength_end_nm: float
    wavelength_interval_nm: float
    thickness_mm: float | None = None
    gloss: float | None = None
    lot_id: str | None = None
    substrate: str | None = None
    backing: str | None = None

    def __post_init__(self) -> None:
        if not self.instrument.strip() or not self.illuminant.strip() or not self.observer.strip():
            raise ValueError("Measurement instrument, illuminant, and observer are required")
        if self.geometry not in {"45a:0", "d:8", "0:45"}:
            raise ValueError("Measurement geometry must be a supported geometry identifier")
        if self.sci_sce not in {"SCI", "SCE", "unspecified"}:
            raise ValueError("SCI/SCE must be SCI, SCE, or unspecified")
        numeric_values = (
            self.wavelength_start_nm,
            self.wavelength_end_nm,
            self.wavelength_interval_nm,
            self.thickness_mm,
            self.gloss,
        )
        if any(value is not None and not math.isfinite(value) for value in numeric_values):
            raise ValueError("Measurement metadata values must be finite")
        if self.wavelength_start_nm >= self.wavelength_end_nm or self.wavelength_interval_nm <= 0:
            raise ValueError("Measurement wavelength bounds are invalid")
        if self.thickness_mm is not None and self.thickness_mm <= 0:
            raise ValueError("Sample thickness must be positive")
        if self.gloss is not None and self.gloss < 0:
            raise ValueError("Sample gloss must be nonnegative")
        if any(value is not None and not value.strip() for value in (self.substrate, self.backing)):
            raise ValueError("Substrate and backing identifiers cannot be blank")


def standard_observer_2deg() -> Observer:
    grid = SpectralGrid.standard()
    return Observer("CIE 1931 2 degree", grid, _CMF_X, _CMF_Y, _CMF_Z)


def standard_observer_10deg() -> Observer:
    grid = SpectralGrid.standard()
    return Observer("CIE 1964 10 degree", grid, _CMF_X_10, _CMF_Y_10, _CMF_Z_10)


def standard_illuminant_d65() -> Illuminant:
    grid = SpectralGrid.standard()
    return Illuminant("D65", Spectrum(grid, _D65_SPD, kind="illuminant"))


def standard_illuminant_a() -> Illuminant:
    """CIE illuminant A from its defining formula, normalized to 100 at 560 nm."""
    grid = SpectralGrid.standard()
    nm = grid.array()
    reference = math.expm1(1.435e7 / (2848 * 560))
    power = 100 * (560 / nm) ** 5 * reference / np.expm1(1.435e7 / (2848 * nm))
    return Illuminant("A", Spectrum.from_array(grid, power, "illuminant"))


def reflectance_to_ks(reflectance: Spectrum) -> Spectrum:
    if reflectance.kind != "reflectance":
        raise ValueError("K/S conversion requires a reflectance spectrum")
    safe = np.clip(reflectance.array(), 1e-5, 1.0)
    return Spectrum.from_array(reflectance.grid, (1 - safe) ** 2 / (2 * safe), kind="ks")


def ks_to_reflectance(ks: Spectrum) -> Spectrum:
    if ks.kind != "ks":
        raise ValueError("Reflectance conversion requires a K/S spectrum")
    values = np.clip(ks.array(), 0, None)
    # Equivalent to 1 + k - sqrt(k^2 + 2k), but without the subtraction of two
    # near-equal terms that loses precision once K/S is large.
    reflectance = 1.0 / (1.0 + values + np.sqrt(values**2 + 2 * values))
    return Spectrum.from_array(ks.grid, np.clip(reflectance, 0, 1), kind="reflectance")


def finite_layer_reflectance(
    k: Spectrum,
    s: Spectrum,
    thickness_mm: float,
    substrate: Spectrum,
) -> Spectrum:
    """Reflectance of a finite K/S layer over a measured substrate.

    The opaque K/S inverse is only the infinite-thickness limit. This two-flux
    solution keeps optical thickness and substrate reflectance in the forward
    model, which is required for translucent coatings and thin plastics.
    ``s`` is interpreted in inverse millimetres so that ``thickness_mm`` has a
    declared physical unit.
    """
    if k.kind != "k" or s.kind != "s" or substrate.kind != "reflectance":
        raise ValueError("Finite-layer mixing needs K, S, and substrate reflectance spectra")
    if k.grid != s.grid or k.grid != substrate.grid:
        raise ValueError("Finite-layer spectra must share a grid")
    if not math.isfinite(thickness_mm) or thickness_mm <= 0:
        raise ValueError("Finite-layer thickness must be positive and finite")

    k_values = np.clip(k.array(), 0, None)
    s_values = np.clip(s.array(), 1e-12, None)
    substrate_values = np.clip(substrate.array(), 0, 1)
    b = np.sqrt(k_values * (k_values + 2 * s_values))
    optical_ratio = np.empty_like(b)
    nonzero = b > 1e-12
    optical_ratio[nonzero] = np.tanh(b[nonzero] * thickness_mm) / b[nonzero]
    optical_ratio[~nonzero] = thickness_mm
    p = k_values + s_values
    denominator = 1 + p * optical_ratio - substrate_values * s_values * optical_ratio
    numerator = s_values * optical_ratio + substrate_values * (1 - p * optical_ratio)
    reflectance = np.divide(numerator, denominator, out=substrate_values.copy(), where=denominator > 1e-12)
    return Spectrum.from_array(k.grid, np.clip(reflectance, 0, 1), kind="reflectance")


def mix_k_s(
    materials: tuple[tuple[Spectrum, Spectrum], ...],
    fractions: np.ndarray,
    *,
    thickness_mm: float | None = None,
    substrate: Spectrum | None = None,
    backing: Spectrum | None = None,
) -> Spectrum:
    """Mix K/S materials, optionally through a finite layer over a substrate."""
    if not materials or len(materials) != len(fractions):
        raise ValueError("K/S materials and fractions must have matching non-empty lengths")
    fractions = np.asarray(fractions, dtype=float)
    if not np.all(np.isfinite(fractions)) or np.any(fractions < 0) or not math.isclose(float(fractions.sum()), 1.0, abs_tol=1e-8):
        raise ValueError("Spectral mixture fractions must be nonnegative and sum to one")
    if substrate is not None and backing is not None:
        raise ValueError("Specify one finite-layer substrate or backing spectrum")
    substrate = substrate or backing
    if thickness_mm is None and substrate is not None:
        raise ValueError("A substrate requires a finite-layer thickness")
    if thickness_mm is not None and substrate is None:
        raise ValueError("Finite-layer mixing requires a substrate reflectance spectrum")

    grid = materials[0][0].grid
    k_values = np.zeros(grid.size)
    s_values = np.zeros(grid.size)
    for fraction, (k, s) in zip(fractions, materials, strict=True):
        if k.kind != "k" or s.kind != "s" or k.grid != grid or s.grid != grid:
            raise ValueError("All K/S materials must share a grid and coefficient kinds")
        k_values += fraction * k.array()
        s_values += fraction * s.array()
    safe_s = np.clip(s_values, 1e-8, None)
    if thickness_mm is None:
        return ks_to_reflectance(Spectrum.from_array(grid, k_values / safe_s, kind="ks"))
    return finite_layer_reflectance(
        Spectrum.from_array(grid, k_values, kind="k"),
        Spectrum.from_array(grid, safe_s, kind="s"),
        thickness_mm,
        substrate,
    )


def spectrum_to_xyz(
    reflectance: Spectrum,
    illuminant: Illuminant | None = None,
    observer: Observer | None = None,
) -> np.ndarray:
    if reflectance.kind != "reflectance":
        raise ValueError("Color conversion requires a reflectance spectrum")
    illuminant = illuminant or standard_illuminant_d65()
    observer = observer or standard_observer_2deg()
    if illuminant.spectrum.grid != reflectance.grid:
        illuminant_spectrum = illuminant.spectrum.resample(reflectance.grid)
    else:
        illuminant_spectrum = illuminant.spectrum
    if observer.grid != reflectance.grid:
        observer = Observer(
            observer.name,
            reflectance.grid,
            tuple(np.interp(reflectance.grid.array(), observer.grid.array(), observer.x_bar)),
            tuple(np.interp(reflectance.grid.array(), observer.grid.array(), observer.y_bar)),
            tuple(np.interp(reflectance.grid.array(), observer.grid.array(), observer.z_bar)),
        )
    x_bar, y_bar, z_bar = observer.arrays()
    wavelengths = reflectance.grid.array()
    power = illuminant_spectrum.array()
    sample = reflectance.array()
    denominator = np.trapezoid(power * y_bar, wavelengths)
    if denominator <= 0:
        raise ValueError("Illuminant/observer normalization is not positive")
    scale = 100 / denominator
    return scale * np.array([
        np.trapezoid(sample * power * x_bar, wavelengths),
        np.trapezoid(sample * power * y_bar, wavelengths),
        np.trapezoid(sample * power * z_bar, wavelengths),
    ])


def xyz_to_lab(xyz: np.ndarray, white_xyz: np.ndarray | None = None) -> np.ndarray:
    values = np.asarray(xyz, dtype=float)
    if values.shape != (3,) or not np.all(np.isfinite(values)):
        raise ValueError("XYZ must contain three finite components")
    if white_xyz is None:
        white_xyz = spectrum_to_xyz(Spectrum(SpectralGrid.standard(), (1.0,) * 31))
    white = np.asarray(white_xyz, dtype=float)
    if white.shape != (3,) or np.any(white <= 0):
        raise ValueError("White point must contain three positive components")
    ratio = values / white
    delta = 6 / 29
    f = np.where(ratio > delta**3, np.cbrt(ratio), ratio / (3 * delta**2) + 4 / 29)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def spectrum_to_lab(
    reflectance: Spectrum,
    illuminant: Illuminant | None = None,
    observer: Observer | None = None,
) -> np.ndarray:
    illuminant = illuminant or standard_illuminant_d65()
    observer = observer or standard_observer_2deg()
    xyz = spectrum_to_xyz(reflectance, illuminant, observer)
    white = spectrum_to_xyz(Spectrum(reflectance.grid, (1.0,) * reflectance.grid.size), illuminant, observer)
    return xyz_to_lab(xyz, white)


@dataclass(frozen=True)
class MetamerismReport:
    delta_e_by_illuminant: dict[str, float]
    primary_illuminant: str
    tolerance: float
    is_metameric: bool


def metamerism_report(
    first: Spectrum,
    second: Spectrum,
    illuminants: tuple[Illuminant, ...],
    observer: Observer | None = None,
    primary_illuminant: str = "D65",
    tolerance: float = 1.0,
) -> MetamerismReport:
    if first.grid != second.grid or not illuminants:
        raise ValueError("Metamerism needs matching spectra and at least one illuminant")
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("Metamerism tolerance must be finite and nonnegative")
    names = [illuminant.name for illuminant in illuminants]
    if len(names) != len(set(names)):
        raise ValueError("Each illuminant in a metamerism report needs a distinct name")
    observer = observer or standard_observer_2deg()
    differences: dict[str, float] = {}
    for illuminant in illuminants:
        first_lab = spectrum_to_lab(first, illuminant, observer)
        second_lab = spectrum_to_lab(second, illuminant, observer)
        differences[illuminant.name] = delta_e_2000(first_lab, second_lab)
    if primary_illuminant not in differences:
        raise ValueError("Primary illuminant is not included in the report")
    primary = differences[primary_illuminant]
    return MetamerismReport(
        differences,
        primary_illuminant,
        tolerance,
        primary <= tolerance and any(value > tolerance for name, value in differences.items() if name != primary_illuminant),
    )
