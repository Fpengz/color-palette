import json

import pytest
from fastapi.testclient import TestClient

from app.agent.grounding import Evidence
from app.agent.workspace import Workspace
from app.main import app

client = TestClient(app)


def test_the_model_sees_a_count_of_materials_but_not_their_details():
    workspace = Workspace(
        inventory=[{"name": "Secret red", "color": "#D92F26", "available_kg": 18, "cost_per_kg": 7.1}],
        palette={"colors": [{"hex": "#EE4C3A", "share": 60}], "file_name": "cup.png"}, batch_kg=5,
    )
    view = json.loads(workspace.for_model())
    assert view["materials_in_inventory"] == 1 and view["palette"]["swatches"][0]["swatch"] == 1
    assert "Secret red" not in str(view) and "7.1" not in str(view)


def test_only_visible_values_count_as_evidence():
    evidence = Evidence()
    Workspace(palette={"colors": [{"hex": "#ee4c3a"}]}, batch_kg=5, baseline=[60, 0, 2]).add_to(evidence)
    assert "#EE4C3A" in evidence.colors and evidence.has_mass(5) and evidence.has_reading((60, 0, 2))
    assert "#D92F26" not in evidence.colors


def test_the_assistants_own_old_replies_do_not_support_a_dose():
    chats = [{"title": "Grey", "evidence": [
        {"type": "message", "question": "炭黑加多少？", "result": "建议加 0.6% 炭黑。"},
        {"type": "formula", "question": "配 2 公斤", "result": "Carbon black 0.0123 kg"},
        {"type": "compare", "confirmed": True, "result": "炭黑从 0.12% 减到 0.10%"},
    ]}]
    evidence = Evidence()
    Workspace(past_chats=json.dumps(chats, ensure_ascii=False)).add_to(evidence)
    assert not evidence.supports("上次建议加 0.6% 炭黑。")
    assert evidence.supports("上次配 2 公斤用了 12.3 克炭黑。") and evidence.supports("炭黑从 0.12% 减到 0.10%。")


@pytest.mark.parametrize("past_chats", ["[", "{}", "[1]", '[{"evidence": [{"type": "formula"}]}]'])
def test_unreadable_past_chats_do_not_stop_a_run(past_chats):
    evidence = Evidence()
    Workspace(past_chats=past_chats, batch_kg=5).add_to(evidence)
    assert evidence.has_mass(5)


def test_hex_comparison_can_be_used_for_lab_followups():
    response = client.post("/api/lab/from-hex", json=["#FFFFFF", "#000000"])
    assert response.status_code == 200
    data = response.json()
    assert data["delta_e_00"] == pytest.approx(100)
    assert client.post("/api/lab/compare", json=data).status_code == 200


@pytest.mark.parametrize("colors", [["#123", "#FFFFFF"], ["#123456"], ["#GGGGGG", "#FFFFFF"]])
def test_hex_comparison_requires_two_rgb_colors(colors):
    assert client.post("/api/lab/from-hex", json=colors).status_code == 422
