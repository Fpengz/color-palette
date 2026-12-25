"""Drafting a trial log entry from the operator's own words."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent.model_client import ModelClient
from app.main import app

client = TestClient(app)


def answer(monkeypatch, text, **last):
    """Replace the local model and return the requests it received."""
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        lines = [{"message": {"content": text}}, {"message": {"content": ""}, "done": True, **last}]
        return httpx.Response(200, text="\n".join(map(json.dumps, lines)))

    mock(monkeypatch, handle)
    return requests


def mock(monkeypatch, handle):
    stream = ModelClient.stream

    async def through(self, _, *arguments):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as fake:
            async for item in stream(self, fake, *arguments):
                yield item

    monkeypatch.setattr(ModelClient, "stream", through)


def draft(*notes, locale="en"):
    return client.post("/api/lab/summary", json={"locale": locale, "notes": list(notes)})


def test_draft_uses_only_the_operators_messages(monkeypatch):
    requests = answer(monkeypatch, "Changed to a new PP lot.")
    assert draft("PP trial, new lot").json() == {"draft": "Changed to a new PP lot."}
    assert json.loads(requests[0]["messages"][1]["content"]) == ["PP trial, new lot"]
    assert "tools" not in requests[0]


def test_draft_may_not_add_an_amount(monkeypatch):
    answer(monkeypatch, "炭黑减到 0.10%。料温升到 230℃。")
    assert draft("炭黑从 0.12% 减到 0.10%", "换了新料", locale="zh").json() == {"draft": "炭黑减到 0.10%。"}


def test_no_facts_leave_the_draft_empty(monkeypatch):
    answer(monkeypatch, "NONE")
    assert draft("How do I fix this?").json() == {"draft": ""}


@pytest.mark.parametrize("text,last", [(" ", {}), ("Changed the", {"done_reason": "length"})])
def test_blank_or_cut_off_drafts_are_not_offered(monkeypatch, text, last):
    answer(monkeypatch, text, **last)
    assert draft("PP").status_code == 503


def test_offline_model_is_reported_by_code(monkeypatch):
    def refuse(request):
        raise httpx.ConnectError("private detail")

    mock(monkeypatch, refuse)
    response = draft("PP")
    assert (response.status_code, response.json()) == (503, {"detail": {"code": "model_offline"}})


@pytest.mark.parametrize("notes", [[], [" "], ["a" * 501], ["test"] * 9])
def test_invalid_notes_are_rejected(notes):
    assert draft(*notes).status_code == 422
