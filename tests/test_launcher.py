import logging
import sqlite3

import httpx
import pytest

from app import __main__ as launcher
from app.agent import model_client
from app.logs import start_logging
from app.records import store


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMIX_DATA", str(tmp_path))
    return tmp_path


def installed(*names):
    async def models():
        return list(names)
    return models


def test_check_passes_when_every_part_works(folder, monkeypatch, capsys):
    monkeypatch.setattr(model_client, "installed_models", installed("qwen3:8b"))
    assert launcher.check()
    assert "PROBLEM" not in capsys.readouterr().out


def test_check_says_how_to_fix_the_model(folder, monkeypatch, capsys):
    monkeypatch.setattr(model_client, "installed_models", installed("other"))
    assert not launcher.check()
    assert "ollama pull qwen3:8b" in capsys.readouterr().out

    async def offline():
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(model_client, "installed_models", offline)
    assert not launcher.check()
    assert "Ollama is not running" in capsys.readouterr().out


def test_a_damaged_records_file_is_reported(folder):
    store.check()
    (folder / "chromix.db").write_bytes(b"not a database" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        store.check()


@pytest.fixture
def restore_logging():
    root, handlers, level = logging.getLogger(), logging.getLogger().handlers[:], logging.getLogger().level
    yield
    for handler in root.handlers:
        if handler not in handlers:
            handler.close()
    root.handlers[:] = handlers
    root.setLevel(level)


def test_the_log_falls_back_to_the_terminal(tmp_path, restore_logging):
    assert start_logging(tmp_path / "logs") == tmp_path / "logs" / "chromix.log"
    (tmp_path / "file").write_text("")
    assert start_logging(tmp_path / "file" / "logs") is None
