from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas.lab import HexColor, LabComparison
from app.color import compare_lab, hex_readings

router = APIRouter()


@router.post("/api/lab/compare")
async def compare_readings(readings: LabComparison) -> dict:
    return compare_lab(readings.target, readings.measured)


@router.post("/api/lab/from-hex")
async def compare_hex(colors: tuple[HexColor, HexColor]) -> dict:
    readings = hex_readings(*colors)
    return {**readings, **compare_lab(**readings)}
