"""The agent loop against a scripted Ollama server."""

import asyncio
import json

import httpx
import pytest

from app.agent import loop
from app.agent.loop import run_agent
from app.agent.model_client import ModelClient
from app.agent.toolbox import SPECS, Session
from app.agent.workspace import Workspace

INVENTORY = [
    {"name": "Resin", "color": "#EFE9DB", "available_kg": 230}, {"name": "Red", "color": "#D92F26", "available_kg": 18, "strength": 10},
    {"name": "Black", "color": "#121416", "available_kg": 12, "strength": 10},
]
PALETTE = {"colors": [{"hex": "#ECE1D8", "share": 60}, {"hex": "#EE4C3A", "share": 25}]}


def says(*chunks, **last):
    lines = [{"message": {"content": chunk}} for chunk in chunks]
    return httpx.Response(200, text="\n".join(map(json.dumps, [*lines, {"message": {"content": ""}, "done": True, **last}])))


def calls(*items):
    return says(message={"tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in items]})


def run(question, replies, *, workspace=None, history=(), model=ModelClient(), **options):
    """Return the events and every request the model received."""
    requests, script = [], iter(replies)

    def handle(request):
        requests.append(json.loads(request.content))
        reply = next(script)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def collect():
        session = Session(Workspace(**{"inventory": INVENTORY, "batch_kg": 1, **(workspace or {})}))
        turns = [{"answer": "", "facts": "", **turn} for turn in history]
        return [event async for event in run_agent(
            question, turns, session, model, transport=httpx.MockTransport(handle), **options)]

    return asyncio.run(collect()), requests


def kinds(events):
    return [event["type"] for event in events]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def sleep(seconds):
        return None
    monkeypatch.setattr(loop.asyncio, "sleep", sleep)


def test_model_reads_each_result_before_the_next_step():
    events, requests = run("Mix 2 kg of the second color, then check it", [
        calls(("mix_recipe", {"target": "swatch 2", "amount": 2, "unit": "kg"})),
        calls(("check_recipe", {})),
        says("The estimate is close. ", "Verify it with a small trial."),
    ], workspace={"palette": PALETTE})
    assert kinds(events) == ["tool_start", "tool_done", "tool_start", "tool_done", "text", "text", "done"]
    recipe = events[1]["data"]
    assert (recipe["target"]["hex"], recipe["batch_kg"]) == ("#EE4C3A", 2)
    seen = json.loads(requests[1]["messages"][-1]["content"])
    assert seen["batch_kg"] == 2 and seen["ingredients"][0]["mass_kg"] > 0
    assert "tolerance" not in json.dumps(seen)
    assert events[-1]["answer"] == "The estimate is close. Verify it with a small trial."
    assert "mix_recipe" in events[-1]["facts"] and events[-1]["complete"]


@pytest.mark.parametrize("name,arguments,message", [
    ("mix_recipe", {"target": "#123456", "amount": 5}, "was not given"),
    ("mix_recipe", {"target": "#D8503F", "amount": 50}, "did not give a batch"),
    ("mix_recipe", {"target": "swatch 3"}, "no swatch 3"),
    ("mix_recipe", {"target": "red"}, "not a color"),
    ("compare_colors", {"target": "60, 0, 2", "sample": "57, 0, 4"}, "did not give the reading"),
    ("compare_colors", {"target": "#D8503F", "sample": "60, 0, 2"}, "cannot be compared"),
    ("mix_recipe", "not json", "valid JSON"), ("shell", {}, "no tool named"), ("show", {"item": "files"}, "Invalid input"),
])
def test_invented_or_invalid_inputs_go_back_to_the_model(name, arguments, message):
    events, requests = run("Mix 5 kg of #D8503F. The target is Lab 60, 0, 2", [calls((name, arguments)), says("Which one?")],
                           workspace={"palette": PALETTE})
    assert kinds(events) == ["tool_start", "tool_error", "text", "done"]
    assert message in requests[1]["messages"][-1]["content"]


def test_asking_for_missing_input_ends_the_run():
    events, _ = run("Match this photo", [calls(("ask_user", {"need": "photo", "question": "Please add the photo."}))])
    assert events[-1]["waiting_for"] == "photo" and events[-1]["answer"] == "Please add the photo."


def test_unsupported_dose_is_withheld_from_the_answer():
    events, _ = run("Why is it dark?", [says("It may be the pigment. Add 5% titanium dioxide. ", "Repeat the reading.")])
    assert events[-1]["withheld"] == 1
    assert "5%" not in json.dumps(events, ensure_ascii=False)


def test_message_sent_during_a_run_is_answered_in_it():
    waiting = [["Use 3 kg instead"], []]
    events, requests = run("Mix 2 kg of #D8503F", [
        calls(("mix_recipe", {"target": "#D8503F", "amount": 3})), says("Done."),
    ], take_messages=lambda: waiting.pop(0) if waiting else [])
    assert events[0] == {"type": "received", "text": "Use 3 kg instead"}
    assert requests[0]["messages"][-1]["content"] == "Use 3 kg instead"
    assert next(event for event in events if event["type"] == "tool_done")["data"]["batch_kg"] == 3


def test_a_late_message_keeps_the_run_open():
    late = [["Also explain ΔE"]]
    events, _ = run("Hello", [says("Hi."), says("It is a color difference.")],
                    finish=lambda: not late, take_messages=lambda: late.pop() if late and events_seen() else [])
    assert kinds(events).count("done") == 1
    assert events[-1]["answer"] == "Hi.\nIt is a color difference."


def events_seen(state={"first": True}):
    first, state["first"] = state["first"], False
    return not first


@pytest.mark.parametrize("failure", [httpx.ConnectError("down"), httpx.Response(503), httpx.Response(429, headers={"retry-after": "1"})])
def test_brief_failures_are_retried(failure):
    events, _ = run("Hello", [failure, says("Hi.")])
    assert kinds(events) == ["retry", "text", "done"]


def test_lasting_failures_are_reported_without_details():
    events, _ = run("Hello", [httpx.Response(500, text="secret")] * 3)
    assert events[-1] == {"type": "error", "code": "model_unavailable"}
    events, requests = run("Hello", [httpx.Response(401, text="secret")])
    assert events == [{"type": "error", "code": "model_key"}] and len(requests) == 1


def test_a_connection_lost_after_text_is_not_retried():
    cut = httpx.Response(200, text=json.dumps({"message": {"content": "The sample is darker. And"}}))
    events, requests = run("Why?", [cut])
    assert kinds(events) == ["text", "error"] and events[-1]["code"] == "model_interrupted"
    assert len(requests) == 1


def test_a_model_that_keeps_calling_tools_is_stopped():
    repeat = calls(("compare_colors", {"target": "#D8503F", "sample": "#EE4C3A"}))
    events, requests = run("Compare #D8503F and #EE4C3A", [repeat] * 20 )
    assert kinds(events).count("tool_done") == 1
    assert "tools" not in requests[-1]
    assert events[-1]["type"] == "done" and not events[-1]["complete"]


def test_cloud_requests_use_the_provider_format_and_omit_the_inventory():
    def event(delta, finish=None):
        return "data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": finish}]}) + "\n\n"

    first = event({"tool_calls": [{"index": 0, "id": "abc", "function": {"name": "compare_colors", "arguments": '{"target": "#D85'}}]})
    second = event({"tool_calls": [{"index": 0, "function": {"arguments": '03F", "sample": "#EE4C3A"}'}}]}) + event({}, "tool_calls")
    replies = [httpx.Response(200, text=first + second + "data: [DONE]\n\n"),
               httpx.Response(200, text=event({"content": "Close."}) + event({}, "stop"))]
    events, requests = run("Compare #D8503F and #EE4C3A", replies, model=ModelClient("openai", "test", "key"))
    assert kinds(events) == ["tool_start", "tool_done", "text", "done"]
    assistant, result = requests[1]["messages"][-2:]
    assert assistant["tool_calls"][0]["id"] == result["tool_call_id"] == "abc"
    assert "Resin" not in json.dumps(requests) and "#EFE9DB" not in json.dumps(requests)


def test_thinking_text_is_not_shown():
    events, _ = run("Hi", [says("<thi", "nk>secret plan</think>\n\nHello", ".")])
    assert events[-1]["answer"] == "Hello."


def test_earlier_results_support_a_follow_up():
    history = [{"question": "Mix 4 kg of #D8503F", "facts": 'mix_recipe: {"batch_kg": 4, "mass_kg": 0.31}'}]
    events, requests = run("Again please", [
        calls(("mix_recipe", {"target": "#D8503F", "amount": 4})), says("Red was 0.31 kg before."),
    ], history=history)
    assert kinds(events) == ["tool_start", "tool_done", "text", "done"]
    assert [message["role"] for message in requests[0]["messages"]] == ["system", "user", "assistant", "user", "user"]


def test_schemas_stay_simple_enough_for_small_models():
    text = json.dumps(SPECS)
    assert "anyOf" not in text and "$ref" not in text


@pytest.mark.parametrize("ask,amount,unit,expected", [
    ("Mix 10 lb of #D8503F", 10, "lb", 4.5359), ("配制 3 斤 #D8503F", 3, "jin", 1.5), ("Mix 0.25 g of #D8503F", 0.25, "g", None),
])
def test_converted_batches_fit_the_scale(ask, amount, unit, expected):
    events, _ = run(ask, [calls(("mix_recipe", {"target": "#D8503F", "amount": amount, "unit": unit})), says("Done.")])
    if expected is None:
        assert "larger batch" in events[1]["message"]
    else:
        assert events[1]["data"]["batch_kg"] == expected
