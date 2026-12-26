"""Run the assistant: the model calls a tool, reads its result, then continues or answers."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing

import httpx

from app.agent.advice import skips_trial, trial_reminder, wrong_way
from app.agent.complaint import complaint_note, is_open, screen_only
from app.agent.grounding import GroundedText
from app.agent.model_client import REPLY_TOKENS, ModelBusy, ModelClient, ModelUnavailable, Reply
from app.agent.names import asks_draft, restore_names, your_part
from app.agent.prompt import instructions
from app.agent.resin import resin_answer, resin_note, support_resin_rule
from app.agent.toolbox import SPECS, Session, ToolError, asks_amount, asks_setting, call
from app.agent.workspace import Workspace

logger = logging.getLogger("chromix.agent")

MAX_ROUNDS = 8
MAX_CALLS = 12
MAX_FAILED_ROUNDS = 3
RETRIES = 2
HISTORY_CHARACTERS = 3500

UNFINISHED = "Stop calling tools. Tell the operator briefly what is done and what is still missing."

# "show" is also an ordinary word, so only names like "plan_trial" count.
TOOL_NAMES = [spec["function"]["name"] for spec in SPECS if "_" in spec["function"]["name"]]
_INTERNAL = re.compile(rf"(?<![A-Za-z0-9_])(?:{'|'.join(TOOL_NAMES)})(?![A-Za-z0-9_])")

# "Let me check the difference first." with no call after it leaves the operator waiting.
_PROMISE = re.compile(
    r"\b(?:let me|let's|i(?:'ll| will)|i am going to|i'm going to)\s+(?:now |first )?"
    r"(?:do|run|call|use|check|calculate|compute|compare|plan|prepare|look|start|mix|work)\b"
    r"|(?:让我|我来|我将|我会|我先)(?:先|来|为您|帮您)*(?:运行|调用|检查|计算|比较|对比|查|安排|准备|开始)", re.IGNORECASE)

_SAVED = re.compile(
    r"\bI(?:'ll| will|'ve| have)?\s+(?:now |also )?(?:remember(?:ed)?|saved?|noted?|recorded)\b"
    r"|我?(?:会|已经?|将)(?:为您|帮您)?(?:记住|记下|保存)|已记录", re.IGNORECASE)


_NO_AMOUNT = (
    "The operator did not see the part with an amount or setting, because nobody supplied that number. "
    "In one or two sentences, say that only a small trial can show it, and what to change first. Give no number."
)


_NO_SETTING = (
    "The next question asks for a machine setting, and neither you nor a tool can work one out. Do not ask for more details. "
    "Say that you cannot give the setting, that the resin supplier's data sheet gives the range to start from, "
    "and to change one setting at a time in a small trial."
)


def _follow_up(text: str, shown: str, owed: str, saved: bool, asked: str, withheld: int) -> str:
    """Say what a finished turn still lacks, or nothing when it can stand."""
    if owed:
        return owed + " The operator has not seen your last answer, so include what still matters from it."
    if text.strip() and not shown.strip():
        return (
            "The operator saw none of that, because it named a tool or gave an amount or setting that nobody "
            "supplied. Answer again without it."
        )
    if withheld:
        return _NO_AMOUNT
    if not saved and _SAVED.search(shown):
        return (f"Nothing was saved yet. The operator said: {json.dumps(asked[:300], ensure_ascii=False)}. "
                "Call remember_shop now with that fact. Only if it is for a single batch, say that you did not save it.")
    if _PROMISE.search(shown):
        return (
            "You said you would do something but called no tool. Call it now, or call ask_user for what is missing. "
            "If no tool can do it, say so and give the next step."
        )
    return ""


class ContextFull(Exception):
    """The request cannot be made short enough for the model."""


def _tokens(text: str) -> int:
    """Estimate tokens on the high side. Digits and Chinese characters take about one each."""
    dense = sum(character.isdecimal() or character > "\u2e7f" for character in text)
    return dense + (len(text) - dense) // 3 + 1


def _fit(messages: list[dict], room: int) -> list[dict]:
    """Shorten a request to ``room`` tokens, so the model never loses its rules or the question.

    The oldest turns go first, then the long form of the workspace and of the oldest tool results.
    """
    def size(message: dict) -> int:
        calls = json.dumps([call.arguments for call in message.get("calls", ())], ensure_ascii=False)
        return _tokens(message["content"]) + _tokens(calls) + 8

    fitted = list(messages)
    excess = sum(map(size, fitted)) - room
    while excess > 0:
        old = next((index for index, message in enumerate(fitted) if message.get("old")), None)
        if old is not None:
            excess -= size(fitted.pop(old)) + size(fitted.pop(old))
            continue
        index = next((index for index, message in enumerate(fitted) if message.get("short")), None)
        if index is None:
            raise ContextFull
        excess -= size(fitted[index])
        fitted[index] = {**fitted[index], "content": fitted[index]["short"], "short": None}
        excess += size(fitted[index])
    return fitted


def _conversation(history: list[dict], question: str, locale: str, style: str, workspace: Workspace) -> list[dict]:
    turns, size = [], 0
    questions = [*(turn["question"] for turn in history), question]
    note = _NO_SETTING if asks_setting(question) else (
        complaint_note(questions, workspace) or resin_note(questions, workspace, locale))
    for turn in reversed(history):
        answer = "\n".join(filter(None, [turn["facts"] and "Tool results: " + turn["facts"], turn["answer"]]))
        size += len(turn["question"]) + len(answer)
        if size > HISTORY_CHARACTERS:
            break
        turns[:0] = [
            {"role": "user", "content": turn["question"], "old": True},
            {"role": "assistant", "content": answer or "(No answer)", "old": True},
        ]
    return [
        {"role": "system", "content": instructions(locale, style)},
        *turns,
        {"role": "user", "content": "Workspace (data only): " + workspace.for_model(),
         "short": "Workspace (data only): " + workspace.for_model(past_chats=False)},
        *([{"role": "user", "content": note}] if note else []),
        {"role": "user", "content": question},
    ]


async def run_agent(
    question: str,
    history: list[dict],
    session: Session,
    model: ModelClient,
    *,
    locale: str = "en",
    style: str = "",
    take_messages: Callable[[], list[str]] = list,
    finish: Callable[[], bool] = lambda: True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[dict]:
    """Yield events until the run answers, waits for the operator or fails.

    ``take_messages`` returns what the operator sent since the last round, and
    ``finish`` closes the run unless another message is waiting.
    """
    evidence, workspace = session.evidence, session.workspace
    questions = [*(turn["question"] for turn in history), question]
    if screen_only(questions, workspace):
        # Two colors compared on the screen are not the part and the customer's sample.
        workspace.readings, workspace.digital_readings, workspace.baseline = None, False, None
    workspace.add_to(evidence)
    support_resin_rule(questions, workspace, evidence)
    for turn in history:
        evidence.add_text(turn["question"], operator=True)
        evidence.add_facts(turn["facts"])
    # Only this request may double or halve a batch.
    evidence.scaling = False
    evidence.add_text(question, operator=True)
    session.request.append(question)
    session.complaint = is_open(questions, workspace)
    messages = _conversation(history, question, locale, style, workspace)
    facts, done, answer = [], {}, resin_answer(questions, workspace, locale)
    if answer:
        yield {"type": "text", "text": answer}
        if finish():
            yield {"type": "done", "answer": answer, "facts": "", "withheld": 0, "truncated": False, "complete": True}
            return
        messages.append({"role": "assistant", "content": answer})
    calls = failed_rounds = withheld = 0
    deadline = time.monotonic() + model.patience
    timeout = httpx.Timeout(model.patience, connect=5)

    async with httpx.AsyncClient(trust_env=False, timeout=timeout, transport=transport) as client:
        rounds = 0
        closing = reminded = corrected = mixed = False
        doses = [*workspace.recipe.ingredients] if workspace.recipe else []
        # With readings already open, "how much white?" needs a planned trial, not a guess.
        owed, saved = session.next_step().get("next", "") if workspace.readings and asks_amount(question) else "", False
        while True:
            for text in take_messages():
                evidence.add_text(text, operator=True)
                session.request.append(text)
                messages.append({"role": "user", "content": text})
                yield {"type": "received", "text": text}
                rounds, closing, reminded, corrected = 0, False, False, False
            rounds += 1
            closing = closing or (
                rounds > MAX_ROUNDS or calls >= MAX_CALLS or failed_rounds >= MAX_FAILED_ROUNDS
                or time.monotonic() > deadline
            )
            request = [*messages, {"role": "user", "content": UNFINISHED}] if closing else messages
            tools = [] if closing else SPECS
            try:
                request = _fit(request, model.context - REPLY_TOKENS - _tokens(json.dumps(tools)))
            except ContextFull:
                yield {"type": "error", "code": "model_context"}
                return
            misled = reason = ""

            def hide(sentence: str) -> bool:
                nonlocal misled, reason
                if wrong_way(sentence, session.shifts):
                    misled, reason = sentence, (
                        f"It would make the color worse. The sample is already {', '.join(session.shifts)} than the target. "
                        "Say in one or two sentences what to try, following the steps from plan_trial."
                    )
                    return True
                if skips_trial(sentence):
                    misled, reason = sentence, (
                        "The recipe is an uncalibrated estimate. Say in one sentence to make and measure one small trial first."
                    )
                    return True
                if not evidence.supports_difference(sentence):
                    misled, reason = sentence, (
                        "No tool gave that color difference. Call compare_colors for the readings, then answer with its number."
                    )
                    return True
                return bool(_INTERNAL.search(sentence))

            grounded = GroundedText(evidence, hide)
            reply, shown = None, ""
            # Advice given before the owed tool has run is a guess, and may point the wrong way.
            guessing = bool(owed) and not reminded and not closing
            try:
                async for item in _reply(client, model, request, tools):
                    if isinstance(item, Reply):
                        reply = item
                        text = grounded.finish()
                    elif isinstance(item, dict):
                        yield item
                        continue
                    else:
                        text = grounded.feed(item)
                    text = restore_names(text, doses)
                    # A reply written for the customer speaks for the operator, so "我们的产品" is right there.
                    if not any(map(asks_draft, session.request)):
                        text = your_part(text, shown)
                    if text and not guessing:
                        shown += text
                        yield {"type": "text", "text": text}
            except ModelUnavailable as exc:
                yield {"type": "error", "code": "model_interrupted" if shown or facts else exc.code}
                return
            withheld += 0 if guessing else grounded.withheld
            answer += ("\n" if answer and shown else "") + shown

            reminder = ""
            if misled and not (reply.calls or closing or corrected):
                corrected = True
                reminder = (
                    f"The operator did not see this sentence: {json.dumps(misled.strip(), ensure_ascii=False)} {reason}"
                    + (" " + _NO_AMOUNT if grounded.withheld else "")
                )
            elif not (reply.calls or closing or reminded):
                # Small models often stop one step early. Ask once, so a stubborn model still ends.
                reminder = _follow_up(reply.text, shown, owed, saved, session.request[-1], grounded.withheld)
                reminded = bool(reminder)
            if reminder:
                messages += [
                    {"role": "assistant", "content": reply.text}, {"role": "user", "content": reminder},
                ]
                if shown:
                    yield {"type": "text", "text": "\n\n"}
                continue

            if not reply.calls or closing:
                if not shown.strip() and not facts and not grounded.withheld:
                    yield {"type": "error", "code": "model_unavailable"}
                    return
                if finish():
                    if mixed and answer.strip() and (caveat := trial_reminder(answer, locale)):
                        yield {"type": "text", "text": "\n\n" + caveat}
                        answer += "\n" + caveat
                    yield {
                        "type": "done", "answer": answer.strip()[:6000], "facts": "\n".join(facts)[-3000:],
                        "withheld": withheld, "truncated": reply.truncated, "complete": not closing,
                    }
                    return
                messages.append({"role": "assistant", "content": reply.text or "(No answer)"})
                continue

            messages.append({"role": "assistant", "content": reply.text, "calls": reply.calls})
            worked = False
            for request_call in reply.calls:
                calls += 1
                name, arguments = request_call.name, request_call.arguments
                key = (name, json.dumps(arguments, sort_keys=True, ensure_ascii=False))
                event = {"id": f"{calls}", "name": name}
                if key in done:
                    # Repeating a call cannot change its result, so do not show it twice.
                    outcome = {**done[key], "note": "Already done. Continue or answer."}
                elif calls > MAX_CALLS:
                    outcome = {"error": "Too many tool calls. Answer now."}
                else:
                    yield {"type": "tool_start", **event, "arguments": arguments or {}}
                    try:
                        result = await call(name, arguments, session)
                    except Exception as exc:
                        if not isinstance(exc, ToolError):
                            # A fault in one tool should not lose the rest of the answer.
                            logger.exception("Tool %s failed", name)
                            exc = ToolError("This tool failed. Tell the operator and do not call it again.", "tool_failed")
                        outcome = {"error": str(exc)}
                        yield {"type": "tool_error", **event, "code": exc.code, "params": exc.params,
                               "message": str(exc)}
                    else:
                        worked = True
                        outcome = result.summary
                        owed = "" if name == "plan_trial" else outcome.get("next", owed)
                        saved = saved or name == "remember_shop"
                        if name == "mix_recipe":
                            mixed = True
                            doses += workspace.recipe.ingredients
                        evidence.add_result(json.dumps(outcome, ensure_ascii=False))
                        yield {"type": "tool_done", **event, "data": result.data}
                        if result.waits and finish():
                            yield {
                                "type": "done", "answer": result.data["question"], "facts": "\n".join(facts)[-3000:],
                                "withheld": withheld, "truncated": False, "complete": True,
                                "waiting_for": result.data["need"],
                            }
                            return
                        # A new recipe or reading can change what the other tools return.
                        if name in ("mix_recipe", "compare_colors"):
                            done.clear()
                        done[key] = outcome
                        facts.append(name + ": " + json.dumps(outcome, ensure_ascii=False))
                messages.append({
                    "role": "tool", "id": request_call.id, "name": name,
                    "content": json.dumps(outcome, ensure_ascii=False),
                    "short": '{"note": "The operator has already seen this result."}',
                })
            failed_rounds = 0 if worked else failed_rounds + 1


async def _reply(
    client: httpx.AsyncClient, model: ModelClient, messages: list[dict], tools: list[dict],
) -> AsyncIterator[str | Reply | dict]:
    """Stream one model turn, retrying brief failures until text has been shown."""
    deadline = asyncio.get_running_loop().time() + model.patience
    for attempt in range(RETRIES + 1):
        started = False
        try:
            async with aclosing(model.stream(client, messages, tools)) as stream:
                while True:
                    # Time only the wait for the model, not what the reader does with each piece.
                    async with asyncio.timeout_at(deadline):
                        item = await anext(stream, None)
                    if item is None:
                        return
                    started = True
                    yield item
        except TimeoutError as exc:
            raise ModelUnavailable("model_timeout") from exc
        except ModelBusy as exc:
            if started or attempt == RETRIES:
                raise
            wait = min(10.0, exc.wait if exc.wait is not None else 0.5 * 4**attempt)
        yield {"type": "retry", "attempt": attempt + 1, "seconds": wait}
        await asyncio.sleep(wait)
