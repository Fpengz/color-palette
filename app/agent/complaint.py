"""Lead a complaint such as "the customer says it's too yellow" to readings of both parts.

Small models asked for a color code instead, which someone without color training cannot give.
The model gets a note only while a complaint is open, because more rules in every request led it
astray.
"""

from __future__ import annotations

import re

from app.agent.amounts import HEX, numbers
from app.agent.swatches import is_about_swatches, swatches_named, told_apart
from app.agent.workspace import Workspace

_COLOR = r"(?:yellow|red|blue|green|black|white|gr[ae]y|brown|orange|purple|pink|dark|light|bright|dull|pale)"
_SHIFT = r"(?:yellow|redd|blu|green|black|whit|gr[ae]y|brown|dark|light|bright|dull|pal)(?:er|ish)"
_COLOR_ZH, _SHIFT_ZH = "黄红蓝绿黑白灰紫橙棕粉", "黄红蓝绿黑白灰暗亮深浅"
_LOOKS_OFF = re.compile(
    rf"\btoo {_COLOR}\b|\b{_COLOR} enough\b|\b(?:{_SHIFT}|more {_COLOR})\b[^.,;?!]{{0,12}}\bthan\b"
    rf"|\b(?:looks?|looked|seems?|turned|came|comes?)\b[^.,;?!]{{0,16}}\b{_SHIFT}\b"
    r"|\b(?:colou?rs?|shade)\b[^.,;?!]{0,24}(?:\b(?:off|wrong|different|not match\w*|mismatch\w*)\b|n't match)|\boff[- ]colou?r\b"
    r"|\b(?:reject|complain)\w*\b[^.?!]{0,50}\b(?:colou?r|shade)\b|\b(?:colou?r|shade)\b[^.?!]{0,50}\b(?:reject|complain)"
    # "A black that is a bit red" (偏红的黑色) is a color to mix, not a part.
    rf"|偏[{_SHIFT_ZH}色](?!的?[{_COLOR_ZH}])|[发泛][黄红蓝绿灰暗](?!光)|(?:太|不够|有点|略|稍微?)[{_SHIFT_ZH}](?!色)"
    rf"|(?<![不经通])过于?[暗亮深浅](?!色)|(?<!对)比(?![例较])[^，。？！?]{{0,10}}[{_SHIFT_ZH}](?!色)"
    r"|颜色[^，。？！?]{0,8}(?:不[对准行]|不一[样致]|对不上|差[得太很]|偏了|有(?:问题|偏差|差别|差异)|[黄红蓝绿灰暗亮深浅]了)"
    r"|(?:有|投诉|反映)[^，。？！?]{0,4}色差|色差[^，。？！?]{0,2}(?:大(?!概)|超)", re.IGNORECASE)
# Only a question about the cause, earlier work, a color to mix or the photo itself needs another answer.
_ANOTHER_ANSWER = re.compile(
    r"(?:\bwhy\b|\bcaus(?:e|es|ed|ing)\b|为什么|为何|原因|怎么回事|导致)"
    r"(?!.*(?:\b(?:what|how) (?:do|should|can) (?:i|we)\b|怎么[办处调改]|如何[处调改]))"
    r"|\b(?:what|how) (?:did|was|were)\b|(?:上[次回]|以前|之前)[^，。]*(?:怎么|如何|什么|解决|处理)"
    r"|\bmix (?:me|us|an?|some\w*|\d)|配(?:一?[个种款点]|\s*\d)"
    r"|\b(?:recipe|prediction|photo|picture|image|lamp|light|screen) (?:is|was|looks?|came out)\b[^.,;?!]{0,12}\btoo\b"
    r"|\bis (?:the|this|that|my|our) (?:recipe|prediction|photo|picture|image|lamp|light|screen) too\b"
    r"|(?:配方|预测|照片|图片|光线|灯光?|屏幕)(?:的颜色|拍得|是不是|会不会|有点|都|也)*(?:太|偏|不够)", re.IGNORECASE | re.DOTALL)
# Mixing a color ends the talk about the part. "They don't match" does not.
_OTHER_JOB = re.compile(r"\b(?:mix|recipe for)\b|(?<!n't )(?<!not )\bmatch\b|配(?!方)|颜色的配方", re.IGNORECASE)

_MEASURE = (
    "The operator's part looks off, and nobody has measured it. Call ask_user with need 'readings'. Ask them to measure the "
    "customer's sample and their own part with the same color meter, and to send the three numbers L, a and b of each. "
    "Add that without a meter, they can put both side by side in even light and take one photo of them together. "
    "Do not ask for a color code."
)
# With a photo open, the code can tell which step is next. A small model given all three at once took the wrong one,
# and it may repeat a question word for word, so each one is written as the operator should read it.
_WHICH = (
    "The operator's part looks off, and a photo is open, but you cannot see which of its colors is which. Call ask_user with need "
    "'other' and ask: Under the photo, which number is the customer's sample, and which number is your own part? If this photo "
    "does not show both, please send one that does."
)
_COMPARE = (
    "The operator's part looks off, and this message says which color under the open photo is which. Call compare_colors with the "
    "customer's swatch as target and their own as sample."
)
_TOO_CLOSE = (
    "The operator's part looks off, but the photo cannot show the difference. Call ask_user with need 'readings' and ask: The photo "
    "is not exact enough for this. Can the customer or your pigment supplier measure both with the same color meter, and send the "
    "three numbers L, a and b of each?"
)
# "I can't tell" and "they look the same", but not "can't you see it?" (你看不出来吗).
_CANNOT_TELL = re.compile(
    r"(?<!you )\b(?:can't|cannot|couldn't|hard to|unable to) (?:really |even )?(?:tell|see|say|distinguish)\b|\bdon't know (?:which|if|whether)\b"
    r"|\b(?:look|seem|are|is)s?\b[^.,;?!]{0,16}\b(?:the same|identical|alike)\b|\bno difference\b|\bnot sure\b"
    r"|(?<!你)(?<!你们)[分看认辨]辨?不[出清开]|不确定|不知道[哪是]|(?:看|是|都|色|两个)[^，。？！?]{0,4}(?<!不)一样|差不多|没[有什么]{0,2}[区差]别",
    re.IGNORECASE)

# With a photo open, only a reply about the photo, the parts or the next step gets a note. "Thanks" and "what does ΔE00
# mean?" do not. Nothing is lost when a reply is missed, because compare_colors asks the same question.
_REPLY = re.compile(
    r"\b(?:photos?|pictures?|pics?|images?|files?|upload\w*|attach\w*|customer'?s|client'?s|theirs|mine|ours|my (?:part|piece|sample)|left|right)\b"
    r"|\b(?:no|without|have|got|own|lack)\b[^.,;?!]{0,16}\bmeter\b|\b(?:can|can't|cannot) (?:you )?see\b|\byou can't\b"
    r"|\bwhat (?:now|next)\b|\b(?:what|how) (?:do|should|can) (?:i|we) (?:do|fix|correct|change|adjust|try)\b"
    r"|^\W*(?:ok(?:ay)?\W+)?done\b|\bhere (?:it is|you go|they are)\b|\bsent (?:it|them|you)\b|\bphone\b|\benough\b"
    r"|照片|图片|相片|合照|文件|上传|添加|[发拍传]好?了|^\W*好了|在这里|手机|客户的|我们?的(?:零?件|样|产品|是|$)|左边|右边|没有?[^，。？！?]{0,6}(?:测色仪|色差仪|仪器)"
    r"|看不|看得?出|怎么[办处调改]|如何[处调改]|接下来|下一步", re.IGNORECASE)


def _gives_values(text: str) -> bool:
    return bool(HEX.search(text)) or len(numbers(text)) > 2


def looks_off(text: str) -> bool:
    """Tell whether the operator describes how a part misses its color, without any value."""
    text = text.replace("’", "'")
    return bool(_LOOKS_OFF.search(text)) and not (_ANOTHER_ANSWER.search(text) or _gives_values(text))


def _complains(text: str, workspace: Workspace) -> bool:
    # With a photo open, "is the second one darker than the third?" is about its colors, not about a part.
    return looks_off(text) and not (workspace.palette and is_about_swatches(text))


def is_open(questions: list[str], workspace: Workspace) -> bool:
    """Tell whether the operator still needs help with a part that looks off. Readings or another job settle it."""
    for question in reversed(questions):
        if _complains(question, workspace):
            return True
        if workspace.readings or _OTHER_JOB.search(question.replace("’", "'")):
            return False
    return False


def screen_only(questions: list[str], workspace: Workspace) -> bool:
    """Tell whether a complaint is open and the only readings are colors that nobody said were the two parts.

    An earlier "is the second darker than the third?" leaves such readings behind.
    """
    if not (workspace.readings and workspace.digital_readings):
        return False
    told = False
    for question in reversed(questions[:-1]):
        if _OTHER_JOB.search(question.replace("’", "'")):
            break
        told = told or told_apart(question) is not None or len(HEX.findall(question)) > 1
        if _complains(question, workspace):
            return not told
    return _complains(questions[-1], workspace)


def complaint_note(questions: list[str], workspace: Workspace) -> str:
    """Tell the model what comes next. Return nothing once there are readings to work with."""
    asked = questions[-1]
    if workspace.readings is not None or _gives_values(asked) or not is_open(questions, workspace):
        return ""
    # "3 is mine, it's too yellow" answers which color is which. It is no new complaint.
    if workspace.palette and swatches_named(asked) and is_open(questions[:-1], workspace):
        return _COMPARE
    if _complains(asked, workspace):
        return _MEASURE
    asked = asked.replace("’", "'")
    if not workspace.palette:
        return ""
    if _CANNOT_TELL.search(asked):
        return _TOO_CLOSE
    return _WHICH if _REPLY.search(asked) else ""
