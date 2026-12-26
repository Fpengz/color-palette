"""Advice must not push a sample further from its target."""

import pytest

from app.agent.advice import skips_trial, trial_reminder, wrong_way

DARK = ["darker", "redder", "yellower"]


@pytest.mark.parametrize("text", [
    "建议调暗一些，减少黄色，增加一点蓝色。", "下一轮增加一点黑色颜料。", "减少白色颜料的用量。",
    "Try a little more black.", "Make the sample a bit darker.", "Reduce the white pigment.", "Add some yellow.", "Increase the redness.",
])
def test_advice_that_makes_it_worse_is_caught(text):
    assert wrong_way(text, DARK)


@pytest.mark.parametrize("text", [
    "The sample is darker, redder, and more yellow than the target.", "Try a little less black, or a little more white.",
    "Reduce the black pigment and add a little white.", "Do not add more black.", "Make it lighter.",
    "当前颜色比目标更暗、更红、更黄。", "减少一点黑色或深色颜料，或者增加一点白色来调亮颜色。", "不要增加黑色颜料。",
    "Add more white to the colored base.", "Add a little white to the measured sample.",
    "Add blue to offset the yellow.", "加一点蓝色来抵消黄色。", "增加蓝色以中和黄色。",
])
def test_good_advice_and_descriptions_are_kept(text):
    assert not wrong_way(text, DARK)


def test_nothing_is_judged_without_a_plan():
    assert not wrong_way("Add more black.", [])


@pytest.mark.parametrize("text,skips", [
    ("You can proceed with these recipes for production.", True), ("No further action is needed.", True),
    ("现在可以进行下一步操作，准备生产所需材料。", True), ("如果没问题就可以开始生产。", True),
    ("This is an uncalibrated digital estimate, not a production recipe.", False),
    ("Make a small trial before you start production.", False), ("这是一个数字估计，不建议直接用于生产。", False),
    ("建议进行小规模试生产以确认效果。", False), ("建议先做一个小样，确认效果后再进行大生产。", False),
    ("Use natural resin and ultramarine.", False),
])
def test_an_estimate_is_never_sent_to_production(text, skips):
    assert skips_trial(text) is skips


def test_a_recipe_answer_always_asks_for_a_trial():
    assert trial_reminder("You can now make the batch.", "en").startswith("This is an uncalibrated estimate")
    assert "小样" in trial_reminder("现在可以配料了。", "zh")
    assert trial_reminder("可以尝试加一点红色。", "zh")
    assert not trial_reminder("Make one small trial first.", "en") and not trial_reminder("建议先试制。", "zh")
