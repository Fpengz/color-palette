"""The operator's open work, sent by the browser with each request."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.agent.grounding import Evidence
from app.api.schemas.formulation import IngredientInput
from app.api.schemas.lab import HexColor, LabComparison, LabReading

ShortText = Annotated[str, Field(max_length=200)]
ShopFact = Literal["products", "resin", "process", "instrument", "light", "tolerance"]
ShopText = Annotated[str, Field(max_length=80)]


class Shop(BaseModel):
    """What the shop usually works with. The operator fills it in once and can change it."""

    model_config = ConfigDict(extra="forbid")

    products: ShopText = ""
    resin: ShopText = ""
    process: ShopText = ""
    instrument: ShopText = ""
    light: ShopText = ""
    tolerance: ShopText = ""


class Swatch(BaseModel):
    hex: HexColor
    share: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)


class Palette(BaseModel):
    source: Literal["full_frame", "roi"] = "full_frame"
    colors: list[Swatch] = Field(min_length=1, max_length=12)
    selected: HexColor | None = None
    file_name: ShortText = ""
    caption: ShortText = ""
    warnings: list[Literal["neutral_background_dominant", "clipped_pixels", "transparent_pixels"]] = Field(
        default_factory=list, max_length=3)


class Dose(BaseModel):
    name: str = Field(max_length=80)
    mass_kg: float = Field(ge=0, le=1_000_000)
    percentage: float | None = Field(default=None, ge=0, le=100)


class LastRecipe(BaseModel):
    target: HexColor
    predicted: HexColor
    batch_kg: float = Field(gt=0, le=1_000_000)
    delta_e_00: float = Field(ge=0, le=1000)
    comparison_lab: dict[Literal["target", "predicted"], tuple[float, float, float]] | None = None
    ingredients: list[Dose] = Field(max_length=12)


class SpectrumPeak(BaseModel):
    peak_nm: float = Field(ge=380, le=780)
    intensity: float = Field(ge=0, allow_inf_nan=False)
    points: int = Field(ge=1, le=100_000)


class Workspace(BaseModel):
    """Structured context. Only :meth:`for_model` is ever sent to a provider."""

    model_config = ConfigDict(extra="forbid")

    palette: Palette | None = None
    readings: LabComparison | None = None
    digital_readings: bool = False
    baseline: LabReading | None = None
    spectrum: SpectrumPeak | None = None
    recipe: LastRecipe | None = None
    inventory: list[IngredientInput] = Field(default_factory=list, max_length=12)
    batch_kg: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    minimum_resin_percent: float = Field(default=90, ge=0, le=100, allow_inf_nan=False)
    shop: Shop = Field(default_factory=Shop)
    notes: str = Field(default="", max_length=800)
    trials: str = Field(default="", max_length=1200)
    past_chats: str = Field(default="", max_length=3000)

    def for_model(self, *, past_chats: bool = True) -> str:
        """Describe the workspace, with only a count for the material inventory."""
        view = self.model_dump(
            include={"readings", "digital_readings", "baseline", "spectrum", "recipe", "shop", "notes", "trials", "past_chats"},
            exclude={"recipe": {"comparison_lab"}}, exclude_defaults=True,
        )
        if not past_chats:
            view.pop("past_chats", None)
        if self.palette:
            view["palette"] = {
                "swatches": [
                    {"swatch": number, "hex": color.hex, "share_percent": color.share}
                    for number, color in enumerate(self.palette.colors, 1)
                ],
                "selected": self.palette.selected, "photo": self.palette.file_name,
                "photo_description": self.palette.caption, "photo_problems": self.palette.warnings,
            }
        view["materials_in_inventory"] = len(self.inventory)
        view["default_batch_kg"] = self.batch_kg
        return json.dumps(view, ensure_ascii=False)

    def add_to(self, evidence: Evidence) -> None:
        used = self.recipe.ingredients if self.recipe else []
        evidence.add_materials(item.name for item in (*self.inventory, *used))
        for text in (*self.shop.model_dump().values(), self.notes, self.trials):
            evidence.add_text(text)
        _add_past_chats(self.past_chats, evidence)
        if self.palette:
            evidence.coverage.extend(color.share for color in self.palette.colors if color.share is not None)
            for color in self.palette.colors:
                evidence.add_color(color.hex)
            if self.palette.selected:
                evidence.add_color(self.palette.selected)
        if self.readings:
            evidence.add_reading(self.readings.target)
            evidence.add_reading(self.readings.measured)
        if self.baseline:
            evidence.add_reading(self.baseline)
        if self.batch_kg:
            evidence.kilograms.append(self.batch_kg)
        if self.recipe:
            evidence.add_color(self.recipe.target)
            evidence.add_color(self.recipe.predicted)
            evidence.kilograms.append(self.recipe.batch_kg)
            evidence.results.append(self.recipe.delta_e_00)
            evidence.kilograms.extend(dose.mass_kg for dose in self.recipe.ingredients)
            evidence.percentages.extend(d.percentage for d in self.recipe.ingredients if d.percentage is not None)


def _add_past_chats(text: str, evidence: Evidence) -> None:
    """Read saved chats. The model wrote part of them, so only questions, recipes and confirmed trials support a dose."""
    evidence.add_values(text)
    try:
        items = [item for chat in json.loads(text or "[]") for item in chat["evidence"]]
        for item in items:
            evidence.add_text(item.get("question") or "")
            if item.get("type") == "formula" or item.get("confirmed"):
                evidence.add_text(item["result"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return  # Not the browser's format, so nothing in it can support a dose.
