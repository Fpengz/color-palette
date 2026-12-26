"""Read which color under a photo is meant, such as "swatch 3", "the third one" or "第三个"."""

from __future__ import annotations

import re
from itertools import groupby

from app.agent.amounts import HEX, clean

# A photo gives at most eight colors.
_WORDS = "first|second|third|fourth|fifth|sixth|seventh|eighth"
_DIGITS = "一二三四五六七八"
_POSITIONS = {word: number for words in (_DIGITS, _WORDS.split("|")) for number, word in enumerate(words, 1)}
_ONE = re.compile(
    rf"(?:the )?(?:(?:swatch|colou?r|number|no\.?|颜色|编号|第)\s*){{0,2}}#?\s*(\d{{1,2}}|[{_DIGITS}]|{_WORDS})(?:st|nd|rd|th)?\s*[个种块号]?"
    r"\s*(?:one|颜色|色块|swatch|colou?r)?", re.IGNORECASE)
_ANY = re.compile(
    rf"(?<!\d)(?<!\d\.)(\d{{1,2}})(?!\.?\d)|第\s*([{_DIGITS}])(?![次天批步])|([{_DIGITS}])号|\b({_WORDS})\b(?! (?:photo|picture|time|batch|step))",
    re.IGNORECASE)
# "The second batch" and "3 号机" are not colors.
_ABOUT = re.compile(
    rf"\b(?:swatch|colou?r|number) ?#?\d|\b(?:{_WORDS}) (?:colou?r|swatch|one)\b"
    rf"|第\s*[\d{_DIGITS}]\s*[个种](?!件|产品|零件|样)|[\d{_DIGITS}]\s*号(?:颜色|色块|[比和跟与是偏太])", re.IGNORECASE)
# Whose a color is. "The customer says", "my customer", "not mine" and "I think" name no owner.
_THEIRS = (
    r"(?<!not the )(?<!n't the )(?<!to the )(?<!for the )\b(?:customer|client)(?! (?:says?|said|thinks?|told|complain))|(?<!not )\btheirs?\b"
    r"|\b(?:target|standard|reference|approved|original)\b|(?<!my )(?<!our )\bsample\b"
    r"|(?<!给)(?<!不是)(?:客户|客人|对方|他们)(?!说|觉得|认为|反映|投诉|告诉|嫌)|标准|标样|目标"
    r"|(?<!我的)(?<!们的)(?<![打做]的)(?<!自己的)样[品板件]")
# "My goal", "our spec" and "我要的" are what the operator wants, so only words for a part or the value itself may follow.
_NO_PART = r"(?!(?:customer|client|photo|picture|target|standard|reference|approved|original|master|goal|spec)s?\b)"
OURS = (
    r"(?<!not )(?<!n't )\b(?:mine|ours|(?:my|our)(?="
    rf"(?: {_NO_PART}[\w-]+){{0,2}} (?:part|piece|sample|plaque|chip|panel|product|production|batch|trial|one|result|reading|measurement)s?\b"
    rf"|\s*:?\s*(?:(?:number|swatch|no\.?|the)\s*)*(?:[#\d]|(?:{_WORDS})\b)))\b"
    r"|(?<!不是)(?<!给)(?<!告诉)我们?(?:自己)?(?:这?边)?(?:生产|[制打]?[做作]|打|注塑|测)?(?:出来)?的?"
    rf"(?=\s*(?:是|[:：,，.。;；、)）\d第]|[{_DIGITS}]号|和|跟|与|比|$|(?!目标|标准|标样|客|参考)[^\s\d，。,和跟与]{{0,3}}(?:件|产品|成品|小样|板子|样[品板])))"
    r"|自己")
# "Sample" and "batch" alone do not say whose they are.
_WEAK = re.compile(r"sample|product|production|batch|样[品板件]|[产成]品|这批", re.IGNORECASE)
_OWNER = re.compile(rf"({_THEIRS})|{OURS}|\b(?:product|production|batch)\b|(?<!的)[产成]品|这批", re.IGNORECASE)
_BOTH = re.compile(r"(?:\bboth\b|都)[^.,;，。；]*$", re.IGNORECASE)
# Words that part a number from a label, as in "lighter than 3, which is mine", and words that only list both owners.
APART = re.compile(
    r"\b(?:than|against|vs|versus|compared|and|or|not)\b|n't\b|[比和跟与或不]|(?<!\bno)[.!?](?!\d)|[。！？\n]", re.IGNORECASE)
_LISTED = re.compile(
    r"(?:s|parts?|pieces?|ones?|the|and|vs|versus|are|respectively|[\W_]|[的件和跟与及是]|分别|依次)*", re.IGNORECASE)
_STOP = re.compile(r"[,;.!?，；、。！？\n]")
_JOINER = re.compile(r"(?:and|then|numbers?|no|the|ones?|swatch(?:es)?|colou?rs?|[\W_]|[和跟与及第个种号])*", re.IGNORECASE)


def _position(word: str) -> int:
    return _POSITIONS.get(word.lower()) or int(word)


def swatch_number(reference: str) -> int | None:
    """Read a reference to one color. Return nothing for any other text."""
    found = _ONE.fullmatch(reference.strip())
    return _position(found[1]) if found else None


def swatches_named(text: str) -> list[int]:
    """List every position in a message, in the order written."""
    return [_position(next(filter(None, found.groups()))) for found in _ANY.finditer(HEX.sub(" ", clean(text)))]


def told_apart(text: str) -> tuple[int, int] | None:
    """Read the customer's position and the operator's own, as in "the fourth is the customer's, the third is mine".

    Return nothing when the wording leaves a doubt, because a swapped pair reverses the advice.
    """
    text = HEX.sub(" ", clean(text).replace("’", "'"))
    positions, spans = swatches_named(text), [found.span() for found in _ANY.finditer(text)]
    if len(positions) == 1 and _BOTH.search(text[:spans[0][0]]):
        return positions[0], positions[0]
    if len(positions) != 2:
        return None
    # The question asks for the customer's number first, so "4 and 3" answers it.
    theirs = True if _JOINER.fullmatch(_ANY.sub(" ", text)) else theirs_first(text, *spans)
    if theirs is None:
        return None
    return (positions[0], positions[1]) if theirs else (positions[1], positions[0])


def theirs_first(text: str, first: tuple[int, int], second: tuple[int, int], *, named: bool = False) -> bool | None:
    """Tell whether the first of two marked places in ``text`` is the customer's and the second the operator's own.

    The labels may stand before or after them. Return nothing when the wording leaves a doubt. With ``named``, a
    sample and a batch are not enough: one label has to say whose it is.
    """
    if named and all(_WEAK.fullmatch(found[0]) for found in _OWNER.finditer(text)):
        return None
    labels = [(bool(found[1]), found.span()) for found in _OWNER.finditer(text)]
    # "The sample the customer gave me" names one owner twice, so only a change counts.
    owners = [(theirs, [span for _, span in group]) for theirs, group in groupby(labels, key=lambda label: label[0])]
    if len(owners) != 2:
        return None
    (theirs, early), (_, late) = owners
    if first > late[0] or second < early[0]:
        # "Mine and the customer's are 3 and 4" lists both. "Mine is yellower than the customer's, 4 and 3" does not.
        words = text[early[-1][1]:late[0][0]] + (_gap(text, first, late) if first > late[0] else _gap(text, second, early))
        return theirs if _LISTED.fullmatch(words) else None
    if first < early[0] and _STOP.search(_gap(text, first, early)) and not _STOP.search(_gap(text, second, early)):
        # In "60 0 2, mine 57 1 4" the label belongs to the value after it.
        return None
    if late[-1] < second and _STOP.search(_gap(text, second, late)) and not _STOP.search(_gap(text, first, late)):
        # In "sample 57 1 4 from my part, spec 60 0 2" both labels belong to the value before them.
        return None
    return None if APART.search(_gap(text, first, early)) or APART.search(_gap(text, second, late)) else theirs


def _gap(text: str, place: tuple[int, int], labels: list[tuple[int, int]]) -> str:
    """Return the words between a place and the nearest of its labels."""
    return min((text[label[1]:place[0]] if label < place else text[place[1]:label[0]] for label in labels), key=len)


def is_about_swatches(text: str) -> bool:
    """Tell whether a message is about colors under the photo, not about a part or a batch."""
    return bool(_ABOUT.search(text))
