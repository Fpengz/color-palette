from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.color import parse_hex
from app.formulation import DigitalFormulationRequest, Ingredient, RecipeConstraints


class IngredientInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str
    available_kg: float = Field(ge=0, le=1_000_000)
    cost_per_kg: float = Field(default=0, ge=0, le=1_000_000)
    strength: float = Field(default=1, gt=0, le=1000)
    resin: bool = False

    @field_validator("name")
    @classmethod
    def normalized_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Material name cannot be blank")
        return normalized

    @field_validator("available_kg", "cost_per_kg", "strength")
    @classmethod
    def finite_values(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Material values must be finite")
        return value

    @field_validator("color")
    @classmethod
    def valid_color(cls, value: str) -> str:
        return parse_hex(value).hex


class RecipeConstraintsInput(BaseModel):
    minimum_dose_kg: float = Field(default=0, ge=0, le=1_000_000)
    scale_increment_kg: float = Field(default=0.0001, gt=0, le=1_000_000)
    locked_materials: list[str] = Field(default_factory=list, max_length=12)
    mutually_exclusive: list[list[str]] = Field(default_factory=list, max_length=12)
    preferred_ingredient_count: int | None = Field(default=None, ge=1, le=12)
    correction_recipe: dict[str, float] = Field(default_factory=dict)
    color_tolerance_delta_e: float | None = Field(default=None, ge=0)
    # Without it the search may leave out the resin, because it treats every material as a color.
    minimum_resin_percent: float = Field(default=90, ge=0, le=100)

    @field_validator("minimum_dose_kg", "scale_increment_kg", "color_tolerance_delta_e", "minimum_resin_percent")
    @classmethod
    def finite_constraint_values(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("Recipe constraints must be finite")
        return value

    @field_validator("locked_materials")
    @classmethod
    def valid_locked_names(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized):
            raise ValueError("Locked material names cannot be blank")
        return normalized

    @field_validator("correction_recipe")
    @classmethod
    def finite_correction_masses(cls, values: dict[str, float]) -> dict[str, float]:
        if any(not name.strip() or not math.isfinite(mass) or mass < 0 for name, mass in values.items()):
            raise ValueError("Correction recipe names and masses must be finite and nonnegative")
        return {name.strip(): mass for name, mass in values.items()}


class MixRequest(BaseModel):
    target: str
    target_source: Literal["manual", "full_frame", "roi"] = "manual"
    batch_kg: float = Field(gt=0, le=1_000_000)
    ingredients: list[IngredientInput] = Field(min_length=2, max_length=12)
    constraints: RecipeConstraintsInput = Field(default_factory=RecipeConstraintsInput)

    @field_validator("target")
    @classmethod
    def valid_target(cls, value: str) -> str:
        return parse_hex(value).hex

    @field_validator("batch_kg")
    @classmethod
    def finite_batch(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Batch mass must be finite")
        return value

    @model_validator(mode="after")
    def unique_material_names(self) -> MixRequest:
        names = [item.name.casefold() for item in self.ingredients]
        if len(names) != len(set(names)):
            raise ValueError("Material names must be unique")
        return self

    def formulation(self) -> DigitalFormulationRequest:
        """The request in the form that the recipe engine takes."""
        limits = self.constraints
        return DigitalFormulationRequest(
            self.target,
            self.batch_kg,
            tuple(
                Ingredient(
                    name=item.name, color=parse_hex(item.color), available_kg=item.available_kg,
                    cost_per_kg=item.cost_per_kg, strength=item.strength, resin=item.resin,
                )
                for item in self.ingredients
            ),
            RecipeConstraints(
                minimum_dose_kg=limits.minimum_dose_kg,
                scale_increment_kg=limits.scale_increment_kg,
                locked_materials=tuple(limits.locked_materials),
                mutually_exclusive=tuple(tuple(group) for group in limits.mutually_exclusive),
                preferred_ingredient_count=limits.preferred_ingredient_count,
                correction_recipe=tuple(limits.correction_recipe.items()),
                color_tolerance_delta_e=limits.color_tolerance_delta_e,
                minimum_resin_percent=limits.minimum_resin_percent,
            ),
        )
