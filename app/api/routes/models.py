from __future__ import annotations

import httpx
from fastapi import APIRouter

from app.agent.model_client import installed_models

router = APIRouter()


@router.get("/api/models/local")
async def local_models() -> dict:
    try:
        return {"models": await installed_models()}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return {"models": []}
