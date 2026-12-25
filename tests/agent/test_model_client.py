"""Provider requests, credentials and errors."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.model_client import ENDPOINTS, LOCAL, ModelClient, ModelUnavailable, Reply
from app.agent.toolbox import SPECS
from app.main import app

client = TestClient(app)


def headers(provider: str) -> dict:
    return {"X-Chromix-Provider": provider, "X-Chromix-Model": "test/model:1", "X-Chromix-Key": "test-token"}


def ask(provider, handle, **options):
    async def collect():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            model = ModelClient(provider, "test/model:1", "test-token", **options)
            return [item async for item in model.stream(http, [{"role": "user", "content": "Plan"}], SPECS)]
    return asyncio.run(collect())


@pytest.mark.parametrize("provider", ENDPOINTS)
def test_each_provider_gets_its_own_request_and_returns_the_same_reply(provider):
    def handle(request):
        body = json.loads(request.content)
        assert str(request.url) == ENDPOINTS[provider]
        assert body["model"] == "test/model:1" and body["tools"]
        assert "test-token" not in str(body)
        assert request.headers.get("authorization") == (None if provider in LOCAL else "Bearer test-token")
        if provider == "ollama":
            call = {"function": {"name": "plan_trial", "arguments": {}}}
            return httpx.Response(200, text=json.dumps({"message": {"tool_calls": [call]}, "done": True}))
        assert "options" not in body and "think" not in body
        call = {"index": 0, "id": "a", "function": {"name": "plan_trial", "arguments": "{}"}}
        choice = {"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}
        return httpx.Response(200, text=f"data: {json.dumps({'choices': [choice]})}\n\ndata: [DONE]\n\n")

    reply = ask(provider, handle)[-1]
    assert isinstance(reply, Reply)
    assert [(call.name, call.arguments) for call in reply.calls] == [("plan_trial", {})]
    assert "test-token" not in repr(ModelClient(provider, "model", "test-token"))


def test_tools_can_be_turned_off():
    def handle(request):
        assert "tools" not in json.loads(request.content)
        return httpx.Response(200, text=json.dumps({"message": {"content": "Hello"}, "done": True}))

    assert ask("ollama", handle, tools=False)[-1].text == "Hello"


def test_provider_errors_do_not_disclose_credentials():
    with pytest.raises(ModelUnavailable) as error:
        ask("deepseek", lambda request: httpx.Response(401, text="invalid test-token"))
    assert error.value.code == "model_key"
    assert "test-token" not in str(error.value)


@pytest.mark.parametrize("config", [
    {"X-Chromix-Provider": "openai"},
    headers("https://example.org"),
    {**headers("qwen"), "X-Chromix-Model": ""},
])
def test_invalid_provider_configuration_is_rejected(config):
    response = client.post("/api/lab/summary", json={"locale": "en", "notes": ["PP"]}, headers=config)
    assert response.status_code == 400
    assert "test-token" not in response.text
