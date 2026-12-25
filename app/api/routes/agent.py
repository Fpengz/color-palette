from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.agent.loop import run_agent
from app.agent.model_client import ModelUnavailable
from app.agent.runs import runs
from app.agent.service import ask_operator_assistant, summarize_trial
from app.agent.toolbox import TOOLS, Session
from app.api.dependencies import SelectedModel
from app.api.schemas.agent import LabChatRequest, RunId, RunMessage, RunRequest, TrialNotes

router = APIRouter()
logger = logging.getLogger("chromix.agent")


@contextmanager
def _model_errors() -> Iterator[None]:
    """Report an unavailable model by code only, never the provider's response."""
    try:
        yield
    except ModelUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": exc.code}) from exc


@router.post("/api/agent/runs")
async def start_run(request: RunRequest, model: SelectedModel) -> StreamingResponse:
    """Stream one assistant run as JSON lines. Closing the connection stops it."""
    run_id = request.run_id

    async def events() -> AsyncIterator[str]:
        started, tools, ending = time.monotonic(), [], "stopped"
        # Open here, not above, so a client that leaves early cannot strand the run.
        if not runs.open(run_id):
            yield json.dumps({"type": "error", "code": "model_unavailable"}) + "\n"
            return
        try:
            yield json.dumps({"type": "start"}) + "\n"
            async for event in run_agent(
                request.question, [turn.model_dump() for turn in request.history],
                Session(request.workspace), model, locale=request.locale, style=request.style.strip(),
                take_messages=lambda: runs.take(run_id), finish=lambda: runs.finish(run_id),
            ):
                match event["type"]:
                    case "tool_done":
                        tools.append(event["name"])
                    case "tool_error":
                        # A name the model made up could hold anything, so do not log it.
                        name = event["name"] if event["name"] in TOOLS else "unknown"
                        tools.append(f"{name}={event['code']}")
                    case "error":
                        ending = event["code"]
                    case "done":
                        ending = f"done complete={event['complete']} withheld={event['withheld']}"
                yield json.dumps(event, ensure_ascii=False) + "\n"
        except Exception:
            ending = "run_failed"
            logger.exception("Run %s failed", run_id[:8])
            yield json.dumps({"type": "error", "code": "run_failed"}) + "\n"
        finally:
            runs.close(run_id)
            # Only codes and timings. The conversation stays out of the log.
            logger.info(
                "run=%s provider=%s model=%s seconds=%.1f tools=%s end=%s", run_id[:8], model.provider, model.model,
                time.monotonic() - started, ",".join(tools) or "-", ending,
            )

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.post("/api/agent/runs/{run_id}/messages", status_code=202)
async def send_to_run(run_id: RunId, message: RunMessage) -> dict[str, bool]:
    if not runs.send(run_id, message.text):
        raise HTTPException(status_code=409, detail={"code": "run_ended"})
    return {"accepted": True}


@router.post("/api/lab/summary")
async def trial_summary(request: TrialNotes, model: SelectedModel) -> dict[str, str]:
    with _model_errors():
        return {"draft": await summarize_trial(request.notes, request.locale, model)}


@router.post("/api/lab/chat")
async def lab_chat(request: LabChatRequest, model: SelectedModel) -> dict:
    messages = []
    for turn in request.history:
        messages.append({"role": "user", "content": turn.question})
        messages.append({"role": "assistant", "content": turn.answer})
    messages.append({"role": "user", "content": request.question})
    with _model_errors():
        return await ask_operator_assistant(
            request.target, request.measured, request.locale, messages,
            system_prompt=request.system_prompt.strip(),
            memory=request.memory.strip() + ("\nWorkspace: " + request.workspace if request.workspace else ""),
            experience=request.experience.strip(),
            previous=request.previous, action=request.action, model=model,
        )
