"""Start Chromix on this computer and open the shade records."""

from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import httpx
import uvicorn


def _is_running(address: str) -> bool:
    try:
        response = httpx.get(address + "/api/health", timeout=1, trust_env=False)
        return response.json().get("service") == "chromix"
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def _open_when_ready(address: str) -> None:
    for _ in range(120):
        if _is_running(address):
            webbrowser.open(address + "/records")
            return
        time.sleep(0.25)


def main() -> None:
    parser = argparse.ArgumentParser(prog="chromix", description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    options = parser.parse_args()
    address = f"http://127.0.0.1:{options.port}"
    if _is_running(address):
        print(f"Chromix is already running at {address}/records")
        if not options.no_browser:
            webbrowser.open(address + "/records")
        return
    if not options.no_browser:
        threading.Thread(target=_open_when_ready, args=(address,), daemon=True).start()
    from app.main import app
    from app.records.store import database_path

    print(f"Chromix: {address}/records\nRecords file: {database_path()}\nPress Ctrl+C to stop.")
    uvicorn.run(app, host="127.0.0.1", port=options.port, log_level="warning")


if __name__ == "__main__":
    main()
