from __future__ import annotations

import math

import numpy as np


# Upper CIEDE2000 limit of each band. These are rules of thumb, never a tolerance.
_VISIBILITY = ((1.0, "hidden"), (2.0, "close"), (10.0, "clear"))


def visibility(delta_e_00: float) -> str:
    """Name how easily an eye sees this difference."""
    return next((name for limit, name in _VISIBILITY if delta_e_00 < limit), "different")


def delta_e_2000(lab_a: np.ndarray, lab_b: np.ndarray) -> float:
    """Calculate CIEDE2000 for two CIE Lab colors."""
    first = np.asarray(lab_a, dtype=float)
    second = np.asarray(lab_b, dtype=float)
    if first.shape != (3,) or second.shape != (3,):
        raise ValueError("CIEDE2000 expects two Lab colors with three components")

    # Plain floats: a recipe search calls this many thousand times.
    l1, a1, b1 = first.tolist()
    l2, a2, b2 = second.tolist()
    c1 = math.hypot(a1, b1)
    c2 = math.hypot(a2, b2)
    mean_c = (c1 + c2) / 2
    twenty_five_seven = 25**7
    g = 0.5 * (1 - math.sqrt(mean_c**7 / (mean_c**7 + twenty_five_seven)))

    a1_prime = (1 + g) * a1
    a2_prime = (1 + g) * a2
    c1_prime = math.hypot(a1_prime, b1)
    c2_prime = math.hypot(a2_prime, b2)

    def hue_angle(a_value: float, b_value: float) -> float:
        if a_value == 0 and b_value == 0:
            return 0.0
        return math.degrees(math.atan2(b_value, a_value)) % 360

    h1_prime = hue_angle(a1_prime, b1)
    h2_prime = hue_angle(a2_prime, b2)
    delta_l = l2 - l1
    delta_c = c2_prime - c1_prime
    if c1_prime * c2_prime == 0:
        delta_h_angle = 0.0
    else:
        delta_h_angle = h2_prime - h1_prime
        if delta_h_angle > 180:
            delta_h_angle -= 360
        elif delta_h_angle < -180:
            delta_h_angle += 360
    delta_h = 2 * math.sqrt(c1_prime * c2_prime) * math.sin(math.radians(delta_h_angle / 2))

    mean_l = (l1 + l2) / 2
    mean_c_prime = (c1_prime + c2_prime) / 2
    if c1_prime * c2_prime == 0:
        mean_h_prime = h1_prime + h2_prime
    elif abs(h1_prime - h2_prime) <= 180:
        mean_h_prime = (h1_prime + h2_prime) / 2
    elif h1_prime + h2_prime < 360:
        mean_h_prime = (h1_prime + h2_prime + 360) / 2
    else:
        mean_h_prime = (h1_prime + h2_prime - 360) / 2

    t = (
        1
        - 0.17 * math.cos(math.radians(mean_h_prime - 30))
        + 0.24 * math.cos(math.radians(2 * mean_h_prime))
        + 0.32 * math.cos(math.radians(3 * mean_h_prime + 6))
        - 0.20 * math.cos(math.radians(4 * mean_h_prime - 63))
    )
    delta_theta = 30 * math.exp(-((mean_h_prime - 275) / 25) ** 2)
    r_c = 2 * math.sqrt(mean_c_prime**7 / (mean_c_prime**7 + twenty_five_seven))
    s_l = 1 + (0.015 * (mean_l - 50) ** 2) / math.sqrt(20 + (mean_l - 50) ** 2)
    s_c = 1 + 0.045 * mean_c_prime
    s_h = 1 + 0.015 * mean_c_prime * t
    r_t = -math.sin(math.radians(2 * delta_theta)) * r_c

    return math.sqrt(
        (delta_l / s_l) ** 2
        + (delta_c / s_c) ** 2
        + (delta_h / s_h) ** 2
        + r_t * (delta_c / s_c) * (delta_h / s_h)
    )
