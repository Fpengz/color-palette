"""The assistant must call a material what the shop calls it."""

import pytest

from app.agent.names import asks_draft, restore_names, your_part
from app.agent.workspace import Dose

DOSES = [
    Dose(name="Natural resin", mass_kg=4.6986, percentage=93.972), Dose(name="Ultramarine", mass_kg=0.0204, percentage=0.408),
    Dose(name="暖黄", mass_kg=0.1707, percentage=3.414),
]


@pytest.mark.parametrize("text,expected", [
    ("- 蓝天蓝 0.0204 公斤（0.41%）", "- Ultramarine 0.0204 公斤（0.41%）"),
    ("- **蓝天石**：0.0204公斤（0.408%）", "- **Ultramarine**：0.0204公斤（0.408%）"),
    ("配方使用天然树脂 93.97%，暖黄 3.41% 和蓝铜矿 0.41%。", "配方使用Natural resin 93.97%，暖黄 3.41% 和Ultramarine 0.41%。"),
    ("蓝铜矿 20.4 克", "Ultramarine 20.4 克"),
])
def test_a_translated_name_becomes_the_stock_name(text, expected):
    assert restore_names(text, DOSES) == expected


@pytest.mark.parametrize("text", [
    "- 暖黄色 0.1707 公斤（3.41%）", "- Ultramarine 0.0204 kg (0.41%)", "10斤的 #8B5A3C 配方已生成。",
    "ΔE00 为 0.03，几乎无法察觉。", "- **Ultramarine**：0.0204 公斤（0.408%）", "- Ultramarine 0.0204 公斤（占 0.41%）", "- Ultramarine 0.0204 公斤，占比 0.41%",
    "- Ultramarine 0.0204 公斤（比例 0.408%）", "先做 5 公斤小样。", "已生成 4.70 公斤批次的配方。", "已为您配制了5公斤#D8503F的配方。",
    "减少一点黑色颜料。",
])
def test_other_text_is_left_alone(text):
    assert restore_names(text, DOSES) == text


def test_equal_doses_are_not_guessed():
    doses = [Dose(name="A-1", mass_kg=1, percentage=50), Dose(name="B-2", mass_kg=1, percentage=50)]
    assert restore_names("- 红 1 公斤", doses) == "- 红 1 公斤"


@pytest.mark.parametrize("text,expected", [
    ("我的件比客户的样品更黄。", "您的件比客户的样品更黄。"), ("我们的产品偏暗，客户的样品更亮。", "您的产品偏暗，客户的样品更亮。"),
    ("我的建议是先做小样。", "我的建议是先做小样。"), ("您的零件偏黄。", "您的零件偏黄。"),
    ("说明：我的件偏黄。", "说明：您的件偏黄。"), ('The part is 5" long. 我的件偏黄。', 'The part is 5" long. 您的件偏黄。'),
])
def test_the_operators_part_is_theirs(text, expected):
    assert your_part(text) == expected


@pytest.mark.parametrize("text", [
    "您可以这样回复客户：“我们的产品颜色偏黄，我们会重新调整。”", '可以写："我们的产品偏黄。"', "回复客户：我们的产品偏黄。", "「我们的样品偏黄」",
])
def test_words_meant_for_the_customer_are_left_alone(text):
    assert your_part(text) == text


def test_a_draft_can_start_in_an_earlier_sentence():
    assert your_part("我们的产品偏黄。", "可以这样回复：“您好。") == "我们的产品偏黄。"
    assert your_part("我们的产品偏黄。", "可以这样回复：“您好。”") == "您的产品偏黄。"


@pytest.mark.parametrize("text,asked", [
    ("帮我写个回复", True), ("怎么跟客户说？", True), ("帮我起草一封邮件", True), ("我写错了，我的件是 90 0 9", False), ("客户说我的件偏黄", False), ("模拟一下配方", False),
])
def test_a_request_for_a_draft_is_recognized(text, asked):
    assert asks_draft(text) is asked
