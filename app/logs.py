"""Diagnostics on this computer. Log codes, counts and timings, never what people wrote or measured."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def start_logging(folder: Path) -> Path | None:
    """Write to ``folder``, or only to the terminal when the folder cannot be used."""
    terminal = logging.StreamHandler()
    terminal.setLevel(logging.WARNING)
    handlers: list[logging.Handler] = [terminal]
    path = folder / "chromix.log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding="utf-8"))
    except OSError:
        path = None
    logging.basicConfig(
        level=logging.WARNING, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s %(message)s", force=True,
    )
    logging.getLogger("chromix").setLevel(logging.INFO)
    return path
