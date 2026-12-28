"""Start an installed Chromix and check that it works: python check.py <command> [arguments]"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import Request, urlopen

PORT = 8791
ADDRESS = f"http://127.0.0.1:{PORT}"
MATERIALS = [
    {"name": "Resin", "color": "#EFE9DB", "available_kg": 10, "strength": 1, "cost_per_kg": 1, "resin": True},
    {"name": "Red", "color": "#D92F26", "available_kg": 10, "strength": 10, "cost_per_kg": 7, "resin": False},
]


def ask(path: str, body: dict | None = None) -> tuple[str, bytes]:
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(ADDRESS + path, data, {"Content-Type": "application/json"}), timeout=60) as response:
        return response.headers.get_content_type(), response.read()


def wait_until_ready(server: subprocess.Popen) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise SystemExit(f"Chromix stopped with code {server.returncode}")
        try:
            ask("/api/health")
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit("Chromix did not start in 90 seconds")


def check(folder: Path) -> None:
    for path, kind in (("/", "text/html"), ("/records", "text/html"), ("/static/app.js", "text/javascript"),
                       ("/static/records.js", "text/javascript"), ("/static/agent.css", "text/css")):
        assert ask(path)[0] == kind, f"{path} was sent as {ask(path)[0]}"
    recipe = json.loads(ask("/api/mix", {"target": "#EE4C3A", "batch_kg": 1, "ingredients": MATERIALS})[1])
    assert recipe["recipe"] and recipe["telemetry"]["runtime_mode"] == "process_pool", recipe["telemetry"]
    job = {"code": "检查-1", "tolerance": 1, "target": {"lab": [52, 0, -1]}}
    ask("/api/records/jobs", job)
    [saved] = json.loads(ask("/api/records/jobs")[1])["jobs"]
    assert saved["code"] == job["code"] and (folder / "chromix.db").exists()


def stop(server: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(server.pid)], check=True, stdout=subprocess.DEVNULL)
    else:
        server.terminate()
    server.wait(30)


if __name__ == "__main__":
    # Windows can hold the database for a moment after the server stops.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name) / "记录 folder"
        started = time.monotonic()
        server = subprocess.Popen(
            [*sys.argv[1:], "--no-browser", "--port", str(PORT)], stdin=subprocess.DEVNULL,
            env={**os.environ, "CHROMIX_DATA": str(folder)},
        )
        try:
            wait_until_ready(server)
            print(f"Started in {time.monotonic() - started:.1f} seconds")
            check(folder)
        finally:
            if server.poll() is None:
                stop(server)
    print("Pages, a recipe and a saved record all work")
