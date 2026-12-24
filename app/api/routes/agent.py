from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException

from app.agent.model_client import ModelUnavailable
from app.agent.service import ask_operator_assistant, ask_workspace, summarize_trial
from app.api.dependencies import SelectedModel
from app.api.schemas.agent import LabChatRequest, TrialNotes, WorkspaceRequest

router = APIRouter()


@contextmanager
def _model_errors() -> Iterator[None]:
    """Report an unavailable model by code only, never the provider's response."""
    try:
        yield
    except ModelUnavailable as exc:
        raise HTTPException(status_code=503, detail={"code": exc.code}) from exc


@router.post("/api/lab/summary")
async def trial_summary(request: TrialNotes, model: SelectedModel) -> dict[str, str]:
    with _model_errors():
        return {"draft": await summarize_trial(request.notes, request.locale, model)}


def _messages(request: WorkspaceRequest) -> list[dict[str, str]]:
    messages = []
    for turn in request.history:
        messages.append({"role": "user", "content": turn.question})
        messages.append({"role": "assistant", "content": turn.answer})
    messages.append({"role": "user", "content": request.question})
    return messages


@router.post("/api/agent/chat")
async def workspace_chat(request: WorkspaceRequest, model: SelectedModel) -> dict:
    with _model_errors():
        return await ask_workspace(
            _messages(request), request.locale, request.system_prompt,
            request.memory, request.workspace, model,
        )


@router.post("/api/lab/chat")
async def lab_chat(request: LabChatRequest, model: SelectedModel) -> dict:
    messages = _messages(request)
    with _model_errors():
        return await ask_operator_assistant(
            request.target, request.measured, request.locale, messages,
            system_prompt=request.system_prompt.strip(),
            memory=request.memory.strip() + ("\nWorkspace: " + request.workspace if request.workspace else ""),
            experience=request.experience.strip(),
            previous=request.previous, action=request.action, model=model,
        )
