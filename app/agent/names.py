"""Put the shop's own material name back where a model translated it.

A small model turns "Ultramarine" into the name of another pigment. The dose beside
the name tells which material is meant, so the text can carry the name in the stock.
It also copies "my part" from the operator, although the assistant has no parts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.agent.workspace import Dose

_CJK = re.compile(r"[\u4e00-\u9fff]")
# One name, then its dose: "- **蓝天蓝**：0.0204 公斤" or "暖黄 0.92%". A dose has two decimals or
# more, or one in grams. A batch size is usually shorter and must not be taken for one.
_DOSE = re.compile(
    r"(?P<name>[^\d\s,，、;；:：()（）*|。\-•][^\d,，、;；:：()（）*|。\n]*?)(?P<gap>\s*\**\s*[:：(（]?\s*(?:约|占比)?\s*)"
    r"(?P<number>\d+\.\d{2,}|\d+\.\d(?=\s*(?:克|g)))\s*(?P<unit>公斤|千克|克|kg|g|[%％])", re.IGNORECASE)
# Words before the name in a sentence, as in "配方使用天然树脂 95.92%".
_LEAD = re.compile(r".*(?:使用了?|采用了?|包括|含有?|加入了?|添加了?|少量的?|需要?|以及|和|与|及|是|为)")
_MY_PART = re.compile(r"我们?的(?=零?件|样[品件板]|产品|成品)")
# "帮我写个回复" and "怎么跟客户说" ask for words that the operator will send.
_ASKS_DRAFT = re.compile(r"写(?:[一个封段份句条给信]|邮件|回复)|草拟|起草|翻译|润色|(?:怎么|如何)[^，。？?]{0,6}(?:回复|答复|回答|告诉|说)|(?:回复|答复)客户")
# "可以这样回复客户：" starts such words too. Quotation marks show where they end.
_DRAFT = re.compile(r"(?:回复|答复|告诉|转告|发给|写给|话术|[跟和对向]客户说)[^。！？\n：:]{0,20}[：:](?!\s*[\"“「『])")
_NOT_A_NAME = re.compile(r"[批配制做样]|生成|总|共|^(?:公斤|千克|克)$|[占约]|比例|含量|用量|重量|质量")


def _matches(dose: Dose, number: str, unit: str) -> bool:
    if unit in "%％":
        value = dose.percentage
    else:
        value = dose.mass_kg * (1000 if unit.lower() in ("克", "g") else 1)
    rounding = 0.5 * 10 ** -len(number.partition(".")[2]) + 1e-9
    return value is not None and abs(float(number) - value) <= rounding


def restore_names(text: str, doses: Iterable[Dose]) -> str:
    """Replace a Chinese name beside a recipe's dose when the stock calls that material something else."""
    doses = list(doses)

    def restore(match: re.Match) -> str:
        lead = _LEAD.match(match["name"])
        start = lead.end() if lead else 0
        written = match["name"][start:].strip()
        names = {dose.name for dose in doses if _matches(dose, match["number"], match["unit"])}
        # Two materials with the same dose cannot be told apart.
        if len(names) != 1 or not _CJK.search(written) or _NOT_A_NAME.search(written):
            return match[0]
        name = names.pop()
        if written in name or name in match["name"]:
            return match[0]
        rest = match[0][len(match["name"]):]
        return match["name"][:start] + name + rest

    return _DOSE.sub(restore, text)


def asks_draft(text: str) -> bool:
    """Tell whether the operator asks for words to send to someone else."""
    return bool(_ASKS_DRAFT.search(text))


def _is_draft(before: str) -> bool:
    """Tell whether the text after ``before`` is quoted, or written for the customer."""
    quoted = any(before.count(start) > before.count(end) for start, end in ("“”", "「」", "『』"))
    return quoted or len(re.findall(r'(?<!\d)"', before)) % 2 == 1 or bool(_DRAFT.search(before))


def your_part(text: str, before: str = "") -> str:
    """Give a part back to the operator where a model repeated their "我的件". ``before`` is the answer so far."""
    return _MY_PART.sub(lambda match: match[0] if _is_draft(before + text[:match.end()]) else "您的", text)
