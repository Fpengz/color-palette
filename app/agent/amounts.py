"""Read amounts from what the operator and the model write, in English and Chinese.

:func:`amounts` also says what each number is about. A number beside a material or a
machine setting is a dose. A number beside a reading, photo or spectrum describes a color.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from typing import Literal, NamedTuple

Topic = Literal["dose", "color"]


class Amount(NamedTuple):
    """A number that could be a dose or a machine setting."""

    written: str
    unit: str
    topic: Topic | None
    # The words right beside the number describe a color.
    names_color: bool


def _any(*patterns: str) -> re.Pattern:
    # In ASCII mode \b also works between Chinese and Latin letters, as in "炭黑N330".
    return re.compile("|".join(patterns), re.IGNORECASE | re.ASCII)


HEX = re.compile(r"#[0-9a-fA-F]{6}(?![0-9a-fA-F])")
# A dash after a digit is a range, not a minus sign. Atomic, so 1.25 is never read as 1.2 or 25.
NUMBER = r"(?>(?<![\d.])[+-]?(?:\d+(?:\.\d+)?|\.\d+))"
# Digits in these names are not values.
_NAMES = _any(r"CIEDE\s*2000", r"(?:Δ|delta\s*)E\s*(?:00|2000|76|94)?", r"\bD(?:50|65)\b", r"\bCIE\s*\d+\b")
# Kilograms in each unit.
UNITS = {
    "kg": 1.0, "kgs": 1.0, "kilo": 1.0, "kilos": 1.0, "kilogram": 1.0, "kilograms": 1.0, "公斤": 1.0, "千克": 1.0,
    "g": 1e-3, "gram": 1e-3, "grams": 1e-3, "克": 1e-3, "mg": 1e-6, "毫克": 1e-6,
    "lb": 0.45359237, "lbs": 0.45359237, "pound": 0.45359237, "pounds": 0.45359237, "磅": 0.45359237,
    "tonne": 1000.0, "tonnes": 1000.0, "吨": 1000.0, "斤": 0.5,
}
_UNIT = "|".join(
    re.escape(unit) + (r"(?![A-Za-z])" if unit.isascii() else "") for unit in sorted(UNITS, key=len, reverse=True)
)
# Machine settings and parts. "60 degree gloss" and "200 度色相" are angles, and "2 份小样" is a count.
_SETTING = (
    r"°\s*[CF](?![A-Za-z])|degrees?(?![A-Za-z])(?!\s+(?:angle|gloss|hue|observer))|度(?![角视观光色数量])"
    r"|(?:rpm|phr|[mk]pa|psi|bar)(?![A-Za-z])|r/min|转(?![变换动向为成到让移])|份(?!数|小?样|试样|记录|报告)"
)
_MASS = _any(rf"({NUMBER})\s*-?\s*({_UNIT})")
# Thousands separators, only before a unit, so "60,000,2" stays a list.
_THOUSANDS = _any(rf"\d{{1,3}}(?:,\d{{3}})+(?=(?:\.\d+)?\s*(?:{_UNIT}|{_SETTING}))")
_AMOUNT = _any(rf"(?<![A-Za-z])({NUMBER})(?:\s*-?\s*(%|{_UNIT}|{_SETTING}))?")

# Amounts written in words.
_WORDS = {
    "half a": 0.5, "half an": 0.5, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50,
}
_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_POWERS = {"十": 10, "百": 100, "千": 1000, "万": 10000}
_NUMERAL = (
    r"(?<![零一二两三四五六七八九十百千点])"
    r"(?>半|(?:[零一二两三四五六七八九十百]|千(?!克))+(?:点[零一二两三四五六七八九]+)?)"
)
_FRACTION = _any(rf"([二三四五六七八九十百千万])分之\s*({_NUMERAL}|\d+(?:\.\d+)?)")
_RATIO = _any(rf"(?<![\d./])([1-9])/([2-9]|10)(?![\d./])(?=\s*({_UNIT})?)")
_TENTHS = _any(r"([一二两三四五六七八九])成(?![分品本型功为了不])")
# 一度 also means "once" and 一份 "a copy".
_SPELLED = _any(rf"(?!一[度份])({_NUMERAL})(?=\s*(?:[公千毫]?[斤克]|磅|吨|%|个?百分点|个点|份|度|转|倍|小时|分钟))")
_SPELLED_LATIN = _any(
    rf"(?<![\w-])(?!a\s+g\b)({'|'.join(sorted(_WORDS, key=len, reverse=True))})[\s-]+"
    rf"(?=(?:{_UNIT}|per\s?cent|parts|degrees|rpm|phr|hours?|minutes?)(?![a-z]))"
)
_PERCENT = _any(rf"({NUMBER})\s*(?:per\s?cent(?:age points?)?|pct\b|wt\.?\s?%|个?百分点|个点(?!位))")
_SHARE_ENDS = r"\b(?=\s+(?:of|less|more)\b|\s*(?:[^\w\s]|$))"
_SHARES = {
    "50%": _any(r"\bhal(?:f|ve[sd]?|ving)\b(?!-)", "一半|减半|对半"),
    "200%": _any(
        r"\bdoubl(?:e[sd]?|ing)\b(?![\s-]*check)",
        r"\btwice(?=\s+(?:the|as|that|this|your|its|what|more|less)\b)", "加倍|翻倍|翻番"),
    # "A third trial" is not a share.
    "33.3333%": _any(rf"\b(?:a|one)[\s-]third{_SHARE_ENDS}"),
    "20%": _any(rf"\b(?:a|one)[\s-]fifth{_SHARE_ENDS}"),
    "10%": _any(rf"\b(?:a|one)[\s-]tenth{_SHARE_ENDS}"),
    "66.6667%": _any(r"\btwo[\s-]thirds\b"),
    "25%": _any(r"\b(?:a|one)[\s-]quarter\b"),
    "75%": _any(r"\bthree[\s-]quarters\b"),
}
# Characters that look alike, and circled list numbers.
_SAME = str.maketrans({
    "−": "-", "∆": "Δ", "δ": "Δ", "º": "°", "˚": "°", **{chr(code): " " for code in range(0x2460, 0x2474)},
})

# A dose or machine setting, even when the same clause also names a color.
_DOSE = _any(
    r"\b(?:resins?|pellets?|pigments?|colou?rants?|dye(?:s|stuffs?)?|master\s?batch(?:es)?|additives?|fillers?|regrind"
    r"|recycl\w+|carbon\s?black|titan\w+|tio2?|ultramarine|phthalo\w*|(?:iron|zinc)\s?oxides?|dispersants?"
    r"|stearates?|talc|wax"
    r"|dos(?:e|es|ed|age|ing)|loadings?|concentrations?|by weight|parts (?:per|of|by)|let-?down"
    r"|(?:mix|dilution|blend) ratio"
    r"|barrel|nozzle|hopper|dies?|screws?|extru\w+|inject\w+|mou?ld\w*|melt\w*"
    r"|(?<!color )(?<!colour )temperatures?|speeds?|throughput|feed(?:er|ing|\s?rate)?|pressures?|cooling|residence"
    r"|dwell|dry(?:ing|er)?|shear|torque|vacuum|mixer"
    r"|add(?:s|ed|ing)?)\b",
    r"树脂|[基底原新回]料|水口|再生[料粒]|色[粉母精砂浆]|颜料|染料|母粒|填料|(?<!偏)粉(?![色红])|剂|钛白"
    r"|氧化[二三]?[钛铁锌铬]|[炭碳]黑|群青|酞菁|铁[红黄黑]|碳酸钙|滑石|硫酸钡|蜡"
    r"|用量|加量|掺|含量|浓度|份数|稀释|配比|\d\s*比\s*\d|(?<![增更附参叠])加(?![深重强大工权以])|投料"
    r"|(?<!色)温|料筒|[机螺]筒|螺杆|转速|车速|模[头具温]|喷嘴|挤出|注塑|熔|压力|[背保]压|射速|喂料|主机|剪切|停留"
    r"|烘|干燥|冷却|真空|搅拌",
    # "To get this color, use 2%", "增加 5% 白色" and "raise the white by 3%".
    r"\b(?:us(?:e|ing)|needs?|try)\b\D{0,12}\d[\d.]*\s*%", r"(?<!占)[用需试]\D{0,4}\d[\d.]*\s*%",
    r"(?:[增加减降]|reduc\w*|increas\w*)\D{0,8}\d[\d.]*\s*%\s*(?:左右)?的?\s*"
    r"(?:[白黑红黄蓝绿]|(?:white|black|red|yellow|blue|green)\b)",
    r"%\s*(?:more|less|extra)\s+(?:white|black|red|yellow|blue|green)\b",
    r"\b(?:white|black|red|yellow|blue|green)\s+(?:by|to|at)\b\D{0,12}\d[\d.]*\s*%",
    r"[白黑红黄蓝绿]色?[增加减降提调]\D{0,4}\d[\d.]*\s*%",
)
_COLOR = _any(
    r"#[0-9a-f]{6}|Δ|delta\s*e|\bde\b|\bcie|\blab\b|\b[ab]\*|\bL\b|\b[ab]\s*值|lightness|brightness|chroma"
    r"|\bhues?\b|satura|colou?rs?\b|swatch|palette|photo|image|picture|reading|measur|differences?\b|\bgap\b|match"
    r"|spectr|wavelength|\bnm\b|\bpeak|reflect|illuminant|observer|\bdark|\blight|\bredd|\bgreen(?:er|ish)"
    r"|\bblu(?:er|ish)|\byellow(?:er|ish)"
    r"|noticeable|perceptible|tolerance|improve|closer|\btoo (?:red|green|yellow|blue|bright)\b"
    r"|\d (?:too )?(?:low|high)\b|\b(?:low|high)er? by\b",
    r"差(?!不多)|亮|暗|明度|彩度|饱和|色[相调块板卡]|颜色|照片|图片|画面|读数|(?<!推)测|匹配|光谱|波长|峰值|反射|光源"
    r"|观察者|视场|[肉人]眼|改善|更接近|接近(?=目标|标准)|[高低]了?\D{0,2}\d|偏[深浅红绿黄蓝黑白灰粉]|发[黄红绿蓝灰黑白]",
)
# These set a machine unless the clause names a color, as in "把亮度调到 60".
_ADJUST = _any(r"\bset\b(?! of)|\bput\b|\bsettings?\b", r"设[定置为到在成]|调整?[到至为成]|参数")

_TOPICS: tuple[tuple[Topic, re.Pattern], ...] = (("dose", _DOSE), ("color", _COLOR), ("dose", _ADJUST))

# Names whose digits are not amounts: D65/10°, TiO2, N330, PB15:3, Pigment Red 122, 颜料蓝 15:3, RAL 9005.
_NOT_UNIT = rf"(?!\.?\d|\s*(?:%|{_UNIT}|{_SETTING}))"
_CODES = _any(
    r"\bD\d\d\s*/\s*\d+", rf"\b[a-z]+-?\d[a-z\d-]*(?::\d)?{_NOT_UNIT}",
    r"(?:\b(?:pigment|solvent)\s+(?:white|black|red|orange|yellow|green|blue|violet|brown)"
    rf"|(?:颜料|溶剂|酞菁)[白黑红橙黄绿蓝紫棕])\s*\d+(?::\d)?{_NOT_UNIT}",
    r"\b(?:iso|astm|gb(?:/t)?|din|ral|pantone|no\.)\s*[a-z]?\d[\d.-]*",
)
_LINK = (
    r"(?:[\s=≈~<>≤≥→值为是约了到至在低高于从由仍还已会能可应将]|大约|只有|提高|提升|增加|减少|降低|下降|上升|小于|大于"
    r"|\b(?:values?|of|is|was|by|to|from|at|about|around|only|below|above|under|over|than|less|more"
    r"|(?:was |has )?(?:reduced|decreased|dropped|fell|improved|increased|rose|went|moved|changed)(?: down| up)?)\b)*"
)
# Numbers that are not amounts, even beside a material.
_OTHER = _any(
    # A color value after its name, such as "L* 提高 1.2" or "darker by 1.2". "1.2 的亮度差" is not one.
    rf"(?:\bhue|色[相调]){_LINK}{NUMBER}\s*(?:°|度|degrees?)?",
    r"(?:(?:Δ|delta\s*)E\s*(?:00|2000|76|94)?|CIEDE\s*(?:2000)?|(?<![a-z])(?:Δ\s*)?[Lab]\*|Δ\s*[LabCH]|\bL\b|\bLab\b"
    r"|\b[ab]\s*值|lightness|brightness|chroma|differences?|shifts?|reflectance|match"
    r"|(?:dark|light|redd|green|blu|yellow)er|[色相偏误]?差[异值距]?|亮度|明度|彩度|反射率|匹配度?|偏[深浅红绿黄蓝]|[暗亮])"
    rf"{_LINK}{NUMBER}(?:{_LINK}{NUMBER})*{_NOT_UNIT}",
    rf"{NUMBER}\s*(?:units?\s+)?(?:(?:dark|light|redd|green|blu|yellow)er|too\s+[a-z]+)",
    rf"{NUMBER}\s*(?:Δ|delta\s*)E\s+(?:away|from|off)",
    rf"{NUMBER}\s+(?:(?:L\*?|lightness|colou?r)\s+)?(?:shift|gap|difference)s?\b",
    rf"(?:弥补|补偿|补回|缩小|减小|消除|抵消|修正|纠正)\D{{0,4}}{NUMBER}\s*的?\s*(?:亮度|明度|颜色|色)?差",
    rf"{NUMBER}\s*(?:°|度|degrees?)?\s*的?\s*(?:hue|chroma|色[相调]|彩度)",
    # Turning a sample between readings.
    rf"(?:\brotat\w+|旋转|转动)\D{{0,20}}{NUMBER}\s*(?:°|度|degrees?)",
    # Dates.
    r"\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}\s*月\s*\d{1,2}\s*日",
    # "Swatch 2", "step 1" and "第 2 次".
    rf"\b(?:swatch|colou?r|sample|step|trial|zone|line|lot|round|option|machine|number)\s*#?\d[\w-]*{_NOT_UNIT}",
    rf"#\d{{1,2}}\b|第\s*\d+|(?<!\d)\d+\s*号|(?:步骤|色块|方案|样品|批[号次])\s*\d[\w-]*{_NOT_UNIT}",
    # "3 trials" and "2 个小样".
    r"(?<![\d.])\d{1,2}(?:\s*(?:[-到至或])\s*\d{1,2})?\s*"
    r"(?:[次遍轮步组种项块片批张台段处类]|个(?!单位|小时|钟头|月)|份(?=小?样|试样|记录|报告))",
    r"(?<![\d.])\d{1,2}(?:\s*(?:-|to|or)\s*\d{1,2})?\s+"
    r"(?:(?:small|separate|repeat|controlled|different|more|further|possible|likely|common|other|new)\s+)*"
    r"(?:times(?!\s+(?:the|as|more|that))|trials?|readings?|samples?|plaques?|chips?|steps?|reasons?|causes?|factors?"
    r"|colou?rs|swatches|materials|ingredients|pigments|options|ways|rounds|batches|measurements?|spots|checks|things)\b",
    r"100\s*%\s*(?:sure|certain|确定|肯定|保证|准确|匹配|一致)",
)
# A material changed by a color difference, as in "reduce it by the L* gap" or "减少量等于亮度差".
_GAP = r"(?:differences?|gap|shift|offset|deviation)\b|Δ\s*[ELab]|\b[Lab]\*|\b[Lab][\s-]*values?\b"
_TO_GAP = (
    r"(?:(?:about|around|roughly|approximately|exactly|the|an?|this|that|its|same|equal|equivalent|corresponding|matching"
    r"|amount|quantity|percentage|value|size|of|as|to|in|measured|calculated|total|full|colou?r|lightness|brightness"
    rf"|{NUMBER})\s+)*(?:{_GAP})"
)
_NOT_COLOR = r"(?:(?!\bby\b|\b[Lab]\b|Δ|lightness|brightness|chroma|colou?r|shade|\bgap|differ)[^.,;\n]){0,60}?"
_GAP_ZH = (
    rf"(?:大约|约|上述|该|这个|目前的?|当前的?|测得的?|[Lab]\*?\s*值?\s*的?|亮度的?|明度的?|颜色的?|总|{NUMBER}\s*的?|\s)*"
    r"(?:色?差[值异距]?|Δ\s*[ELab])"
)
_AS_DOSE = _any(
    r"\b(?:(?:reduc|decreas|lower|cut|drop|remov|tak|increas|rais|add|adjust|chang|scal|trim)\w*|(?:go|come)s? (?:down|up))\b"
    rf"{_NOT_COLOR}\b(?:by|equal to|equivalent to)\s+{_TO_GAP}",
    rf"\bsubtract\w*\s+{_TO_GAP}[^.\n]{{0,20}}\bfrom\s+(?:the\s+)?(?:current\s+)?(?:carbon|pigment|amount|dose|loading|recipe)",
    r"\b(?:reduction|decrease|increase|adjustment|amount|quantity|dose|dosage|loading|cut)\b"
    rf"{_NOT_COLOR}(?:=|\b(?:equals?|is|be|match(?:es)?|corresponds?)\b)\s*{_TO_GAP}",
    rf"(?:[减降增加调添][^\s,。;]{{0,6}}?(?:量|幅度|比例)|用量|加量)\s*(?:应该?|需要?|可以?|大?约|大致|正好|就|\s)*"
    rf"(?:等于|=|≈|为|即|是|相当于|对应(?!的)|按照?)\s*{_GAP_ZH}",
    rf"(?:按照?|依照|以)\s*{_GAP_ZH}(?!\s*的?方向)[^,。;]{{0,12}}?[减降增加调]",
    rf"[减降增加调添][^,。;]{{0,10}}?[与和跟同]\s*{_GAP_ZH}[^,。;]{{0,12}}?(?:相同|相等|一致|对应|相当|同等|等同)",
    rf"(?:减去|减掉|扣除|扣掉)\s*{_GAP_ZH}|[减降增加调]\S?\s*{_GAP_ZH}[^,。;]{{0,12}}?(?:对应|相应)的",
)
# The shares of a whole recipe add up to 100%.
_TOTAL = _any(r"(\b(?:total|sum)\b|\badds? up\b|合计|总计|总和)([^\n]{0,60}?)(?<![\d.])100(?:\.0+)?(?=\s*[%|])")
#: Three values in a row, with or without their L, a and b.
READING = _any(
    rf"(?:\bL\*?[\s=:]*)?{NUMBER}[\s,/、]+(?:a\*?[\s=:]*)?{NUMBER}[\s,/、]+(?:b\*?[\s=:]*)?{NUMBER}{_NOT_UNIT}")
_CLAUSE = _any(
    r"[,;:、()\[\]|·\n。!?]|\.(?=\s|$)|\s[-–]\s|—+", r"\b(?:and|but|so|because|which|while|then)\b", "所以|因此|因为|从而")
#: "1." or "- 2)" at the start of a line, or the number in the first column of a table.
MARKER = re.compile(r"^\s*(?:[-*•]\s+)?\(?\d{1,2}[.)、](?!\d)|^\s*\|\s*\d{1,2}\s*(?=\|)", re.MULTILINE)


def _digits(numeral: str) -> str:
    """Write a Chinese numeral such as 十三, 两百一 or 零点五 in digits."""
    if numeral == "半":
        return "0.5"
    if len(numeral) == 2 and set(numeral) <= set(_DIGITS):
        return f"{_DIGITS[numeral[0]]}-{_DIGITS[numeral[1]]}"  # 两三 means two to three.
    whole, _, decimals = numeral.partition("点")
    total, digit, power = 0, 0, 10
    for character in whole:
        if character in _POWERS:
            power = _POWERS[character]
            total, digit = total + (digit or 1) * power, 0
        else:
            digit = _DIGITS[character]
            power = 10 if digit == 0 else power
    # 两百一 is 210, but 两百零一 is 201.
    total += digit * power // 10
    return f"{total}." + "".join(str(_DIGITS[character]) for character in decimals) if decimals else str(total)


def _fraction(match: re.Match) -> str:
    """Write 百分之五 as 5% and 三分之一 as 33.3333%."""
    whole = {**_DIGITS, **_POWERS}[match[1]]
    parts = match[2] if match[2].isascii() else _digits(match[2])
    return "-".join(f"{100 * float(part) / whole:g}" for part in parts.split("-")) + "%"


def _ratio(match: re.Match) -> str:
    """Write 1/2 as 50%, or as 0.5 before a unit."""
    value = int(match[1]) / int(match[2])
    return f"{value:g}" if match[3] else f"{100 * value:g}%"


def normal(text: str) -> str:
    """Write each amount one way, so 百分之五, five percent and ５％ all become 5%."""
    text = unicodedata.normalize("NFKC", text.translate(_SAME)).replace("\u2044", "/")
    text = re.sub(r"(?<=\d)\s*[–—~]\s*(?=\d)", "-", text)
    text = _THOUSANDS.sub(lambda m: m[0].replace(",", ""), text)
    text = _RATIO.sub(_ratio, _FRACTION.sub(_fraction, text))
    text = _SPELLED.sub(lambda m: _digits(m[1]), _TENTHS.sub(lambda m: f"{_DIGITS[m[1]] * 10}%", text))
    text = _PERCENT.sub(r"\1%", _SPELLED_LATIN.sub(lambda m: f"{_WORDS[' '.join(m[1].lower().split())]:g} ", text))
    for share, words in _SHARES.items():
        text = words.sub(share, text)
    return text


def clean(text: str) -> str:
    """Return the normal form without names such as ΔE00, whose digits are not values."""
    return _NAMES.sub(" ", normal(text))


def numbers(text: str) -> list[float]:
    """Return the values in ``text``, skipping hex colors and metric names."""
    return [float(value) for value in re.findall(NUMBER, HEX.sub(" ", clean(text)))]


def masses(text: str) -> list[float]:
    """Return every mass in ``text`` in kilograms, including masses written in words."""
    return [float(value) * UNITS[unit.lower()] for value, unit in _MASS.findall(HEX.sub(" ", clean(text)))]


def plain(text: str) -> str:
    """Return the normal form without Markdown, which can part a value from its unit, as in "**3** kg"."""
    text = re.sub(r"\\(?=[^\w\s])", "", text)
    return normal(re.sub(r"\*\*|(?<![Lab])\*|`+|__+", "", text))


def _clauses(text: str, topic: Topic | None) -> Iterator[tuple[str, Topic | None, Topic | None]]:
    """Yield each clause with the topic it names and the topic it is about.

    A clause that names no topic continues the one before it, or else leads into the next.
    ``topic`` is for text that names no topic at all.
    """
    text = _TOTAL.sub(r"\1\2", MARKER.sub(" ", plain(text)))
    text = _CODES.sub(lambda match: re.sub(r"\d", "", match[0]), text)
    # Keep both sides of a 1:50 ratio in one clause.
    text = re.sub(r"(?<![\d.:])(\d{1,3}):(\d{1,3})(?![\d.:]|\s*%)", r"\1比\2", text)
    clauses = [clause for clause in _CLAUSE.split(text) if clause.strip()]
    named: list[Topic | None] = [
        next((name for name, words in _TOPICS if words.search(clause)), None) for clause in clauses
    ]
    current = None
    for position, clause in enumerate(clauses):
        current = named[position] or current or next(filter(None, named[position:]), topic)
        yield clause, named[position], current


def topic_of(text: str) -> Topic | None:
    """Say whether ``text`` is about a dose or a color. A dose outweighs a color."""
    named = {name for _, name, _ in _clauses(text, None)}
    return "dose" if "dose" in named else "color" if "color" in named else None


def color_as_dose(text: str) -> bool:
    """Say whether ``text`` changes something by a color difference, with or without a number."""
    return bool(_AS_DOSE.search(plain(text)))


def amounts(text: str, topic: Topic | None = None) -> Iterator[Amount]:
    """Yield the numbers in ``text`` that could be amounts, skipping dates, counts and labeled color values."""
    for clause, named, about in _clauses(text, topic):
        for match in _AMOUNT.finditer(_OTHER.sub(" ", HEX.sub(" ", clause))):
            yield Amount(match[1], (match[2] or "").lower(), about, named == "color")
