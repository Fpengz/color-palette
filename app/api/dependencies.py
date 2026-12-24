from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.agent.model_client import ModelClient, ModelUnavailable


def _model(request: Request) -> ModelClient:
    headers = request.headers
    try:
        return ModelClient(
            provider=headers.get("x-chromix-provider", "ollama"),
            model=headers.get("x-chromix-model", "qwen3:8b"),
            key=headers.get("x-chromix-key", ""),
            tools=headers.get("x-chromix-tools") != "off",
        )
    except ModelUnavailable as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code}) from exc


SelectedModel = Annotated[ModelClient, Depends(_model)]
