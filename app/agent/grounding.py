"""Tie every number the model uses to the operator, the workspace or a tool result.

The model may choose a tool and its inputs, but it may not invent a color, a mass
or a reading. In the text it writes, a number about a material or a machine setting
must come from the operator or a recipe. A color difference is never a dose.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Iterable
from itertools import pairwise

from app.agent.amounts import (
    HEX, MARKER, NUMBER, READING, UNITS, Amount, Topic, amounts, clean, color_as_dose, masses, numbers, plain, topic_of,
)
from app.agent.swatches import APART, OURS, theirs_first

_SCALING = re.compile(r"\b(?:double|twice|half|halve)\b|加倍|翻倍|两倍|一半|减半", re.IGNORECASE)
# A material named only "Red" cannot be told apart from the color.
_COLOR_NAME = re.compile(
    r"(?:white|black|gr[ae]y|red|orange|yellow|green|blue|purple|violet|brown|pink)|[白黑灰红橙黄绿蓝紫棕粉]色?", re.IGNORECASE)


def _shortens(written: str, value: float) -> bool:
    """Accept a value shortened for reading, such as 2.46 for 2.4631, but not 3 for 2.6."""
    decimals = len(written.partition(".")[2])
    gap = abs(abs(float(written)) - abs(value))
    # Two decimals are how amounts are displayed. Anything shorter must stay within 5%.
    return gap <= 0.5 * 10**-decimals + 1e-9 and (decimals > 1 or gap <= 0.05 * abs(value) + 1e-9)


_DELTA_E = r"(?:(?:[Δ∆]|delta[\s-]?)E(?:\*?\s?(?:00|2000|76|ab))?(?!\d)|colou?r difference|色差)"
# "ΔE00 is 3.3", "ΔE00 从 3.31" and "off by 3.3 ΔE". Whole numbers are left to general explanations.
_DIFFERENCE = re.compile(
    rf"{_DELTA_E}\s*(?:values?|值)?[\s:：=(（]*(?:(?:is|was|of|at|about|around|only|from|now|为|是|约|大约|只有|从|由)\s*)*(\d+\.\d+)"
    rf"|(\d+\.\d+)\s*(?:units? of |个)?\s*{_DELTA_E}", re.IGNORECASE)
_GENERAL = re.compile(
    r"\b(?:less|more|greater|smaller) than\b|\b(?:below|above|under|over|between|usually|generally|typically|noticeable|"
    r"tolerance|threshold)\b|[<>≤≥]|小于|大于|低于|高于|超过|以上|以下|以内|之间|通常|一般|容差|公差|阈值", re.IGNORECASE)

_TARGET = re.compile(r"\b(?:target|standard|reference|master)\b|目标|标准|标样|参考", re.IGNORECASE)
_SAMPLE = re.compile(
    r"\b(?:sample|measured|plaque|chip|trial|batch|came out|we got)\b"
    rf"|样品|样板|小样|实测|测得|打出|板子|产品|成品|零件|这批|{OURS}", re.IGNORECASE)
_LISTS = re.compile(r"and|or|vs|versus|[和跟与或]", re.IGNORECASE)
_SENTENCE = re.compile(r"(?<!\bno)[.!?](?!\d)|[。！？\n]", re.IGNORECASE)
# "The customer's sample" is the target, although it is called a sample.
_THEIRS = re.compile(
    r"\b(?:(?:customer|client)(?:'?s'?)?|(?:(?:customer|client)'?s'?|their) \w+|their) (?:sample|plaque|chip|part|piece|panel)s?\b"
    r"|(?:客户|客人|对方|他们)(?:给|提供|送来?|寄来?|要)?的?(?:标准)?(?:样[品板件]?|小样|板子|产品|零件|件)", re.IGNORECASE)
_JOINED = re.compile(r"[\s,;:/()（）、]*(?:vs\.?|versus|and|with|to|和|跟|与|对比)?[\s,;:/()（）、]*(?:lab)?[\s:(]*", re.IGNORECASE)


def _find(text: str, value: str | tuple[float, ...]) -> tuple[int, int] | None:
    if isinstance(value, str):
        start = text.upper().find(value.upper())
        return None if start < 0 else (start, start + len(value))
    # Blank out hex colors without moving the text after them.
    found = list(re.finditer(rf"(?<![\d.]){NUMBER}", HEX.sub(lambda m: " " * len(m[0]), text)))
    for start in range(len(found) - len(value) + 1):
        part = found[start:start + len(value)]
        if all(math.isclose(float(m[0]), v, abs_tol=1e-6) for m, v in zip(part, value, strict=True)):
            return part[0].start(), part[-1].end()
    return None


def _is_target(part: str) -> bool | None:
    """Tell whether the words before a value call it the target or the sample. Return nothing when they do not say."""
    sentence = _THEIRS.sub(" target ", _SENTENCE.split(part)[-1])
    # A label before "than" does not belong to the value.
    cuts = list(APART.finditer(sentence))
    start, end = cuts[-1].span() if cuts else (0, 0)
    before, near = sentence[:start], sentence[end:]
    target, sample = bool(_TARGET.search(near)), bool(_SAMPLE.search(near))
    if target == sample:
        return None
    # "Target and sample: A, B" names both before the first value, so the nearer label is not its own.
    other = (_SAMPLE if target else _TARGET).search(before)
    listed = cuts and _LISTS.fullmatch(cuts[-1][0]) and re.search(r"\w", before)
    return None if other or listed else target


def target_first(text: str, first: str | tuple[float, ...], second: str | tuple[float, ...]) -> bool | None:
    """Tell whether ``first`` is the operator's target, or None when the text does not say.

    Labels decide. An unlabeled pair such as "A vs B" lists the target first.
    """
    text = clean(text).replace("’", "'")
    a, b = _find(text, first), _find(text, second)
    if a is None or b is None or a == b:
        return None
    swapped = b < a
    if swapped:
        a, b = b, a
    if (theirs := theirs_first(text, a, b, named=True)) is not None:
        return theirs != swapped
    between = text[a[1]:b[0]]
    early, late = _is_target(text[:a[0]]), _is_target(between)
    if early is None and late is None:
        if _TARGET.search(text) or _SAMPLE.search(text) or not _JOINED.fullmatch(between):
            return None
        early = True
    elif early is None:
        # In "A is the target" or "A target, B sample" the label belongs to the value before it.
        after = text[b[1]:]
        if re.match(r"\s*(?:is|was|as|=|是|为|作为|[(（])", between, re.IGNORECASE) or _TARGET.search(after) or _SAMPLE.search(after):
            return None
        early = not late
    elif late is early:
        return None
    return early != swapped


class Evidence:
    """What the operator said and what the tools returned in this conversation."""

    def __init__(self) -> None:
        self.colors: set[str] = set()
        self.values: list[list[float]] = []
        self.results: list[float] = []
        self.kilograms: list[float] = []
        self.percentages: list[float] = []
        # Machine settings, parts and doses without a unit.
        self.stated: list[float] = []
        # How much of a photo each color covers, in percent. Never a dose.
        self.coverage: list[float] = []
        self.scaling = False
        self.messages: list[str] = []
        # What the operator last asked about, for an answer such as "About 2%."
        self.topic: Topic | None = None
        self._materials: re.Pattern | None = None

    def add_values(self, text: str) -> None:
        """Remember colors and readings, which never support a dose."""
        self.colors.update(color.upper() for color in HEX.findall(text))
        self.values.append(numbers(text))

    def add_text(self, text: str, *, operator: bool = False) -> None:
        """Read the operator's words, including their notes and confirmed trials."""
        self.add_values(text)
        self.kilograms.extend(masses(text))
        for amount in amounts(self._named(text)):
            if amount.unit == "%" and not amount.names_color:
                self.percentages.append(float(amount.written))
            elif amount.unit not in ("%", *UNITS) and (amount.unit or amount.topic == "dose"):
                self.stated.append(float(amount.written))
        if operator:
            self.messages.append(text)
            self.scaling = self.scaling or bool(_SCALING.search(text))
            self.topic = topic_of(self._named(text)) or self.topic

    def add_facts(self, text: str) -> None:
        """Read earlier tool results, which name their masses and shares by key."""
        self.add_values(text)
        self.kilograms.extend(masses(text))
        self.kilograms.extend(float(value) for value in re.findall(rf'"(?:mass|batch)_kg": ({NUMBER})', text))
        self.percentages.extend(float(value) for value in re.findall(rf'"percentage": ({NUMBER})', text))

    def add_result(self, text: str) -> None:
        """Remember a tool result's values, which a table may repeat without units."""
        self.results.extend(numbers(text))
        self.kilograms.extend(masses(text))

    def add_color(self, color: str) -> None:
        self.colors.add(color.upper())

    def add_reading(self, lab: tuple[float, ...]) -> None:
        self.values.append(list(lab))

    def target_first(self, first: str | tuple[float, ...], second: str | tuple[float, ...]) -> bool | None:
        """Read the order from the latest message that gives both values."""
        for text in reversed(self.messages):
            if (order := target_first(text, first, second)) is not None:
                return order
        return None

    def add_materials(self, names: Iterable[str]) -> None:
        """Recognize the shop's own material names, so "BK-101" is a material and not an amount."""
        known = {plain(name).strip() for name in names}
        known = sorted((name for name in known if len(name) > 1 and not _COLOR_NAME.fullmatch(name)), key=len, reverse=True)
        if known:
            pattern = "|".join(map(re.escape, known))
            self._materials = re.compile(rf"(?<![a-z\d])(?:{pattern})(?![a-z\d])", re.IGNORECASE)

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

    def supports_difference(self, sentence: str) -> bool:
        """Reject a color difference that no tool, trial or message gave. General statements pass."""
        if _GENERAL.search(sentence):
            return True
        known = [*self.results, *(value for values in self.values for value in values)]
        for match in _DIFFERENCE.finditer(re.sub(r"[*_`]", "", sentence)):
            written = match[1] or match[2]
            rounding = 0.5 * 10 ** -len(written.partition(".")[2]) + 1e-9
            if not any(abs(float(written) - abs(value)) <= rounding for value in known):
                return False
        return True

    def topic_of(self, sentence: str) -> Topic | None:
        return topic_of(self._named(sentence))

    def supports(self, sentence: str, topic: Topic | None = None) -> bool:
        """Reject a sentence that states a dose or machine setting nobody supplied.

        ``topic`` is what the text before it was about, for a sentence that does not say.
        """
        row = sentence.lstrip().startswith("|")
        text = self._named(sentence)
        if color_as_dose(text) and "dose" in (topic, topic_of(text)):
            return False
        # Units may be in the heading of a table, so an unexplained number in a row counts as a dose.
        found = amounts(text, topic or ("dose" if row else None))
        # "From 5 kg to 10 kg, so everything doubles" states only the ratio of its own two masses.
        said = masses(text)
        ratios = [100 * after / before for before, after in pairwise(said) if before]
        return all(any(_shortens(amount.written, value) for value in [*known, *(ratios if amount.unit == "%" else ())])
                   for amount in found if (known := self._known(amount, row)) is not None)

    def _known(self, amount: Amount, row: bool) -> list[float] | None:
        """Return the values this amount may repeat, or None if it needs no support."""
        if amount.unit in UNITS:
            return [mass / UNITS[amount.unit] for mass in self.kilograms]
        if amount.unit not in ("", "%"):
            return self.stated
        if amount.topic == "dose":
            in_scale_units = [mass * factor for mass in self.kilograms for factor in (1, 1000)]
            return [*self.percentages, *self.stated, *([] if amount.unit else in_scale_units)]
        if amount.unit and not amount.names_color:
            return [*self.percentages, *self.stated, *self.coverage]
        if row:
            return [*self.results, *self.coverage, *(value for values in self.values for value in values)]
        return None

    def _named(self, text: str) -> str:
        """Replace the shop's materials and known readings with words, so their digits are not amounts."""
        text = plain(text)
        if self._materials:
            text = self._materials.sub(" pigment ", text)
        return READING.sub(lambda match: " Lab " if self.has_reading(tuple(numbers(match[0]))) else match[0], text)


class GroundedText:
    """Release streamed text a sentence at a time, dropping unsupported doses and settings.

    ``hide`` drops a sentence for any other reason. Those are not counted as withheld.
    """

    _END = re.compile(r"[。！？!?\n]+|[.](?=\s)")

    def __init__(self, evidence: Evidence, hide: Callable[[str], bool] = lambda sentence: False) -> None:
        self._evidence = evidence
        self._hide = hide
        self._topic = evidence.topic
        self._pending = ""
        self.withheld = 0

    def feed(self, delta: str) -> str:
        self._pending += delta
        released = ""
        while match := self._sentence_end():
            sentence, self._pending = self._pending[:match.end()], self._pending[match.end():]
            released += self._checked(sentence)
        return released

    def finish(self) -> str:
        sentence, self._pending = self._pending, ""
        return self._checked(sentence)

    def _sentence_end(self) -> re.Match | None:
        # The dot in a list number such as "1." does not end a sentence.
        marker = MARKER.match(self._pending)
        return self._END.search(self._pending, marker.end() if marker else 0)

    def _checked(self, sentence: str) -> str:
        supported = self._evidence.supports(sentence, self._topic)
        self._topic = self._evidence.topic_of(sentence) or self._topic
        if supported:
            return "" if self._hide(sentence) else sentence
        self.withheld += 1
        return ""


def grounded(text: str, evidence: Evidence) -> tuple[str, int]:
    """Return finished text without its unsupported sentences, and how many were left out."""
    checked = GroundedText(evidence)
    return (checked.feed(text) + checked.finish()).strip(), checked.withheld
