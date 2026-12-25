from __future__ import annotations

import time
from typing import Literal

import httpx
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app import vision
from app.agent.model_client import ModelUnavailable
from app.api.errors import failure_detail
from app.calibration.contracts import TargetMeasurement
from app.color.extraction import MAX_UPLOAD_BYTES, ImageAnalysisError, extract_palette

router = APIRouter()


async def _read_upload_with_limit(file: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    chunk_size = 1024 * 1024
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise ImageAnalysisError("Image is larger than the 12 MB limit", code="upload_too_large")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/api/target/validate")
def validate_target(target: TargetMeasurement) -> dict:
    return {
        "status": "accepted",
        "source": target.source,
        "calibration_status": "uncalibrated" if target.source == "hex" else "pending",
        "calibration_reason_code": "digital_target_only" if target.source == "hex" else "calibration_unconfigured",
        "target": target.model_dump(mode="json"),
        "disclaimer": "Target metadata is validated; production use still requires a validated material calibration.",
    }


@router.post("/api/vision")
async def image_embedding(
    file: UploadFile = File(...),
    caption_model: str = Form(default="", max_length=160, pattern=r"^[a-zA-Z0-9_./:+-]*$"),
    locale: Literal["en", "zh"] = Form(default="en"),
) -> dict:
    started = time.perf_counter()
    try:
        data = await _read_upload_with_limit(file)
        vector, preview = await run_in_threadpool(vision.describe, data, bool(caption_model))
    except ImageAnalysisError as exc:
        raise HTTPException(
            status_code=400,
            detail=failure_detail("image_analysis_failed", str(exc), started, exc.code, exc.params),
        ) from exc
    except (ModelUnavailable, httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail={"code": "model_unavailable"}) from exc
    label = await vision.product_caption(preview, caption_model, locale)
    return {"version": vision.VERSION, "vector": vector, "caption": label}


@router.post("/api/extract")
async def extract(
    file: UploadFile = File(...),
    colors: int = Form(default=5, ge=1, le=8),
    roi_x: int | None = Form(default=None, ge=0),
    roi_y: int | None = Form(default=None, ge=0),
    roi_width: int | None = Form(default=None, gt=0),
    roi_height: int | None = Form(default=None, gt=0),
) -> dict:
    started = time.perf_counter()
    roi_values = (roi_x, roi_y, roi_width, roi_height)
    if any(value is not None for value in roi_values) and not all(value is not None for value in roi_values):
        raise HTTPException(
            status_code=422,
            detail=failure_detail(
                "invalid_roi", "ROI requires x, y, width, and height", started, "roi_incomplete"
            ),
        )
    roi = tuple(value for value in roi_values if value is not None)
    try:
        data = await _read_upload_with_limit(file)
        result = await run_in_threadpool(extract_palette, data, colors, roi=roi or None)
        result["telemetry"] = {
            "outcome": "success",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }
        return result
    except ImageAnalysisError as exc:
        raise HTTPException(
            status_code=400,
            detail=failure_detail(
                "image_analysis_failed", str(exc), started, exc.code, exc.params
            ),
        ) from exc
