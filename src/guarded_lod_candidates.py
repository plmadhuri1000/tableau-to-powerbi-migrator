"""Conservative FIXED LOD review suggestions; never auto-promote semantic parity."""
from __future__ import annotations
import re
from typing import Any

_FIXED_DISTINCT = re.compile(
    r"\{\s*FIXED\s+\[(?P<group>[^\]]+)\]\s*:\s*COUNTD\s*\(\s*\[(?P<value>[^\]]+)\]\s*\)\s*\}",
    flags=re.IGNORECASE,
)


def _physical_field(calc: dict[str, Any], token: str) -> dict[str, Any] | None:
    matches = [item for item in (calc.get("referenced_fields") or [])
               if isinstance(item, dict)
               and str(item.get("source_field_id") or "").strip("[]").casefold() == token.casefold()
               and str(item.get("mapping_status") or item.get("status") or "") == "PLANNED"
               and item.get("target_table") and item.get("target_column")
               and item.get("target_reference")]
    return matches[0] if len(matches) == 1 else None


def add_fixed_lod_review_suggestions(dax_plan: dict[str, Any]) -> list[dict[str, str]]:
    """Provide bounded DAX review text only when physical references are proven.

    A FIXED calculation uses Tableau's context-filter order and can differ from
    Power BI ALLEXCEPT; this is deliberately never a promotion candidate.
    """
    added: list[dict[str, str]] = []
    for workbook in dax_plan.get("workbooks", []):
        for calc in workbook.get("calculations", []):
            if not isinstance(calc, dict):
                continue
            if calc.get("translation_status") != "REVIEW_REQUIRED":
                continue
            if calc.get("candidate_dax_expression") or calc.get("review_suggestion_dax_expression"):
                continue
            match = _FIXED_DISTINCT.fullmatch(" ".join(str(calc.get("source_formula") or "").split()))
            if match is None:
                continue
            group = _physical_field(calc, match.group("group"))
            value = _physical_field(calc, match.group("value"))
            if not group or not value or group["target_table"] != value["target_table"]:
                continue
            group_ref, value_ref = group["target_reference"], value["target_reference"]
            table = "'" + str(group["target_table"]).replace("'", "''") + "'"
            calc["review_suggestion_dax_expression"] = (
                f"CALCULATE(DISTINCTCOUNTNOBLANK({value_ref}), ALLEXCEPT({table}, {group_ref}))"
            )
            calc["review_suggestion_context"] = {
                "method": "FIXED_COUNTD_SAME_TABLE_REVIEW_ONLY",
                "semantic_equivalence_proven": False,
                "requires_source_context_filter_classification": True,
                "requires_relationship_and_grain_parity": True,
                "requires_null_and_empty_partition_parity": True,
                "review_notes": (
                    "ALLEXCEPT is a diagnostic candidate, not verified Tableau FIXED semantics: "
                    "Tableau context/data-source/extract filters, dimension filters, "
                    "relationship propagation, partition grain, and blank members must be compared. "
                    "Do not materialize this candidate as a verified measure."
                ),
            }
            added.append({"source_calculation_id": str(calc.get("source_calculation_id") or ""),
                          "method": "FIXED_COUNTD_SAME_TABLE_REVIEW_ONLY"})
    return added
