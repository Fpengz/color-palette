from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.routing import APIRoute

from app.api.errors import failure_detail
from app.api.schemas.records import SpectrumText
from app.errors import CodedError
from app.records import store
from app.records.export import job_csv
from app.records.models import Decision, JobInput, SampleInput
from app.records.spectra import parse_reflectance

STATUS = {
    "record_not_found": 404,
    "job_code_taken": 409,
    "job_locked": 409,
    "job_has_samples": 409,
    "sample_locked": 409,
}


class RecordRoute(APIRoute):
    """Report known record failures with a code the interface can translate."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            started = time.perf_counter()
            try:
                return await handler(request)
            except CodedError as exc:
                raise HTTPException(
                    STATUS.get(exc.code, 400),
                    failure_detail("records_failed", str(exc), started, exc.code, exc.params),
                ) from exc
            except (sqlite3.Error, OSError) as exc:
                message = "The records file could not be opened or saved"
                raise HTTPException(
                    503, failure_detail("records_failed", message, started, "records_unavailable")
                ) from exc

        return handle


router = APIRouter(prefix="/api/records", route_class=RecordRoute)


@router.get("/jobs")
def jobs() -> dict:
    return {"jobs": store.list_jobs()}


@router.post("/jobs", status_code=201)
def create_job(job: JobInput) -> dict:
    return store.create_job(job)


@router.get("/jobs/{job_id}")
def job(job_id: int) -> dict:
    return store.get_job(job_id)


@router.put("/jobs/{job_id}")
def update_job(job_id: int, job: JobInput) -> dict:
    return store.update_job(job_id, job)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: int) -> None:
    store.delete_job(job_id)


@router.post("/jobs/{job_id}/samples", status_code=201)
def add_sample(job_id: int, sample: SampleInput) -> dict:
    return store.add_sample(job_id, sample)


@router.put("/samples/{sample_id}")
def update_sample(sample_id: int, sample: SampleInput) -> dict:
    return store.update_sample(sample_id, sample)


@router.post("/samples/{sample_id}/finalize")
def finalize_sample(sample_id: int, decision: Decision) -> dict:
    return store.finalize_sample(sample_id, decision)


@router.post("/spectra/parse")
def parse_spectra(request: SpectrumText) -> dict:
    return {"readings": parse_reflectance(request.text, request.unit)}


def _download(content: bytes | str, media_type: str, name: str) -> Response:
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
        "Cache-Control": "no-store",
    })


@router.get("/jobs/{job_id}/export.csv")
def export_job(job_id: int, lang: Literal["en", "zh"] = "en") -> Response:
    job = store.get_job(job_id)
    return _download(job_csv(job, lang), "text/csv; charset=utf-8", f"{job['code']}.csv")


@router.get("/backup")
def backup() -> Response:
    name = f"chromix-{datetime.now():%Y%m%d-%H%M%S}.db"
    return _download(store.backup(), "application/vnd.sqlite3", name)
