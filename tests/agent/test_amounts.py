"""Amounts as people write them, and what each one is about."""

import time

import pytest

from app.agent.amounts import amounts, normal, topic_of
from app.agent.grounding import Evidence


@pytest.mark.parametrize("text,expected", [
    ("百分之五", "5%"), ("五个百分点", "5%"), ("千分之三", "0.3%"), ("三分之一", "33.3333%"), ("两成", "20%"), ("减半", "50%"),
    ("加倍", "200%"), ("１.５％", "1.5%"), ("两百一十度", "210度"), ("两三公斤", "2-3公斤"), ("零点五克", "0.5克"),
    ("five percent", "5%"), ("5 percentage points", "5%"), ("in half", "in 50%"), ("two thirds", "66.6667%"),
    ("by a tenth.", "by 10%."), ("a third trial", "a third trial"),
    ("1/2", "50%"), ("1/2 kg", "0.5 kg"), ("half a kilo", "0.5 kilo"), ("1,200 kg", "1200 kg"), ("60,000,2", "60,000,2"),
])
def test_amounts_are_written_one_way(text, expected):
    assert normal(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("炭黑要减多少？", "dose"), ("把料筒调到 200", "dose"), ("要匹配目标颜色，用 2%。", "dose"), ("For this color, use 2%.", "dose"),
    ("差多少？", "color"), ("把亮度调到 60", "color"), ("The sample is 1.2 darker.", "color"), ("你好", None),
])
def test_a_number_beside_a_material_or_machine_is_a_dose(text, expected):
    assert topic_of(text) == expected


@pytest.mark.parametrize("text", [
    "换用炭黑 N330 或颜料蓝 15:3", "TiO2 and Pigment Red 122", "D65/10°", "2026年11月3日的炭黑", "炭黑做 3 个小样", "第 2 次加料",
    "carbon black in swatch 2", "Take 3 readings of the resin", "炭黑使 ΔL* 低了 1.2", "add pigment near hue 200°",
    "Rotate the resin plaque 90 degrees", "树脂样板旋转 90 度",
])
def test_names_dates_counts_and_color_values_are_not_amounts(text):
    assert not list(amounts(text))


@pytest.mark.parametrize("text", [
    "ΔE " + "1" * 6000 + "%", "一" * 6000, "1:" * 3000, "| 1 " * 1500, " " * 6000 + "5%", "delta " * 1000,
])
def test_long_text_is_read_quickly(text):
    started = time.perf_counter()
    list(amounts(text))
    assert time.perf_counter() - started < 5


def test_a_change_in_color_difference_beside_a_material_is_not_a_dose():
    evidence = Evidence()
    assert evidence.supports("The ΔE00 reduced from 3.310 to 1.020 by changing to a new carbon black lot.")
    assert not evidence.supports("The carbon black was reduced from 3 to 2.")
