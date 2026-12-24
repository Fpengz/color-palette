"""Tools the assistant can call, with checked inputs.

Each tool returns two views: a short one for the model and the full result for the
browser. A :class:`ToolError` goes back to the model so it can correct the call.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.grounding import Evidence, numbers
from app.agent.workspace import Dose, LastRecipe, Workspace
from app.api.schemas.formulation import MixRequest
from app.api.schemas.lab import LabComparison
from app.color import compare_lab, hex_readings, parse_hex
from app.errors import CodedError
from app.formulation import DigitalFormulationRequest, Ingredient, RecipeConstraints
from app.formulation.policy import DISPENSING_UNIT_KG
from app.formulation.runtime import FormulationBusy, formulation_runtime

KILOGRAMS = {"kg": 1.0, "g": 0.001, "lb": 0.45359237, "tonne": 1000.0, "jin": 0.5}
AXES = [("darker", "lighter"), ("greener", "redder"), ("bluer", "yellower")]
CORRECTIONS = {
    "darker": "increase L*", "lighter": "decrease L*",
    "greener": "increase a*", "redder": "decrease a*",
    "bluer": "increase b*", "yellower": "decrease b*",
}


class ToolError(Exception):
    """A call the model can correct, or a tool that could not run."""

    def __init__(self, message: str, code: str = "invalid_call", params: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.params = params or {}


@dataclass
class ToolResult:
    summary: dict
    data: dict
    waits: bool = False


@dataclass
class Session:
    """State shared by the tools in one run."""

    workspace: Workspace
    evidence: Evidence = field(default_factory=Evidence)


class NoInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


class MixInput(NoInput):
    target: str = Field(
        default="selected", max_length=40,
        description="Color to match: a #RRGGBB the operator gave, 'swatch 2' for a palette number, or 'selected'",
    )
    amount: float | None = Field(
        default=None, gt=0, allow_inf_nan=False,
        description="Batch size exactly as the operator wrote it. Omit it when they gave none",
    )
    unit: Literal["kg", "g", "lb", "tonne", "jin"] = Field(
        default="kg", description="Unit the operator used. 公斤 and 千克 are kg, 克 is g, 斤 is jin",
    )


class CompareInput(NoInput):
    target: str | None = Field(
        default=None, max_length=80,
        description="Reference: 'L, a, b' as written, a #RRGGBB, or 'swatch 1'. Omit both to use the current readings",
    )
    sample: str | None = Field(default=None, max_length=80, description="Sample to compare, in the same form")


class ShowInput(NoInput):
    item: Literal["palette", "spectrum", "notes"]


class AskInput(NoInput):
    need: Literal["photo", "spectrum", "readings", "target", "amount", "other"]
    question: str = Field(min_length=1, max_length=400, description="One short question in the operator's language")


def color_of(reference: str, session: Session) -> str:
    """Resolve a color the operator can see, never one the model made up."""
    workspace = session.workspace
    text = reference.strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", text) and not text.isdigit() or re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        color = parse_hex(text).hex
        if color not in session.evidence.colors:
            raise ToolError(
                f"{color} was not given by the operator or a tool. Use their color, a swatch number, or ask_user."
            )
        return color
    number = re.fullmatch(r"(?:swatch|colou?r)?\s*#?\s*(\d{1,2})", text, re.IGNORECASE)
    if number:
        colors = workspace.palette.colors if workspace.palette else []
        index = int(number[1])
        if not 1 <= index <= len(colors):
            raise ToolError(f"There is no swatch {index}. The palette has {len(colors)} swatches.")
        return colors[index - 1].hex.upper()
    if text.lower() in ("", "selected", "current"):
        if workspace.palette and workspace.palette.selected:
            return workspace.palette.selected.upper()
        if workspace.recipe:
            return workspace.recipe.target.upper()
        raise ToolError(
            "No color is selected. Use a color or swatch the operator named, otherwise call ask_user with need 'target'."
        )
    raise ToolError(f"{reference!r} is not a color. Use #RRGGBB, 'swatch N' or 'selected'.")


def ingredients_of(request: MixRequest) -> tuple[Ingredient, ...]:
    return tuple(
        Ingredient(
            name=item.name, color=parse_hex(item.color), available_kg=item.available_kg,
            cost_per_kg=item.cost_per_kg, strength=item.strength,
        )
        for item in request.ingredients
    )


async def mix_recipe(args: MixInput, session: Session) -> ToolResult:
    workspace, evidence = session.workspace, session.evidence
    target = color_of(args.target, session)
    if args.amount is None:
        batch = workspace.batch_kg
        if batch is None:
            raise ToolError("No batch size is known. Call ask_user with need 'amount'.")
    else:
        batch = args.amount * KILOGRAMS[args.unit]
        if not evidence.has_mass(batch):
            raise ToolError(
                f"The operator did not give a batch of {args.amount:g} {args.unit}. "
                "Copy their amount and unit, omit it to use the default, or call ask_user with need 'amount'."
            )
        # Converted units rarely land on the scale's increment, and the solver needs them to.
        on_scale = round(round(batch / DISPENSING_UNIT_KG) * DISPENSING_UNIT_KG, 10)
        if abs(on_scale - batch) > batch * 0.005:
            raise ToolError(f"The scale weighs in steps of {DISPENSING_UNIT_KG * 1000:g} g. Ask for a larger batch.")
        batch = on_scale
    if len(workspace.inventory) < 2:
        raise ToolError("The inventory needs at least two complete materials. Ask the operator to check it under Formula.",
                        "too_few_materials")
    palette = workspace.palette
    from_photo = palette is not None and any(color.hex.upper() == target for color in palette.colors)
    try:
        request = MixRequest(
            target=target, target_source=palette.source if from_photo else "manual",
            batch_kg=batch, ingredients=workspace.inventory,
        )
        result = await formulation_runtime.solve(
            DigitalFormulationRequest(request.target, request.batch_kg, ingredients_of(request), RecipeConstraints())
        )
    except FormulationBusy as exc:
        raise ToolError("The recipe engine is busy. Try once more.", "formulation_busy", {"queued": exc.queued}) from exc
    except ValidationError as exc:
        raise ToolError(f"The inventory or batch is not valid: {exc.errors()[0]['msg']}") from exc
    except CodedError as exc:
        raise ToolError(str(exc), exc.code or "formulation_failed", exc.params) from exc
    except ValueError as exc:
        raise ToolError(str(exc), "formulation_failed") from exc

    used = [row for row in result["recipe"] if row["mass_kg"] > 0]
    workspace.recipe = LastRecipe(
        target=result["target"]["hex"], predicted=result["predicted"]["hex"], batch_kg=result["batch_kg"],
        delta_e_00=result["delta_e"], comparison_lab=result["comparison_lab"],
        ingredients=[Dose(name=row["name"], mass_kg=row["mass_kg"], percentage=row["percentage"]) for row in used],
    )
    workspace.add_to(evidence)
    reach = result["target_reachability"]
    return ToolResult(
        summary={
            "target": result["target"]["hex"], "predicted": result["predicted"]["hex"],
            "batch_kg": result["batch_kg"], "delta_e_00": result["delta_e"],
            "ingredients": [{key: row[key] for key in ("name", "mass_kg", "percentage")} for row in used],
            # The solver's "tolerance" is not the customer's, so do not pass that word on.
            "match": "The digital model can reach this color with these materials"
            if reach.get("status") == "reachable" else reach.get("summary"),
            "why": [reason["message"] for reason in reach.get("reasons", [])],
            "suggestions": [suggestion["message"] for suggestion in reach.get("suggestions", [])],
            "note": "Uncalibrated digital estimate, not a production recipe",
        },
        data=result,
    )


def _side(value: str, session: Session) -> tuple[str, str | tuple[float, ...]]:
    if not re.search(r"#[0-9a-fA-F]{6}|swatch|selected|colou?r", value, re.IGNORECASE):
        lab = tuple(numbers(value))
        if len(lab) == 3:
            if not session.evidence.has_reading(lab):
                raise ToolError(
                    f"The operator did not give the reading {value!r}. Copy their numbers or call ask_user."
                )
            return "lab", lab
    return "hex", color_of(value, session)


async def compare_colors(args: CompareInput, session: Session) -> ToolResult:
    workspace = session.workspace
    colors = None
    if args.target is None and args.sample is None:
        if workspace.readings is None:
            raise ToolError("There are no current readings. Call ask_user with need 'readings'.")
        readings, digital = workspace.readings, workspace.digital_readings
    elif args.target is None or args.sample is None:
        raise ToolError("Give both target and sample, or neither to use the current readings.")
    else:
        (kind, target), (other, sample) = _side(args.target, session), _side(args.sample, session)
        if kind != other:
            raise ToolError("A measured Lab reading cannot be compared with a screen color. Use two of the same kind.")
        digital = kind == "hex"
        if digital:
            colors = [target, sample]
            values = hex_readings(target, sample)
        else:
            values = {"target": target, "measured": sample}
        try:
            readings = LabComparison(**values)
        except ValidationError as exc:
            raise ToolError("L* must be 0 to 100, and a* and b* must be -200 to 200.") from exc
        if workspace.readings is None or readings.target != workspace.readings.target:
            workspace.baseline = None
        workspace.readings, workspace.digital_readings = readings, digital
    result = compare_lab(readings.target, readings.measured)
    session.evidence.add_reading(readings.target)
    session.evidence.add_reading(readings.measured)
    return ToolResult(
        summary={
            "target_lab": [round(v, 3) for v in readings.target], "sample_lab": [round(v, 3) for v in readings.measured],
            "delta_e_00": round(result["delta_e_00"], 3),
            "sample_minus_target": [round(v, 3) for v in result["delta_lab"]],
            "sample_is": shifts(result["delta_lab"]), "source": "screen colors" if digital else "measured readings",
        },
        data={**readings.model_dump(), **result, "digital": digital, "colors": colors},
    )


async def check_recipe(args: NoInput, session: Session) -> ToolResult:
    recipe = session.workspace.recipe
    if recipe is None or recipe.comparison_lab is None:
        raise ToolError("There is no recipe to check. Call mix_recipe first.")
    target, predicted = recipe.comparison_lab["target"], recipe.comparison_lab["predicted"]
    result = compare_lab(target, predicted)
    return ToolResult(
        summary={
            "target": recipe.target, "predicted": recipe.predicted, "delta_e_00": round(result["delta_e_00"], 3),
            "predicted_is": shifts(result["delta_lab"]), "source": "digital prediction, not a measurement",
        },
        data={"target": target, "measured": predicted, **result, "colors": [recipe.target, recipe.predicted]},
    )


def shifts(delta_lab: list[float]) -> list[str]:
    return [pair[value > 0] for value, pair in zip(delta_lab, AXES, strict=True) if value != 0]


def progress(readings: LabComparison, previous: tuple[float, ...] | None) -> dict:
    if previous is None:
        return {"status": "missing_previous"}
    before = compare_lab(readings.target, previous)["delta_e_00"]
    after = compare_lab(readings.target, readings.measured)["delta_e_00"]
    return {"before": before, "after": after, "reduction": before - after}


def trial_plan(readings: LabComparison) -> dict:
    observed = shifts(compare_lab(readings.target, readings.measured)["delta_lab"])
    steps = ["verify_conditions", "repeat_readings"]
    if observed:
        steps += ["vary_one_factor", "compare_again"]
    return {"steps": steps, "directions": [CORRECTIONS[shift] for shift in observed]}


def _readings(session: Session) -> LabComparison:
    if session.workspace.readings is None:
        raise ToolError("There are no current readings. Call ask_user with need 'readings'.")
    return session.workspace.readings


async def compare_previous(args: NoInput, session: Session) -> ToolResult:
    result = progress(_readings(session), session.workspace.baseline)
    if "status" in result:
        raise ToolError(
            "No earlier sample is pinned for this target. Tell the operator to pin one before changing the readings.",
            "missing_previous",
        )
    return ToolResult(summary={key: round(value, 3) for key, value in result.items()}, data=result)


async def plan_trial(args: NoInput, session: Session) -> ToolResult:
    result = trial_plan(_readings(session))
    return ToolResult(summary=result, data=result)


async def show(args: ShowInput, session: Session) -> ToolResult:
    workspace = session.workspace
    summary: dict | None
    if args.item == "palette":
        summary = workspace.palette and {"swatches": [color.hex for color in workspace.palette.colors]}
        need = "photo"
    elif args.item == "spectrum":
        summary = workspace.spectrum and workspace.spectrum.model_dump()
        need = "spectrum"
    else:
        summary = {"notes": workspace.notes, "trials": workspace.trials}
    if not summary:
        raise ToolError(f"There is no {args.item} yet. Call ask_user with need '{need}'.")
    return ToolResult(summary={"shown": args.item, **summary}, data={"item": args.item})


async def ask_user(args: AskInput, session: Session) -> ToolResult:
    data = args.model_dump()
    return ToolResult(summary=data, data=data, waits=True)


@dataclass(frozen=True)
class Tool:
    description: str
    arguments: type[BaseModel]
    run: Callable[..., Awaitable[ToolResult]]


TOOLS = {
    "mix_recipe": Tool(
        "Estimate a digital recipe that matches one color from the materials in the inventory.", MixInput, mix_recipe),
    "compare_colors": Tool(
        "Calculate the color difference between a target and a sample. Use it for Lab readings or two colors.",
        CompareInput, compare_colors),
    "check_recipe": Tool(
        "Compare the latest recipe's predicted color with its target. Call it after mix_recipe when asked to check it.",
        NoInput, check_recipe),
    "compare_previous": Tool(
        "Check whether the current sample is closer to the target than the pinned earlier sample.",
        NoInput, compare_previous),
    "plan_trial": Tool(
        "Build a controlled checklist for the next physical trial from the current readings.", NoInput, plan_trial),
    "show": Tool(
        "Display the photo palette, the light spectrum, or the saved notes and trials.", ShowInput, show),
    "ask_user": Tool(
        "Ask for one missing input and stop. Use it when a photo, spectrum, reading, color or amount is missing "
        "or unclear.", AskInput, ask_user),
}


def _plain(schema: dict) -> dict:
    """Drop titles and nullable unions, which small models and some providers mishandle."""
    fields = {}
    for name, spec in schema.get("properties", {}).items():
        spec = {key: value for key, value in spec.items() if key not in ("title", "default")}
        for option in spec.pop("anyOf", []):
            if option.get("type") != "null":
                spec.update(option)
        spec.pop("exclusiveMinimum", None)
        fields[name] = spec
    plain = {"type": "object", "properties": fields, "additionalProperties": False}
    if schema.get("required"):
        plain["required"] = schema["required"]
    return plain


SPECS = [
    {"type": "function", "function": {
        "name": name, "description": tool.description, "parameters": _plain(tool.arguments.model_json_schema()),
    }}
    for name, tool in TOOLS.items()
]


async def call(name: str, arguments: dict | None, session: Session) -> ToolResult:
    tool = TOOLS.get(name)
    if tool is None:
        raise ToolError(f"There is no tool named {name!r}. Available: {', '.join(TOOLS)}.")
    if arguments is None:
        raise ToolError("The arguments were not a valid JSON object.")
    try:
        # Models often send null or "" for an input they mean to leave out.
        parsed = tool.arguments.model_validate({k: v for k, v in arguments.items() if v not in (None, "")})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3])
        raise ToolError(f"Invalid input. {problems}") from exc
    return await tool.run(parsed, session)
