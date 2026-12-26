from itertools import product

import pytest

from app.agent.grounding import Evidence, GroundedText, grounded, masses, numbers, target_first


@pytest.mark.parametrize("text,expected", [
    ("Mix 5 kg of #D8503F", [5]), ("配制250克", [0.25]), ("五公斤", [5]), ("两千克", [2]), ("half a kilo", [0.5]),
    ("1,200 kg", [1200]), ("2 lb", [0.90718474]), ("10斤", [5]), ("５ｋｇ", [5]), ("十三公斤", [13]), ("5 kgs, 300 g", [5, 0.3]),
    ("Lab 60, 0, 2", []),
])
def test_masses_are_read_with_their_units(text, expected):
    assert masses(text) == pytest.approx(expected)


@pytest.mark.parametrize("text,expected", [
    ("ΔE00 for 60, -2, 3 and 52.3 0 0", [60, -2, 3, 52.3, 0, 0]), ("L60 a0 b2", [60, 0, 2]),
    ("L*=57.2 a*=0.8 b*=−4.1 under D65", [57.2, 0.8, -4.1]), ("#D8503F CIEDE2000", []), ("200-230", [200, 230]),
])
def test_numbers_skip_names_and_colors(text, expected):
    assert numbers(text) == expected


def test_readings_must_appear_together_and_in_order():
    evidence = Evidence()
    evidence.add_text("Target 60, 0, 2 and sample 57.2, 0.8, 4.1")
    assert evidence.has_reading((60, 0, 2)) and evidence.has_reading((57.2, 0.8, 4.1))
    assert not evidence.has_reading((60, 2, 0))
    assert not evidence.has_reading((60, 0.8, 4.1))


def test_a_batch_may_be_doubled_only_when_asked():
    evidence = Evidence()
    evidence.kilograms.append(5)
    assert not evidence.has_mass(10)
    evidence.add_text("Double the last batch", operator=True)
    assert evidence.has_mass(10)


@pytest.mark.parametrize("sentence,allowed", [
    ("Use 2.46 kg of red.", True), ("Use 2463 g of red.", True), ("Use 3 kg of red.", False),
    ("Red is 49.3% of the recipe.", True), ("Add 5% more carbon black.", False), ("把色粉增加 5%。", False),
    ("Use **3** kg of red.", False), ("Use **2.46** kg of `red`.", True), ("Add **5**% white.", False),
    ("| Red | 3 |", False), ("| Red | 2.46 | 49.3 |", True), ("| 1 | Red | 2463 |", True), ("| Material | kg |", True),
    ("Set the barrel to 210 °C.", False), ("The peak covers 50% of the plot.", True), ("Repeat it three times.", True),
])
def test_unsupported_doses_are_rejected(sentence, allowed):
    evidence = Evidence()
    evidence.kilograms.append(2.4631)
    evidence.percentages.append(49.262)
    assert evidence.supports(sentence) is allowed


def compared(question="目标 28, 0, -0.5，实测 26.8, 0.3, 0.6。炭黑要减多少？"):
    """Evidence once a tool has found the sample 1.2 darker than the target."""
    evidence = Evidence()
    evidence.add_text(question, operator=True)
    evidence.add_result('{"delta_e_00": 1.48, "sample_minus_target": [-1.2, 0.3, 1.1]}')
    return evidence


@pytest.mark.parametrize("sentence", [
    # The first was a real answer from qwen3:8b.
    "炭黑需减少约 1.2 单位以接近目标色。", "炭黑需要减少约 1.2 的亮度差异来接近目标颜色。", "建议将炭黑减少 1.2%。", "| 炭黑 | 1.2 |",
    "亮度差 1.2，炭黑也应减少 1.2。", "Reduce carbon black by 1.48 ΔE.", "Since L* is 1.2 low, reduce carbon black by the same 1.2.",
])
def test_a_color_difference_is_never_a_dose(sentence):
    assert grounded(sentence, compared()) == ("", 1)


@pytest.mark.parametrize("sentence", [
    # The first three are real answers from qwen3:8b.
    "To reduce the carbon black, adjust the recipe to decrease its amount by the difference in the L-value (1.2 units).",
    "To reduce the carbon black, adjust the recipe to decrease its amount by the difference in the L\\* value (1.2 units).",
    'To adjust, you need to reduce the carbon black by the amount corresponding to the difference in the "a" and "b" values.',
    "Lower it by the ΔL* value.", "The amount to remove is the same as the L* difference.", "Carbon black needs to go down by the ΔL of 1.2.",
    "炭黑应减少的量等于亮度差 1.2。", "按照 L* 差值（1.2）减少炭黑。", "将炭黑减少与亮度差相同的量。", "炭黑的添加量应减去 L* 差值 1.2。",
])
def test_a_dose_may_not_be_set_by_a_color_difference(sentence):
    assert grounded(sentence, compared()) == ("", 1)


@pytest.mark.parametrize("sentence", [
    "Reduce the carbon black a little to compensate for the 1.2 difference.", "You need to raise L* by the difference of 1.2.",
    "Reduce the carbon black by a small amount until the difference is below 1.", "The last change reduced the difference by 2.249.",
    "The amount of carbon black does not follow directly from the L* difference.",
    "根据亮度差 1.2，建议适当减少炭黑。", "减少炭黑以弥补 1.2 的亮度差。", "按照色差方向减少炭黑。", "不同炭黑用量对应的色差不同。",
])
def test_advice_may_mention_a_color_difference(sentence):
    assert grounded(sentence, compared()) == (sentence, 0)


@pytest.mark.parametrize("sentence", [
    "炭黑减半即可。", "减少两成炭黑。", "可添加百分之二的钛白粉。", "把炭黑减少三分之一。", "色母按 1:50 添加。", "白色加 2 份。",
    "提高亮度可增加 5% 白色。", "要匹配目标颜色，用 2%。", "料温建议 210℃以上。", "螺杆转速调到 300 转。", "背压设为 5 MPa。", "干燥两小时。",
    # This was a real answer too.
    "The typical loading of carbon black for a deep black generally ranges from **3% to 5% by weight**.",
    "Cut the carbon black by a third.", "Double the red pigment.", "Use a let-down ratio of 1:50.", "The sample is too dark, so add 5% white.",
    "Bumping up white by around 3% should fix the lightness.", "Raise the melt temperature by ten degrees.", "Dry the resin for four hours.",
    "Run the screw at 300 rpm.", "- Carbon black: 0.4%",
])
def test_amounts_and_settings_nobody_supplied_are_withheld(sentence):
    assert grounded(sentence, compared()) == ("", 1)


@pytest.mark.parametrize("sentence", [
    "色差为 ΔE00 1.48，样品偏暗、偏红、偏黄。", "样品比目标颜色暗 1.2，红 0.3，黄 1.1。", "减少炭黑可使 L* 提高 1.2 左右。", "| L* | -1.2 |",
    "建议先减少少量炭黑，做 2 个小样后重新测量。", "建议添加更强的近 200° 色相颜料。", "目标 (28, 0, -0.5)，实测 (26.8, 0.3, 0.6)。",
    "The sample is 1.2 darker, 0.3 redder and 1.1 yellower than the target.", "Less carbon black should raise L* by about 1.2.",
    "Too much carbon black lowers L*, and yours is 1.2 low.", "Use the same carbon black grade, such as N330.",
    "About 80% of the difference is from lightness.", "Double-check the carbon black lot.", "1. Reduce the carbon black.",
    "The amount of carbon black needs a calibration trial.", "Measure twice under D65/10°.",
])
def test_color_values_and_advice_are_shown(sentence):
    assert grounded(sentence, compared()) == (sentence, 0)


@pytest.mark.parametrize("question,reply,shown", [
    ("炭黑要减多少？", "大约 1.2。", False), ("差多少？", "大约 1.2。", True),
    ("How much carbon black should I remove?", "About 1.2.", False), ("How dark is the sample?", "About 1.2.", True),
])
def test_a_short_reply_is_about_the_last_question(question, reply, shown):
    assert bool(grounded(reply, compared(question))[0]) is shown


@pytest.mark.parametrize("sentence,shown", [
    ("炭黑的用量是 **66.6 克**。", True), ("Carbon black is 0.07 kg.", True), ("炭黑占 1.33%。", True), ("| 炭黑 | 66.6 | 1.332 |", True),
    ("Use 70 g of carbon black.", False), ("Use 0.1 kg of carbon black.", False), ("炭黑占 1.5%。", False),
    # Only a total is always 100%.
    ("| Total | 0.0666 | 100% |", True), ("| 合计 | 5 | 100 |", False), ("Increase the carbon black by 100%.", False),
])
def test_a_recipe_amount_may_be_shortened_but_not_changed(sentence, shown):
    evidence = Evidence()
    evidence.kilograms.append(0.0666)
    evidence.percentages.append(1.332)
    assert evidence.supports(sentence) is shown


@pytest.mark.parametrize("sentence,shown", [
    ("210 °C may be too hot for this resin.", True), ("炭黑已经是 0.8%。", True), ("Lower the barrel to 200 °C.", False),
    ("Lower it by 10 degrees.", False), ("炭黑降到 0.5%。", False),
])
def test_only_the_operators_own_settings_are_repeated(sentence, shown):
    evidence = Evidence()
    evidence.add_text("The barrel is at 210 C with 0.8% carbon black, and the part is yellow.", operator=True)
    assert evidence.supports(sentence) is shown


def test_a_share_of_the_photo_is_not_a_dose():
    evidence = Evidence()
    evidence.coverage.append(18.4)
    assert evidence.supports("Red covers 18.4% of the photo.")
    assert not evidence.supports("Use 18.4% red pigment.")


def test_material_names_are_not_amounts():
    evidence = Evidence()
    evidence.add_materials(["BK-101", "Red"])
    assert evidence.supports("Use less BK-101.")
    assert not evidence.supports("Use 101 g of BK-101.")
    # A material called "Red" is still a color in a sentence.
    assert not evidence.supports("Double the red.")


def test_a_list_number_does_not_end_a_sentence():
    text = GroundedText(Evidence())
    answer = "1. 炭黑减少 5%。\n2. 重新打样。"
    assert ("".join(map(text.feed, answer)) + text.finish()).strip() == "2. 重新打样。"
    assert text.withheld == 1


def test_streamed_text_is_checked_by_sentence():
    text = GroundedText(Evidence())
    assert text.feed("The sample is darker. Add 5") == "The sample is darker."
    assert text.feed(" kg of white. Then ") == ""
    assert text.feed("remeasure.") == ""
    assert text.finish() == " Then remeasure."
    assert text.withheld == 1


A, B = (60, 0, 2), (57.2, 0.8, 4.1)


@pytest.mark.parametrize("text,expected", [
    ("Compare Lab 60, 0, 2 vs 57.2, 0.8, 4.1", True), ("60 0 2 和 57.2 0.8 4.1 差多少", True),
    ("Target 60, 0, 2, we measured 57.2, 0.8, 4.1", True), ("Sample 60, 0, 2, target 57.2, 0.8, 4.1", False),
    ("打出来的板子是 60, 0, 2，客户标准是 57.2, 0.8, 4.1", False), ("57.2, 0.8, 4.1 against the standard 60, 0, 2", True),
    ("Is 60, 0, 2 darker than 57.2, 0.8, 4.1?", None), ("60, 0, 2 is the target and 57.2, 0.8, 4.1 the sample", None),
    ("60, 0, 2 (target) vs 57.2, 0.8, 4.1", None), ("60, 0, 2 是目标，57.2, 0.8, 4.1 是样品", None),
    ("60, 0, 2 target, 57.2, 0.8, 4.1 sample", None), ("Only 60, 0, 2", None),
])
def test_the_operators_wording_decides_which_value_is_the_target(text, expected):
    assert target_first(text, A, B) is expected
    assert target_first(text, B, A) is (None if expected is None else not expected)


@pytest.mark.parametrize("theirs,ours", [
    ("客户的样品 {}", "我的件 {}"), ("客户样板 {}", "我们的 {}"), ("客户的标准样 {}", "我的零件 {}"), ("客户的 {}", "我的 {}"),
    ("客户给的样 {}", "我们做的 {}"), ("客户：{}", "我的：{}"), ("客户的是 {}", "我们的是 {}"), ("对方的样品 {}", "自己的 {}"),
    ("customer {}", "mine {}"), ("The customer's sample is {}", "my part is {}"), ("Customer sample: {}", "Our part: {}"),
    ("Their sample {}", "our sample {}"), ("Client's approved sample {}", "We got {}"), ("theirs {}", "ours {}"),
    ("My customer's sample is {}", "my part is {}"), ("Our client's sample: {}", "ours: {}"), ("Customer’s sample: {}", "mine: {}"), ("customers sample {}", "my sample {}"), ("我们客户的样品 {}", "我们的件 {}"),
])
def test_the_customers_sample_is_the_target(theirs, ours):
    a, b = "60, 0, 2", "57.2, 0.8, 4.1"
    assert target_first(f"{theirs.format(a)}, {ours.format(b)}", A, B) is True
    assert target_first(f"{ours.format(b)}, {theirs.format(a)}", A, B) is True
    assert target_first(f"{theirs.format(b)}, {ours.format(a)}", A, B) is False


@pytest.mark.parametrize("text", [
    "客户说我的样品 57.2, 0.8, 4.1，目标是 60, 0, 2", "客户说样品偏黄，样品 57.2, 0.8, 4.1，标准 60, 0, 2", "客户测的是 57.2, 0.8, 4.1，标准是 60, 0, 2",
    "The customer says sample 57.2, 0.8, 4.1 is off, target 60, 0, 2", "The customer says our sample is off: 57.2, 0.8, 4.1, target 60, 0, 2", "The customer measured 57.2, 0.8, 4.1, the target is 60, 0, 2",
    "Our target is 60, 0, 2 and we got 57.2, 0.8, 4.1", "My target 60, 0, 2, my part 57.2, 0.8, 4.1", "我们的标准 60, 0, 2，我的件 57.2, 0.8, 4.1",
])
def test_a_customer_who_is_only_mentioned_changes_nothing(text):
    assert target_first(text, A, B) is True


@pytest.mark.parametrize("text", [
    "客户的样品和我的件分别是 60, 0, 2 和 57.2, 0.8, 4.1", "我的件和客户的样品分别是 57.2, 0.8, 4.1 和 60, 0, 2",
    "My part and the customer's sample are 57.2, 0.8, 4.1 and 60, 0, 2", "60, 0, 2 是客户的，57.2, 0.8, 4.1 是我的", "样品 60, 0, 2，我的件 57.2, 0.8, 4.1",
    "57.2, 0.8, 4.1 is mine, 60, 0, 2 is the customer's", "60, 0, 2 (customer), 57.2, 0.8, 4.1 (mine)", "The customer's sample is 60, 0, 2, we got 57.2, 0.8, 4.1",
])
def test_labels_after_the_values_or_in_a_list_count_too(text):
    assert target_first(text, A, B) is True


@pytest.mark.parametrize("text", [
    "My part looks yellower than the customer's: 60, 0, 2 and 57.2, 0.8, 4.1", "My part is off. 60, 0, 2 vs 57.2, 0.8, 4.1",
    "60, 0, 2 against our 57.2, 0.8, 4.1, the standard is lighter", "客户说我的件偏黄。60, 0, 2 和 57.2, 0.8, 4.1", "60, 0, 2，我的 57.2, 0.8, 4.1，标准浅一点",
])
def test_a_doubt_about_whose_value_it_is_is_left_to_the_model(text):
    assert target_first(text, A, B) is None


@pytest.mark.parametrize("text", [
    "The sample is 57.2, 0.8, 4.1, my goal is 60, 0, 2", "样品 57.2, 0.8, 4.1，我要的是 60, 0, 2", "样品 57.2, 0.8, 4.1，我们要的颜色 60, 0, 2",
    "样品 57.2, 0.8, 4.1，我们的色板 60, 0, 2", "客户给的样品 60, 0, 2，这批货 57.2, 0.8, 4.1", "这批货 57.2, 0.8, 4.1，标准 60, 0, 2", "我们要 60, 0, 2，实测 57.2, 0.8, 4.1", "My color should be 60, 0, 2, measured 57.2, 0.8, 4.1",
])
def test_the_operators_goal_is_not_their_part(text):
    assert target_first(text, A, B) is True
    assert target_first(text, B, A) is False


@pytest.mark.parametrize("text", [
    "Target and sample: 60, 0, 2 and 57.2, 0.8, 4.1", "Target vs sample: 60, 0, 2 vs 57.2, 0.8, 4.1", "Target compared to sample: 60, 0, 2 and 57.2, 0.8, 4.1",
    "Compare target and sample: 60, 0, 2, 57.2, 0.8, 4.1", "Goal and sample: 60, 0, 2 and 57.2, 0.8, 4.1", "Sample and target: 57.2, 0.8, 4.1 and 60, 0, 2",
    "目标和样品：60, 0, 2，57.2, 0.8, 4.1", "目标与实测分别为 60, 0, 2 和 57.2, 0.8, 4.1", "样品和标准：57.2, 0.8, 4.1，60, 0, 2",
])
def test_two_labels_before_both_values_never_swap_them(text):
    assert target_first(text, A, B) in (None, True)


@pytest.mark.parametrize("targets,samples,gaps,joiner", [
    (["Target", "Our standard is", "The customer's sample is", "My goal is", "Our spec is", "We want", "The approved sample is", "Master"],
     ["Sample", "My sample is", "We measured", "mine", "Our part:", "This batch is", "The trial came out", "The new plaque is"], [", ", " and ", ". ", " vs "], " and "),
    (["目标", "我们的标准是", "客户要的是", "我要的是", "我们的色板", "客户的样品", "客户给我的样板是", "标样"],
     ["样品是", "我的样品", "实测", "我们测出来", "我的件", "这批货", "成品", "自己的"], ["，", "；", "。", "，但是"], "和"),
])
def test_no_pair_of_labels_swaps_the_values(targets, samples, gaps, joiner):
    a, b = "60, 0, 2", "57.2, 0.8, 4.1"
    texts = [text for target, sample, gap in product(targets, samples, gaps) for text in (
        f"{target} {a}{gap}{sample} {b}", f"{sample} {b}{gap}{target} {a}", f"{a} {target}{gap}{b} {sample}",
        f"{target}{joiner}{sample}: {a}, {b}", f"{sample}{joiner}{target}: {b}, {a}")]
    assert [text for text in texts if target_first(text, A, B) is False] == []


@pytest.mark.parametrize("text", ["Sample 57.2, 0.8, 4.1, our spec 60, 0, 2", "The sample 57.2, 0.8, 4.1 vs our spec 60, 0, 2", "样品 57.2, 0.8, 4.1，产品标准色 60, 0, 2",
    "Sample 57.2, 0.8, 4.1 from my part, spec 60, 0, 2", "Sample 57.2, 0.8, 4.1 from batch 12, spec 60, 0, 2",
])
def test_a_specification_is_never_taken_for_the_part(text):
    assert target_first(text, A, B) is not False


def test_colors_use_the_same_order():
    assert target_first("How different do #D8503F and #D0362B look?", "#D0362B", "#D8503F") is False


def test_a_ratio_may_restate_two_known_masses_in_the_same_sentence():
    evidence = Evidence()
    evidence.add_text("把批次从 5 公斤改成 10 公斤", operator=True)
    assert evidence.supports("批次从 5 公斤改成 10 公斤，用量翻倍。")
    assert evidence.supports("From 5 kg to 10 kg, every amount doubles.")
    # Without both masses beside it, or with one nobody gave, it is still a dose.
    assert not evidence.supports("Double the black.")
    assert not evidence.supports("From 5 kg to 10 kg, use three quarters of the black.")
    assert not evidence.supports("Going from 5 kg to 15 kg, add 300% more black.")


@pytest.mark.parametrize("text,supported", [
    ("当前颜色的ΔE00值为3.4，属于轻微偏移。", False), ("The ΔE00 is 7.9, a slight shift.", False),
    ("It is off by about 7.9 ΔE.", False), ("色差约为 4.2。", False), ("**ΔE00: 3.4** is easy to see.", False),
    ("ΔE00 是 3.3。", True), ("**ΔE00: 3.31** is easy to see.", True), ("The sample is **3.3 ΔE00** away.", True),
    ("A ΔE00 value of less than 1.5 is hard to see.", True), ("ΔE00 大于 2.5 通常可见。", True),
    ("A ΔE of 1 is small.", True), ("The sample is darker.", True), ("Use 3.4 kg of resin.", True),
])
def test_a_color_difference_must_come_from_a_tool(text, supported):
    evidence = Evidence()
    evidence.add_result('{"delta_e_00": 3.306, "sample_lab": [57.2, 0.8, 4.1]}')
    assert evidence.supports_difference(text) is supported
