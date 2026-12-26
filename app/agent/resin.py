"""Answer questions about the minimum resin share.

The model gets the rule only with such a question, because in every request it led a small
model astray. No tool can change the minimum, but small models say that they did. Chromix
therefore answers a request to change it without the model.
"""

from __future__ import annotations

import re

from app.agent.amounts import HEX, masses
from app.agent.grounding import Evidence
from app.agent.workspace import Workspace

_PERCENT = r"(?:\d ?(?:[%％]|percent\b)|百分之|[一二三四五六七八九]成)"
# The words have to stand together: "How much red does this resin need?" asks for something else.
_SHARE = re.compile(
    r"\b(?:any|no|much|less|least|more|most|half|min(?:imum)?|max(?:imum)?|amount|share|percentage|reduce|lower|raise|increase)"
    r"(?: of)?(?: the| this| that| your| our)?(?: recipe is| batch is)? resins?\b"
    rf"|{_PERCENT}(?: of)?(?: \w+)? resins?\b"
    r"|\bresins? (?:share|content|percentage|minimum|amount|rule|limit)\b"
    rf"|\bresins? (?:to|at|is|below|above|must be|should be)(?: at least)? [\d.]*{_PERCENT}"
    rf"|(?:多少|最[少低]|[少多][放加用]|减少|降低|提高|增加|没有|{_PERCENT})[^，。？！?]{{0,2}}树脂"
    r"|树脂的?(?:最[少低]|占|比例|含量|用量|至少|下限|规则|[这那]么多|太多)"
    rf"|树脂[^，。？！?]{{0,3}}[放加用]多少(?=[，。？！? ]|$)|树脂[^，。？！?]{{0,8}}{_PERCENT}", re.IGNORECASE)
# "OK, make it 80%" is still about the share, but "Make it 5% darker" is not.
_GOES_ON = re.compile(
    r"^(?!.*(?:\b(?:red|yellow|blue|green|black|white|darker|lighter|redder|greener|yellower|bluer|pigments?|colou?rs?)\b"
    rf"|[红黄蓝绿黑白色暗亮])).*(?:{_PERCENT}"
    r"|\b(?:change|lower|raise|reduce|increase|drop|disable|remove) (?:it|that|this)\b|怎么改|关掉|取消)", re.IGNORECASE | re.DOTALL)
# "Yes, please do it" accepts what the last answer offered.
_ACCEPTS = re.compile(
    r"^\W*(?:(?:yes|yeah|yep|ok|okay|sure|please|do|it|that|go|ahead|好的?|嗯|是的?|对|行|可以|确认|请|继续|修改|更改|改|吧)\W*)+$", re.IGNORECASE)
# "What if I lower it?" asks about the effect, so a request has to open the message.
_CHANGE = re.compile(
    r"^\W*(?:(?:ok|okay|yes|no|then|so|now|and|well|please|(?:can|could|may|how do|how can) (?:you|i|we)|(?:i|we) (?:want|need) to)\b\W*)*"
    r"(?:change|lower|raise|reduce|increase|drop|disable|remove|set|turn|switch|make (?:it|that|the))\b"
    r"|^(?!.*(?:为什么|如果|会)).*(?:改|降[到为低]|调整?[到为成低高]|设置?[到为成]|提高|关掉|取消)", re.IGNORECASE | re.DOTALL)


def _about_share(questions: list[str]) -> bool:
    """Tell whether the last question is about how much resin a recipe has."""
    about = False
    for text in questions:
        about = bool(_SHARE.search(text) or (about and (_GOES_ON.search(text) or _ACCEPTS.search(text))))
    return about


def resin_note(questions: list[str], workspace: Workspace, locale: str) -> str:
    """Give the model the rule, and say if the open recipe is older than it."""
    if not _about_share(questions):
        return ""
    share = workspace.minimum_resin_percent
    rule = f"Chromix keeps at least {share:g}% resin in every recipe." if share else "No minimum share of resin is set."
    resins = {item.name for item in workspace.inventory if item.resin}
    for dose in workspace.recipe.ingredients if workspace.recipe else []:
        if dose.name in resins and dose.percentage is not None and dose.percentage < share:
            rule += f" The open recipe has only {dose.percentage:g}%, because it was calculated without this minimum."
    return (
        f"{rule} The operator can change this minimum in the panel {'配方估算' if locale == 'zh' else 'Formulation'}. "
        "No tool can do that for them, so tell them where it is."
    )


def support_resin_rule(questions: list[str], workspace: Workspace, evidence: Evidence) -> None:
    """Let the answer give the minimum, also in kg. What is left for pigments could pass for a dose."""
    if _about_share(questions):
        evidence.percentages.append(workspace.minimum_resin_percent)
        if workspace.batch_kg:
            evidence.kilograms.append(workspace.batch_kg * workspace.minimum_resin_percent / 100)


def resin_answer(questions: list[str], workspace: Workspace, locale: str) -> str:
    """Answer a request to change the minimum. Return nothing when the model should answer."""
    asked = questions[-1]
    if not _about_share(questions) or not _CHANGE.search(asked) or HEX.search(asked) or masses(asked):
        return ""
    share = f"{workspace.minimum_resin_percent:g}%"
    if locale == "zh":
        return f"最低树脂占比仍是 {share}。我不能修改这个设置。请打开“配方估算”，在“最低树脂占比”中填写新的数值。"
    return f"The minimum resin share is still {share}. I can't change it for you. Open Formulation and enter the new value under Minimum resin share."
