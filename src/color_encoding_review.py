"""Deterministic review item for Tableau colour encodings that could not be migrated.

A Tableau view can colour marks by a text calculation (for example ``IF <condition> THEN "A" ELSE "B" END``).  Power BI cannot use a text measure as a
series colour, so the generator removes that binding and the visual falls back to one colour.
Writing conditional-formatting JSON that cannot be verified against Power BI risks a
report that will not open, so instead this module lists exactly which visuals are
affected and the steps to restore the colours in the Power BI UI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REMOVAL_REASON = "NOT_NUMERIC_CHART_VALUE"


def _load(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def find_color_encoded_removals(workbook_root: str | Path) -> list[dict[str, str]]:
    """[{'visual', 'calculation'}] where a removed text calculation was a COLOR encoding."""

    root = Path(workbook_root)
    review = _load(root / "generation" / "runtime_safe_artifact_review.json")
    removed = (review.get("visual_runtime_sanitization") or {}).get("calculation_bindings_removed") or []
    removed = [r for r in removed if r.get("reason") == REMOVAL_REASON]
    if not removed:
        return []

    dax = _load(root / "generation" / "dax_plan.json")
    id_by_name: dict[str, str] = {}
    for workbook in dax.get("workbooks", []):
        for calc in workbook.get("calculations", []):
            name = str(calc.get("target_name") or calc.get("source_calculation_name") or "")
            source_id = str(calc.get("source_calculation_id") or "").strip("[]")
            if name and source_id:
                id_by_name[name] = source_id

    visuals: dict[str, dict[str, Any]] = {}
    for workbook in _load(root / "planning" / "visual_plan.json").get("workbooks", []):
        for visual in workbook.get("visuals", []):
            visuals[str(visual.get("source_worksheet_name"))] = visual

    found: list[dict[str, str]] = []
    for record in removed:
        visual = visuals.get(str(record.get("visual")))
        source_id = id_by_name.get(str(record.get("calculation")), "")
        if not visual or not source_id:
            continue
        encodings = (visual.get("source_visual_evidence") or {}).get("mark_encodings") or []
        if any(
            str(e.get("channel")).upper() == "COLOR" and source_id in str(e.get("source_column") or "")
            for e in encodings
        ):
            found.append({"visual": str(record["visual"]), "calculation": str(record["calculation"])})
    return found


def build_color_encoding_item(workbook_root: str | Path) -> dict[str, Any] | None:
    found = find_color_encoded_removals(workbook_root)
    if not found:
        return None

    calculations = sorted({f["calculation"] for f in found})
    visuals = sorted({f["visual"] for f in found})
    calc = calculations[0]
    return {
        "priority": "MEDIUM",
        "category": "VISUAL",
        "title": "Colour by text calculation was not migrated",
        "reason": (
            f"{len(visuals)} Tableau view(s) colour their marks by the text calculation "
            f"'{calc}'. Power BI cannot use a text measure as a series colour, so these "
            "visuals now show a single colour."
        ),
        "developer_action": (
            f"In the model add a helper measure that returns a colour code for each value of '{calc}', for "
            f"example `{calc} Color = IF([{calc}] = \"<value>\", \"<hex colour>\", \"<other hex colour>\")`. "
            f"Then for each visual ({', '.join(visuals)}): Format > Visual > Bars/Markers > Colors > fx > "
            "Format style 'Field value' > select the helper measure."
        ),
        "deployment_blocker": False,
        "affected_objects": visuals,
        "source": "Visual Fidelity Check",
        "issue_id": "COLOR_ENCODING_REVIEW",
    }
