from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.agent.tools import Action
from app.api.schemas.lab import LabComparison, LabReading


class LabTurn(BaseModel):
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    answer: str = Field(min_length=1, max_length=3000)


class TrialNotes(BaseModel):
    locale: Literal["en", "zh"]
    notes: list[Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]] = Field(
        min_length=1, max_length=8
    )


class WorkspaceRequest(BaseModel):
    workspace: str = Field(default="", max_length=3000)
    system_prompt: str = Field(default="", max_length=800)
    memory: str = Field(default="", max_length=800)
    experience: str = Field(default="", max_length=1200)
    locale: Literal["en", "zh"]
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    history: list[LabTurn] = Field(default_factory=list, max_length=3)


class LabChatRequest(WorkspaceRequest, LabComparison):
    previous: LabReading | None = None
    action: Action | None = None
