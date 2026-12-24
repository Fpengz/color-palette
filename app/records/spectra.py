"""Read reflectance exports pasted or loaded from instrument software."""

from __future__ import annotations

import math
import re
from itertools import pairwise
from typing import Literal

from app.errors import CodedError

ReflectanceUnit = Literal["percent", "fraction"]
MAX_READINGS = 20
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?%?")
_WAVELENGTH = re.compile(r"[A-Za-z_ ]{0,5}(\d{3}(?:\.\d+)?)\s*(?:nm)?", re.IGNORECASE)


def _number(cell: str) -> float | None:
    return float(cell.rstrip("%")) if _NUMBER.fullmatch(cell) else None


def _wavelength(cell: str) -> float | None:
    match = _WAVELENGTH.fullmatch(cell)
    value = float(match[1]) if match else 0
    return value if 300 <= value <= 1100 else None


def _rows(text: str) -> list[tuple[int, list[str]]]:
    text = text.lstrip("\ufeff").replace("，", ",")
    delimiter = next((mark for mark in "\t;," if mark in text), None)
    return [
        (number, [cell.strip().strip('"').strip() for cell in line.split(delimiter)])
        for number, line in enumerate(text.splitlines(), 1)
        if line.strip()
    ]


def check_spectrum(wavelengths: list[float], reflectance: list[float]) -> None:
    """Reject data that cannot support a color calculation from 400 to 700 nm."""
    if len(wavelengths) != len(reflectance) or not all(map(math.isfinite, (*wavelengths, *reflectance))):
        raise CodedError("Every wavelength needs one finite reflectance value", code="spectrum_unreadable")
    steps = [right - left for left, right in pairwise(wavelengths)]
    if any(step <= 0 for step in steps):
        raise CodedError("Wavelengths must increase", code="spectrum_order")
    if not wavelengths or wavelengths[0] > 400 or wavelengths[-1] < 700:
        raise CodedError("The spectrum must cover 400 to 700 nm", code="spectrum_range")
    if max(steps) > 10:
        raise CodedError(
            "The spectrum interval must be 10 nm or less", code="spectrum_interval", interval_nm=round(max(steps), 2)
        )
    if any(not 0 <= value <= 1 for value in reflectance):
        raise CodedError(
            "Reflectance must be between 0 and 100%. Check the selected unit.", code="spectrum_values"
        )


def _wide(rows: list[tuple[int, list[str]]]) -> tuple[list[float], list[tuple[str, list[float]]]] | None:
    """Wavelengths across a header, one reading in each following row."""
    for index, (_, cells) in enumerate(rows):
        columns = [(at, nm) for at, cell in enumerate(cells) if (nm := _wavelength(cell)) is not None]
        if len(columns) < 10:
            continue
        readings = []
        for line, row in rows[index + 1 :]:
            values = [_number(row[at]) if at < len(row) else None for at, _ in columns]
            if any(value is None for value in values):
                raise CodedError(f"Line {line} has missing or invalid values", code="spectrum_line", line=line)
            label = row[0] if columns[0][0] > 0 else ""
            readings.append((label, values))
        return [nm for _, nm in columns], readings
    return None


def _tall(rows: list[tuple[int, list[str]]]) -> tuple[list[float], list[tuple[str, list[float]]]] | None:
    """Wavelengths down the first column, one reading in each following column."""
    def values(cells: list[str]) -> list[float] | None:
        numbers = [_number(cell) for cell in cells[1:]]
        return numbers if numbers and _wavelength(cells[0]) and None not in numbers else None

    start = next((index for index, (_, cells) in enumerate(rows) if values(cells)), None)
    if start is None:
        return None
    width = len(rows[start][1])
    wavelengths, columns = [], []
    for line, cells in rows[start:]:
        row = values(cells)
        if row is None or len(cells) != width:
            raise CodedError(f"Line {line} has missing or invalid values", code="spectrum_line", line=line)
        wavelengths.append(_wavelength(cells[0]))
        columns.append(row)
    header = rows[start - 1][1] if start else []
    labels = header[1:] if len(header) == width else [""] * (width - 1)
    return wavelengths, list(zip(labels, map(list, zip(*columns, strict=True)), strict=True))


def parse_reflectance(text: str, unit: ReflectanceUnit) -> list[dict]:
    """Return one labelled spectrum per reading, as reflectance fractions.

    The caller must state the unit. Dark plaques reflect so little that a
    percentage below 1 is indistinguishable from a fraction.
    """
    rows = _rows(text)
    found = _wide(rows) or _tall(rows)
    if found is None or not found[1]:
        raise CodedError("No wavelength and reflectance table was found", code="spectrum_unreadable")
    wavelengths, readings = found
    if len(readings) > MAX_READINGS:
        raise CodedError(
            f"Import at most {MAX_READINGS} readings at once", code="spectrum_too_many", limit=MAX_READINGS
        )
    scale = 100 if unit == "percent" else 1
    result = []
    for label, values in readings:
        reflectance = [round(value / scale, 8) for value in values]
        check_spectrum(wavelengths, reflectance)
        result.append({
            "label": label[:80],
            "spectrum": {"wavelengths_nm": wavelengths, "reflectance": reflectance},
        })
    return result
