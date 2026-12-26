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
from app.color.guidance import STEPS

INVENTORY = [
    {"name": "Resin", "color": "#EFE9DB", "available_kg": 230, "resin": True}, {"name": "Red", "color": "#D92F26", "available_kg": 18, "strength": 10},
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
    assert seen["batch_kg"] == 2 and seen["ingredients_already_shown_in_a_table"][0]["mass_kg"] > 0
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
    events, requests = run("Why is it dark?", [
        says("It may be the pigment. Add 5% titanium dioxide. ", "Repeat the reading."),
        says("Only a small trial can show the amount."),
    ])
    assert events[-1]["withheld"] == 1
    assert "5%" not in json.dumps(events, ensure_ascii=False)
    # The operator should learn why there is no number.
    assert "only a small trial can show it" in requests[1]["messages"][-1]["content"]
    assert events[-1]["answer"].endswith("Only a small trial can show the amount.")


def test_a_measured_difference_is_not_given_as_a_dose():
    question = "目标 Lab 28, 0, -0.5，打样实测 26.8, 0.3, 0.6。差多少？和炭黑有关吗？"
    events, _ = run(question, [
        calls(("compare_colors", {"target": "28, 0, -0.5", "sample": "26.8, 0.3, 0.6"})),
        says("样品偏暗 1.2。", "炭黑需减少约 1.2 ", "单位以接近目标色。"),
        says("用量要靠小样确定。"),
    ])
    assert events[-1]["answer"] == "样品偏暗 1.2。\n用量要靠小样确定。" and events[-1]["withheld"] == 1
    assert "炭黑" not in "".join(event["text"] for event in events if event["type"] == "text")


def test_the_assistant_keeps_the_resin_share_and_can_name_it():
    white = {"name": "White", "color": "#FAFAF7", "available_kg": 25, "strength": 6}
    answers = says("The recipe keeps at least 90% resin. ", "That leaves at most 10% for the other materials.")
    workspace = {"inventory": [*INVENTORY, white], "batch_kg": 5}
    events, _ = run("Mix #000000", [calls(("mix_recipe", {"target": "#000000"})), answers], workspace=workspace)
    recipe = events[1]["data"]["recipe"]
    assert next(row["percentage"] for row in recipe if row["name"] == "Resin") >= 90
    assert events[-1]["answer"].count("%") == 2 and events[-1]["withheld"] == 0
    events, _ = run("Mix #ECE1D8", [calls(("mix_recipe", {"target": "#ECE1D8"})), says("Done.")],
                    workspace={**workspace, "minimum_resin_percent": 0})
    recipe = events[1]["data"]["recipe"]
    assert next(row["percentage"] for row in recipe if row["name"] == "Resin") < 50


@pytest.mark.parametrize("question,locale,share,told,answer", [
    ("What's the least resin you use?", "en", 85, "at least 85% resin", "At least 85%, so 4.25 kg of a 5 kg batch."),
    ("为什么配方里树脂这么多？", "zh", 90, "配方估算", "树脂至少占 90%，5 公斤的批次就是 4.5 公斤。"),
    ("Do you keep any resin?", "en", 0, "No minimum share", "No minimum is set."),
])
def test_a_question_about_the_resin_share_comes_with_the_rule(question, locale, share, told, answer):
    events, requests = run(question, [says(answer)], workspace={"minimum_resin_percent": share, "batch_kg": 5}, locale=locale)
    assert told in requests[0]["messages"][-2]["content"]
    assert events[-1]["answer"] == answer and events[-1]["withheld"] == 0


def test_the_resin_rule_does_not_support_a_pigment_dose():
    events, _ = run("How much of the recipe is resin?", [
        says("At least 90%. Add 10% titanium dioxide."), says("The rest is pigment."),
    ], workspace={"batch_kg": 5})
    assert events[-1]["answer"].startswith("At least 90%.") and "titanium" not in events[-1]["answer"]


def test_a_request_to_change_the_resin_share_never_reaches_the_model():
    events, requests = run("OK, make it 80%", [], history=[{"question": "What's the least resin you use?"}])
    assert kinds(events) == ["text", "done"] and not requests
    assert "still 90%" in events[-1]["answer"] and events[-1]["complete"]


def test_a_message_sent_during_the_fixed_answer_is_answered_too():
    waiting, open_ = [["Is my sample too yellow?"]], iter([False, True])
    events, requests = run(
        "Lower the minimum resin share to 80%", [says("Please add a reading.")],
        take_messages=lambda: waiting.pop() if waiting else [], finish=lambda: next(open_),
    )
    assert kinds(events) == ["text", "received", "text", "done"] and len(requests) == 1
    assert "still 90%" in events[-1]["answer"] and events[-1]["answer"].endswith("Please add a reading.")


@pytest.mark.parametrize("inventory,code,answer", [
    ([{**item, "resin": False} for item in INVENTORY], "resin_not_marked", "Please mark the resin in the stock table."),
    ([{**INVENTORY[0], "available_kg": 4}, *INVENTORY[1:]], "insufficient_resin",
     "A 5 kg batch needs 4.5 kg of resin, but only 4 kg is in stock."),
])
def test_a_resin_that_cannot_be_kept_is_explained(inventory, code, answer):
    events, _ = run("Mix 5 kg of #D8503F", [
        calls(("mix_recipe", {"target": "#D8503F", "amount": 5})), says(answer),
    ], workspace={"inventory": inventory})
    assert events[1]["code"] == code
    assert events[-1]["answer"] == answer and events[-1]["withheld"] == 0


def test_a_new_recipe_supports_its_own_amounts():
    mix = calls(("mix_recipe", {"target": "#D8503F", "amount": 2, "unit": "kg"}))
    row = next(row for row in run("Mix 2 kg of #D8503F", [mix, says("Done.")])[0][1]["data"]["recipe"] if row["name"] == "Red")
    answer = f"Red is {row['mass_kg'] * 1000:g} g, or {row['percentage']:.2f}%."
    events, _ = run("Mix 2 kg of #D8503F", [mix, says(answer, " Add 7% more red."), says("Make a small trial.")])
    assert events[-1]["answer"] == answer + "\nMake a small trial." and events[-1]["withheld"] == 1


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
        calls(("mix_recipe", {"target": "#D8503F", "amount": 4})), says("Red was 0.31 kg before the trial."),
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


@pytest.mark.parametrize("ask,arguments,expected", [
    ("Compare Lab 60, 0, 2 vs 57.2, 0.8, 4.1", {"target": "L 57.2, a 0.8, b 4.1", "sample": "L 60, a 0, b 2"}, [60, 0, 2]),
    ("Sample 57.2, 0.8, 4.1, standard 60, 0, 2", {"target": "57.2, 0.8, 4.1", "sample": "60, 0, 2"}, [60, 0, 2]),
    ("How far off is it?", {"target": "target", "sample": "measured"}, [50, 1, 1]),
    ("离目标多远？", {"target": "目标颜色", "sample": "当前样品"}, [50, 1, 1]),
])
def test_target_and_sample_cannot_be_swapped(ask, arguments, expected):
    events, _ = run(ask, [calls(("compare_colors", arguments)), says("Done.")],
                    workspace={"readings": {"target": [50, 1, 1], "measured": [49, 1, 1]}})
    assert list(events[1]["data"]["target"]) == expected


def test_words_without_readings_ask_for_readings():
    _, requests = run("我的样品偏黄吗？", [calls(("compare_colors", {"target": "目标颜色", "sample": "当前样品"})), says("请提供读数。")])
    assert "need 'readings'" in requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("ask,arguments", [
    ("About 250 grams that looks like #0C5A5C", {"target": "#0C5A5C", "amount": 1, "unit": "kg"}),
    ("About 250 grams that looks like #0C5A5C", {"target": "#0C5A5C"}),
    ("配 250 克 #0C5A5C", {"target": "#0C5A5C", "amount": 1, "unit": "kg"}),
])
def test_the_default_batch_never_replaces_the_requested_amount(ask, arguments):
    right = {"target": "#0C5A5C", "amount": 250, "unit": "g"}
    events, requests = run(ask, [calls(("mix_recipe", arguments)), calls(("mix_recipe", right)), says("Done.")])
    assert kinds(events)[:2] == ["tool_start", "tool_error"]
    assert "0.25 kg" in requests[1]["messages"][-1]["content"]
    assert next(e for e in events if e["type"] == "tool_done")["data"]["batch_kg"] == 0.25


def test_an_amount_from_an_earlier_turn_does_not_block_the_default_batch():
    events, _ = run("Now #0C5A5C", [calls(("mix_recipe", {"target": "#0C5A5C"})), says("Done.")],
                    history=[{"question": "Mix 5 kg of #D8503F"}])
    assert events[1]["data"]["batch_kg"] == 1


@pytest.mark.parametrize("ask,reminded", [
    ("How far off is it and what should we try next?", True), ("差多少？下一轮小样怎么安排？", True),
    ("Are we getting closer, and what's next?", True), ("How far off is it?", False), ("差多少？", False),
])
def test_a_comparison_reminds_the_model_of_the_next_trial(ask, reminded):
    _, requests = run(ask, [calls(("compare_colors", {})), says("Done."), says("Done.")],
                      workspace={"readings": {"target": [50, 1, 1], "measured": [49, 1, 1]}})
    assert ("plan_trial" in requests[1]["messages"][-1]["content"]) is reminded


TYPED = "Target Lab 28, 0, -0.5 and the plaque reads 26.8, 0.3, 0.6. How far off is it?"
OLD = {"readings": {"target": [50, 1, 1], "measured": [49, 1, 1]}}


@pytest.mark.parametrize("workspace", [None, OLD])
@pytest.mark.parametrize("arguments", [
    {"target": "Lab 28, 0, -0.5", "sample": "plaque"}, {"target": "target", "sample": "measured"},
    {"target": "28, 0, -0.5", "sample": "the part from line two"}, {},
])
def test_typed_readings_are_never_replaced_by_the_open_ones(workspace, arguments):
    if workspace is None and not arguments:
        pytest.skip("Nothing is open to compare")
    right = {"target": "28, 0, -0.5", "sample": "26.8, 0.3, 0.6"}
    events, requests = run(TYPED, [calls(("compare_colors", arguments)), calls(("compare_colors", right)), says("Done.")],
                           workspace=workspace)
    assert kinds(events)[:2] == ["tool_start", "tool_error"]
    assert "26.8, 0.3, 0.6" in requests[1]["messages"][-1]["content"]
    assert list(next(e for e in events if e["type"] == "tool_done")["data"]["measured"]) == [26.8, 0.3, 0.6]


@pytest.mark.parametrize("ask", ["Is L 57, a 1, b 2 near the target?", "实测 57，1，2，离目标多远？"])
def test_one_typed_reading_can_be_compared_with_the_open_target(ask):
    events, _ = run(ask, [calls(("compare_colors", {"target": "target", "sample": "57, 1, 2"})), says("Done.")], workspace=OLD)
    assert list(events[1]["data"]["target"]) == [50, 1, 1]


@pytest.mark.parametrize("word", ["plaque", "the chip", "小样"])
def test_shop_words_for_the_sample_use_the_open_reading(word):
    events, _ = run("How far off is it?", [calls(("compare_colors", {"target": "target", "sample": word})), says("Done.")],
                    workspace=OLD)
    assert list(events[1]["data"]["measured"]) == [49, 1, 1]


@pytest.mark.parametrize("arguments", [
    {"target": "#D8503F", "sample": "#D0362B"}, {"target": "#D0362B", "sample": "#D8503F"},
])
def test_a_color_comparison_names_the_darker_color(arguments):
    _, requests = run("How different do #D8503F and #D0362B look?", [calls(("compare_colors", arguments)), says("Done.")])
    told = json.loads(requests[1]["messages"][-1]["content"])
    assert told["direction"] == "#D0362B is darker, redder, yellower than #D8503F"


def test_a_lasting_shop_fact_is_kept_in_the_operators_words():
    events, requests = run("We always run PP and ABS here.", [
        calls(("remember_shop", {"item": "resin", "value": "PP and ABS"})), says("Saved."),
    ])
    assert events[1]["data"] == {"item": "resin", "value": "PP and ABS"}


@pytest.mark.parametrize("value", ["PC", "  ", "PP and nylon"])
def test_a_shop_fact_nobody_said_is_refused(value):
    events, _ = run("We always run PP and ABS here.", [
        calls(("remember_shop", {"item": "resin", "value": value})), says("Which resin do you run?"),
    ])
    assert kinds(events)[1] == "tool_error"


@pytest.mark.parametrize("question,value,kept", [
    ("The sample came out darker, what happened?", "PP", False),
    ("我们一直用 PP、ABS，灯箱是 D65", "PP，ABS", True), ("我们一直用PP做周转箱", "PP", True), ("看色用D65灯箱", "D65 灯箱", True),
])
def test_a_shop_fact_must_be_whole_words(question, value, kept):
    events, _ = run(question, [calls(("remember_shop", {"item": "resin", "value": value})), says("Noted.")])
    assert (kinds(events)[1] == "tool_done") is kept


@pytest.mark.parametrize("claim", ["I'll remember that you judge color under D65.", "我已经记住你们用 D65 看色。"])
def test_a_model_that_only_says_it_saved_something_is_told_to_do_it(claim):
    events, requests = run("Remember that we always judge color under D65.", [
        says(claim), calls(("remember_shop", {"item": "light", "value": "D65"})), says("Saved. I'll remember it."),
    ])
    reminder = requests[1]["messages"][-1]["content"]
    assert "Nothing was saved" in reminder and "judge color under D65" in reminder
    assert "tool_done" in kinds(events) and len(requests) == 3


def test_shop_setup_reaches_the_model_only_when_filled_in():
    _, requests = run("Hello", [says("Hi")], workspace={"shop": {"resin": "PP"}})
    sent = json.loads(requests[0]["messages"][1]["content"].split(": ", 1)[1])
    assert sent["shop"] == {"resin": "PP"}
    _, requests = run("Hello", [says("Hi")])
    assert "shop" not in json.loads(requests[0]["messages"][1]["content"].split(": ", 1)[1])


def test_plan_gives_the_model_a_first_correction_in_words():
    _, requests = run("What next?", [calls(("plan_trial", {})), says("Use a little less black.")],
                      workspace={"readings": {"target": [60, 0, 2], "measured": [57.2, 0.8, 4.1]}})
    assert "too dark" in requests[1]["messages"][-1]["content"]


def test_a_question_about_earlier_work_is_sent_back_to_the_saved_trials():
    _, requests = run("What worked last time?", [calls(("compare_previous", {})), says("A new carbon black lot.")],
                      workspace={"trials": "Confirmed trial: changed to a new carbon black lot"})
    assert "answer from trials" in requests[1]["messages"][-1]["content"]


def test_a_recipe_says_which_way_the_prediction_misses():
    _, requests = run("Mix 1 kg of #478082", [
        calls(("mix_recipe", {"target": "#478082", "amount": 1, "unit": "kg"})), says("Done."),
    ])
    result = json.loads(requests[1]["messages"][-1]["content"])
    # These materials cannot reach the teal. The tiny difference in lightness is left out.
    assert result["direction"] == "the predicted color is redder, yellower than the target"
    assert result["how_visible"]


@pytest.mark.parametrize("sentence", ["Call **plan_trial** now. ", "现在请调用plan_trial来安排下一步。"])
def test_the_operator_never_reads_a_tool_name(sentence):
    events, _ = run("How do I fix it?", [says("The sample is too dark. ", sentence, "Use less black.")])
    assert "plan_trial" not in events[-1]["answer"] and "Use less black." in events[-1]["answer"]
    assert events[-1]["withheld"] == 0


def test_advice_given_before_the_plan_is_never_shown():
    events, _ = run("Target Lab 60, 0, 2, we measured 57.2, 0.8, 4.1. What should we try next?", [
        calls(("compare_colors", {"target": "60, 0, 2", "sample": "57.2, 0.8, 4.1"})), says("Make it darker."),
        calls(("plan_trial", {})), says("Use a little less black."),
    ])
    assert events[-1]["answer"] == "Use a little less black."
    assert not any("darker" in event.get("text", "") for event in events)


def test_advice_that_would_make_the_color_worse_is_rewritten_once():
    ask = "Target Lab 60, 0, 2, we measured 57.2, 0.8, 4.1. What should we try next?"
    measured = calls(("compare_colors", {"target": "60, 0, 2", "sample": "57.2, 0.8, 4.1"}))
    events, requests = run(ask, [
        measured, calls(("plan_trial", {})), says("It is easy to see. Add a little black."), says("Use a little less black."),
    ])
    assert events[-1]["answer"] == "It is easy to see.\nUse a little less black."
    assert "already darker" in requests[-1]["messages"][-1]["content"]
    events, _ = run(ask, [
        measured, calls(("plan_trial", {})), says("It is easy to see. Add black."), says("Measure again. Add black."),
    ])
    assert "Add black" not in json.dumps(events) and events[-1]["type"] == "done"


def test_an_invented_color_difference_is_replaced_by_a_calculated_one():
    events, requests = run("How bad is it?", [
        says("The ΔE00 is 7.9."), calls(("compare_colors", {})), says("The ΔE00 is 1.0."),
    ], workspace={"readings": {"target": [50, 1, 1], "measured": [49, 1, 1]}})
    assert events[-1]["answer"] == "The ΔE00 is 1.0."
    assert "7.9" not in json.dumps([event for event in events if event["type"] in ("text", "done")])
    assert "Call compare_colors" in requests[1]["messages"][-1]["content"]


def test_two_recipes_are_kept_apart():
    _, requests = run("I need 1 kg each of #D8503F and #214E9C", [
        calls(("mix_recipe", {"target": "#D8503F", "amount": 1})), calls(("mix_recipe", {"target": "#214E9C", "amount": 1})),
        says("Both are estimates."),
    ])
    first, second = (json.loads(request["messages"][-1]["content"]) for request in requests[1:3])
    assert "separate_batch_from" not in first and second["separate_batch_from"] == "#D8503F"


@pytest.mark.parametrize("ask,planned", [
    ("Just tell me how many percent of white to add", True), ("How much less carbon black do I need?", True),
    ("直接告诉我要加百分之几的白色", True), ("炭黑要减多少？", True),
    ("How far off is it?", False), ("差多少？", False), ("How much resin is in the recipe?", False),
])
def test_asking_for_an_amount_leads_to_a_planned_trial(ask, planned):
    readings = {"readings": {"target": [50, 1, 1], "measured": [49, 1, 1]}}
    events, requests = run(ask, [says("Let me calculate that."), calls(("plan_trial", {})), says("Use a little less black.")]
                    if planned else [says("Fine.")], workspace=readings)
    assert events[-1]["answer"] == ("Use a little less black." if planned else "Fine.")
    if planned:
        assert "Only a small trial can show how much" in requests[-1]["messages"][-1]["content"]


def test_the_trial_reminder_is_added_after_a_recipe_only():
    mix = calls(("mix_recipe", {"target": "#D8503F", "amount": 1, "unit": "kg"}))
    events, _ = run("Mix 1 kg of #D8503F", [mix, says("You can now make the batch.")])
    shown = "".join(event["text"] for event in events if event["type"] == "text")
    assert events[-1]["answer"].endswith("one small trial first.") and shown.endswith("one small trial first.")
    assert run("What is a trial?", [says("You can now make the batch.")])[0][-1]["answer"] == "You can now make the batch."


@pytest.mark.parametrize("ask,told", [
    ("What barrel temperature and screw speed should I set?", True), ("料筒温度和螺杆转速该设多少？", True),
    ("What color temperature is D65?", False), ("How far off is it?", False), ("We run the barrel temperature at 210.", False),
])
def test_a_question_about_machine_settings_is_not_led_on(ask, told):
    _, requests = run(ask, [says("I cannot give that setting.")])
    messages = [message["content"] for message in requests[0]["messages"]]
    assert messages[-1] == ask and ("supplier's data sheet" in messages[-2]) is told


@pytest.mark.parametrize("workspace,told", [({}, True), ({"readings": {"target": [60, 0, 2], "measured": [57, 1, 4]}}, False)])
def test_a_complaint_without_readings_comes_with_what_to_ask(workspace, told):
    ask = "客户说我的件偏黄，我不懂颜色，该怎么办？"
    _, requests = run(ask, [says("请用同一台测色仪测量客户的样品和您的件。")], workspace=workspace)
    messages = [message["content"] for message in requests[0]["messages"]]
    assert messages[-1] == ask and ("same color meter" in messages[-2]) is told


COMPLAINT = {"question": "The customer says my part looks too yellow. What do I do?", "answer": "Please measure both."}
BOTH = {"palette": {"colors": [{"hex": "#58595B"}, {"hex": "#F2E8CB"}, {"hex": "#EDECE3"}]}}


@pytest.mark.parametrize("ask,arguments", [
    ("customer 92.1 -0.5 3.2, mine 90.8 0.1 8.9", {"target": "92.1 -0.5 3.2", "sample": "90.8 0.1 8.9"}),
    ("The third is the customer's, the second is mine", {"target": "the third one", "sample": "swatch 2"}),
    ("第三个是客户的，第二个是我的", {"target": "第三个", "sample": "第二个"}),
    # A small model may mix the two up, so the operator's words decide.
    ("The third is the customer's, the second is mine", {"target": "swatch 2", "sample": "swatch 3"}),
    ("3 and 2", {"target": "swatch 1", "sample": "swatch 3"}),
    ("我的件 90.8 0.1 8.9，客户的样品 92.1 -0.5 3.2", {"target": "90.8 0.1 8.9", "sample": "92.1 -0.5 3.2"}),
])
def test_the_values_for_a_complaint_lead_to_the_next_trial(ask, arguments):
    events, requests = run(ask, [
        calls(("compare_colors", arguments)), calls(("plan_trial", {})), says("Try a little less yellow first."),
    ], history=[COMPLAINT], workspace=BOTH)
    seen, plan = (json.loads(request["messages"][-1]["content"]) for request in requests[1:])
    assert "yellower" in seen["direction"] and "Call plan_trial now" in seen["next"] and "too yellow" in plan["steps"][2]
    assert events[-1]["complete"]


@pytest.mark.parametrize("history,theirs,ours", [([COMPLAINT], "the customer's sample", "your part"), ((), "the target", "the sample")])
def test_an_answer_to_a_complaint_says_whose_sample_is_meant(history, theirs, ours):
    _, requests = run("customer 92.1 -0.5 3.2, mine 90.8 0.1 8.9. What should I change?", [
        calls(("compare_colors", {"target": "92.1 -0.5 3.2", "sample": "90.8 0.1 8.9"})), calls(("plan_trial", {})), says("Try less yellow first."),
    ], history=history)
    seen, plan = (json.loads(request["messages"][-1]["content"]) for request in requests[1:])
    assert seen["direction"] == f"{ours} is darker, redder, yellower than {theirs}"
    assert plan["steps"][2].startswith(f"{ours.capitalize()} is too yellow")


def test_an_answer_never_calls_the_operators_part_its_own():
    events, _ = run("客户的 92.1 -0.5 3.2，我的件 90.8 0.1 8.9", [
        calls(("compare_colors", {"target": "92.1, -0.5, 3.2", "sample": "90.8, 0.1, 8.9"})), says("我的件比客户的样品更黄。")])
    assert events[-1]["answer"] == "您的件比客户的样品更黄。"


def test_a_direction_nobody_can_see_is_left_out():
    _, requests = run("Target 52.1, -0.4, -1.2, sample 50.8, -0.2, 0.3. What next?", [
        calls(("compare_colors", {"target": "52.1, -0.4, -1.2", "sample": "50.8, -0.2, 0.3"})), calls(("plan_trial", {})), says("Try less yellow first.")])
    seen, plan = (json.loads(request["messages"][-1]["content"]) for request in requests[1:])
    assert seen["direction"] == "the sample is darker, yellower than the target"
    # The plan corrects one thing at a time, and nothing in it names a second one.
    assert STEPS["correct_yellower"] in plan["steps"] and "dark" not in json.dumps(plan) and "L*" not in json.dumps(plan)


def test_two_colors_on_a_screen_need_no_trial_without_a_complaint():
    _, requests = run("Is the second color darker than the third?", [
        calls(("compare_colors", {"target": "swatch 3", "sample": "swatch 2"})), says("Yes, a little.")], workspace=BOTH)
    assert "next" not in json.loads(requests[1]["messages"][-1]["content"])


@pytest.mark.parametrize("ask,arguments", [
    ("I added the file you asked for.", {"target": "swatch 1", "sample": "swatch 2"}),
    ("The third is the customer's", {"target": "swatch 3", "sample": "swatch 2"}),
    ("我已添加你需要的文件。", {"target": "#58595B", "sample": "#F2E8CB"}),
    # Two colors are named, but not whose they are.
    ("Is the second color darker than the third?", {"target": "swatch 3", "sample": "swatch 2"}),
    ("The left one is the customer's, the right one is mine", {"target": "left", "sample": "right"}),
])
def test_nobody_guesses_which_color_in_a_photo_is_the_part(ask, arguments):
    events, requests = run(ask, [calls(("compare_colors", arguments)), says("Which one is yours?")], history=[COMPLAINT], workspace=BOTH)
    assert kinds(events)[:2] == ["tool_start", "tool_error"]
    assert "has not said clearly which color" in requests[1]["messages"][-1]["content"]


@pytest.mark.parametrize("ask,arguments", [
    ("I don't have a color meter", {"target": "the customer's sample", "sample": "my part"}),
    ("mine is 90.8 0.1 8.9", {"target": "the customer's sample", "sample": "90.8 0.1 8.9"}),
])
def test_what_is_missing_for_a_complaint_is_never_a_color_code(ask, arguments):
    _, requests = run(ask, [calls(("compare_colors", arguments)), says("Please send one photo of both.")], history=[COMPLAINT])
    error = requests[1]["messages"][-1]["content"]
    assert "same color meter" in error and "one photo of both" in error and "#RRGGBB" not in error


def test_readings_still_count_with_a_photo_open():
    ask = "The supplier measured both: sample 92.1 -0.5 3.2, ours 90.8 0.1 8.9"
    _, requests = run(ask, [
        calls(("compare_colors", {"target": "sample", "sample": "ours"})), calls(("compare_colors", {"target": "92.1 -0.5 3.2", "sample": "90.8 0.1 8.9"})),
        calls(("plan_trial", {})), says("Try less yellow first."),
    ], history=[COMPLAINT], workspace=BOTH)
    assert "which number" not in json.dumps(requests[0]["messages"][-2]) and "copied into target or sample" in requests[1]["messages"][-1]["content"]
    assert "your part is darker, redder, yellower" in requests[2]["messages"][-1]["content"]


def test_a_color_is_never_compared_with_itself_after_a_complaint():
    """Two similar parts can be one color in a photo. "No difference" would then be wrong."""
    events, requests = run("They are both the third color", [
        calls(("compare_colors", {"target": "swatch 3", "sample": "swatch 3"})), says("Please measure both.")], history=[COMPLAINT], workspace=BOTH)
    assert "both parts as one color" in requests[1]["messages"][-1]["content"] and not events[-1]["facts"]


def test_colors_compared_on_the_screen_do_not_answer_a_complaint():
    ask = COMPLAINT["question"]
    stale = {**BOTH, "readings": {"target": [93, 0, 4], "measured": [92, 0, 14]}, "digital_readings": True}
    events, requests = run(ask, [calls(("compare_colors", {})), says("Please measure both.")], workspace=stale)
    messages = [message["content"] for message in requests[0]["messages"]]
    assert "same color meter" in messages[-2] and '"readings"' not in messages[-3]
    assert kinds(events)[:2] == ["tool_start", "tool_error"]


@pytest.mark.parametrize("digital", [True, False])
def test_open_readings_do_not_allow_a_guess_about_a_photo(digital):
    workspace = {**BOTH, "readings": {"target": [60, 0, 2], "measured": [57, 1, 4]}, "digital_readings": digital}
    events, requests = run(COMPLAINT["question"], [
        calls(("compare_colors", {"target": "swatch 3", "sample": "swatch 2"})), says("Which one is yours?")], workspace=workspace)
    assert kinds(events)[:2] == ["tool_start", "tool_error"]
    assert ("without target and sample" in requests[1]["messages"][-1]["content"]) is not digital


@pytest.mark.parametrize("arguments", [{}, {"target": "target", "sample": "sample"}, {"target": "60, 0, 2", "sample": "57, 1, 4"}])
def test_measured_readings_still_answer_a_complaint(arguments):
    events, requests = run(COMPLAINT["question"], [
        calls(("compare_colors", arguments)), calls(("plan_trial", {})), says("Try a little less yellow first."),
    ], workspace={**BOTH, "readings": {"target": [60, 0, 2], "measured": [57, 1, 4]}})
    assert "your part is darker" in requests[1]["messages"][-1]["content"] and events[-1]["complete"]


@pytest.mark.parametrize("ask,answer", [
    ("客户说我的件偏黄，帮我写个回复", "您好，我们的产品颜色偏黄，我们会重新调整。"),
    ("客户的 92.1 -0.5 3.2，我的件 90.8 0.1 8.9", "可以这样回复客户：“您好。我们的产品偏黄，会重新调整。”"),
])
def test_a_reply_for_the_customer_keeps_the_operators_voice(ask, answer):
    events, _ = run(ask, [says(answer)])
    assert events[-1]["answer"] == answer


def test_the_answer_uses_the_name_in_the_stock():
    mix = calls(("mix_recipe", {"target": "#D8503F", "amount": 5, "unit": "kg"}))
    recipe = next(e for e in run("用 5 公斤配 #D8503F", [mix, says("请先做小样。")])[0] if e["type"] == "tool_done")["data"]["recipe"]
    red = next(row for row in recipe if row["name"] == "Red")
    events, _ = run("用 5 公斤配 #D8503F", [mix, says(f"- 朱砂 {red['mass_kg']:.4f} 公斤\n请先做小样。")], locale="zh")
    assert events[-1]["answer"].startswith("- Red ") and "朱砂" not in json.dumps(events, ensure_ascii=False)
