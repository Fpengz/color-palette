"""Limits that keep a run useful with a slow, small or missing model."""

import asyncio
import json

import httpx
import pytest

from app.agent import loop, toolbox
from app.agent.loop import ContextFull, _fit, _tokens, run_agent
from app.agent.model_client import ModelClient
from app.agent.toolbox import Session
from app.agent.workspace import Workspace


def answer(text="Done."):
    return httpx.Response(200, text=json.dumps({"message": {"content": text}, "done": True}))


def tool(name, arguments):
    message = {"tool_calls": [{"function": {"name": name, "arguments": arguments}}]}
    return httpx.Response(200, text=json.dumps({"message": message, "done": True}))


def run(question, handle, *, history=(), workspace=None, model=ModelClient()):
    async def collect():
        return [event async for event in run_agent(
            question, list(history), Session(Workspace(**(workspace or {}))), model, transport=httpx.MockTransport(handle))]

    return asyncio.run(collect())


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def sleep(seconds):
        return None
    monkeypatch.setattr(loop.asyncio, "sleep", sleep)


def test_a_long_chinese_chat_fits_the_local_model():
    requests = []

    def handle(request):
        requests.append(json.loads(request.content))
        return answer()

    history = [{"question": "调色" * 400, "answer": "偏暗" * 400, "facts": ""}] * 3
    events = run("为什么偏黄" * 400, handle, history=history, workspace={
        "notes": "车间" * 400, "trials": "试验" * 600, "past_chats": "记录" * 1500})
    assert events[-1]["type"] == "done"
    messages = requests[0]["messages"]
    assert messages[0]["role"] == "system" and messages[-1]["content"] == "为什么偏黄" * 400
    assert sum(_tokens(message["content"]) for message in messages) < requests[0]["options"]["num_ctx"] - 900


def test_older_text_goes_first():
    messages = [
        {"role": "system", "content": "r" * 30},
        {"role": "user", "content": "1" * 100, "old": True}, {"role": "assistant", "content": "2" * 100, "old": True},
        {"role": "user", "content": "3" * 100, "old": True}, {"role": "assistant", "content": "4" * 100, "old": True},
        {"role": "user", "content": "5" * 100, "short": "5"}, {"role": "user", "content": "6" * 100},
    ]
    assert _fit(messages, 10_000) == messages
    assert [message["content"][0] for message in _fit(messages, 500)] == ["r", "3", "4", "5", "6"]
    shortest = _fit(messages, 200)
    assert [message["content"][0] for message in shortest] == ["r", "5", "6"] and shortest[1]["content"] == "5"
    assert len(messages[5]["content"]) == 100
    with pytest.raises(ContextFull):
        _fit(messages, 50)


def test_a_message_that_cannot_fit_is_reported():
    events = run("色" * 8000, lambda request: answer())
    assert events == [{"type": "error", "code": "model_context"}]


def test_a_model_that_never_finishes_is_stopped(monkeypatch):
    monkeypatch.setattr(ModelClient, "patience", 0.05)

    class Silent(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"message": {"content": "The sample"}}\n'
            await asyncio.Event().wait()

    events = run("Why?", lambda request: httpx.Response(200, stream=Silent()))
    assert events[-1] == {"type": "error", "code": "model_timeout"}


def test_a_broken_tool_does_not_end_the_run(monkeypatch):
    def broken(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(toolbox, "compare_lab", broken)
    replies = iter([tool("compare_colors", {}), answer("That step failed.")])
    events = run("How far off?", lambda request: next(replies),
                 workspace={"readings": {"target": [60, 0, 2], "measured": [57, 1, 4]}})
    assert [event["type"] for event in events] == ["tool_start", "tool_error", "text", "done"]
    assert events[1]["code"] == "tool_failed" and "secret" not in json.dumps(events)


@pytest.mark.parametrize("reply,model,code", [
    (httpx.ConnectError("refused"), ModelClient(), "model_offline"),
    (httpx.ConnectError("refused"), ModelClient("openai", "m", "key"), "model_unavailable"),
    (httpx.Response(404), ModelClient(), "model_missing"),
    (httpx.Response(404), ModelClient("openai", "m", "key"), "model_config"),
])
def test_failures_name_what_to_fix(reply, model, code):
    def handle(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    assert run("Hello", handle, model=model)[-1] == {"type": "error", "code": code}


READINGS = {"readings": {"target": [60, 0, 2], "measured": [57, 1, 4]}}


def scripted(*replies):
    """Return a handler that plays ``replies``, and the requests it received."""
    requests, script = [], iter(replies)

    def handle(request):
        requests.append(json.loads(request.content))
        return next(script)

    return handle, requests


def test_a_forgotten_plan_is_asked_for_once():
    handle, requests = scripted(tool("compare_colors", {}), answer("It is darker."), tool("plan_trial", {}), answer("Vary one factor."))
    events = run("How far off is it, and what next?", handle, workspace=READINGS)
    assert [event["name"] for event in events if event["type"] == "tool_done"] == ["compare_colors", "plan_trial"]
    # What it said before planning was a guess, so only the answer after the plan is shown.
    assert events[-1]["answer"] == "Vary one factor."
    assert "include what still matters" in requests[2]["messages"][-1]["content"]
    handle, requests = scripted(tool("compare_colors", {}), answer("It is darker."), answer("Vary one factor."))
    assert run("How far off is it, and what next?", handle, workspace=READINGS)[-1]["type"] == "done"
    assert len(requests) == 3


def test_an_answer_that_was_withheld_whole_is_rewritten():
    handle, requests = scripted(answer("Add 5% titanium dioxide."), answer("Make one small trial first."))
    events = run("Why is it dark?", handle)
    assert events[-1]["answer"] == "Make one small trial first." and events[-1]["withheld"] == 1
    assert "5%" not in json.dumps(events)


@pytest.mark.parametrize("text,reminded", [
    ("Let me check the color difference first.", True), ("让我先计算色差。", True),
    ("Let me know the target.", False), ("The sample is darker.", False),
])
def test_a_promise_without_a_call_is_followed_up(text, reminded):
    handle, requests = scripted(answer(text), answer("The sample is darker."))
    assert run("Is it off?", handle)[-1]["type"] == "done"
    assert len(requests) == (2 if reminded else 1)
