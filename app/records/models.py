"""Shade job and sample contents, before storage adds identifiers and status."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.records.spectra import MAX_READINGS, check_spectrum

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class RecordModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ReflectanceSpectrum(RecordModel):
    wavelengths_nm: list[float] = Field(min_length=2, max_length=1000)
    reflectance: list[float] = Field(min_length=2, max_length=1000)

    @model_validator(mode="after")
    def usable(self) -> ReflectanceSpectrum:
        check_spectrum(self.wavelengths_nm, self.reflectance)
        return self


class Reading(RecordModel):
    """One measurement: the instrument's Lab, or a spectrum Lab is derived from."""

    label: Text = ""
    lab: tuple[
        Annotated[float, Field(ge=0, le=100)],
        Annotated[float, Field(ge=-200, le=200)],
        Annotated[float, Field(ge=-200, le=200)],
    ] | None = None
    spectrum: ReflectanceSpectrum | None = None

    @model_validator(mode="after")
    def one_source(self) -> Reading:
        if (self.lab is None) == (self.spectrum is None):
            raise ValueError("A reading needs either Lab values or a spectrum")
        return self


class Conditions(RecordModel):
    instrument: Text = ""
    illuminant: Literal["D65", "A"] = "D65"
    observer: Literal["10", "2"] = "10"
    geometry: Literal["d:8", "45:0"] = "d:8"
    sci_sce: Literal["SCI", "SCE", "unspecified"] = "SCI"


class JobInput(RecordModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    customer_code: Text = ""
    color_name: Text = ""
    resin: Text = ""
    tolerance: float = Field(gt=0, le=50)
    formula: Literal["de2000", "de76"] = "de2000"
    conditions: Conditions = Field(default_factory=Conditions)
    target: Reading
    notes: Notes = ""


class Material(RecordModel):
    material: Name
    lot: Text = ""
    mass_g: float = Field(gt=0, le=1_000_000_000)


class Process(RecordModel):
    machine: Text = ""
    zone_temperatures: Text = ""
    screw_rpm: float | None = Field(default=None, gt=0, le=10_000)
    thickness_mm: float | None = Field(default=None, gt=0, le=1000)
    cooling: Text = ""


class SampleInput(RecordModel):
    adjustment: Notes = ""
    operator: Text = ""
    materials: list[Material] = Field(default_factory=list, max_length=40)
    process: Process = Field(default_factory=Process)
    readings: list[Reading] = Field(default_factory=list, max_length=MAX_READINGS)


class Decision(RecordModel):
    decision: Literal["accepted", "rejected"]
    decided_by: Name
