import json
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.color.extraction import MAX_UPLOAD_BYTES
from app.main import app

client = TestClient(app)


def test_health_and_home() -> None:
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["formulation"]["queue_limit"] >= health["formulation"]["slots"]
    assert "CHROMIX" in client.get("/").text


def test_records_page_is_served() -> None:
    page = client.get("/records")

    assert page.status_code == 200
    assert "/static/records.js" in page.text
    assert client.get("/static/records.js").status_code == 200
    assert client.get("/static/records.css").status_code == 200


def test_home_exposes_chinese_demo_locale() -> None:
    page = client.get("/").text

    assert 'data-locale="zh"' in page
    assert 'href="?lang=zh"' in page
    assert '/static/app.js"' in page
    assert "中文" in page
    assert "pageDescription" in page


def test_target_validation_accepts_explicit_hex_provenance() -> None:
    response = client.post("/api/target/validate", json={"source": "hex", "hex_color": "#123456"})

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["calibration_status"] == "uncalibrated"
    assert response.json()["calibration_reason_code"] == "digital_target_only"
    assert response.json()["target"]["hex_color"] == "#123456"


def test_extract_endpoint() -> None:
    output = BytesIO()
    Image.new("RGB", (24, 24), "#12AB34").save(output, "PNG")
    response = client.post(
        "/api/extract",
        files={"file": ("sample.png", output.getvalue(), "image/png")},
        data={"colors": 1},
    )
    assert response.status_code == 200
    assert response.json()["dominant"]["hex"] == "#12AB34"
    assert response.json()["source"] == "full_frame"
    assert response.json()["full_frame"]["palette"][0]["hex"] == "#12AB34"
    assert response.json()["calibration_status"] == "uncalibrated"
    assert response.json()["telemetry"]["outcome"] == "success"


def test_extract_endpoint_accepts_roi_and_returns_full_frame_context() -> None:
    output = BytesIO()
    image = Image.new("RGB", (40, 20), "#D8503F")
    for x in range(10):
        for y in range(20):
            image.putpixel((x, y), (20, 40, 220))
    image.save(output, "PNG")

    response = client.post(
        "/api/extract",
        files={"file": ("sample.png", output.getvalue(), "image/png")},
        data={"colors": 2, "roi_x": 0, "roi_y": 0, "roi_width": 10, "roi_height": 20},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "roi"
    assert data["roi"] == {"x": 0, "y": 0, "width": 10, "height": 20}
    assert data["dominant"]["hex"] == "#1428DC"
    assert data["full_frame"]["dominant"]["hex"] == "#D8503F"


def test_extract_endpoint_rejects_partial_roi() -> None:
    output = BytesIO()
    Image.new("RGB", (24, 24), "#12AB34").save(output, "PNG")

    response = client.post(
        "/api/extract",
        files={"file": ("sample.png", output.getvalue(), "image/png")},
        data={"roi_x": 0, "roi_y": 0},
    )

    assert response.status_code == 422
    assert "ROI requires" in response.json()["detail"]["message"]


def test_extract_endpoint_uses_decoded_content_not_client_mime() -> None:
    output = BytesIO()
    Image.new("RGB", (24, 24), "#12AB34").save(output, "PNG")

    valid_response = client.post(
        "/api/extract",
        files={"file": ("sample.bin", output.getvalue(), "text/plain")},
        data={"colors": 1},
    )
    invalid_response = client.post(
        "/api/extract",
        files={"file": ("sample.png", b"not an image", "image/png")},
        data={"colors": 1},
    )

    assert valid_response.status_code == 200
    assert valid_response.json()["format"] == "PNG"
    assert invalid_response.status_code == 400


def test_extract_endpoint_enforces_upload_limit_while_reading() -> None:
    response = client.post(
        "/api/extract",
        files={"file": ("oversized.bin", b"x" * (MAX_UPLOAD_BYTES + 1), "application/octet-stream")},
    )

    assert response.status_code == 400
    assert "12 MB" in response.json()["detail"]["message"]


def test_extract_dispatches_cpu_work_to_threadpool(monkeypatch: pytest.MonkeyPatch) -> None:
    output = BytesIO()
    Image.new("RGB", (24, 24), "#12AB34").save(output, "PNG")
    dispatched: dict[str, object] = {}

    async def fake_run_in_threadpool(function: object, *args: object, **kwargs: object) -> dict:
        dispatched["function"] = function
        return function(*args, **kwargs)  # type: ignore[operator]

    monkeypatch.setattr("app.api.routes.extraction.run_in_threadpool", fake_run_in_threadpool)
    response = client.post(
        "/api/extract",
        files={"file": ("sample.png", output.getvalue(), "image/png")},
        data={"colors": 1},
    )

    assert response.status_code == 200
    assert getattr(dispatched["function"], "__name__", "") == "extract_palette"


def test_mix_validation_error() -> None:
    response = client.post("/api/mix", json={"target": "nope", "batch_kg": 100, "ingredients": []})
    assert response.status_code == 422


def test_mix_response_exposes_model_status_and_timing() -> None:
    response = client.post(
        "/api/mix",
        json={
            "target": "#888888",
            "target_source": "roi",
            "batch_kg": 1,
            "ingredients": [
                {"name": "Black", "color": "#000000", "available_kg": 1},
                {"name": "White", "color": "#FFFFFF", "available_kg": 1},
            ],
            "constraints": {"minimum_resin_percent": 0},
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["model_version"] == "digital-km-prototype-v1"
    assert data["model_semantics"] == "visual_interpolation_demo"
    assert data["physical_formulation_claim"] is False
    assert data["calibration_status"] == "uncalibrated"
    assert data["uncertainty"]["status"] == "unavailable"
    assert data["input_provenance"]["target_source"] == "roi"
    assert data["optimizer_status"] == "success"
    assert data["telemetry"]["outcome"] == "success"


def test_mix_accepts_operational_constraints_contract() -> None:
    response = client.post(
        "/api/mix",
        json={
            "target": "#AA4444",
            "batch_kg": 1,
            "ingredients": [
                {"name": "Resin", "color": "#EFE9DB", "available_kg": 10, "resin": True},
                {"name": "Black", "color": "#121416", "available_kg": 10, "strength": 10},
                {"name": "Red", "color": "#D92F26", "available_kg": 10, "strength": 10},
            ],
            "constraints": {
                "minimum_dose_kg": 0.1,
                "scale_increment_kg": 0.1,
                "locked_materials": ["Red"],
                "preferred_ingredient_count": 2,
            },
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["constraints"]["scale_increment_kg"] == pytest.approx(0.1)
    assert any(row["name"] == "Red" and row["mass_kg"] >= 0.1 for row in data["recipe"])


RESIN_AND_WHITE = {
    "target": "#ECE1D8",
    "batch_kg": 5,
    "ingredients": [
        {"name": "Resin", "color": "#EFE9DB", "available_kg": 230, "resin": True},
        {"name": "White", "color": "#FAFAF7", "available_kg": 25, "strength": 6},
        {"name": "Red", "color": "#D92F26", "available_kg": 18, "strength": 10},
    ],
}


@pytest.mark.parametrize(("constraints", "least", "most"), [
    (None, 90, 100), ({}, 90, 100), ({"minimum_resin_percent": 95}, 95, 100), ({"minimum_resin_percent": 0}, 0, 50),
])
def test_mix_keeps_the_resin_unless_the_share_is_changed(constraints: dict | None, least: float, most: float) -> None:
    payload = RESIN_AND_WHITE if constraints is None else {**RESIN_AND_WHITE, "constraints": constraints}
    response = client.post("/api/mix", json=payload)

    assert response.status_code == 200
    data = response.json()
    assert data["constraints"]["minimum_resin_percent"] == (constraints or {}).get("minimum_resin_percent", 90)
    resin = next(row["percentage"] for row in data["recipe"] if row["name"] == "Resin")
    assert least <= resin <= most


def test_mix_without_a_marked_resin_says_how_to_fix_it() -> None:
    ingredients = [{**item, "resin": False} for item in RESIN_AND_WHITE["ingredients"]]
    response = client.post("/api/mix", json={**RESIN_AND_WHITE, "ingredients": ingredients})

    assert response.status_code == 400
    assert response.json()["detail"]["reason_code"] == "resin_not_marked"


@pytest.mark.parametrize("share", [-1, 100.5, "NaN"])
def test_mix_rejects_a_resin_share_outside_0_to_100(share: float | str) -> None:
    payload = json.dumps({**RESIN_AND_WHITE, "constraints": {"minimum_resin_percent": share}})
    response = client.post("/api/mix", content=payload, headers={"Content-Type": "application/json"})

    assert response.status_code == 422


def test_mix_explains_a_target_the_inventory_cannot_reach() -> None:
    response = client.post(
        "/api/mix",
        json={
            "target": "#FFFFFF",
            "batch_kg": 10,
            "ingredients": [
                {"name": "Charcoal", "color": "#404040", "available_kg": 10},
                {"name": "Ink", "color": "#121416", "available_kg": 10, "strength": 10},
            ],
            "constraints": {"minimum_resin_percent": 0},
        },
    )

    assert response.status_code == 200
    reachability = response.json()["target_reachability"]
    assert reachability["status"] == "unreachable"
    assert reachability["summary"]
    reason = reachability["reasons"][0]
    # Every entry carries a stable code plus parameters so the interface can
    # localize it, alongside a human-readable English message for API clients.
    assert reason["code"] == "target_lighter_than_inventory"
    assert reason["message"]
    assert reason["params"]["inventory_max_lightness"] < 100
    assert "add_lighter_base" in {item["code"] for item in reachability["suggestions"]}


def test_mix_rejects_an_impossible_ingredient_limit_with_an_explanation() -> None:
    response = client.post(
        "/api/mix",
        json={
            "target": "#7A5544",
            "batch_kg": 10,
            "ingredients": [
                {"name": "A", "color": "#EFE9DB", "available_kg": 3},
                {"name": "B", "color": "#121416", "available_kg": 3},
                {"name": "C", "color": "#D92F26", "available_kg": 3},
                {"name": "D", "color": "#214E9C", "available_kg": 3},
            ],
            "constraints": {"preferred_ingredient_count": 2, "minimum_resin_percent": 0},
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "formulation_failed"
    assert "needs at least 4 materials" in detail["message"]


def test_mix_failure_returns_structured_telemetry_without_recipe_data() -> None:
    response = client.post(
        "/api/mix",
        json={
            "target": "#888888",
            "batch_kg": 100,
            "ingredients": [
                {"name": "Black", "color": "#000000", "available_kg": 10},
                {"name": "White", "color": "#FFFFFF", "available_kg": 10},
            ],
            "constraints": {"minimum_resin_percent": 0},
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "formulation_failed"
    assert detail["telemetry"]["outcome"] == "error"
    assert "recipe" not in detail


def test_mix_rejects_blank_and_duplicate_material_names() -> None:
    materials = [
        {"name": "  ", "color": "#000000", "available_kg": 10},
        {"name": "White", "color": "#FFFFFF", "available_kg": 10},
    ]
    blank_response = client.post("/api/mix", json={"target": "#888888", "batch_kg": 1, "ingredients": materials})

    duplicate_materials = [
        {"name": " Resin ", "color": "#000000", "available_kg": 10},
        {"name": "resin", "color": "#FFFFFF", "available_kg": 10},
    ]
    duplicate_response = client.post(
        "/api/mix",
        json={"target": "#888888", "batch_kg": 1, "ingredients": duplicate_materials},
    )

    assert blank_response.status_code == 422
    assert duplicate_response.status_code == 422
    assert "unique" in str(duplicate_response.json()["detail"]).lower()


def test_mix_rejects_non_finite_numeric_values() -> None:
    payload = {
        "target": "#888888",
        "batch_kg": 1,
        "ingredients": [
            {"name": "Black", "color": "#000000", "available_kg": 10},
            {"name": "White", "color": "#FFFFFF", "available_kg": "NaN"},
        ],
    }
    response = client.post("/api/mix", content=json.dumps(payload), headers={"Content-Type": "application/json"})

    assert response.status_code == 422


def test_lab_comparison_reference_and_signed_errors() -> None:
    target = [50, 2.6772, -79.7751]
    response = client.post("/api/lab/compare", json={
        "target": target, "measured": [50, 0, -82.7485],
    })
    assert response.status_code == 200
    assert response.json()["delta_e_00"] == pytest.approx(2.0425, abs=0.0001)
    assert response.json()["delta_lab"] == pytest.approx([0, -2.6772, -2.9734])
    same = client.post("/api/lab/compare", json={"target": target, "measured": target})
    assert same.json() == {"delta_e_00": 0, "visibility": "hidden", "delta_lab": [0, 0, 0]}


@pytest.mark.parametrize("invalid", [
    [], [50, 0], [101, 0, 0], [-1, 0, 0], [50, -201, 0], [50, 0, 201],
    [True, 0, 0], [50, None, 0], [50, "NaN", 0],
])
def test_lab_comparison_rejects_invalid_readings(invalid: list) -> None:
    response = client.post("/api/lab/compare", json={"target": [50, 0, 0], "measured": invalid})
    assert response.status_code == 422
