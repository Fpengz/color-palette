"""Say what a color difference means and what to try first, for someone who is not a color specialist.

The interface and the assistant share these answers, so a language model never has to work
them out. Steps are codes that both languages translate. ``STEPS`` is what the model reads.
"""

from __future__ import annotations

from app.color.conversion import compare_lab

AXES = [("darker", "lighter"), ("greener", "redder"), ("bluer", "yellower")]
DIRECTIONS = {
    "darker": "increase L*", "lighter": "decrease L*",
    "greener": "increase a*", "redder": "decrease a*",
    "bluer": "increase b*", "yellower": "decrease b*",
}
VISIBILITY = {
    "hidden": "hard to see, even side by side", "close": "visible when you look closely, side by side",
    "clear": "easy to see at a glance", "different": "looks like a different color",
}
# Removing the colorant that pushes the color away keeps it clean. Its opposite makes it darker and duller.
STEPS = {
    "verify_conditions": "Check that both readings used the same light, instrument settings and plaque thickness.",
    "repeat_readings": "Measure the same plaque at least three times to see how much the readings vary.",
    "correct_darker": "The sample is too dark: try a little less black or dark pigment first, or a little more white.",
    "correct_lighter": "The sample is too light: try a little more black or dark pigment first, or a little less white.",
    "correct_greener": "The sample is too green: try a little less green pigment first. Red also corrects it, but dulls the color.",
    "correct_redder": "The sample is too red: try a little less red pigment first. Green also corrects it, but dulls the color.",
    "correct_bluer": "The sample is too blue: try a little less blue pigment first. Yellow also corrects it, but dulls the color.",
    "correct_yellower": "The sample is too yellow: try a little less yellow pigment first. Blue also corrects it, but dulls the color.",
    "vary_one_factor": "Change only that one thing in a small trial and write down what changed.",
    "compare_again": "Measure the new plaque and compare it with this one.",
}


def shifts(delta_lab: list[float]) -> list[str]:
    """Name how the sample differs from the target on each axis."""
    return [pair[value > 0] for value, pair in zip(delta_lab, AXES, strict=True) if value != 0]


def progress(target: tuple[float, ...], measured: tuple[float, ...], previous: tuple[float, ...]) -> dict:
    """Tell whether the current sample is closer to the target than the earlier one."""
    before = compare_lab(target, previous)["delta_e_00"]
    after = compare_lab(target, measured)["delta_e_00"]
    return {"before": before, "after": after, "reduction": before - after}


def trial_plan(target: tuple[float, ...], measured: tuple[float, ...]) -> dict:
    """Plan one controlled trial that corrects the largest shift first."""
    delta = compare_lab(target, measured)["delta_lab"]
    observed = shifts(delta)
    steps = ["verify_conditions", "repeat_readings"]
    if observed:
        largest = max(range(3), key=lambda axis: abs(delta[axis]))
        steps += ["correct_" + AXES[largest][delta[largest] > 0], "vary_one_factor", "compare_again"]
    return {"steps": steps, "directions": [DIRECTIONS[shift] for shift in observed]}
