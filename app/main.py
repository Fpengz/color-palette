from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.protection import LocalOnly
from app.api.routes import agent, extraction, formulation, lab, models, records
from app.formulation.runtime import formulation_runtime

BASE_DIR = Path(__file__).resolve().parent

# Windows lets other programs change these types. A script sent as plain text would not run.
for suffix, media_type in ((".js", "text/javascript"), (".css", "text/css"), (".woff2", "font/woff2")):
    mimetypes.add_type(media_type, suffix)

app = FastAPI(
    title="Chromix API",
    version="0.1.0",
    description="Shade records, color difference and uncalibrated digital formulation.",
)
app.add_middleware(LocalOnly)
# Records have no login, so refuse other host names. This stops a website from
# reaching them by pointing its own domain at this computer.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
for module in (lab, models, agent, extraction, formulation, records):
    app.include_router(module.router)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/records", include_in_schema=False)
def shade_records() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "records.html")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "chromix", "formulation": formulation_runtime.snapshot()}
