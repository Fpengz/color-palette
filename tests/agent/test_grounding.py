import pytest

from app.agent.grounding import Evidence, GroundedText, masses, numbers


@pytest.mark.parametrize("text,expected", [
    ("Mix 5 kg of #D8503F", [5]), ("配制250克", [0.25]), ("五公斤", [5]), ("两千克", [2]), ("half a kilo", [0.5]),
    ("1,200 kg", [1200]), ("2 lb", [0.90718474]), ("10斤", [5]), ("５ｋｇ", [5]), ("十三公斤", []), ("5 kgs, 300 g", [5, 0.3]),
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


def test_streamed_text_is_checked_by_sentence():
    text = GroundedText(Evidence())
    assert text.feed("The sample is darker. Add 5") == "The sample is darker."
    assert text.feed(" kg of white. Then ") == ""
    assert text.feed("remeasure.") == ""
    assert text.finish() == " Then remeasure."
    assert text.withheld == 1
