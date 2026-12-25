"""Plain-language guidance that the page and the assistant share."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.color.difference import visibility
from app.color.guidance import AXES, STEPS, VISIBILITY, trial_plan
from app.main import app

client = TestClient(app)


@pytest.mark.parametrize("measured,step", [
    ((57.2, 0.8, 4.1), "correct_darker"), ((63, 0, 2), "correct_lighter"), ((60, 3, 2), "correct_redder"),
    ((60, -3, 2), "correct_greener"), ((60, 0, 6), "correct_yellower"), ((60, 0, -2), "correct_bluer"),
])
def test_plan_corrects_the_largest_shift_and_only_that(measured, step):
    steps = trial_plan((60, 0, 2), measured)["steps"]
    assert steps == ["verify_conditions", "repeat_readings", step, "vary_one_factor", "compare_again"]


def test_identical_readings_need_no_correction():
    assert trial_plan((60, 0, 2), (60, 0, 2)) == {"steps": ["verify_conditions", "repeat_readings"], "directions": []}


def test_every_step_is_translated():
    assert {f"correct_{name}" for pair in AXES for name in pair} <= STEPS.keys()
    for locale in ("en", "zh"):
        texts = json.loads(Path(f"frontend/src/i18n/{locale}.json").read_text(encoding="utf-8"))
        assert STEPS.keys() <= texts.keys()
        assert {f"visibility_{band}" for band in VISIBILITY} <= texts.keys()


@pytest.mark.parametrize("difference,band", [
    (0, "hidden"), (0.99, "hidden"), (1, "close"), (2, "clear"), (9.9, "clear"), (10, "different"), (80, "different")])
def test_visibility_bands(difference, band):
    assert visibility(difference) == band


def test_trial_endpoint_plans_and_compares_with_an_earlier_sample():
    body = {"target": [60, 0, 2], "measured": [57.2, 0.8, 4.1]}
    result = client.post("/api/lab/trial", json=body).json()
    assert result["plan"]["directions"] == ["increase L*", "decrease a*", "decrease b*"]
    assert result["progress"] is None
    progress = client.post("/api/lab/trial", json={**body, "previous": [45, 0, 2]}).json()["progress"]
    assert progress["after"] == pytest.approx(3.31, abs=0.005)
    assert progress["reduction"] == pytest.approx(progress["before"] - progress["after"])
    for invalid in ({"previous": [200, 1, 1]}, {"target": [101, 0, 0]}):
        assert client.post("/api/lab/trial", json={**body, **invalid}).status_code == 422
