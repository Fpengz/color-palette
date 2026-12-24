from __future__ import annotations

from functools import lru_cache

import numpy as np

from app.color import linear_to_lab, srgb_to_linear


def _reflectance_to_ks(reflectance: np.ndarray) -> np.ndarray:
    """Convert reflectance to opaque-material K/S using Kubelka-Munk theory."""
    safe = np.clip(reflectance, 1e-5, 1.0)
    return (1.0 - safe) ** 2 / (2.0 * safe)


@lru_cache(maxsize=256)
def _cached_ingredient_ks(rgb: tuple[int, int, int], strength: float) -> tuple[float, ...]:
    """Cache material preprocessing across repeated formulations."""
    reflectance = srgb_to_linear(np.asarray(rgb, dtype=float))
    return tuple((_reflectance_to_ks(reflectance) * strength).tolist())


def _ks_to_reflectance(mixed_ks: np.ndarray) -> np.ndarray:
    """Invert Kubelka-Munk K/S back to reflectance.

    Written as ``1 / (1 + k + sqrt(k^2 + 2k))`` rather than the textbook
    ``1 + k - sqrt(k^2 + 2k)``. The two are algebraically identical, but the
    subtraction cancels catastrophically once K/S is large: a black pigment at
    strength 10 reaches K/S ~ 5e5, where the textbook form keeps only five
    significant digits. This form has no subtraction and stays exact.

    For K/S >= 0 the result lies in (0, 1]; the guard only defends against a
    negative value arriving from an optimizer iterate.
    """
    safe = np.maximum(mixed_ks, 0.0)
    return 1.0 / (1.0 + safe + np.sqrt(safe * safe + 2.0 * safe))


def _ks_to_rgb(mixed_ks: np.ndarray) -> np.ndarray:
    reflectance = _ks_to_reflectance(mixed_ks)
    srgb = np.where(
        reflectance <= 0.0031308,
        12.92 * reflectance,
        1.055 * reflectance ** (1 / 2.4) - 0.055,
    )
    return srgb * 255


def _mixed_rgb(fractions: np.ndarray, ingredient_ks: np.ndarray) -> np.ndarray:
    return _ks_to_rgb(fractions @ ingredient_ks)


def _mixed_lab(fractions: np.ndarray, ingredient_ks: np.ndarray) -> np.ndarray:
    """Lab of a mixture, straight from reflectance.

    Reflectance is already linear light, so this skips the sRGB encode/decode
    that :func:`_mixed_rgb` followed by ``rgb_to_lab`` would perform. That pair
    is an identity, and it is the hottest path in the optimizer.
    """
    return linear_to_lab(_ks_to_reflectance(fractions @ ingredient_ks))
