from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field

LabAxis = Annotated[float, Field(strict=True, ge=-200, le=200)]
LabReading = tuple[Annotated[float, Field(strict=True, ge=0, le=100)], LabAxis, LabAxis]


class LabComparison(BaseModel):
    target: LabReading
    measured: LabReading


class TrialRequest(LabComparison):
    previous: LabReading | None = None


HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
