"""Admission control and worker-process dispatch for the formulation endpoint."""

from __future__ import annotations

import os
import pickle
import signal
import subprocess
import sys
import time

import anyio
import pytest
from fastapi.testclient import TestClient

from app import main
from app.color import parse_hex
from app.color.extraction import ImageAnalysisError
from app.errors import CodedError
from app.formulation import DigitalFormulationRequest, Ingredient, RecipeConstraints, optimize_recipe
from app.formulation.runtime import (
    FORMULATION_SLOTS,
    FormulationRuntime,
    FormulationTimeout,
    formulation_runtime,
)

client = TestClient(main.app)

REQUEST = {
    "target": "#EE4C3A",
    "batch_kg": 10,
    "ingredients": [
        {"name": "Resin", "color": "#EFE9DB", "available_kg": 10, "resin": True},
        {"name": "Red", "color": "#D92F26", "available_kg": 10, "strength": 10},
    ],
}


def test_formulation_concurrency_is_bounded() -> None:
    assert 1 <= FORMULATION_SLOTS <= 8
    assert formulation_runtime.queue_limit >= formulation_runtime.slots


def test_saturated_queue_sheds_load_instead_of_piling_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """Past the queue limit the API rejects rather than accepting unbounded work."""
    monkeypatch.setattr(formulation_runtime, "queue_limit", 0)

    response = client.post("/api/mix", json=REQUEST)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    detail = response.json()["detail"]
    assert detail["code"] == "formulation_busy"
    assert detail["reason_code"] == "formulation_busy"
    assert detail["telemetry"]["outcome"] == "error"


def test_waiting_counter_is_released_after_a_request() -> None:
    before = formulation_runtime.waiting

    assert client.post("/api/mix", json=REQUEST).status_code == 200
    telemetry = client.post("/api/mix", json=REQUEST).json()["telemetry"]
    assert telemetry["runtime_mode"] in {"process_pool", "thread_fallback", "not_started"}
    assert client.post("/api/mix", json={**REQUEST, "batch_kg": 1_000_000}).status_code == 400

    # A leak here would eventually wedge the endpoint at a permanent 503.
    assert formulation_runtime.waiting == before


@pytest.mark.parametrize(
    "error",
    [
        CodedError("boom", code="insufficient_inventory", available_kg=248.0, batch_kg=500.0),
        ImageAnalysisError("bad image", code="undecodable_image"),
    ],
)
def test_coded_errors_survive_pickling(error: CodedError) -> None:
    """Solving in a worker process pickles exceptions back to the request.

    Default exception reduction replays ``cls(*args)`` and would drop the code
    the interface localizes on.
    """
    restored = pickle.loads(pickle.dumps(error))

    assert type(restored) is type(error)
    assert str(restored) == str(error)
    assert restored.code == error.code
    assert restored.params == error.params


def test_solver_arguments_and_result_are_picklable() -> None:
    """Everything crossing the process boundary must serialize."""
    ingredients = [
        Ingredient("Resin", parse_hex("#EFE9DB"), 10),
        Ingredient("Red", parse_hex("#D92F26"), 10, 7.1, 10),
    ]
    constraints = RecipeConstraints(minimum_dose_kg=0.1, scale_increment_kg=0.1)

    assert pickle.loads(pickle.dumps(ingredients)) == ingredients
    assert pickle.loads(pickle.dumps(constraints)) == constraints
    result = optimize_recipe("#AA4444", 1, ingredients, constraints)
    assert pickle.loads(pickle.dumps(result))["delta_e"] == result["delta_e"]


def test_formulation_falls_back_when_no_worker_process_is_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sandboxes that forbid subprocesses must still serve requests."""
    monkeypatch.setattr(formulation_runtime, "_pool", None)
    monkeypatch.setattr(formulation_runtime, "_pool_unavailable", True)

    response = client.post("/api/mix", json=REQUEST)

    assert response.status_code == 200
    assert response.json()["delta_e"] >= 0


SERVER = """
import os
from app.formulation.runtime import FormulationRuntime
if __name__ == "__main__":
    pool = FormulationRuntime(slots=2)._pool_or_none()
    print(*{pool.submit(os.getpid).result() for _ in range(2)}, flush=True)
    input()
"""


@pytest.mark.skipif(sys.platform == "win32", reason="uses SIGKILL")
def test_workers_stop_when_the_server_is_killed(tmp_path) -> None:
    """A crashed server must not leave workers holding memory until the next reboot."""
    script = tmp_path / "server.py"
    script.write_text(SERVER, encoding="utf-8")
    server = subprocess.Popen(
        [sys.executable, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": os.getcwd()},
    )
    workers = [int(pid) for pid in server.stdout.readline().split()]
    server.send_signal(signal.SIGKILL)
    server.communicate()
    assert workers
    deadline = time.monotonic() + 10
    while workers and time.monotonic() < deadline:
        time.sleep(0.05)
        workers = [pid for pid in workers if _is_alive(pid)]
    assert not workers


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_formulation_runtime_times_out_and_releases_admission(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = FormulationRuntime(slots=1, queue_limit=1, timeout_seconds=0.01)

    async def delayed_run(request: object) -> object:
        await anyio.sleep(0.05)
        return request

    monkeypatch.setattr(runtime, "_run", delayed_run)

    with pytest.raises(FormulationTimeout, match="time limit"):
        anyio.run(
            runtime.solve,
            DigitalFormulationRequest("#123456", 1, ()),
        )
    assert runtime.waiting == 0


@pytest.mark.skipif(sys.platform == "win32", reason="reads process ids with POSIX signals")
def test_a_solve_that_runs_too_long_is_stopped_with_its_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = FormulationRuntime(slots=1, timeout_seconds=0.2)
    pool = runtime._pool_or_none()
    worker = pool.submit(os.getpid).result()
    pool.submit(time.sleep, 60)

    async def solve_behind_a_stuck_worker() -> None:
        await runtime.solve(DigitalFormulationRequest("#123456", 1, ()))

    with pytest.raises(FormulationTimeout):
        anyio.run(solve_behind_a_stuck_worker)
    deadline = time.monotonic() + 5
    while _is_alive(worker) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _is_alive(worker)
    runtime.shutdown()
