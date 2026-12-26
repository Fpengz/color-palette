"""Catch advice that would push a sample further from its target, or skip the physical trial.

The tools already say which way to go and that recipes are estimates, but a small model can
still write the opposite. This reads English and Chinese and only judges clear wording.
"""

from __future__ import annotations

import re

_OPPOSITE = {"darker": "lighter", "redder": "greener", "yellower": "bluer"}
_OPPOSITE |= {other: name for name, other in _OPPOSITE.items()}

_COLORANTS = {
    "darker": r"black|dark|黑|深色", "lighter": r"white|titanium|白",
    "redder": r"\bred(?:ness)?\b|红", "greener": r"green|绿", "yellower": r"yellow|黄", "bluer": r"blue|蓝",
}
_MOVES = {
    "darker": r"darken|调[暗深]|加深|压暗|变[暗深]", "lighter": r"lighten|brighten|调[亮浅]|提亮|变[亮浅]",
    "redder": r"调红|变红", "greener": r"调绿|变绿", "yellower": r"调黄|变黄", "bluer": r"调蓝|变蓝",
}
# What follows "to offset" is the fault being corrected, not something to add.
_CLAUSE = re.compile(
    r"[,;:，；：、。.!?！？\n]|\b(?:and|or|but|then)\b|或者?|并且?|同时|然后"
    r"|\bto (?:offset|counter\w*|cancel|balance|neutrali[sz]e)\b|来?(?:抵消|中和|平衡)", re.IGNORECASE)
_NOT = re.compile(r"\b(?:not|never|avoid|without|instead)\b|n't\b|不|别|避免|而非", re.IGNORECASE)
# "It is more yellow than the target" describes the sample, so a bare "more" needs no verb before it.
_DESCRIBES = re.compile(r"\b(?:is|are|was|looks?|appears?|reads?|has|than)\b", re.IGNORECASE)
_LESS = r"\b(?:reduc|decreas|remov|lower|cut)\w*|减少|降低|减"
_MORE = r"\b(?:add|increas|rais)\w*|增加|添加|加入|多加|加"


def _suggested(clause: str) -> set[str]:
    """Name the directions a clause says to move in."""
    bare = not _DESCRIBES.search(clause)
    less = _LESS + (r"|\bless\b" if bare else "")
    more = _MORE + (r"|\bmore\b" if bare else "")
    reducing = re.search(less, clause, re.IGNORECASE)
    ways = set()
    for way, colorant in _COLORANTS.items():
        if re.search(rf"(?:{less if reducing else more}).{{0,30}}?(?:{colorant})", clause, re.IGNORECASE):
            ways.add(_OPPOSITE[way] if reducing else way)
        if re.search(rf"{_MOVES[way]}|\b(?:make|making|adjust\w*|to be|go)\b.{{0,30}}\b{way}\b", clause, re.IGNORECASE):
            ways.add(way)
    return ways


def wrong_way(text: str, shifts: list[str]) -> bool:
    """Tell whether ``text`` suggests more of what is already wrong, such as "darker" for a dark sample."""
    return any(_suggested(clause) & set(shifts) for clause in _CLAUSE.split(text) if clause and not _NOT.search(clause))


_RELEASE = re.compile(
    r"\b(?:proceed|ready|start|go ahead|use|suitable|move|begin|prepare)\b.{0,60}\bproduction\b"
    r"|\bproceed with (?:this|the|these|both)\b"
    r"|\bno (?:further|more|additional) (?:action|trials?|tests?|testing|checks?)\b"
    r"|(?:可以|可|准备|开始|直接|用于|投入|进行)[^，。；]{0,12}(?<!试)生产|投产", re.IGNORECASE)
_STILL_TESTING = re.compile(r"\b(?:not|never|before|until|cannot|after|first|estimates?|uncalibrated)\b|n't\b|不|别|未|前|后再|小样", re.IGNORECASE)


def skips_trial(sentence: str) -> bool:
    """Tell whether a sentence sends an estimate to production or says nothing is left to check."""
    return bool(_RELEASE.search(sentence)) and not _STILL_TESTING.search(sentence)


_CAVEAT = re.compile(r"\b(?:estimate[sd]?|uncalibrated|trials?|test batch|small batch)\b|估算|估计|未经校准|(?<!尝)试|小样|打样", re.IGNORECASE)
_REMINDER = {
    "en": "This is an uncalibrated estimate, so make and measure one small trial first.",
    "zh": "这是未经校准的估算，请先做一个小样并测量。",
}


def trial_reminder(answer: str, locale: str) -> str:
    """Return the sentence a recipe answer still needs, or nothing when it already mentions a trial."""
    return "" if _CAVEAT.search(answer) else _REMINDER["zh" if locale == "zh" else "en"]
