from __future__ import annotations

from pydantic import BaseModel, Field

from app.records.spectra import ReflectanceUnit


class SpectrumText(BaseModel):
    text: str = Field(min_length=1, max_length=500_000)
    unit: ReflectanceUnit
