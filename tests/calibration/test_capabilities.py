import pytest

from app.calibration.registry import CalibrationEvidence, CalibrationRegistry


def evidence(**overrides: object) -> CalibrationEvidence:
    values: dict[str, object] = {
        "version": "cal-1",
        "repeatability_report": "repeatability.pdf",
        "held_out_evaluation": "held-out.json",
        "metamerism_report": "metamerism.json",
        "uncertainty_report": "uncertainty.json",
        "ood_report": "ood.json",
        "material_process_scope": ("PP / matte / 1.0 mm",),
        "compatible_illuminants": ("D65", "A"),
    }
    values.update(overrides)
    return CalibrationEvidence(**values)


def test_registry_keeps_calibration_pending_until_all_evidence_is_present() -> None:
    registry = CalibrationRegistry()

    capability = registry.register(evidence(held_out_evaluation=None))

    assert capability.status == "pending"
    assert "held_out_evaluation" in capability.missing_evidence
    with pytest.raises(ValueError, match="not active"):
        registry.require_active("cal-1")


def test_registry_activates_only_a_complete_scoped_calibration() -> None:
    registry = CalibrationRegistry()

    capability = registry.register(evidence())

    assert capability.status == "active"
    assert registry.require_active("cal-1") == capability
    with pytest.raises(ValueError, match="not compatible"):
        registry.require_active("cal-1", "F11")
