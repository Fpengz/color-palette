from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas.lab import HexColor, LabComparison, TrialRequest
from app.color import compare_lab, hex_readings
from app.color.guidance import progress, trial_plan

router = APIRouter()


@router.post("/api/lab/compare")
async def compare_readings(readings: LabComparison) -> dict:
    return compare_lab(readings.target, readings.measured)


@router.post("/api/lab/from-hex")
async def compare_hex(colors: tuple[HexColor, HexColor]) -> dict:
    readings = hex_readings(*colors)
    return {**readings, **compare_lab(**readings)}


@router.post("/api/lab/trial")
async def next_trial(request: TrialRequest) -> dict:
    """Plan the next trial, and compare with an earlier sample when one is given."""
    return {
        "plan": trial_plan(request.target, request.measured),
        "progress": progress(request.target, request.measured, request.previous) if request.previous else None,
    }
