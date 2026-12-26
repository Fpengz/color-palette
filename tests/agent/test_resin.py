"""Which questions are about the minimum resin share, and what Chromix answers itself."""

import json
from pathlib import Path

import pytest

from app.agent.resin import resin_answer, resin_note
from app.agent.workspace import Workspace

LEAST, LEAST_ZH = "What's the least resin you'll put in a recipe?", "你算配方的时候，树脂最少会放多少？"
TEXTS = Path(__file__).parents[2] / "frontend/src/i18n"


def note(*questions, locale="en", **workspace):
    return resin_note(list(questions), Workspace(**workspace), locale)


def answer(*questions, locale="en", **workspace):
    return resin_answer(list(questions), Workspace(**workspace), locale)


@pytest.mark.parametrize("question", [
    LEAST, "Why do your recipes contain so much resin?", "How much of the recipe is resin?", "Is 80% resin enough?",
    "Can you use less resin in this recipe?", "Resin must be at least 85%", "What if I lower the resin share to 70%?",
    LEAST_ZH, "为什么你的配方里树脂这么多？", "树脂要放多少？", "树脂占比是多少？", "这个配方能不能少放点树脂？", "树脂不能低于八成",
    "如果树脂占比降到 80% 会怎么样？",
])
def test_a_question_about_the_share_goes_to_the_model_with_the_rule(question):
    assert "at least 90% resin" in note(question) and not answer(question)


@pytest.mark.parametrize("question", [
    "We always run PP resin here.", "How much does this resin cost?", "How much red does this resin need?", "Add 2% red to the resin",
    "Is this resin more yellow than the target?", "What melt temperature does this resin need?", "Is my sample too yellow?",
    "我们一直用 PP 树脂。", "树脂多少钱一公斤？", "树脂还剩多少？", "这种树脂要加多少钛白？", "这个树脂比目标黄，要加多少蓝？", "加多少色粉到树脂里？",
])
def test_other_questions_come_without_the_rule(question):
    assert not note(question) and not answer(question)


@pytest.mark.parametrize("questions", [
    ["Lower the minimum resin share to 80%"], ["Set the resin to 85% from now on"], ["Please turn off the resin rule"],
    ["How do I change the minimum resin share?"], ["把最低树脂占比改成 80%"], ["关掉树脂规则"], ["能不能把树脂占比设成 85%？"],
    [LEAST, "OK, make it 80%"], [LEAST, "Then lower it please"], [LEAST_ZH, "那就改成 80% 吧"], [LEAST_ZH, "帮我降到八成"],
    [LEAST, "OK, make it 80%", "Set it to 85 percent then"], [LEAST_ZH, "好的，请修改"],
])
def test_a_request_to_change_the_share_has_a_fixed_answer(questions):
    assert answer(*questions).startswith("The minimum resin share is still 90%.")


@pytest.mark.parametrize("reply", ["Yes", "Yes, please do it", "Sure, go ahead", "是的", "So it's 80% now?"])
def test_a_reply_about_the_share_still_comes_with_the_rule(reply):
    assert "No tool can do that" in note(LEAST, reply) and not answer(LEAST, reply)


@pytest.mark.parametrize("questions", [
    [LEAST, "OK, thanks"], [LEAST, "Yes, mix 5 kg of #D8503F"], [LEAST_ZH, "是的，太黄了"], ["Is my sample too yellow?", "Yes"],
    [LEAST, "Is my sample too yellow?"], [LEAST, "Make it 5% darker"], [LEAST, "Reduce that red"], [LEAST, "Mix 5 kg of #D8503F"],
    [LEAST_ZH, "把红色改成 2%"], [LEAST_ZH, "帮我调一个蓝色"], ["Is my sample too yellow?", "OK, make it 80%"],
    [LEAST, "Is my sample too yellow?", "OK, make it 80%"],
])
def test_a_new_subject_ends_the_talk_about_the_share(questions):
    assert not note(*questions) and not answer(*questions)


@pytest.mark.parametrize("question", ["Mix 5 kg of #D8503F with less resin", "Lower the resin in the #D8503F recipe", "Reduce the resin to 4 kg"])
def test_a_request_for_a_recipe_goes_to_the_model(question):
    assert not answer(question)


@pytest.mark.parametrize("locale,question", [("en", "Lower the minimum resin share"), ("zh", "降低最低树脂占比")])
def test_the_fixed_answer_uses_the_labels_on_the_page(locale, question):
    labels = json.loads((TEXTS / f"{locale}.json").read_text(encoding="utf-8"))
    text = answer(question, locale=locale, minimum_resin_percent=87.5)
    assert "87.5%" in text and labels["formula"] in text and labels["minimumResinShare"] in text
    assert labels["formula"] in note(question, locale=locale)


@pytest.mark.parametrize("percentage,older", [(84, True), (95, False)])
def test_the_rule_names_a_recipe_from_before_it(percentage, older):
    recipe = {"target": "#D8503F", "predicted": "#D7513F", "batch_kg": 5, "delta_e_00": 0.4,
              "ingredients": [{"name": "PP", "mass_kg": percentage / 20, "percentage": percentage}]}
    inventory = [{"name": "PP", "color": "#EFE9DB", "available_kg": 230, "resin": True}]
    assert (f"only {percentage}%" in note(LEAST, recipe=recipe, inventory=inventory)) is older
