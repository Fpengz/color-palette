from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException

from app.api.errors import failure_detail
from app.api.schemas.formulation import MixRequest
from app.color import parse_hex
from app.formulation import DigitalFormulationRequest, Ingredient, RecipeConstraints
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
    ingredients = [
        Ingredient(
            name=item.name,
            color=parse_hex(item.color),
            available_kg=item.available_kg,
            cost_per_kg=item.cost_per_kg,
            strength=item.strength,
        )
        for item in request.ingredients
    ]
    try:
        recipe_constraints = RecipeConstraints(
            minimum_dose_kg=request.constraints.minimum_dose_kg,
            scale_increment_kg=request.constraints.scale_increment_kg,
            locked_materials=tuple(request.constraints.locked_materials),
            mutually_exclusive=tuple(tuple(group) for group in request.constraints.mutually_exclusive),
            preferred_ingredient_count=request.constraints.preferred_ingredient_count,
            correction_recipe=tuple(request.constraints.correction_recipe.items()),
            color_tolerance_delta_e=request.constraints.color_tolerance_delta_e,
        )
        result = await formulation_runtime.solve(
            DigitalFormulationRequest(
                request.target,
                request.batch_kg,
                tuple(ingredients),
                recipe_constraints,
            )
        )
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
