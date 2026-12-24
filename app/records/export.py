"""Write one job as a spreadsheet-friendly CSV."""

from __future__ import annotations

import csv
from io import StringIO

HEADERS = {
    "en": [
        "Sample", "Decision", "Decided by", "Decided at (UTC)", "Adjustment", "Operator", "Machine",
        "Zone temperatures", "Screw speed (rpm)", "Thickness (mm)", "Cooling", "Readings", "L*", "a*", "b*",
        "Target L*", "Target a*", "Target b*", "ΔL*", "Δa*", "Δb*", "ΔE", "Formula", "Tolerance", "Reading spread",
        "Instrument", "Illuminant", "Observer", "Geometry", "SCI / SCE",
    ],
    "zh": [
        "样品编号", "判定", "判定人", "判定时间 (UTC)", "本轮调整", "打样人", "机台",
        "各区温度", "螺杆转速 (rpm)", "样板厚度 (mm)", "冷却条件", "读数次数", "L*", "a*", "b*",
        "目标 L*", "目标 a*", "目标 b*", "ΔL*", "Δa*", "Δb*", "ΔE", "色差公式", "容差", "读数离散",
        "测色仪型号", "光源", "观察者", "测量几何", "SCI / SCE",
    ],
}
WORDS = {
    "en": {"accepted": "Accepted", "rejected": "Rejected", None: "Draft", "mass": "(g)", "lot": "lot", "unspecified": "Not specified"},
    "zh": {"accepted": "合格", "rejected": "不合格", None: "草稿", "mass": "(g)", "lot": "批号", "unspecified": "未注明"},
}
FORMULAS = {"de2000": "ΔE00", "de76": "ΔE*ab"}
GEOMETRIES = {"d:8": "d/8°", "45:0": "45°/0°"}


def _safe(value: object) -> object:
    """Stop spreadsheets from running entered text as a formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return "" if value is None else value


def job_csv(job: dict, locale: str) -> str:
    words = WORDS[locale]
    names = list(dict.fromkeys(item["material"] for sample in job["samples"] for item in sample["materials"]))
    conditions = job["conditions"]
    measured_under = [
        conditions["instrument"], conditions["illuminant"], f"{conditions['observer']}°",
        GEOMETRIES[conditions["geometry"]], words.get(conditions["sci_sce"], conditions["sci_sce"]),
    ]
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow([
        *HEADERS[locale],
        *(_safe(f"{name} {words[key]}") for name in names for key in ("mass", "lot")),
    ])
    for sample in job["samples"]:
        process, result = sample["process"], sample["result"]
        measured = (
            [*result["mean_lab"], *result["target_lab"], *result["delta_lab"], result["delta_e"],
             FORMULAS[result["formula"]], result["tolerance"], result["spread"]]
            if result else [None] * 10 + [FORMULAS[job["formula"]], job["tolerance"], None]
        )
        row = [
            sample["code"], words[sample["decision"]], sample["decided_by"], sample["decided_at"],
            sample["adjustment"], sample["operator"], process["machine"], process["zone_temperatures"],
            process["screw_rpm"], process["thickness_mm"], process["cooling"], len(sample["readings"]), *measured, *measured_under,
        ]
        for name in names:
            used = [item for item in sample["materials"] if item["material"] == name]
            row.append(sum(item["mass_g"] for item in used) if used else None)
            row.append("; ".join(item["lot"] for item in used if item["lot"]))
        writer.writerow([_safe(value) for value in row])
    # Excel needs the byte order mark to read Chinese text as UTF-8.
    return "\ufeff" + output.getvalue()
