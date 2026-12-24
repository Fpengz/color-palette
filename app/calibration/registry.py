"""Evidence-gated calibration capability registration.

Software primitives and a calibration version are not enough to make a
physical formulation path active. This registry keeps the release decision
explicit and makes missing evidence visible to callers.
"""

from __future__ import annotations

from dataclasses import dataclass

_REPORT_FIELDS = (
    "repeatability_report",
    "held_out_evaluation",
    "metamerism_report",
    "uncertainty_report",
    "ood_report",
)


@dataclass(frozen=True)
class CalibrationEvidence:
    version: str
    repeatability_report: str | None
    held_out_evaluation: str | None
    metamerism_report: str | None
    uncertainty_report: str | None
    ood_report: str | None
    material_process_scope: tuple[str, ...]
    compatible_illuminants: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("Calibration evidence needs a version")
        if any(not value.strip() for value in self.material_process_scope):
            raise ValueError("Calibration material/process scope cannot contain blanks")
        if any(not value.strip() for value in self.compatible_illuminants):
            raise ValueError("Calibration illuminant compatibility cannot contain blanks")

    @property
    def missing_evidence(self) -> tuple[str, ...]:
        missing = [field for field in _REPORT_FIELDS if not getattr(self, field)]
        if not self.material_process_scope:
            missing.append("material_process_scope")
        if not self.compatible_illuminants:
            missing.append("compatible_illuminants")
        return tuple(missing)


@dataclass(frozen=True)
class CalibrationCapability:
    version: str
    status: str
    missing_evidence: tuple[str, ...]
    evidence: CalibrationEvidence


class CalibrationRegistry:
    """Store calibration capabilities and require complete evidence to activate."""

    def __init__(self) -> None:
        self._capabilities: dict[str, CalibrationCapability] = {}

    def register(self, evidence: CalibrationEvidence) -> CalibrationCapability:
        missing = evidence.missing_evidence
        capability = CalibrationCapability(
            evidence.version,
            "active" if not missing else "pending",
            missing,
            evidence,
        )
        self._capabilities[evidence.version] = capability
        return capability

    def get(self, version: str) -> CalibrationCapability | None:
        return self._capabilities.get(version)

    def require_active(self, version: str, illuminant: str | None = None) -> CalibrationCapability:
        capability = self._capabilities.get(version)
        if capability is None:
            raise ValueError(f"Calibration {version!r} is not registered")
        if capability.status != "active":
            missing = ", ".join(capability.missing_evidence)
            raise ValueError(f"Calibration {version!r} is not active; missing evidence: {missing}")
        if illuminant is not None and illuminant not in capability.evidence.compatible_illuminants:
            raise ValueError(f"Calibration {version!r} is not compatible with illuminant {illuminant!r}")
        return capability
