"""Check the bilingual interface against the codes emitted by the server."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {
    locale: json.loads((ROOT / "frontend/src/i18n" / f"{locale}.json").read_text(encoding="utf-8"))
    for locale in ("en", "zh")
}


def _messages() -> dict[str, list[set[str]]]:
    """Collect parameters at every call site, including single-line suggestions."""
    messages = {}
    for path in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            keywords = {kw.arg: kw.value for kw in call.keywords}
            if isinstance(call.func, ast.Name) and call.func.id in ("CodedError", "ImageAnalysisError"):
                prefix = "error"
                code = keywords.get("code")
            elif (
                isinstance(call.func, ast.Name) and call.func.id == "add"
                and len(call.args) >= 2 and isinstance(call.args[0], ast.Name)
                and call.args[0].id in ("reasons", "suggestions")
            ):
                prefix = call.args[0].id.removesuffix("s")
                code = call.args[1]
            else:
                continue
            if isinstance(code, ast.Constant):
                messages.setdefault(f"{prefix}_{code.value}", []).append(set(keywords))
    return messages


MESSAGES = _messages()


def test_both_locales_define_the_same_keys() -> None:
    assert LOCALES["en"].keys() == LOCALES["zh"].keys()


def test_missing_record_information_is_translated() -> None:
    source = (ROOT / "app/records/results.py").read_text(encoding="utf-8")
    checks = source.split("checks = {")[1].split("}")[0]
    codes = set(re.findall(r'^        "(\w+)": ', checks, re.MULTILINE))
    assert len(codes) == 13
    for translations in LOCALES.values():
        assert {f"missing_{code}" for code in codes} <= translations.keys()


def test_every_raised_error_code_is_translated() -> None:
    errors = {key for key in MESSAGES if key.startswith("error_")}
    assert errors
    for translations in LOCALES.values():
        assert errors <= translations.keys()


@pytest.mark.parametrize("locale", LOCALES)
def test_reachability_codes_are_translated(locale: str) -> None:
    for prefix in ("reason_", "suggestion_"):
        keys = {key for key in MESSAGES if key.startswith(prefix)}
        assert keys and keys <= LOCALES[locale].keys()


@pytest.mark.parametrize("locale", LOCALES)
def test_translation_placeholders_match_the_parameters_the_server_sends(locale: str) -> None:
    for key, sites in MESSAGES.items():
        required = set(re.findall(r"\{(\w+)\}", LOCALES[locale][key]))
        for supplied in sites:
            assert required <= supplied, f"{locale}/{key} missing {required - supplied}"


def test_every_run_failure_is_translated() -> None:
    codes = set()
    for name in ("agent/loop.py", "agent/model_client.py", "api/routes/agent.py"):
        source = (ROOT / "app" / name).read_text(encoding="utf-8")
        codes |= set(re.findall(r'"((?:model|run)_(?:unavailable|key|config|limit|offline|missing|timeout|context|interrupted|failed))"', source))
    assert {"model_offline", "model_timeout", "model_context", "run_failed"} <= codes
    # The interface shows its general message for this one.
    codes -= {"model_unavailable"}
    for translations in LOCALES.values():
        assert {f"error_{code}" for code in codes} <= translations.keys()
