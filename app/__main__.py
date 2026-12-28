"""Start Chromix on this computer and open the shade records."""

from __future__ import annotations

import argparse
import asyncio
import sqlite3
import threading
import time
import webbrowser

import httpx
import uvicorn

from app.errors import CodedError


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


def check() -> bool:
    """Try each part Chromix needs and say how to fix what is missing."""
    from app.agent.model_client import ModelClient, installed_models
    from app.color import parse_hex
    from app.formulation import DigitalFormulationRequest, Ingredient, RecipeConstraints
    from app.formulation.runtime import formulation_runtime
    from app.records import store

    def records() -> str:
        store.check()
        return str(store.database_path())

    def recipes() -> str:
        materials = (Ingredient("Resin", parse_hex("#EFE9DB"), 10), Ingredient("Red", parse_hex("#D92F26"), 10, strength=10))
        asyncio.run(formulation_runtime.solve(DigitalFormulationRequest("#EE4C3A", 1, materials, RecipeConstraints())))
        return "digital estimates work"

    def assistant() -> str:
        model = ModelClient().model
        try:
            installed = asyncio.run(installed_models())
        except httpx.HTTPError as exc:
            raise RuntimeError("Ollama is not running. Start it, or choose a cloud model in Settings.") from exc
        if model not in installed:
            raise RuntimeError(f"{model} is not installed. Run: ollama pull {model}")
        return f"{model} is installed"

    ready = True
    for name, part in (("Records", records), ("Recipes", recipes), ("Assistant", assistant)):
        try:
            print(f"ok       {name}: {part()}")
        except (CodedError, sqlite3.Error, OSError, RuntimeError, ValueError, KeyError) as exc:
            ready = False
            print(f"PROBLEM  {name}: {exc}")
    return ready


def main() -> None:
    parser = argparse.ArgumentParser(prog="chromix", description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    parser.add_argument("--check", action="store_true", help="test the records file, recipes and local model, then exit")
    options = parser.parse_args()
    if options.check:
        raise SystemExit(0 if check() else 1)
    address = f"http://127.0.0.1:{options.port}"
    if _is_running(address):
        print(f"Chromix is already running at {address}/records")
        if not options.no_browser:
            webbrowser.open(address + "/records")
        return
    if not options.no_browser:
        threading.Thread(target=_open_when_ready, args=(address,), daemon=True).start()
    from app.logs import start_logging
    from app.main import app
    from app.records.store import database_path

    log = start_logging(database_path().parent / "logs")
    print(f"Chromix: {address}/records\nRecords file: {database_path()}\nLog: {log or 'terminal only'}\nPress Ctrl+C or close this window to stop.")
    # An answer still streaming must not keep the program from closing.
    uvicorn.run(
        app, host="127.0.0.1", port=options.port, log_config=None, log_level="warning", access_log=False,
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    main()
