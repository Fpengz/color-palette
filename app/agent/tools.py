"""Read-only tools bound to the current operator-supplied sample."""

from typing import Literal

from app.color import compare_lab

Action = Literal["compare_previous", "plan_trial"]

DESCRIPTIONS = {
    "compare_previous": "Compare the pinned previous sample with the current one against the same target. Use for improvement or regression questions.",
    "plan_trial": "Build a controlled trial checklist from the current shifts. Use for correction plans or next steps.",
}


def tool_specs(executed: dict) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        }
        for name, description in DESCRIPTIONS.items() if name not in executed
    ]


def execute(name: str, context: dict, previous: tuple[float, ...] | None) -> dict:
    if name == "compare_previous":
        if previous is None:
            return {"status": "missing_previous"}
        before = compare_lab(context["target"], previous)["delta_e_00"]
        after = compare_lab(context["target"], context["measured"])["delta_e_00"]
        return {"before": before, "after": after, "reduction": before - after}
    if name == "plan_trial":
        steps = ["verify_conditions", "repeat_readings"]
        if context["observed_shifts"]:
            steps.extend(["vary_one_factor", "compare_again"])
        return {"steps": steps, "directions": context["required_direction"]}
    raise ValueError("Unknown Lab tool")


def tool_reply(results: dict, locale: str) -> dict:
    """Render verified results without letting generated prose add a dose."""
    zh = locale == "zh"
    parts = []
    if "compare_previous" in results:
        result = results["compare_previous"]
        if "status" in result:
            parts.append("缺少同一目标下的对照样。" if zh else "No baseline for this target.")
        else:
            change = result["reduction"]
            if abs(change) < 0.0005:
                parts.append("ΔE00 变化小于 0.0005。" if zh else "ΔE00 changed by less than 0.0005.")
            else:
                verb = ("降低" if change > 0 else "升高") if zh else (
                    "decreased by" if change > 0 else "increased by"
                )
                parts.append(f"ΔE00 {verb} {abs(change):.3f}。" if zh else
                             f"ΔE00 {verb} {abs(change):.3f}.")
    if "plan_trial" in results:
        directions = results["plan_trial"]["directions"]
        if directions:
            if zh:
                axes = "、".join(d.replace("increase ", "提高").replace("decrease ", "降低")
                                for d in directions)
                parts.append(f"若超出客户容差，小样修色方向为{axes}。具体用量需通过材料标定确认。")
            else:
                parts.append("If outside tolerance, " + ", ".join(directions)
                             + ". Determine quantities through material calibration.")
        else:
            parts.append("读数一致，无需修色。" if zh else "Identical readings. No correction needed.")
    return {"answer": "\n".join(parts), "tools": results}
