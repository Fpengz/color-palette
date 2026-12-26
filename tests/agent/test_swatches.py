"""Which color under a photo is meant."""

import pytest

from app.agent.swatches import is_about_swatches, swatch_number, swatches_named, told_apart


@pytest.mark.parametrize("reference,number", [
    ("swatch 2", 2), ("2", 2), ("color #3", 3), ("Colour 3", 3), ("the third one", 3), ("3rd", 3), ("eighth", 8), ("第三个", 3), ("第 3 种颜色", 3),
    ("三号", 3), ("第八个", 8), ("12", 12), ("number 4", 4), ("color number 4", 4), ("No. 4", 4), ("编号 4", 4), ("4号", 4),
    ("red", None), ("selected", None), ("the third batch", None), ("60, 0, 2", None), ("#D8503F", None), ("", None),
])
def test_one_color_is_read_by_its_position(reference, number):
    assert swatch_number(reference) == number


@pytest.mark.parametrize("text,named", [
    ("The fourth is the customer's and the third is mine", {3, 4}), ("4 customer, 3 mine", {3, 4}), ("第四个是客户的，第三个是我的", {3, 4}),
    ("4是客户的3是我的", {3, 4}), ("三号是我的，六号是客户的", {3, 6}), ("I added the file you asked for.", set()), ("我已添加你需要的文件。", set()),
    # Readings, color codes and color names give no position.
    ("ΔE 2.5", set()), ("I measured 4.5 and 0.3", set()), ("#123456 是客户的", set()), ("白的是客户的，黄的是我的", set()), ("第一次发的照片，the first photo", set()),
])
def test_every_position_in_a_message_is_found(text, named):
    assert {*swatches_named(text)} == named


@pytest.mark.parametrize("text", [
    "The fourth is the customer's and the third is mine", "The third is mine, the fourth is the customer’s", "customer: 4, mine: 3", "#4 is theirs, #3 is ours",
    "My customer's is number 4, mine is number 3", "The sample is 4 and mine is 3", "4 is the standard, 3 is our production part", "The customer gave me number 4, mine is 3",
    "The customer says 3 is mine and 4 is theirs", "My sample is 3, the customer's sample is 4", "In my photo 4 is the sample and 3 is mine",
    "第四个是客户的，第三个是我的", "我的是第三个，客户的是第四个", "客户4，我3", "样品是4号，我的是3号", "样板是4号，产品是3号", "我觉得 4 号是客户的，3 号是我的",
    "我们觉得3号是我们的，4号是客户的", "客户说3号是我的，4号是他们的", "我客户的是4号，我的是3号", "第四个是客户给我的样品，第三个是我的件", "3号是我的产品，4号是客户的产品",
    "The customer's is 4 and mine is 3.", "No.4 is the customer's, No.3 is mine.", "4 is the customer's 3 is mine", "3 is mine, which is yellower than the customer's 4",
    "Mine and the customer's are 3 and 4", "我的件和客户的样品分别是3和4", "3是我的，比客户的4黄",
    # The question asks for the customer's number first.
    "4 and 3", "4, 3", "number 4 and number 3", "4和3", "4号，3号",
])
def test_the_operator_says_which_color_is_whose(text):
    assert told_apart(text) == (4, 3)


@pytest.mark.parametrize("text", ["4 is the sample, my goal is 3", "4号是样品，我要的是3号", "客户给我的是4号，3号是样品"])
def test_a_goal_is_not_the_operators_part(text):
    assert told_apart(text) is None


def test_both_parts_can_be_one_color():
    assert told_apart("They are both the third color") == told_apart("两个都是3号") == (3, 3)
    assert told_apart("Both parts are in the photo, 3 is mine") is None


@pytest.mark.parametrize("text", [
    "The fourth is the customer's", "4 is not mine, 3 is", "4号不是我的，3号才是", "2 and 3 are both mine", "4 is what I sent to the customer, 3 is what they sent",
    "第三个是给客户做的，第四个是客户的样品", "左边是客户的，右边是我的", "Is the second color darker than the third?", "I have 2 machines and 3 people", "2, 3 and 4",
    "The customer's sample and my part", "I added the file you asked for.",
    # A comparison names both owners, but not whose number is whose.
    "My part looks too yellow compared to the customer's sample, 4 and 3", "Mine does not match the customer's: 4 and 3", "My part is too yellow. 4 and 3",
    "The customer's sample is lighter than 3, which is mine, so it must be 4", "4 and our 3, the standard is lighter", "4, our 3, the standard is lighter",
    "The customer's is not 3, mine is not 4", "4 and 3, mine is yellower than the customer's", "我的件比客户的样品黄，4和3", "我的件跟客户的样品不一样，4和3",
    "客户说我的件偏黄。4和3", "4和我的3，标准浅一点", "客户的不是3，我的不是4",
])
def test_a_doubt_about_whose_color_it_is_stays_a_doubt(text):
    assert told_apart(text) is None


@pytest.mark.parametrize("text,about", [
    ("Is the second color darker than the third?", True), ("Is swatch 2 too yellow?", True), ("Is number 2 too yellow?", True), ("第三个是不是偏黄？", True), ("2号比3号黄吗？", True),
    ("The second batch is too yellow", False), ("第二批货偏黄", False), ("第二个件偏黄", False), ("3 号机做的件偏黄", False), ("3号那批偏黄", False),
])
def test_a_part_or_batch_is_not_a_photo_color(text, about):
    assert is_about_swatches(text) is about
