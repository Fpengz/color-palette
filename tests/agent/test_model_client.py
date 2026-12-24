import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.model_client import ENDPOINTS, LOCAL, ModelClient
from app.main import app

client = TestClient(app)
question = {
    "locale": "en", "question": "Did it improve? Plan the next trial.",
    "target": [70, 0, 0], "measured": [69, 1, 2], "previous": [60, 1, 2],
}


def headers(provider: str) -> dict:
    return {
        "X-Chromix-Provider": provider,
        "X-Chromix-Model": "test/model:1",
        "X-Chromix-Key": "test-token",
    }


def reply(url, message):
    response = {"choices": [{"finish_reason": "stop", "message": message}]}
    return httpx.Response(200, request=httpx.Request("POST", url), json=response)


@pytest.mark.parametrize("provider", ENDPOINTS)
def test_model_routing_and_ordered_calls(monkeypatch, provider):
    async def post(self, url, json, headers=None):
        assert url == ENDPOINTS[provider]
        assert json["model"] == "test/model:1"
        assert "test-token" not in str(json)
        assert "test-token" not in repr(ModelClient(provider, "model", "test-token"))
        if provider in LOCAL:
            assert not headers
        else:
            assert headers == {"Authorization": "Bearer test-token"}
        message = {"tool_calls": [
            {"function": {"name": name, "arguments": '{"batch_kg":999}'}}
            for name in ["compare_previous", "plan_trial"]
        ]}
        if provider == "ollama":
            return httpx.Response(200, request=httpx.Request("POST", url), json={"message": message})
        assert "options" not in json and "think" not in json
        return reply(url, message)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json=question, headers=headers(provider))
    assert list(response.json()["tools"]) == ["compare_previous", "plan_trial"]


@pytest.mark.parametrize("calls", [["plan_trial", "plan_trial"], ["plan_trial", "unknown"]])
def test_reject_entire_invalid_sequence(monkeypatch, calls):
    async def post(self, url, **kwargs):
        return reply(url, {"tool_calls": [{"function": {"name": name}} for name in calls]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json=question, headers=headers("openai"))
    assert response.status_code == 503


def test_shared_model_for_lab_and_trial_summaries(monkeypatch):
    async def post(self, url, json, headers):
        assert url == ENDPOINTS["openrouter"]
        assert "tools" not in json
        assert json["model"] == "test/model:1"
        return reply(url, {"content": "Test result"})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    config = {**headers("openrouter"), "X-Chromix-Tools": "off"}
    notes = {"locale": "en", "notes": ["Changed the resin"]}
    assert client.post("/api/lab/chat", json=question, headers=config).json()["answer"] == "Test result"
    assert client.post("/api/lab/summary", json=notes, headers=config).json()["draft"] == "Test result"


def test_provider_errors_do_not_disclose_credentials(monkeypatch):
    async def post(self, url, **kwargs):
        return httpx.Response(401, text="invalid test-token", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/lab/chat", json=question, headers=headers("deepseek"))
    assert response.json() == {"detail": {"code": "model_key"}}


@pytest.mark.parametrize("config", [
    {"X-Chromix-Provider": "openai"},
    headers("https://example.org"),
    {**headers("qwen"), "X-Chromix-Model": ""},
])
def test_invalid_provider_configuration_is_rejected(config):
    response = client.post("/api/lab/chat", json=question, headers=config)
    assert response.status_code == 400
    assert "test-token" not in response.text
