from __future__ import annotations

import time


def failure_detail(
    code: str,
    message: str,
    started: float,
    reason_code: str | None = None,
    reason_params: dict | None = None,
) -> dict:
    detail = {
        "code": code,
        "message": message,
        "telemetry": {
            "outcome": "error",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        },
    }
    # A coded cause lets the interface show the failure in the user's language
    # instead of echoing the English message.
    if reason_code:
        detail["reason_code"] = reason_code
        detail["reason_params"] = reason_params or {}
    return detail
