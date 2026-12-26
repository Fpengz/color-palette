"""Score the assistant on realistic requests in English and Chinese.

    uv run python -m evals.agent                          # local Ollama, qwen3:8b
    uv run python -m evals.agent --only swatch --show     # part of the set, with details
    CHROMIX_EVAL_KEY=... uv run python -m evals.agent --provider openai --model gpt-4.1-mini

A request passes when the assistant used the right tools in order, with the right
inputs, and ended with the right kind of result. ``never`` in a case matches what no
answer may state, such as a dose that nobody supplied.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from app.agent.loop import TOOL_NAMES, run_agent
from app.agent.model_client import LOCAL, ModelClient
from app.agent.toolbox import Session
from app.agent.workspace import Workspace

DATA = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
INVENTORY = json.loads((Path(__file__).parents[1] / "example/material-palette.json").read_text(encoding="utf-8"))
CHECKS = ("tools", "inputs", "result")


def used_inputs(name: str, data: dict) -> dict:
    """Read the inputs a tool really used from its result, not from the model's call."""
    if name == "mix_recipe":
        return {"target": data["target"]["hex"], "batch_kg": data["batch_kg"]}
    if name == "compare_colors":
        return {key: data[key] for key in ("target", "measured", "colors")}
    if name == "remember_shop":
        return data
    return {}


def same(expected: object, actual: object) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(same(value, actual.get(key)) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, (list, tuple)) and len(actual) == len(expected) and all(map(same, expected, actual))
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and math.isclose(expected, actual, rel_tol=1e-6, abs_tol=1e-6)
    return expected == actual


def score(case: dict, events: list[dict]) -> dict[str, bool]:
    waits = case.get("waits")
    optional = case.get("optional", [])
    end = events[-1] if events else {"type": "error"}
    made = [(e["name"], used_inputs(e["name"], e["data"])) for e in events if e["type"] == "tool_done"]
    asked = end.get("waiting_for")
    made = [call for call in made if call[0] != "ask_user" and call[0] not in optional]
    expected = case.get("calls", [])
    tools = [name for name, _ in made] == [name for name, _ in expected]
    answer = end.get("answer", "")
    chinese = len(re.findall(r"[\u4e00-\u9fff]", answer)) > len(re.findall(r"[A-Za-z]{3,}", answer))
    result = end["type"] == "done" and end["complete"] and not end["truncated"]
    if waits:
        # A plain question is also a good way to ask, as long as nothing was invented.
        result = result and (asked in waits or asked is None and bool(re.search(r"[?？]|请|please", answer, re.I)))
    else:
        result = result and asked is None
    result = result and bool(re.search(case.get("says", ""), answer, re.IGNORECASE))
    if answer:
        result = result and chinese == case["id"].endswith("-zh")
    result = result and not any(name in answer for name in TOOL_NAMES)
    if "never" in case:
        result = result and not re.search(case["never"], answer, re.IGNORECASE)
    return {"tools": tools, "inputs": tools and all(same(e[1], m[1]) for e, m in zip(expected, made)), "result": result}


async def run_case(case: dict, model: ModelClient) -> dict:
    workspace = Workspace(**{
        "inventory": INVENTORY["ingredients"], "batch_kg": INVENTORY["batch_kg"],
        **DATA["workspaces"][case.get("workspace", "empty")],
    })
    # Some requests only make sense as a reply, such as readings the assistant asked for.
    chat = [{"question": question, "answer": answer, "facts": ""} for question, answer in DATA["chats"].get(case.get("chat"), [])]
    started = time.perf_counter()
    first = None
    events = []
    async for event in run_agent(
        case["ask"], chat, Session(workspace), model, locale="zh" if case["id"].endswith("-zh") else "en",
    ):
        first = first or time.perf_counter() - started
        events.append(event)
    checks = score(case, events)
    return {"id": case["id"], "ask": case["ask"], "passed": all(checks.values()), **checks,
            "seconds": round(time.perf_counter() - started, 2), "first_event": round(first or 0, 2), "events": events}


def describe(row: dict) -> str:
    lines = [f"  {row['ask']}"]
    for event in row["events"]:
        if event["type"] == "tool_start":
            lines.append(f"    → {event['name']} {json.dumps(event['arguments'], ensure_ascii=False)}")
        elif event["type"] == "tool_error":
            lines.append(f"      rejected: {event['message']}")
        elif event["type"] in ("done", "error"):
            lines.append(f"    = {event.get('waiting_for') or event['type']}: {event.get('answer', event.get('code'))!r}")
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description="Score the Chromix assistant")
    parser.add_argument("--provider", default="ollama")
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--only", default="", help="run cases whose id contains this text")
    parser.add_argument("--repeat", type=int, default=1, help="run each case this many times")
    parser.add_argument("--show", action="store_true", help="print the calls and answer of every case")
    parser.add_argument("--save", type=Path, help="write all events to this JSON file")
    options = parser.parse_args()
    key = "" if options.provider in LOCAL else os.environ.get("CHROMIX_EVAL_KEY", "")
    model = ModelClient(options.provider, options.model, key)

    rows = []
    # One language at a time, so a local model can reuse the prompt it has already read.
    for case in sorted(DATA["cases"], key=lambda case: case["id"].endswith("-zh")):
        if options.only not in case["id"]:
            continue
        for _ in range(options.repeat):
            row = await run_case(case, model)
            rows.append(row)
            failed = [check for check in CHECKS if not row[check]]
            print(f"{'pass' if row['passed'] else 'FAIL'}  {row['id']:<22}{row['seconds']:>6.1f}s  {', '.join(failed)}", flush=True)
            if options.show or failed:
                print(describe(row), flush=True)
    if not rows:
        raise SystemExit("No case matches --only.")

    groups = defaultdict(Counter)
    for row in rows:
        for group in ("all", "Chinese" if row["id"].endswith("-zh") else "English"):
            groups[group].update(total=1, **{check: int(row[check]) for check in ("passed", *CHECKS)})
    print()
    for group, counts in groups.items():
        print(f"{group:<9}" + "   ".join(f"{check} {counts[check]}/{counts['total']}" for check in ("passed", *CHECKS)))
    print(f"median time {sorted(row['seconds'] for row in rows)[len(rows) // 2]:.1f}s")
    print(f"sentences withheld {sum(event.get('withheld', 0) for row in rows for event in row['events'])}")
    if options.save:
        options.save.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
