"""Which messages describe a part that looks off, so that the assistant asks for readings first."""

import pytest

from app.agent.complaint import complaint_note, is_open, looks_off, screen_only
from app.agent.workspace import Workspace

READINGS = {"target": [60, 0, 2], "measured": [57.2, 0.8, 4.1]}
COMPLAINT, PHOTO = "客户说我的件偏黄，该怎么办？", {"colors": [{"hex": "#F2E8CB"}, {"hex": "#EDECE3"}]}
MEASURE, WHICH = "one photo of them together", "which number is the customer's sample"
COMPARE, TOO_CLOSE = "Call compare_colors", "not exact enough"


@pytest.mark.parametrize("message", [
    "The customer says my part looks too yellow. I have no idea about color, what do I do?", "Is my sample too yellow?",
    "My part came out darker than the sample, what now?", "Our black parts aren't black enough. How do I fix it?",
    "The customer rejected this batch because the color is off.", "Customer says the color doesn't match.", "The color doesn’t match the customer’s sample",
    "The housings came out a little yellowish and the client is unhappy.", "It's more yellow than the approved sample",
    "This 500 kg batch came out too yellow", "My part is too yellow and I don't know why. What should I do?",
    "客户说我的件偏黄，我不懂颜色，该怎么办？", "我的样品是不是偏黄？", "做出来的产品比样板深，怎么办？", "我们的黑色件不够黑，怎么调？",
    "这批货颜色不对，客户要退货", "客户说有色差，我该怎么办？", "新到的色母做出来颜色有点红，怎么办", "注塑出来的件有点发黄", "客户嫌颜色太深",
    "这批 500 公斤的货颜色偏黄", "件偏黄，不知道为什么，该怎么办？", "在日光灯下偏黄",
])
def test_a_part_that_looks_off_has_to_be_measured(message):
    note = complaint_note([message], Workspace())
    assert "same color meter" in note and "photo" in note
    # With readings open, Chromix can work out the difference itself.
    assert not complaint_note([message], Workspace(readings=READINGS))


@pytest.mark.parametrize("message", [
    "Is the second color darker than the third?", "Is swatch 2 more yellow than swatch 3?", "Is the first one yellower than the fourth?",
    "第二个颜色比第三个深吗？", "第二个比第三个深多少？", "第三个颜色是不是偏黄？", "2号比3号黄吗？",
])
def test_comparing_the_colors_in_a_photo_is_no_complaint(message):
    workspace = Workspace(palette=PHOTO)
    assert not is_open([message], workspace) and not complaint_note([message], workspace)
    # After a complaint, it only says which color is meant.
    assert is_open([COMPLAINT, message], workspace) and COMPARE in complaint_note([COMPLAINT, message], workspace)


@pytest.mark.parametrize("message,note", [
    ("我已添加你需要的文件。", WHICH), ("我没有测色仪", WHICH), ("左边是客户的，右边是我的", WHICH), ("你看不出来吗？", WHICH), ("You can't tell from the photo?", WHICH),
    ("第二个是客户的，第一个是我的", COMPARE), ("2 and 1", COMPARE), ("1 is mine, it's too yellow", COMPARE), ("客户的是2，我的是1，我的偏黄", COMPARE),
    ("I can’t tell, they look the same in the photo", TOO_CLOSE), ("I don't know which is mine", TOO_CLOSE), ("照片里看起来一样，我分不出来", TOO_CLOSE), ("看不出区别", TOO_CLOSE),
    ("另一个客户也说颜色偏红", MEASURE), ("Another customer says the parts look too dark", MEASURE),
    ("I uploaded it", WHICH), ("Here is the picture", WHICH), ("I don't have a meter", WHICH), ("Done", WHICH), ("I've sent it", WHICH), ("好了", WHICH), ("拍好了", WHICH), ("深一点的是我的", WHICH), ("What should I do now?", WHICH), ("照片发了，接下来怎么办？", WHICH),
    # Another subject gets its own answer.
    ("Thanks", None), ("谢谢", None), ("What does ΔE00 mean?", None), ("什么是同色异谱？", None), ("How much does a color meter cost?", None),
    ("What is the minimum resin share?", None), ("Remember we always use PP", None),
    ("用 5 公斤配第一个颜色", None), ("Match the second color", None), ("#F2E8CB 是我的，#EDECE3 是客户的", None),
    ("客户的样品 92.1 -0.5 3.2，我的件 90.8 0.1 8.9", None), ("customer 92 0 3, mine 90 0 9", None),
])
def test_a_photo_of_both_parts_leads_to_one_next_step(message, note):
    given = complaint_note([COMPLAINT, message], Workspace(palette=PHOTO))
    assert [text for text in (WHICH, COMPARE, TOO_CLOSE, MEASURE) if text in given] == ([note] if note else []) and bool(given) == bool(note)
    # Readings settle the complaint. Without one, the photo may be there for something else.
    assert not complaint_note([COMPLAINT, message], Workspace(palette=PHOTO, readings=READINGS))
    assert looks_off(message) or not complaint_note(["Match this photo", message], Workspace(palette=PHOTO))


@pytest.mark.parametrize("later,still_open", [
    (["我没有测色仪", "我已添加你需要的文件。"], True), (["要改配方吗？", "一共 500 公斤"], True), (["They don’t match at all"], True),
    (["Mix 5 kg of #D8503F", "What should I try next?"], False), (["用第二个颜色配 3 公斤"], False), (["Match the second color", "Thanks"], False),
    (["Mix 5 kg of #D8503F", "The customer says it's too dark"], True),
])
def test_a_complaint_stays_open_until_another_job(later, still_open):
    assert is_open([COMPLAINT, *later], Workspace()) is still_open
    assert not is_open([COMPLAINT, "好的"], Workspace(readings=READINGS)) and not is_open(later[:1], Workspace())


@pytest.mark.parametrize("message", [
    # A color to mix.
    "Mix 3 kg of a nice dark green", "Mix 5 kg of #000000. Why is it not black enough?", "Mix me something lighter than that",
    "Mix 5 kg a bit darker than the sample", "Is this recipe too dark?", "The recipe looks too dark",
    "配 3 公斤深绿色", "帮我配一个偏蓝的黑色", "帮我配一个稍红的灰", "用 5 公斤配 #000000，为什么不够黑？",
    "帮我配 5 公斤，要比样板深一点", "这个配方是不是太深了？", "#D8503F 比 #D0362B 深吗？",
    # Readings in the message.
    "Target Lab 60, 0, 2, we measured 57.2, 0.8, 4.1. Is it too yellow?", "标准 L52.1 a-0.4 b-1.2，样品 L50.8 a-0.2 b0.3，偏黄吗？",
    # A cause, earlier work or general knowledge.
    "Why do white parts turn yellowish with age?", "What did we do last time it was too yellow?", "What does ΔE00 mean?",
    "我的件发黄是什么原因？", "上次偏黄是怎么解决的？", "什么是色差？", "色差大概多少算小？",
    # The photo, not the part.
    "My photo is too dark, can you still read it?", "照片太暗了怎么办？", "光线有点太亮",
    # Color words that describe no problem.
    "We always run black and gray parts.", "Do lighter parts cost more than darker parts?", "Match the color in my photo",
    "记住，我们只做黑色和灰色的件", "不过黑色件还好", "比例里黑的放多少？", "发蓝光的灯波长是多少？", "PP 做深黑色，炭黑一般加多少？",
])
def test_other_messages_come_without_the_note(message):
    assert not looks_off(message)


@pytest.mark.parametrize("questions,expected", [
    # Two colors compared on the screen say nothing about a part.
    ([COMPLAINT], True), (["Is the second color darker than the third?", COMPLAINT], True), ([COMPLAINT, "2 is theirs, 1 is mine"], True),
    # Once the operator has said whose colors they are, the readings belong to the complaint.
    ([COMPLAINT, "2 is theirs, 1 is mine", "What should I try next?"], False), ([COMPLAINT, "2 is theirs, 1 is mine", "It is still too yellow"], False),
    ([COMPLAINT, "2 is theirs, 1 is mine", "Mix 5 kg of #D8503F", COMPLAINT], True),
    (["Is the second color darker than the third?"], False),
])
def test_screen_colors_do_not_settle_a_complaint(questions, expected):
    assert screen_only(questions, Workspace(palette=PHOTO, readings=READINGS, digital_readings=True)) is expected
    assert not screen_only(questions, Workspace(palette=PHOTO, readings=READINGS)) and not screen_only(questions, Workspace(palette=PHOTO))
