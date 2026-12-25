import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
sample = {
    "locale": "zh",
    "target": [60, 0, 2],
    "measured": [57.2, 0.8, 4.1],
    "question": "怎么修色？",
}


def test_local_chat_uses_computed_readings_and_ordered_history(monkeypatch):
    async def post(self, url, **kwargs):
        assert url == "http://127.0.0.1:11434/api/chat"
        messages = kwargs["json"]["messages"]
        assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
        context = json.loads(messages[0]["content"].split("Current readings: ")[1])
        assert context["measured_minus_target_L_a_b"] == [-2.8, 0.8, 2.1]
        assert context["CIEDE2000"] == pytest.approx(3.31, abs=0.005)
        assert context["observed_shifts"] == ["darker", "redder", "yellower"]
        assert context["required_direction"] == ["increase L*", "decrease a*", "decrease b*"]
        assert messages[-1]["content"] == sample["question"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "偏暗"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    history = [{"question": "偏色吗？", "answer": "偏暗"}]
    response = client.post("/api/lab/chat", json={**sample, "history": history})
    assert response.json() == {"answer": "偏暗"}


@pytest.mark.parametrize("override", [
    {"locale": "fr"}, {"target": [101, 0, 0]}, {"question": "  "},
    {"question": "a" * 501}, {"history": [{"role": "system"}]},
    {"history": [{"question": "a", "answer": "b"}] * 4},
])
def test_invalid_conversation(override):
    assert client.post("/api/lab/chat", json={**sample, **override}).status_code == 422


@pytest.mark.parametrize("failure", ["offline", "blank", "truncated"])
def test_no_fabricated_reply(monkeypatch, failure):
    async def post(self, url, **kwargs):
        if failure == "offline":
            raise httpx.ConnectError("offline")
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "message": {"content": " " if failure == "blank" else "partial"},
            "done_reason": "length" if failure == "truncated" else "stop",
        })

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json=sample)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "model_unavailable"


def test_prompt_preferences_and_unverified_memory(monkeypatch):
    async def post(self, url, **kwargs):
        messages = kwargs["json"]["messages"]
        assert "用短句" in messages[0]["content"]
        assert "Never recalculate" in messages[0]["content"]
        assert "车间常用" not in messages[0]["content"]
        assert messages[1]["role"] == "user"
        assert "车间常用 PP" in messages[1]["content"]
        assert messages[-1]["content"] == sample["question"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "已收到"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    body = {**sample, "system_prompt": "用短句", "memory": "车间常用 PP"}
    assert client.post("/api/lab/chat", json=body).status_code == 200


@pytest.mark.parametrize("field", ["system_prompt", "memory"])
def test_chat_settings_are_bounded(field):
    body = {**sample, field: "x" * 801}
    assert client.post("/api/lab/chat", json=body).status_code == 422


def tool_response(url, name, arguments=None):
    function = {"name": name, "arguments": {} if arguments is None else arguments}
    return httpx.Response(200, request=httpx.Request("POST", url), json={
        "message": {"role": "assistant", "tool_calls": [{"function": function}]},
    })


def test_agent_compares_then_plans(monkeypatch):
    async def post(self, url, json):
        messages = json["messages"]
        if messages[-1]["role"] == "user":
            return tool_response(url, "compare_previous", {"measured": [0, 0, 0]})
        if messages[-1]["tool_name"] == "compare_previous":
            assert messages[-2]["tool_calls"][0]["function"]["arguments"] == {}
            assert [spec["function"]["name"] for spec in json["tools"]] == ["plan_trial"]
            return tool_response(url, "plan_trial")
        assert "tools" not in json
        assert "vary_one_factor" in messages[-1]["content"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "比较完成"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json={**sample, "previous": [45, 0, 2]})
    tools = response.json()["tools"]
    assert tools["compare_previous"]["after"] == pytest.approx(3.31, abs=0.005)
    assert "提高L*" in response.json()["answer"]
    assert tools["compare_previous"]["reduction"] > 0
    assert tools["plan_trial"]["directions"] == ["increase L*", "decrease a*", "decrease b*"]


@pytest.mark.parametrize("name,args", [
    ("unknown", {}), ("compare_previous", []), ("plan_trial", {}),
])
def test_agent_rejects_unknown_malformed_or_repeated_calls(monkeypatch, name, args):
    async def post(self, url, **kwargs):
        return tool_response(url, name, args)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert client.post("/api/lab/chat", json=sample).status_code == 503


def test_missing_baseline_and_identical_trial(monkeypatch):
    async def post(self, url, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "OK"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json={**sample, "action": "compare_previous"})
    assert response.json()["tools"]["compare_previous"]["status"] == "missing_previous"
    body = {**sample, "action": "plan_trial", "measured": sample["target"]}
    plan = client.post("/api/lab/chat", json=body).json()["tools"]["plan_trial"]
    assert plan["steps"] == ["verify_conditions", "repeat_readings"]
    assert plan["directions"] == []
    for invalid in [{"action": "shell"}, {"previous": [200, 1, 1]}]:
        assert client.post("/api/lab/chat", json={**sample, **invalid}).status_code == 422


def test_summary_and_recall_are_separate(monkeypatch):
    async def post(self, url, **kwargs):
        messages = kwargs["json"]["messages"]
        if "tools" in kwargs["json"]:
            assert "confirmed PP" in messages[1]["content"]
            assert [t["function"]["name"] for t in kwargs["json"]["tools"]] == ["plan_trial"]
            assert messages[1]["role"] == "user"
        else:
            assert json.loads(messages[1]["content"]) == ["PP trial"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "PP"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    body = {"locale": "en", "notes": ["PP trial"]}
    assert client.post("/api/lab/summary", json=body).json() == {"draft": "PP"}
    response = client.post("/api/lab/chat", json={**sample, "experience": "confirmed PP"})
    assert response.status_code == 200


def test_summary_may_not_add_an_amount(monkeypatch):
    async def post(self, url, **kwargs):
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "炭黑减到 0.10%。料温升到 230℃。"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    body = {"locale": "zh", "notes": ["炭黑从 0.12% 减到 0.10%", "换了新料"]}
    assert client.post("/api/lab/summary", json=body).json() == {"draft": "炭黑减到 0.10%。"}


@pytest.mark.parametrize("notes", [[], [" "], ["a" * 501], ["test"] * 9])
def test_summary_rejects_invalid_notes(notes):
    assert client.post("/api/lab/summary", json={"locale": "zh", "notes": notes}).status_code == 422


def test_summary_handles_offline_model(monkeypatch):
    async def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx.AsyncClient, "post", offline)
    response = client.post("/api/lab/summary", json={"locale": "zh", "notes": ["PP"]})
    assert response.status_code == 503
