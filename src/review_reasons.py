"""Plain-language explanations for every review reason the accelerator can raise.

Keyed by issue code, so any workbook gets the same wording. Unknown codes fall back
to a generic explanation, so new codes never appear without an explanation.
"""
from __future__ import annotations

from typing import Any

REASONS: dict[str, dict[str, str]] = {
    "RELATIONSHIP_NOT_MIGRATED": {
        "title": "A table link could not be created",
        "why": "Two tables are joined on a column whose values are not unique on either side, or the join key contains blank values. Power BI needs one side to be unique, so the link was not created, and visuals that depend on it cannot filter each other.",
        "check": "Find the rows that repeat or have blank keys in the source, correct or remove them, then re-run.",
    },
    "DAX_SEMANTIC_REVIEW": {
        "title": "Some calculations need checking",
        "why": "The calculation's meaning depends on Tableau behaviour that is not proven to match the generated formula, such as table calculations, level-of-detail expressions, ranking, or parameter-driven logic.",
        "check": "Compare the calculation's results with Tableau on a few points before relying on it.",
    },
    "VISUAL_SEMANTIC_REVIEW": {
        "title": "Some visuals need checking",
        "why": "A chart's behaviour depends on Tableau settings (such as sorting, partitioning or grouping) that are not fully proven in Power BI.",
        "check": "Open the visual in Power BI and compare its values and sort order with the Tableau worksheet.",
    },
    "SECURITY_REVIEW_REQUIRED": {
        "title": "Access rules need a decision",
        "why": "Tableau user filters or permissions were found, but the accelerator cannot tell which access rules must be recreated in Power BI.",
        "check": "Confirm with the business owner whether row-level security is needed, and set it up if so.",
    },
    "DASHBOARD_LAYOUT_REVIEW": {
        "title": "Layout needs checking",
        "why": "The dashboard layout was converted approximately, so positions or sizes may differ from Tableau.",
        "check": "Review the page layout in Power BI against the Tableau dashboard.",
    },
    "MODEL_RELATIONSHIP_REVIEW": {
        "title": "Table relationships need confirming",
        "why": "Relationships were found in the Tableau model and have been mapped, but their direction or cardinality is not proven.",
        "check": "Confirm each relationship's direction and cardinality in the Power BI model view.",
    },
    "LEGEND_HELPER_SHEETS": {
        "title": "Helper sheets were found",
        "why": "Tableau worksheets that only create legends or helper values were found. They are not dashboard visuals.",
        "check": "Confirm they are not needed, then leave them out of the final report.",
    },
    "ARTIFACT_VALIDATION_ERRORS": {
        "title": "The generated report failed validation",
        "why": "The generated Power BI project has structural errors, such as withheld worksheets or invalid references. It cannot be deployed until they are fixed.",
        "check": "Open the validation report for the workbook and resolve each error listed there.",
    },
    "PARTIAL_REVIEW_PREVIEW_NOT_EQUIVALENT": {
        "title": "Preview visuals differ from the final design",
        "why": "A visual is shown as a preview because its full behaviour is not proven. The preview does not match the Tableau worksheet exactly.",
        "check": "Compare the preview with the Tableau worksheet, and finish or remove it before deployment.",
    },
    "UNFILTERED_DIAGNOSTIC_PREVIEW": {
        "title": "Diagnostic previews are not filtered",
        "why": "A preview was created without the Tableau filters, for diagnosis only. Its numbers are not the dashboard's numbers.",
        "check": "Do not use these previews for results. Remove them once the filtered visual is in place.",
    },
    "PLANNED_WORKSHEET_NOT_EMITTED": {
        "title": "Planned worksheets were not created",
        "why": "A worksheet was planned for the report but was not created, so part of the Tableau content is missing.",
        "check": "Find the worksheet's reason in the visual plan, and recreate it if it is needed.",
    },
}

FAMILIES: dict[str, dict[str, str]] = {
    "RELATIONSHIP_": {
        "title": "Table links need checking",
        "why": "A link between tables could not be created or confirmed, usually because a join column is not unique, has blank values, or does not match between tables.",
        "check": "Check the join columns in the source for repeated, blank or unmatched values.",
    },
    "DAX_": {
        "title": "Calculations need checking",
        "why": "A calculation could not be translated, or its generated formula was not validated against Tableau.",
        "check": "Compare the calculation with Tableau on a few values before relying on it.",
    },
    "VISUAL_": {
        "title": "Visuals need checking",
        "why": "A visual was created with a fallback type, a missing binding, or a filter or calculation that is not fully proven.",
        "check": "Open the visual in Power BI and compare its values and settings with the Tableau worksheet.",
    },
    "PARAMETER_": {
        "title": "Parameters need checking",
        "why": "A Tableau parameter could not be recreated exactly, so the selector or the values it drives may differ.",
        "check": "Test each parameter in Power BI and confirm the values it changes.",
    },
    "DASHBOARD_": {
        "title": "Dashboard layout or content needs checking",
        "why": "Dashboard zones, actions or assets were converted approximately or could not be recreated.",
        "check": "Review the dashboard page against the Tableau dashboard, including actions and images.",
    },
    "SOURCE_": {
        "title": "Source data or worksheets need checking",
        "why": "A source table or worksheet could not be fully read or materialised from the Tableau file.",
        "check": "Confirm the source data and worksheet are present in the Tableau file and rerun the migration.",
    },
    "TABLEAU_": {
        "title": "Tableau features need manual rebuilding",
        "why": "A Tableau feature with no direct Power BI equivalent was found, such as a tooltip viz, a dashboard action or a mapped background.",
        "check": "Rebuild the feature in Power BI, or confirm it is not needed.",
    },
    "CALCULATION_": {
        "title": "Calculations were left out",
        "why": "Calculations were left out of the model or the preview because they could not be translated safely.",
        "check": "Decide whether each left-out calculation is needed, and translate it if so.",
    },
    "LAYOUT_": {
        "title": "Layout was adjusted",
        "why": "Overlapping or colliding items were moved to fit the Power BI page.",
        "check": "Check the page layout against the Tableau dashboard.",
    },
    "COMPOUND_": {
        "title": "Compound axes need checking",
        "why": "A chart axis combines several measures in a way that could not be fully recreated.",
        "check": "Compare the chart with the Tableau worksheet.",
    },
    "NUMERICAL_": {
        "title": "Numbers differ from Tableau",
        "why": "A value check found a difference between the migrated and the original results.",
        "check": "Find the calculation behind the difference and correct it.",
    },
}


def _family(code: str) -> dict[str, str] | None:
    for prefix, info in FAMILIES.items():
        if code.startswith(prefix):
            return info
    return None


GENERIC = {
    "title": "Manual review needed",
    "why": "The accelerator could not prove this part of the migration matches Tableau.",
    "check": "Review this item against the Tableau workbook.",
}


def explain(code: str) -> dict[str, str]:
    """Plain-language title, reason and check for an issue code (exact code first, then its family)."""
    key = str(code or "").upper()
    return REASONS.get(key) or _family(key) or GENERIC


WORKSHEET_CODES: dict[str, str] = {
    "AXIS_BINDING_UNRESOLVED": "a chart axis could not be matched to a field",
    "AXIS_CALCULATION_REVIEW_REQUIRED": "an axis uses a calculation that still needs checking",
    "FILTER_CALCULATION_REVIEW_REQUIRED": "a filter uses a calculation that still needs checking",
    "FILTER_NOT_PLANNED": "a filter was not carried over",
    "AI_UNSUPPORTED_REQUIRES_DETERMINISTIC_CONFIRMATION": "the translation could not be confirmed automatically",
    "NO_RENDERABLE_VISUAL": "no chart type could be determined",
    "CALCULATION_NOT_MATERIALIZABLE": "a calculation it needs could not be translated",
}


def worksheet_reason(message: str) -> str:
    """Plain-language reason a worksheet was withheld, from the generator's message."""
    import re

    match = re.search(r"reason=\[?([A-Z_',\s]+)\]?", str(message))
    if not match:
        return "withheld for review"
    codes = [c.strip(" '") for c in match.group(1).split(",") if c.strip(" '")]
    parts = [WORKSHEET_CODES.get(c, "needs developer review") for c in codes]
    return "; ".join(dict.fromkeys(parts)) or "withheld for review"
