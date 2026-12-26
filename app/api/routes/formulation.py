from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException

from app.api.errors import failure_detail
from app.api.schemas.formulation import MixRequest
from app.formulation.runtime import (
    FORMULATION_SLOTS,
    FormulationBusy,
    FormulationTimeout,
    formulation_runtime,
)

router = APIRouter()


@router.post("/api/mix")
async def mix(request: MixRequest) -> dict:
    started = time.perf_counter()
    try:
        result = await formulation_runtime.solve(request.formulation())
        if not isinstance(result, dict):
            raise TypeError("The digital formulation returned an unexpected result")
        result["input_provenance"]["target_source"] = request.target_source
        result["constraints"] = request.constraints.model_dump()
        result["telemetry"] = {
            "outcome": "success",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "queue_slots": FORMULATION_SLOTS,
            "queue_depth": formulation_runtime.waiting,
            "runtime_mode": formulation_runtime.pool_state,
        }
        return result
    except FormulationBusy as exc:
        raise HTTPException(
            status_code=503,
            detail=failure_detail(
                "formulation_busy",
                str(exc),
                started,
                "formulation_busy",
                {"queued": exc.queued},
            ),
            headers={"Retry-After": "5"},
        ) from exc
    except FormulationTimeout as exc:
        raise HTTPException(
            status_code=503,
            detail=failure_detail(
                "formulation_timeout",
                str(exc),
                started,
                "formulation_timeout",
                {"timeout_seconds": formulation_runtime.timeout_seconds},
            ),
            headers={"Retry-After": "5"},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=failure_detail(
                "formulation_failed", str(exc), started, getattr(exc, "code", None), getattr(exc, "params", None)
            ),
        ) from exc
