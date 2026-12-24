"""Tie every number the model uses to the operator, the workspace or a tool result.

The model may choose a tool and its inputs, but it may not invent a color, a mass
or a reading. Text it writes is held to the same rule for doses and setpoints.
"""

from __future__ import annotations

import math
import re
import unicodedata

HEX = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")
# A dash after a digit is a range, not a minus sign.
_NUMBER = r"(?:(?<!\d)[+-])?(?:\d+(?:\.\d+)?|\.\d+)"
# Digits in these names are not values.
_NAMES = re.compile(r"CIEDE\s*2000|(?:Δ|delta\s*)E\s*(?:00|2000|76|94)?|\bD(?:50|65)\b|\bCIE\s*\d+\b", re.IGNORECASE)
_UNITS = {
    "kg": 1.0, "kgs": 1.0, "kilo": 1.0, "kilos": 1.0, "kilogram": 1.0, "kilograms": 1.0, "公斤": 1.0, "千克": 1.0,
    "g": 1e-3, "gram": 1e-3, "grams": 1e-3, "克": 1e-3, "mg": 1e-6, "毫克": 1e-6,
    "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237, "磅": 0.45359237,
    "tonne": 1000.0, "tonnes": 1000.0, "吨": 1000.0, "斤": 0.5,
}
_WORDS = {
    "half a": 0.5, "a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "半": 0.5, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_UNIT = "|".join(
    re.escape(unit) + (r"(?![A-Za-z])" if unit.isascii() else "") for unit in sorted(_UNITS, key=len, reverse=True)
)
_MASS = re.compile(rf"({_NUMBER})\s*-?\s*({_UNIT})", re.IGNORECASE)
_WORD_MASS = re.compile(
    rf"(?:(?<![\w-])({'|'.join(w for w in _WORDS if w.isascii())})\s+|(?<![一二两三四五六七八九十百千])({'|'.join(w for w in _WORDS if not w.isascii())})\s*)({_UNIT})",
    re.IGNORECASE,
)
_SCALING = re.compile(r"\b(?:double|twice|half|halve)\b|加倍|翻倍|两倍|一半|减半", re.IGNORECASE)
_PERCENT = re.compile(rf"({_NUMBER})\s*%")
_SETPOINT = re.compile(rf"({_NUMBER})\s*(?:°\s*[CF]|℃|℉|rpm\b|phr\b|转/分)", re.IGNORECASE)
_DOSING = re.compile(
    r"\b(?:add|adding|reduc\w*|increas\w*|decreas\w*|dos\w+|load\w*|pigment\w*|masterbatch|recipe|by weight)\b"
    r"|添加|加入|增加|减少|降低|提高|用量|比例|色粉|色母|颜料|配方",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    # Join thousands separators only before a unit, so "60,000,2" stays a list.
    text = re.sub(rf"\d{{1,3}}(?:,\d{{3}})+(?=(?:\.\d+)?\s*(?:{_UNIT}))", lambda m: m[0].replace(",", ""), text)
    return _NAMES.sub(" ", text)


def numbers(text: str) -> list[float]:
    """Return the values in ``text``, skipping hex colors and metric names."""
    return [float(value) for value in re.findall(rf"(?<![\d.]){_NUMBER}", HEX.sub(" ", _clean(text)))]


def masses(text: str) -> list[float]:
    """Return every mass in ``text`` in kilograms, including simple number words."""
    text = HEX.sub(" ", _clean(text))
    found = [float(value) * _UNITS[unit.lower()] for value, unit in _MASS.findall(text)]
    for latin, chinese, unit in _WORD_MASS.findall(text):
        found.append(_WORDS[(latin or chinese).lower()] * _UNITS[unit.lower()])
    return found


def _rounds_to(written: str, value: float) -> bool:
    """Accept a value shortened for reading, such as 2.46 for 2.4631."""
    digits = len(written.partition(".")[2])
    return math.isclose(abs(float(written)), round(abs(value), digits), abs_tol=1e-9)


class Evidence:
    """What the operator said and what the tools returned in this conversation."""

    def __init__(self) -> None:
        self.colors: set[str] = set()
        self.kilograms: list[float] = []
        self.percentages: list[float] = []
        self.values: list[list[float]] = []
        self.results: list[float] = []
        self.scaling = False

    def add_result(self, text: str) -> None:
        """Remember a tool result's values, which a table may repeat without units."""
        self.results.extend(numbers(text))

    def add_text(self, text: str, *, operator: bool = False) -> None:
        self.colors.update(color.upper() for color in HEX.findall(text))
        self.kilograms.extend(masses(text))
        self.percentages.extend(float(value) for value in _PERCENT.findall(_clean(text)))
        self.values.append(numbers(text))
        self.scaling = self.scaling or (operator and bool(_SCALING.search(text)))

    def add_facts(self, text: str) -> None:
        """Read earlier tool results, which name their masses and shares by key."""
        self.add_text(text)
        self.kilograms.extend(float(value) for value in re.findall(rf'"(?:mass|batch)_kg": ({_NUMBER})', text))
        self.percentages.extend(float(value) for value in re.findall(rf'"percentage": ({_NUMBER})', text))

    def add_color(self, color: str) -> None:
        self.colors.add(color.upper())

    def add_reading(self, lab: tuple[float, ...]) -> None:
        self.values.append(list(lab))

    def has_mass(self, kilograms: float) -> bool:
        factors = (1.0, 2.0, 0.5) if self.scaling else (1.0,)
        return any(math.isclose(kilograms, known * f, rel_tol=1e-6) for known in self.kilograms for f in factors)

    def has_reading(self, lab: tuple[float, ...]) -> bool:
        """Require the three values together and in order, as the operator gave them."""
        size = len(lab)
        return any(
            all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(lab, row[start:start + size], strict=True))
            for row in self.values for start in range(len(row) - size + 1)
        )

    def supports(self, sentence: str) -> bool:
        """Reject a sentence that states a dose or setpoint nobody supplied."""
        # Formatting must not separate a value from its unit, as in "**3** kg".
        text = HEX.sub(" ", _clean(re.sub(r"[*`]+|__+", "", sentence)))
        if text.lstrip().startswith("|"):
            return self._supports_row(text)
        for written, unit in _MASS.findall(text):
            if not any(_rounds_to(written, known / _UNITS[unit.lower()]) for known in self.kilograms):
                return False
        if _DOSING.search(text):
            for written in _PERCENT.findall(text):
                if not any(_rounds_to(written, known) for known in self.percentages):
                    return False
        known_values = [value for row in self.values for value in row]
        return all(any(_rounds_to(written, value) for value in known_values) for written in _SETPOINT.findall(text))


    def _supports_row(self, row: str) -> bool:
        """Check every value in a table row, because its unit may be in the heading."""
        known = [*self.results, *self.percentages, *(v for values in self.values for v in values)]
        known += [mass * factor for mass in self.kilograms for factor in (1, 1000)]
        written = re.findall(rf"(?<![\w.]){_NUMBER}", row.split("|", 2)[-1])
        return all(any(_rounds_to(value, item) for item in known) for value in written)


class GroundedText:
    """Release streamed text a sentence at a time, dropping unsupported doses."""

    _END = re.compile(r"[。！？!?\n]+|[.](?=\s)")

    def __init__(self, evidence: Evidence) -> None:
        self._evidence = evidence
        self._pending = ""
        self.withheld = 0

    def feed(self, delta: str) -> str:
        self._pending += delta
        released = ""
        while match := self._END.search(self._pending):
            sentence, self._pending = self._pending[:match.end()], self._pending[match.end():]
            released += self._checked(sentence)
        return released

    def finish(self) -> str:
        sentence, self._pending = self._pending, ""
        return self._checked(sentence)

    def _checked(self, sentence: str) -> str:
        if self._evidence.supports(sentence):
            return sentence
        self.withheld += 1
        return ""
