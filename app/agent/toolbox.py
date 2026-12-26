"""Tools the assistant can call, with checked inputs.

Each tool returns two views: a short one for the model and the full result for the
browser. A :class:`ToolError` goes back to the model so it can correct the call.
"""

from __future__ import annotations

import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.amounts import HEX, NUMBER, clean
from app.agent.grounding import Evidence, grounded, masses, numbers
from app.agent.swatches import swatch_number, told_apart
from app.agent.workspace import Dose, LastRecipe, ShopFact, Workspace
from app.api.schemas.formulation import MixRequest
from app.api.schemas.lab import LabComparison
from app.color import compare_lab, hex_readings, parse_hex
from app.color.guidance import STEPS, VISIBILITY, progress, shifts, trial_plan
from app.errors import CodedError
from app.formulation.policy import DISPENSING_UNIT_KG
from app.formulation.runtime import FormulationBusy, FormulationTimeout, formulation_runtime

_ASKS_AMOUNT = re.compile(
    r"\bhow (?:much|many)\b[^?.]{0,40}\b(?:add|less|more|reduce|remove|cut)\b"
    r"|[加减降添][^，。？?]{0,8}(?:多少|几)|百分之几", re.IGNORECASE)
_ASKS_NEXT = re.compile(
    r"\bwhat(?:'s| is| should| do| can| would)?\b[^.?!]{0,30}\b(?:next|try|change|adjust)\b|\bnext (?:step|trial|sample|move)"
    r"|\bhow (?:should|do|can) (?:we|i) (?:adjust|correct|fix|change)|\bwhat (?:do|should|can) (?:we|i) do\b"
    r"|下一|接下来|下步|怎么[调改试办处]|如何[调改处]", re.IGNORECASE)
KILOGRAMS = {"kg": 1.0, "g": 0.001, "lb": 0.45359237, "tonne": 1000.0, "jin": 0.5}


_ASKS_SETTING = re.compile(
    r"\b(?:barrel|melt|mold|die|zone|process\w*) temperatures?\b|\bscrew speed\b|\bback pressure\b|\brpm\b"
    r"|料筒|螺杆|转速|背压|(?:加工|熔体|模具|注塑|挤出)温度", re.IGNORECASE)


def asks_setting(text: str) -> bool:
    """Tell whether the operator asks for a machine setting, which no tool can work out."""
    return bool(_ASKS_SETTING.search(text) and re.search(r"\b(?:what|which|how|should)\b|多少|怎么|如何|几|该", text, re.IGNORECASE))


def asks_amount(text: str) -> bool:
    """Tell whether the operator asks how much of something to add or take out."""
    return bool(_ASKS_AMOUNT.search(text))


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
    # What the operator typed for this run, without earlier turns.
    request: list[str] = field(default_factory=list)
    # Someone complained about a part. Readings sent on request still have to lead to advice.
    complaint: bool = False
    # How the sample misses its target, once a trial is planned. Advice must not add to it.
    shifts: list[str] = field(default_factory=list)

    def names(self) -> tuple[str, str]:
        """Name the target and the sample. After a complaint, "the sample" could also mean the customer's."""
        return ("the customer's sample", "your part") if self.complaint else ("the target", "the sample")

    def next_step(self) -> dict:
        """Remind the model to plan a trial for "what next?" and for "how much should I add?"."""
        if any(asks_amount(text) for text in self.request):
            return {"next": "The operator asked how much to add or remove, which no tool can calculate. Call plan_trial now. "
                            "Then say what to change first, and that only a small trial can show how much."}
        if self.complaint or any(_ASKS_NEXT.search(text) for text in self.request):
            return {"next": "The operator asked what to do next. Call plan_trial now, before you answer."}
        return {}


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
        description="Reference: the operator's three Lab numbers, a #RRGGBB, or 'swatch 1'. In 'A vs B', A is the target. "
        "Omit both to use the current readings",
    )
    sample: str | None = Field(default=None, max_length=80, description="Sample to compare, in the same form")


class ShowInput(NoInput):
    item: Literal["palette", "spectrum", "notes"]


class ShopInput(NoInput):
    item: ShopFact = Field(description="What the fact is about")
    value: str = Field(min_length=1, max_length=80, description="The operator's own words, such as 'PP and ABS'")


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
    if (index := swatch_number(text)) is not None:
        colors = workspace.palette.colors if workspace.palette else []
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
    raise ToolError(
        f"{reference!r} is not a color. Use #RRGGBB, 'swatch N' or 'selected'. "
        "If the operator gave only a color name, call ask_user with need 'target'."
    )


def _support(params: dict, evidence: Evidence) -> None:
    """Let the answer repeat the masses and shares in a message from the recipe engine."""
    for key, value in params.items():
        if isinstance(value, int | float) and key.endswith("_kg"):
            evidence.kilograms.append(value)
        elif isinstance(value, int | float) and key.endswith("_percent"):
            evidence.percentages.append(value)


def _check_batch(kilograms: float | None, session: Session) -> None:
    """Never replace the amount in this request with the default or an earlier batch."""
    asked = [mass for text in session.request for mass in masses(text)]
    factors = (1.0, 2.0, 0.5) if session.evidence.scaling else (1.0,)
    if asked and not any(
        kilograms is not None and math.isclose(kilograms, mass * factor, rel_tol=1e-6)
        for mass in asked for factor in factors
    ):
        written = ", ".join(f"{mass:g} kg" for mass in asked)
        given = "the default size" if kilograms is None else f"{kilograms:g} kg"
        raise ToolError(
            f"The operator did not give a batch of {given}. Their request says {written}. Use that, in their own unit. "
            "If it is not the batch size, call ask_user with need 'amount'."
        )


def _visible_shifts(delta_lab: list[float]) -> list[str]:
    """Name how a color misses its target, without an axis that nobody could see on its own."""
    return shifts([value if abs(value) >= 0.5 else 0 for value in delta_lab])


async def mix_recipe(args: MixInput, session: Session) -> ToolResult:
    workspace, evidence = session.workspace, session.evidence
    target = color_of(args.target, session)
    _check_batch(None if args.amount is None else args.amount * KILOGRAMS[args.unit], session)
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
            constraints={"minimum_resin_percent": workspace.minimum_resin_percent},
        )
        result = await formulation_runtime.solve(request.formulation())
    except FormulationBusy as exc:
        raise ToolError("The recipe engine is busy. Try once more.", "formulation_busy", {"queued": exc.queued}) from exc
    except FormulationTimeout as exc:
        raise ToolError("The recipe took too long. Tell the operator to try fewer materials.", "formulation_timeout") from exc
    except ValidationError as exc:
        raise ToolError(f"The inventory or batch is not valid: {exc.errors()[0]['msg']}") from exc
    except CodedError as exc:
        _support(exc.params, evidence)
        raise ToolError(str(exc), exc.code or "formulation_failed", exc.params) from exc
    except ValueError as exc:
        raise ToolError(str(exc), "formulation_failed") from exc

    used = [row for row in result["recipe"] if row["mass_kg"] > 0]
    earlier = workspace.recipe
    workspace.recipe = LastRecipe(
        target=result["target"]["hex"], predicted=result["predicted"]["hex"], batch_kg=result["batch_kg"],
        delta_e_00=result["delta_e"], comparison_lab=result["comparison_lab"],
        ingredients=[Dose(name=row["name"], mass_kg=row["mass_kg"], percentage=row["percentage"]) for row in used],
    )
    workspace.add_to(evidence)
    reach = result["target_reachability"]
    for reason in reach["reasons"]:
        _support(reason["params"], evidence)
    lab = result["comparison_lab"]
    gap = compare_lab(lab["target"], lab["predicted"])
    shift = "" if gap["visibility"] == "hidden" else ", ".join(_visible_shifts(gap["delta_lab"]))
    return ToolResult(
        summary={
            "target": result["target"]["hex"], "predicted": result["predicted"]["hex"],
            "batch_kg": result["batch_kg"], "delta_e_00": result["delta_e"],
            "how_visible": VISIBILITY[gap["visibility"]],
            "direction": f"the predicted color is {shift} than the target" if shift
            else "No visible difference, so name no direction",
            # The key tells the model what to do with them. A note would be read out to the operator.
            "ingredients_already_shown_in_a_table": [{key: row[key] for key in ("name", "mass_kg", "percentage")} for row in used],
            # The solver's "tolerance" is not the customer's, so do not pass that word on.
            "match": "The digital model can reach this color with these materials"
            if reach.get("status") == "reachable" else reach.get("summary"),
            "why": [reason["message"] for reason in reach.get("reasons", [])],
            "suggestions": [suggestion["message"] for suggestion in reach.get("suggestions", [])],
            "note": "Uncalibrated digital estimate, not a production recipe",
            **({"separate_batch_from": earlier.target} if earlier and earlier.target != result["target"]["hex"] else {}),
        },
        data=result,
    )


_ROLE = re.compile(
    r"(?:the|my|our|this|current|latest|colou?r|lab|readings?|values?|(target|reference|standard)|(sample|measured|plaque|chip)"
    r"|当前|现在|这个|我的|的|颜色|读数|数值|值|(目标|标准|参考)|(样品|样板|小样|打样|板子|实测|测量)|\s)+", re.IGNORECASE)
_NO_READINGS = "There are no current readings. Call ask_user with need 'readings'."
# Three values in a row, as in "60, 0, 2", "L 60, a 0, b 2" or "L*=60 a*=0 b*=2".
_GAP = r"(?:\s*[,;/、]\s*|\s+)(?:[ab]\*?\s*[=:]?\s*)?"
_LAB = re.compile(rf"({NUMBER}){_GAP}({NUMBER}){_GAP}({NUMBER})", re.IGNORECASE)


def _require_typed(session: Session, *used: tuple[float, ...]) -> None:
    """Never let an open reading stand in for one the operator typed in this request."""
    typed = [tuple(map(float, found)) for text in session.request for found in _LAB.findall(HEX.sub(" ", clean(text)))]
    left = [lab for lab in typed if lab[0] >= 0 and lab not in used]
    if left:
        written = " and ".join(", ".join(f"{value:g}" for value in lab) for lab in left)
        raise ToolError(f"The operator's message gives the Lab reading {written}. "
                        "Call compare_colors again with all three numbers copied into target or sample.")


def _current(value: str, session: Session) -> tuple[float, ...] | None:
    """Resolve a word such as 'target' or '实测' to the open reading it names."""
    match = _ROLE.fullmatch(value.strip())
    if not match or not any(match.groups()):
        return None
    target, sample = bool(match[1] or match[3]), bool(match[2] or match[4])
    if target == sample:
        return None
    if session.workspace.readings is None:
        raise ToolError(_NO_READINGS)
    return session.workspace.readings.target if target else session.workspace.readings.measured


def _side(value: str, other: str, session: Session) -> tuple[str, str | tuple[float, ...]]:
    named = _ROLE.fullmatch(value.strip()) or not re.search(r"\d|swatch|selected|colou?r", value, re.IGNORECASE)
    if named and value.strip():
        _require_typed(session, tuple(numbers(other)))
    if (reading := _current(value, session)) is not None:
        return "lab", tuple(reading)
    if not re.search(r"#[0-9a-fA-F]{6}|swatch|selected|colou?r", value, re.IGNORECASE):
        lab = tuple(numbers(value))
        if len(lab) == 3:
            if not session.evidence.has_reading(lab):
                raise ToolError(
                    f"The operator did not give the reading {value!r}. Copy their numbers or call ask_user."
                )
            return "lab", lab
    return "hex", color_of(value, session)


def _told_colors(session: Session) -> tuple[str, str] | None:
    """Return the photo colors that the operator called the customer's and their own."""
    palette = session.workspace.palette
    colors = {number: color.hex.upper() for number, color in enumerate(palette.colors, 1)} if palette else {}
    told = [tuple(map(colors.get, pair)) for pair in map(told_apart, session.request) if pair]
    return told[-1] if told and None not in told[-1] else None


def _given(value: str, session: Session) -> bool:
    """Tell whether a value is a reading, or a color code that the operator typed."""
    codes, typed = ({code.upper() for text in texts for code in HEX.findall(clean(text))} for texts in ([value], session.request))
    return codes <= typed if codes else len(numbers(value)) == 3


def _names_open_reading(value: str, session: Session) -> bool:
    return session.workspace.readings is not None and _current(value, session) is not None


def _parts_in_photo(args: CompareInput, session: Session) -> tuple[str, str]:
    """Take the two parts of a complaint from an open photo. A guess at which color is whose could reverse the advice."""
    _require_typed(session, tuple(numbers(args.target)), tuple(numbers(args.sample)))
    told = _told_colors(session)
    if told is None and session.workspace.readings is not None:
        raise ToolError("Readings of both parts are already open. Call compare_colors without target and sample to use them. "
                        "Do not guess which color in a photo is whose.")
    if session.workspace.palette is None or any(_LAB.search(clean(text)) for text in session.request):
        raise ToolError("The comparison needs the customer's sample and the operator's own part. Call ask_user with need 'readings' for what "
                        "is missing: the three numbers L, a and b of each, from the same color meter. Without a meter, one photo of both "
                        "side by side in even light also helps. Do not ask for a color code.")
    if told is None:
        raise ToolError("The operator has not said clearly which color in the photo is which. Call ask_user with need 'other' and ask: "
                        "Under the photo, which number is the customer's sample, and which number is your own part? "
                        'Please write it like this: "1 is the customer\'s, 2 is mine".')
    if told[0] == told[1]:
        raise ToolError("The photo shows both parts as one color, so it cannot show their difference. Call ask_user with need 'readings'. "
                        "Say that this takes a color meter, and that the customer or the pigment supplier can measure both.")
    return told


async def compare_colors(args: CompareInput, session: Session) -> ToolResult:
    workspace = session.workspace
    colors = None
    if args.target is None and args.sample is None:
        if workspace.readings is None:
            raise ToolError(_NO_READINGS)
        readings, digital = workspace.readings, workspace.digital_readings
        _require_typed(session, tuple(readings.target), tuple(readings.measured))
    elif args.target is None or args.sample is None:
        raise ToolError("Give both target and sample, or neither to use the current readings.")
    else:
        if session.complaint and not all(
            _given(value, session) or _names_open_reading(value, session) for value in (args.target, args.sample)
        ):
            kind, (target, sample) = "hex", _parts_in_photo(args, session)
        else:
            (kind, target), (other, sample) = _side(args.target, args.sample, session), _side(args.sample, args.target, session)
            if kind != other:
                raise ToolError("A measured Lab reading cannot be compared with a screen color. Use two of the same kind.")
        # A swapped pair would reverse every correction, so the operator's wording decides.
        if _told_colors(session) == (sample, target) or session.evidence.target_first(target, sample) is False:
            target, sample = sample, target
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
    # Name both sides: the order may differ from the one the model passed in.
    typed = any(HEX.search(clean(text)) for text in session.request)
    first, second = colors if colors and (typed or not session.complaint) else session.names()
    shift = ", ".join(_visible_shifts(result["delta_lab"]))
    return ToolResult(
        summary={
            **({"target": first, "sample": second} if colors else {}),
            "target_lab": [round(v, 3) for v in readings.target], "sample_lab": [round(v, 3) for v in readings.measured],
            "delta_e_00": round(result["delta_e_00"], 3),
            "how_visible": VISIBILITY[result["visibility"]],
            "sample_minus_target": [round(v, 3) for v in result["delta_lab"]],
            "direction": f"{second} is {shift} than {first}" if shift else "No visible difference, so name no direction",
            "source": "screen colors" if digital else "measured readings",
            # Two colors on a screen need no trial, but two parts in one photo do.
            **({} if digital and not session.complaint else session.next_step()),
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


def _readings(session: Session) -> LabComparison:
    if session.workspace.readings is None:
        raise ToolError(_NO_READINGS)
    return session.workspace.readings


async def compare_previous(args: NoInput, session: Session) -> ToolResult:
    if session.workspace.readings is None and (session.workspace.trials or session.workspace.past_chats):
        raise ToolError("There are no current readings. If they ask about earlier work, answer from trials and "
                        "past_chats in the workspace.")
    readings, baseline = _readings(session), session.workspace.baseline
    if baseline is None:
        raise ToolError(
            "No earlier sample is pinned for this target. Tell the operator to pin one before changing the readings.",
            "missing_previous",
        )
    result = progress(readings.target, readings.measured, baseline)
    return ToolResult(summary={**{key: round(value, 3) for key, value in result.items()}, **session.next_step()}, data=result)


async def plan_trial(args: NoInput, session: Session) -> ToolResult:
    readings = _readings(session)
    result = trial_plan(readings.target, readings.measured)
    difference = compare_lab(readings.target, readings.measured)
    session.shifts = shifts(difference["delta_lab"])
    return ToolResult(
        summary={
            # The last result weighs most in the answer, so it repeats what the operator asked for.
            "delta_e_00": round(difference["delta_e_00"], 2), "how_visible": VISIBILITY[difference["visibility"]],
            **({"how_much_to_change": "Only a small trial can show how much. Say so."}
               if any(map(asks_amount, session.request)) else {}),
            # The steps correct the largest shift only. A list of every shift led to advice to change two things at once.
            "steps": [STEPS[step].replace("The sample", session.names()[1].capitalize()) for step in result["steps"]],
            "note": "The operator sees this checklist. Name only the first correction, without an amount.",
        },
        data=result,
    )


async def remember_shop(args: ShopInput, session: Session) -> ToolResult:
    """Keep one lasting fact, in the operator's own words. The browser stores it and offers to undo."""
    def words(text: str) -> str:
        # Whole words, so "PP" is not found in "happened". Each Chinese character counts as one.
        return " " + " ".join(re.findall(r"[^\W\u2e80-\uffff]+|(?=\w)[\u2e80-\uffff]", text.casefold())) + " "

    value = args.value.strip()
    if not words(value).strip() or not any(words(value) in words(text) for text in session.request):
        raise ToolError("The operator did not say that. Copy their exact words, or do not save anything.")
    setattr(session.workspace.shop, args.item, value)
    return ToolResult(summary={"saved": {args.item: value}}, data={"item": args.item, "value": value})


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
    if grounded(args.question, session.evidence)[1]:
        raise ToolError("The question gives an amount or setting nobody supplied. Ask without suggesting a value.")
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
        "Check whether the current sample is closer to the target than the pinned earlier sample. "
        "Call it when the operator asks about progress or whether a change helped. "
        "Saved trials of other jobs are in the workspace instead.",
        NoInput, compare_previous),
    "plan_trial": Tool(
        "Build a controlled checklist for the next physical trial from the current readings. "
        "Call it whenever the operator asks what to try, change or do next.", NoInput, plan_trial),
    "show": Tool(
        "Display the photo palette, the light spectrum, or the saved notes and trials.", ShowInput, show),
    "remember_shop": Tool(
        "Save what the shop always uses: its products, resin, process, color meter, light or tolerance. "
        "Call it when the operator says 'always', 'usually' or 'remember'.", ShopInput, remember_shop),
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
