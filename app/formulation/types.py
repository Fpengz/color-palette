from __future__ import annotations

from dataclasses import dataclass

from app.color import Color


@dataclass(frozen=True)
class Ingredient:
    name: str
    color: Color
    available_kg: float
    cost_per_kg: float = 0.0
    strength: float = 1.0
