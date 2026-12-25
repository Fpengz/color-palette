import json

import pytest
from fastapi.testclient import TestClient

from app.agent.runs import Runs, runs
from app.api.routes import agent
from app.main import app

client = TestClient(app)
request = {"run_id": "0f8fad5b-d9cb-469f-a165-70867728950e", "locale": "en", "question": "Hello"}


def test_a_run_streams_json_lines_and_then_closes(monkeypatch):
    async def fake(question, history, session, model, *, take_messages, finish, **options):
        assert client.post(f"/api/agent/runs/{request['run_id']}/messages", json={"text": "More"}).status_code == 202
        assert not finish()
        yield {"type": "text", "text": "|".join([question, *take_messages()])}
        assert finish()

    monkeypatch.setattr(agent, "run_agent", fake)
    response = client.post("/api/agent/runs", json=request)
    assert [json.loads(line) for line in response.text.splitlines()] == [
        {"type": "start"}, {"type": "text", "text": "Hello|More"}]
    late = client.post(f"/api/agent/runs/{request['run_id']}/messages", json={"text": "Late"})
    assert late.status_code == 409


def test_a_failed_run_is_closed(monkeypatch):
    async def broken(*args, **options):
        raise RuntimeError
        yield

    monkeypatch.setattr(agent, "run_agent", broken)
    response = client.post("/api/agent/runs", json=request)
    assert json.loads(response.text.splitlines()[-1]) == {"type": "error", "code": "run_failed"}
    assert runs.open(request["run_id"])
    runs.close(request["run_id"])


def test_the_log_records_a_run_without_its_words(monkeypatch, caplog):
    async def fake(*args, **options):
        yield {"type": "tool_error", "name": "mix_recipe", "code": "invalid_call"}
        yield {"type": "tool_error", "name": "secret\nname", "code": "invalid_call"}
        yield {"type": "tool_done", "name": "mix_recipe", "data": {"secret": "Resin X"}}
        yield {"type": "done", "answer": "secret answer", "complete": True, "withheld": 1}

    monkeypatch.setattr(agent, "run_agent", fake)
    with caplog.at_level("INFO", "chromix.agent"):
        client.post("/api/agent/runs", json={**request, "question": "secret question"},
                    headers={"X-Chromix-Provider": "openai", "X-Chromix-Model": "m", "X-Chromix-Key": "secret-key"})
    assert "tools=mix_recipe=invalid_call,unknown=invalid_call,mix_recipe end=done complete=True withheld=1" in caplog.text
    assert "secret" not in caplog.text


def test_unread_messages_are_limited():
    active = Runs()
    assert active.open("a") and not active.open("a")
    assert [active.send("a", "x") for _ in range(6)] == [True] * 5 + [False]
    assert not active.finish("a")
    assert len(active.take("a")) == 5 and active.finish("a") and not active.send("a", "x")


@pytest.mark.parametrize("change", [
    {"question": " "}, {"run_id": "../x"}, {"question": "x" * 4001}, {"workspace": {"unknown": 1}},
    {"workspace": {"readings": {"target": [101, 0, 0], "measured": [1, 1, 1]}}},
])
def test_invalid_runs_are_rejected(change):
    assert client.post("/api/agent/runs", json={**request, **change}).status_code == 422
