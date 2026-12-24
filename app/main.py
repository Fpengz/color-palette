from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import agent, extraction, formulation, lab, models

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="Chromix API",
    version="0.1.0",
    description="Image color intelligence and constrained material formulation prototype.",
)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
for module in (lab, models, agent, extraction, formulation):
    app.include_router(module.router)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "chromix"}
