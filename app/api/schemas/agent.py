from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.agent.tools import Action
from app.agent.workspace import Workspace
from app.api.schemas.lab import LabComparison, LabReading


class LabTurn(BaseModel):
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    answer: str = Field(min_length=1, max_length=3000)


class TrialNotes(BaseModel):
    locale: Literal["en", "zh"]
    notes: list[Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]] = Field(
        min_length=1, max_length=8
    )


RunId = Annotated[str, Field(pattern=r"^[0-9a-fA-F-]{8,64}$")]
RunText = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"\S")]


class RunTurn(BaseModel):
    question: RunText
    answer: str = Field(default="", max_length=6000)
    facts: str = Field(default="", max_length=3000)


class RunRequest(BaseModel):
    run_id: RunId
    locale: Literal["en", "zh"]
    question: RunText
    style: str = Field(default="", max_length=800)
    history: list[RunTurn] = Field(default_factory=list, max_length=12)
    workspace: Workspace = Field(default_factory=Workspace)


class RunMessage(BaseModel):
    text: RunText


class LabChatRequest(LabComparison):
    workspace: str = Field(default="", max_length=3000)
    system_prompt: str = Field(default="", max_length=800)
    memory: str = Field(default="", max_length=800)
    experience: str = Field(default="", max_length=1200)
    locale: Literal["en", "zh"]
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    history: list[LabTurn] = Field(default_factory=list, max_length=3)
    previous: LabReading | None = None
    action: Action | None = None
