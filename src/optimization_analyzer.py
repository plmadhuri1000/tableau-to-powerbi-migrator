"""Stage 16 - optimization analyzer.

Inspects the generated project and reports model, DAX, visual and security recommendations.
No change is applied to the project.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


PRIORITY_RANK = {
    "HIGH": 3,
    "MEDIUM": 2,
    "LOW": 1,
}

ITERATOR_PATTERNS = {
    "SUMX": re.compile(
        r"\bSUMX\s*\(",
        re.IGNORECASE,
    ),
    "AVERAGEX": re.compile(
        r"\bAVERAGEX\s*\(",
        re.IGNORECASE,
    ),
    "MAXX": re.compile(
        r"\bMAXX\s*\(",
        re.IGNORECASE,
    ),
    "MINX": re.compile(
        r"\bMINX\s*\(",
        re.IGNORECASE,
    ),
    "FILTER": re.compile(
        r"\bFILTER\s*\(",
        re.IGNORECASE,
    ),
}

BROAD_FILTER_PATTERNS = {
    "ALL_TABLE": re.compile(
        r"\bALL\s*\(\s*'([^']+)'\s*\)",
        re.IGNORECASE,
    ),
    "REMOVEFILTERS_TABLE": re.compile(
        r"\bREMOVEFILTERS\s*\(\s*'([^']+)'\s*\)",
        re.IGNORECASE,
    ),
}

FORMAT_PATTERN = re.compile(
    r"\bFORMAT\s*\(",
    re.IGNORECASE,
)

DIVIDE_PATTERN = re.compile(
    r"\bDIVIDE\s*\(",
    re.IGNORECASE,
)

RAW_DIVISION_PATTERN = re.compile(
    r"(?<!/)/(?!/)",
)

YEAR_SCAN_PATTERN = re.compile(
    r"\bYEAR\s*\(",
    re.IGNORECASE,
)

CALCULATE_PATTERN = re.compile(
    r"\bCALCULATE\s*\(",
    re.IGNORECASE,
)


def load_json(
    path: Path,
) -> dict[str, Any]:
    if not path.exists():
        return {}

    with path.open(
        "r",
        encoding="utf-8",
    ) as handle:
        payload = json.load(handle)
        if not isinstance(payload, dict):
            raise ValueError(f"Expected JSON object in {path}")
        return payload


def write_json(
    path: Path,
    data: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
    ) as handle:
        json.dump(
            data,
            handle,
            indent=2,
            ensure_ascii=False,
        )


def normalize(
    value: Any,
) -> str:
    if value is None:
        return ""

    return re.sub(
        r"\s+",
        " ",
        str(value).strip().lower(),
    )


def workbook_for_name(
    document: dict[str, Any],
    workbook_name: str,
) -> dict[str, Any] | None:
    workbooks = (
        document.get(
            "workbooks",
            [],
        )
        or []
    )

    for workbook in workbooks:
        if (
            workbook.get(
                "workbook_name"
            )
            == workbook_name
        ):
            return workbook

    if len(workbooks) == 1:
        return workbooks[0]

    return None


def get_workbook_name(
    root: Path,
    model_plan: dict[str, Any],
    visual_plan: dict[str, Any],
) -> str:
    for document in (
        model_plan,
        visual_plan,
    ):
        workbooks = (
            document.get(
                "workbooks",
                [],
            )
            or []
        )

        if workbooks:
            name = workbooks[
                0
            ].get(
                "workbook_name"
            )

            if name:
                return str(name)

    return root.name


def add_recommendation(
    recommendations: list[
        dict[str, Any]
    ],
    *,
    code: str,
    category: str,
    priority: str,
    title: str,
    rationale: str,
    developer_action: str,
    affected_objects: list[str] | None = None,
    deployment_blocker: bool = False,
    automatic_change_allowed: bool = False,
) -> None:
    affected_objects = (
        affected_objects
        or []
    )

    identity = (
        code,
        tuple(
            sorted(
                str(item)
                for item
                in affected_objects
            )
        ),
    )

    existing = {
        (
            item.get("code"),
            tuple(
                sorted(
                    str(value)
                    for value
                    in (
                        item.get(
                            "affected_objects"
                        )
                        or []
                    )
                )
            ),
        )
        for item in recommendations
    }

    if identity in existing:
        return

    recommendations.append(
        {
            "code": code,
            "category": category,
            "priority": priority,
            "title": title,
            "rationale": rationale,
            "developer_action": (
                developer_action
            ),
            "affected_objects": (
                affected_objects
            ),
            "deployment_blocker": (
                deployment_blocker
            ),
            "automatic_change_allowed": (
                automatic_change_allowed
            ),
        }
    )


def inspect_model(
    model_workbook: dict[str, Any],
    recommendations: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    tables = (
        model_workbook.get(
            "tables",
            [],
        )
        or []
    )

    fields = (
        model_workbook.get(
            "field_mappings",
            [],
        )
        or []
    )

    relationships = (
        model_workbook.get(
            "relationships",
            [],
        )
        or []
    )

    parameters = (
        model_workbook.get(
            "parameter_mappings",
            [],
        )
        or []
    )

    field_counts: Counter[
        str
    ] = Counter()

    for field in fields:
        table = field.get(
            "target_table"
        )

        if table:
            field_counts[
                str(table)
            ] += 1

    wide_tables = [
        table
        for table, count
        in field_counts.items()
        if count >= 40
    ]

    if wide_tables:
        add_recommendation(
            recommendations,
            code=(
                "MODEL_WIDE_TABLE_REVIEW"
            ),
            category="MODEL",
            priority="MEDIUM",
            title=(
                "Review wide imported tables"
            ),
            rationale=(
                "Wide imported tables can "
                "increase model size and "
                "refresh cost when many "
                "columns are not required."
            ),
            developer_action=(
                "Confirm column usage across "
                "visuals, measures, "
                "relationships, exports, and "
                "downstream consumers before "
                "removing any columns."
            ),
            affected_objects=wide_tables,
        )

    relationship_review = []

    for relationship in relationships:
        if (
            relationship.get(
                "target_semantics_status"
            )
            == "REVIEW_REQUIRED"
            or relationship.get(
                "status"
            )
            == "REVIEW_REQUIRED"
        ):
            name = (
                relationship.get(
                    "source_relationship_id"
                )
                or (
                    f"{relationship.get('target_first_table')}"
                    " -> "
                    f"{relationship.get('target_second_table')}"
                )
            )

            relationship_review.append(
                str(name)
            )

    if relationship_review:
        add_recommendation(
            recommendations,
            code=(
                "RELATIONSHIP_SEMANTICS_REVIEW"
            ),
            category="MODEL",
            priority="HIGH",
            title=(
                "Validate Power BI relationship semantics"
            ),
            rationale=(
                "Source topology was migrated, "
                "but target cardinality, filter "
                "direction, active state, or "
                "key-role semantics remain "
                "review-gated."
            ),
            developer_action=(
                "Validate one-side uniqueness, "
                "cardinality, cross-filter "
                "direction, and active state "
                "against Tableau behavior and "
                "business expectations."
            ),
            affected_objects=(
                relationship_review
            ),
            deployment_blocker=False,
        )

    parameter_review = []

    for parameter in parameters:
        if (
            parameter.get(
                "behavior_review_required"
            )
            is True
            or parameter.get(
                "behavior_review_status"
            )
            not in (
                None,
                "",
                "PLANNED",
            )
        ):
            parameter_review.append(
                str(
                    parameter.get(
                        "source_parameter_name"
                    )
                    or "UNKNOWN"
                )
            )

    if parameter_review:
        add_recommendation(
            recommendations,
            code=(
                "PARAMETER_BEHAVIOR_REVIEW"
            ),
            category="MODEL",
            priority="MEDIUM",
            title=(
                "Validate migrated parameter behavior"
            ),
            rationale=(
                "A Power BI parameter artifact "
                "can be generated even when the "
                "complete Tableau interaction "
                "behavior still requires review."
            ),
            developer_action=(
                "Test defaults, allowed values, "
                "selection behavior, dependent "
                "measures, and visual reactions."
            ),
            affected_objects=(
                parameter_review
            ),
        )

    return {
        "table_count": len(
            tables
        ),
        "field_count": len(
            fields
        ),
        "relationship_count": len(
            relationships
        ),
        "parameter_count": len(
            parameters
        ),
        "wide_table_count": len(
            wide_tables
        ),
        "relationship_review_count": (
            len(
                relationship_review
            )
        ),
        "parameter_review_count": (
            len(
                parameter_review
            )
        ),
    }


def inspect_dax(
    dax_workbook: dict[str, Any],
    recommendations: list[
        dict[str, Any]
    ],
    visual_workbook: dict[str, Any] | None = None,
) -> dict[str, Any]:
    calculations = (
        dax_workbook.get(
            "calculations",
            [],
        )
        or []
    )

    def explicitly_used(calculation: dict[str, Any]) -> bool:
        if visual_workbook is None:
            return True
        source_id = str(calculation.get("source_calculation_id") or "")
        source_token = (
            source_id[1:-1]
            if source_id.startswith("[") and source_id.endswith("]")
            else source_id
        )
        source_name = str(calculation.get("source_calculation_name") or "")
        needles = [value for value in (source_id, source_token, source_name) if value]
        if not needles:
            return True

        def contains(node: Any) -> bool:
            if isinstance(node, dict):
                return any(contains(value) for value in node.values())
            if isinstance(node, list):
                return any(contains(value) for value in node)
            if isinstance(node, str):
                return any(needle in node for needle in needles)
            return False

        formula = " ".join(
            str(calculation.get("source_formula") or "").split()
        )
        scaffold_formula = bool(
            re.fullmatch(
                r"(?:MIN|MAX)\s*\(\s*[-+]?\d+(?:\.\d+)?\s*\)",
                formula,
                flags=re.IGNORECASE,
            )
            or re.fullmatch(r"[-+]?\d+(?:\.\d+)?", formula)
            or re.fullmatch(
                r"WINDOW_MAX\s*\(.*\)\s*\*\s*[-+]?\d+(?:\.\d+)?",
                formula,
                flags=re.IGNORECASE,
            )
        )

        for visual in visual_workbook.get("visuals", []) or []:
            evidence = (visual or {}).get("source_visual_evidence") or {}
            if not contains(evidence):
                continue

            # Do not treat Tableau axis-padding/coordinate calculations as
            # deployment-relevant business DAX when the formula is a recognized
            # scaffold and it is referenced only on Rows/Columns.
            if scaffold_formula:
                shelf_text = " ".join(
                    str(evidence.get(key) or "") for key in ("rows", "columns")
                )
                on_shelf = any(needle in shelf_text for needle in needles)
                on_marks = any(
                    any(needle in str((encoding or {}).get("source_column") or "") for needle in needles)
                    for encoding in evidence.get("mark_encodings", []) or []
                )
                on_filter = any(
                    any(needle in str((source_filter or {}).get("source_column") or "") for needle in needles)
                    for source_filter in evidence.get("filters", []) or []
                )
                if on_shelf and not on_marks and not on_filter:
                    continue

            return True

        return False

    generated = []
    review_required = []
    review_required_all = []
    text_measures = []
    iterator_measures = []
    broad_filter_measures = []
    raw_division_measures = []
    year_scan_measures = []
    review_generated = []

    iterator_counts: Counter[
        str
    ] = Counter()

    broad_filter_tables: Counter[
        str
    ] = Counter()

    for calculation in calculations:
        name = str(
            calculation.get(
                "target_name"
            )
            or calculation.get(
                "source_calculation_name"
            )
            or "UNKNOWN"
        )

        expression = str(
            calculation.get(
                "dax_expression"
            )
            or ""
        )

        translation_status = (
            calculation.get(
                "translation_status"
            )
        )

        if (
            translation_status
            == "GENERATED"
            and expression
        ):
            generated.append(name)
        else:
            review_required_all.append(name)
            if explicitly_used(calculation):
                review_required.append(name)

        if calculation.get(
            "artifact_generation_review_required"
        ):
            review_generated.append(
                name
            )

        if not expression:
            continue

        if FORMAT_PATTERN.search(
            expression
        ):
            text_measures.append(
                name
            )

        iterator_hits = []

        for (
            iterator_name,
            pattern,
        ) in (
            ITERATOR_PATTERNS.items()
        ):
            if pattern.search(
                expression
            ):
                iterator_hits.append(
                    iterator_name
                )

                iterator_counts[
                    iterator_name
                ] += 1

        if iterator_hits:
            iterator_measures.append(
                {
                    "measure": name,
                    "patterns": (
                        iterator_hits
                    ),
                }
            )

        table_hits = []

        for (
            pattern_name,
            pattern,
        ) in (
            BROAD_FILTER_PATTERNS.items()
        ):
            for match in (
                pattern.finditer(
                    expression
                )
            ):
                table = (
                    match.group(1)
                    if match.groups()
                    else "UNKNOWN"
                )

                table_hits.append(
                    {
                        "pattern": (
                            pattern_name
                        ),
                        "table": table,
                    }
                )

                broad_filter_tables[
                    table
                ] += 1

        if table_hits:
            broad_filter_measures.append(
                {
                    "measure": name,
                    "patterns": (
                        table_hits
                    ),
                }
            )

        if (
            RAW_DIVISION_PATTERN.search(
                expression
            )
            and not DIVIDE_PATTERN.search(
                expression
            )
        ):
            raw_division_measures.append(
                name
            )

        if YEAR_SCAN_PATTERN.search(
            expression
        ):
            year_scan_measures.append(
                name
            )

    if review_required:
        add_recommendation(
            recommendations,
            code=(
                "DAX_REVIEW_ITEMS_REMAIN"
            ),
            category="DAX",
            priority="HIGH",
            title=(
                "Review unresolved DAX translations"
            ),
            rationale=(
                "Some Tableau calculations "
                "remain review-gated and "
                "require semantic validation."
            ),
            developer_action=(
                "Reconcile each calculation "
                "against Tableau results, "
                "especially LOD, table "
                "calculation, ranking, "
                "parameter, and filter-context "
                "behavior."
            ),
            affected_objects=(
                sorted(
                    set(
                        review_required
                    )
                )
            ),
            deployment_blocker=False,
        )

    if review_generated:
        add_recommendation(
            recommendations,
            code=(
                "BEST_EFFORT_DAX_REVIEW"
            ),
            category="DAX",
            priority="HIGH",
            title=(
                "Validate best-effort generated DAX"
            ),
            rationale=(
                "Review-required Tableau "
                "calculations were materialized "
                "so the Power BI developer has "
                "a complete working artifact, "
                "but semantic equivalence is "
                "not automatically guaranteed."
            ),
            developer_action=(
                "Compare measure outputs with "
                "Tableau using representative "
                "filters, dates, parameter "
                "values, totals, and edge cases."
            ),
            affected_objects=(
                sorted(
                    set(
                        review_generated
                    )
                )
            ),
            deployment_blocker=True,
        )

    if text_measures:
        add_recommendation(
            recommendations,
            code=(
                "TEXT_FORMATTED_MEASURE_REVIEW"
            ),
            category="DAX",
            priority="LOW",
            title=(
                "Review text-formatted measures"
            ),
            rationale=(
                "FORMAT returns text. Text "
                "measures can limit numeric "
                "sorting, aggregation, chart "
                "usage, and reuse."
            ),
            developer_action=(
                "Where business behavior "
                "allows, keep the base measure "
                "numeric and use Power BI "
                "format strings or dynamic "
                "format strings for display."
            ),
            affected_objects=(
                sorted(
                    set(
                        text_measures
                    )
                )
            ),
        )

    if iterator_measures:
        add_recommendation(
            recommendations,
            code=(
                "ITERATOR_DAX_REVIEW"
            ),
            category="PERFORMANCE",
            priority="MEDIUM",
            title=(
                "Review iterator-heavy DAX"
            ),
            rationale=(
                "Iterator functions such as "
                "SUMX, AVERAGEX, MAXX, and "
                "FILTER can be appropriate, "
                "but repeated use across large "
                "tables can increase query cost."
            ),
            developer_action=(
                "Use Performance Analyzer and "
                "DAX query diagnostics to "
                "confirm whether iterator "
                "patterns are material "
                "performance bottlenecks before "
                "rewriting them."
            ),
            affected_objects=[
                item["measure"]
                for item
                in iterator_measures
            ],
        )

    if broad_filter_measures:
        add_recommendation(
            recommendations,
            code=(
                "BROAD_FILTER_CONTEXT_REVIEW"
            ),
            category="PERFORMANCE",
            priority="MEDIUM",
            title=(
                "Review broad ALL-table filter context"
            ),
            rationale=(
                "Clearing filters from an "
                "entire table can be required "
                "for Tableau-equivalent LOD "
                "semantics, but it may be "
                "broader than necessary."
            ),
            developer_action=(
                "Validate semantics first. If "
                "equivalent behavior can be "
                "preserved, consider narrower "
                "column-level filter removal."
            ),
            affected_objects=[
                item["measure"]
                for item
                in broad_filter_measures
            ],
        )

    if raw_division_measures:
        add_recommendation(
            recommendations,
            code=(
                "RAW_DIVISION_REVIEW"
            ),
            category="DAX",
            priority="LOW",
            title=(
                "Review direct division operators"
            ),
            rationale=(
                "DIVIDE can handle zero or "
                "blank denominators more safely "
                "than direct division in many "
                "business measures."
            ),
            developer_action=(
                "Confirm denominator behavior. "
                "Use DIVIDE where its blank/"
                "alternate-result behavior "
                "matches the Tableau calculation."
            ),
            affected_objects=(
                sorted(
                    set(
                        raw_division_measures
                    )
                )
            ),
        )

    if year_scan_measures:
        add_recommendation(
            recommendations,
            code=(
                "DATE_MODEL_OPTIMIZATION_REVIEW"
            ),
            category="MODEL",
            priority="MEDIUM",
            title=(
                "Consider a dedicated date dimension"
            ),
            rationale=(
                "Several migrated measures "
                "derive year logic directly "
                "from the fact-table date "
                "column. A date dimension can "
                "improve consistency and time "
                "intelligence design."
            ),
            developer_action=(
                "Evaluate whether a proper date "
                "dimension and standard time-"
                "intelligence measures can "
                "replace repeated fact-table "
                "date scanning without changing "
                "Tableau semantics."
            ),
            affected_objects=(
                sorted(
                    set(
                        year_scan_measures
                    )
                )
            ),
        )

    return {
        "calculation_count": len(
            calculations
        ),
        "generated_count": len(
            generated
        ),
        "review_required_count": len(
            review_required_all
        ),
        "used_review_required_count": len(
            review_required
        ),
        "unused_review_required_count": max(
            0, len(review_required_all) - len(review_required)
        ),
        "review_generated_count": len(
            review_generated
        ),
        "text_measure_count": len(
            text_measures
        ),
        "iterator_measure_count": len(
            iterator_measures
        ),
        "broad_filter_measure_count": (
            len(
                broad_filter_measures
            )
        ),
        "raw_division_measure_count": (
            len(
                raw_division_measures
            )
        ),
        "year_scan_measure_count": len(
            year_scan_measures
        ),
        "iterator_pattern_counts": dict(
            iterator_counts
        ),
        "broad_filter_table_counts": dict(
            broad_filter_tables
        ),
    }


def inspect_visuals(
    visual_workbook: dict[str, Any],
    recommendations: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    visuals = (
        visual_workbook.get(
            "visuals",
            [],
        )
        or []
    )

    dashboards = (
        visual_workbook.get(
            "dashboards",
            [],
        )
        or []
    )

    review_visuals = []
    unsupported_visuals = []
    high_binding_visuals = []
    filtered_visuals = []

    type_counts: Counter[
        str
    ] = Counter()

    for visual in visuals:
        name = str(
            visual.get(
                "source_worksheet_name"
            )
            or "UNKNOWN"
        )

        visual_type = str(
            visual.get(
                "target_visual_type"
            )
            or "UNKNOWN"
        )

        type_counts[
            visual_type
        ] += 1

        status = visual.get(
            "status"
        )

        if status == "REVIEW_REQUIRED":
            review_visuals.append(
                name
            )

        if status == "UNSUPPORTED":
            unsupported_visuals.append(
                name
            )

        context = (
            visual.get(
                "target_context"
            )
            or {}
        )

        binding_count = (
            len(
                context.get(
                    "fields"
                )
                or []
            )
            + len(
                context.get(
                    "calculations"
                )
                or []
            )
            + len(
                context.get(
                    "parameters"
                )
                or []
            )
        )

        if binding_count >= 10:
            high_binding_visuals.append(
                name
            )

        evidence = (
            visual.get(
                "source_visual_evidence"
            )
            or {}
        )

        if (
            evidence.get(
                "filters"
            )
            or evidence.get(
                "filter_count",
                0,
            )
        ):
            filtered_visuals.append(
                name
            )

    if review_visuals:
        add_recommendation(
            recommendations,
            code=(
                "VISUAL_SEMANTIC_REVIEW"
            ),
            category="VISUAL",
            priority="HIGH",
            title=(
                "Validate review-required visuals"
            ),
            rationale=(
                "These visuals contain "
                "Tableau semantics that were "
                "materialized as best-effort "
                "Power BI implementations."
            ),
            developer_action=(
                "Compare visual values, filters, "
                "parameter behavior, ranking, "
                "sorting, labels, and totals "
                "against Tableau."
            ),
            affected_objects=(
                sorted(
                    set(
                        review_visuals
                    )
                )
            ),
            deployment_blocker=False,
        )

    if unsupported_visuals:
        add_recommendation(
            recommendations,
            code=(
                "UNSUPPORTED_VISUAL_REDESIGN"
            ),
            category="VISUAL",
            priority="HIGH",
            title=(
                "Redesign unsupported visuals"
            ),
            rationale=(
                "Unsupported Tableau behavior "
                "cannot be claimed as an "
                "equivalent Power BI migration."
            ),
            developer_action=(
                "Choose an approved Power BI "
                "redesign and obtain business "
                "owner sign-off."
            ),
            affected_objects=(
                sorted(
                    set(
                        unsupported_visuals
                    )
                )
            ),
            deployment_blocker=True,
        )

    if high_binding_visuals:
        add_recommendation(
            recommendations,
            code=(
                "HIGH_BINDING_VISUAL_REVIEW"
            ),
            category="VISUAL",
            priority="LOW",
            title=(
                "Review visually dense report objects"
            ),
            rationale=(
                "Visuals with many bound fields "
                "or calculations can become "
                "harder to maintain and may "
                "increase query complexity."
            ),
            developer_action=(
                "Confirm every bound field is "
                "needed and simplify only where "
                "the intended Tableau behavior "
                "is preserved."
            ),
            affected_objects=(
                high_binding_visuals
            ),
        )

    dashboard_review = [
        str(
            dashboard.get(
                "source_dashboard_name"
            )
            or "UNKNOWN"
        )
        for dashboard in dashboards
        if (
            dashboard.get(
                "status"
            )
            == "REVIEW_REQUIRED"
            or dashboard.get(
                "target_layout_generated"
            )
            is False
        )
    ]

    if dashboard_review:
        add_recommendation(
            recommendations,
            code=(
                "DASHBOARD_LAYOUT_REVIEW"
            ),
            category="VISUAL",
            priority="MEDIUM",
            title=(
                "Review dashboard layout fidelity"
            ),
            rationale=(
                "Tableau placements were used "
                "as source evidence and "
                "transformed into Power BI "
                "coordinates, but pixel-perfect "
                "layout equivalence is not "
                "guaranteed."
            ),
            developer_action=(
                "Review spacing, overlap, titles, "
                "responsive behavior, alignment, "
                "and page readability in Power "
                "BI Desktop."
            ),
            affected_objects=(
                dashboard_review
            ),
        )

    return {
        "visual_count": len(
            visuals
        ),
        "dashboard_count": len(
            dashboards
        ),
        "review_visual_count": len(
            review_visuals
        ),
        "unsupported_visual_count": (
            len(
                unsupported_visuals
            )
        ),
        "filtered_visual_count": len(
            filtered_visuals
        ),
        "high_binding_visual_count": (
            len(
                high_binding_visuals
            )
        ),
        "visual_type_counts": dict(
            type_counts
        ),
    }


def inspect_security(
    security_plan: dict[str, Any],
    recommendations: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    if not security_plan:
        add_recommendation(
            recommendations,
            code=(
                "SECURITY_ASSESSMENT_MISSING"
            ),
            category="SECURITY",
            priority="HIGH",
            title=(
                "Complete security assessment"
            ),
            rationale=(
                "No security assessment output "
                "was available."
            ),
            developer_action=(
                "Run the security assessment "
                "before deployment."
            ),
            deployment_blocker=True,
        )

        return {
            "security_status": (
                "NOT_ASSESSED"
            ),
            "evidence_count": 0,
        }

    status = security_plan.get(
        "security_status"
    )

    summary = (
        security_plan.get(
            "summary"
        )
        or {}
    )

    if status in {
        "NOT_ASSESSED",
        "REVIEW_REQUIRED",
    }:
        add_recommendation(
            recommendations,
            code=(
                "SECURITY_DEVELOPER_REVIEW"
            ),
            category="SECURITY",
            priority="HIGH",
            title=(
                "Complete Power BI security review"
            ),
            rationale=(
                "Security cannot be considered "
                "complete from workbook metadata "
                "alone."
            ),
            developer_action=(
                "Confirm Tableau user filters, "
                "permissions, entitlement logic, "
                "and required Power BI RLS before "
                "deployment."
            ),
            affected_objects=[
                str(status)
            ],
            # Only high-confidence security evidence hard-blocks; "no evidence
            # found" is a checklist confirmation with the business owner.
            deployment_blocker=(status == "REVIEW_REQUIRED"),
        )

    return {
        "security_status": status,
        "evidence_count": (
            summary.get(
                "evidence_count",
                0,
            )
        ),
        "rls_generated": (
            security_plan.get(
                "rls_generated",
                False,
            )
        ),
    }


def inspect_artifact_review(
    runtime_review: dict[str, Any],
    best_effort_review: dict[str, Any],
    recommendations: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    deferred_filters = 0
    omitted_calculations = 0
    fallback_or_review_items = 0

    if best_effort_review:
        summary = (
            best_effort_review.get(
                "summary"
            )
            or {}
        )

        deferred_filters = int(
            summary.get(
                "deferred_filters",
                0,
            )
            or 0
        )

        omitted_calculations = int(
            summary.get(
                "omitted_calculations",
                0,
            )
            or 0
        )

    if runtime_review:
        visual_section = (
            runtime_review.get(
                "visual_runtime_sanitization"
            )
            or {}
        )

        fallback_or_review_items = len(
            visual_section.get(
                "calculation_bindings_removed"
            )
            or []
        )

    if deferred_filters:
        add_recommendation(
            recommendations,
            code=(
                "DEFERRED_TABLEAU_FILTER_REVIEW"
            ),
            category="VISUAL",
            priority="HIGH",
            title=(
                "Validate deferred Tableau filters"
            ),
            rationale=(
                "Some Tableau filter semantics "
                "were intentionally not applied "
                "to the generated Power BI "
                "artifact because equivalence "
                "could not be proven."
            ),
            developer_action=(
                "Implement or redesign the "
                "deferred filters and reconcile "
                "results against Tableau."
            ),
            affected_objects=[
                f"{deferred_filters} deferred filters"
            ],
            deployment_blocker=True,
        )

    if omitted_calculations:
        add_recommendation(
            recommendations,
            code=(
                "OMITTED_CALCULATION_REVIEW"
            ),
            category="DAX",
            priority="HIGH",
            title=(
                "Review calculations omitted from visual bindings"
            ),
            rationale=(
                "Some calculations were omitted "
                "from visual bindings because a "
                "runtime-safe implementation was "
                "not available."
            ),
            developer_action=(
                "Resolve those calculations and "
                "restore them to the affected "
                "visuals if required by the "
                "business design."
            ),
            affected_objects=[
                (
                    f"{omitted_calculations} "
                    "omitted calculations"
                )
            ],
            deployment_blocker=True,
        )

    return {
        "deferred_filter_count": (
            deferred_filters
        ),
        "omitted_calculation_count": (
            omitted_calculations
        ),
        "runtime_binding_removal_count": (
            fallback_or_review_items
        ),
    }


def determine_status(
    recommendations: list[
        dict[str, Any]
    ],
) -> tuple[str, str]:
    blockers = [
        item
        for item in recommendations
        if item.get(
            "deployment_blocker"
        )
    ]

    high = [
        item
        for item in recommendations
        if (
            item.get(
                "priority"
            )
            == "HIGH"
        )
    ]

    if blockers:
        return (
            "COMPLETED_WITH_REQUIRED_REVIEW",
            (
                "Optimization analysis completed. "
                "The generated Power BI artifact "
                "contains review items that must "
                "be resolved or explicitly "
                "accepted before deployment."
            ),
        )

    if high:
        return (
            "COMPLETED_WITH_RECOMMENDATIONS",
            (
                "Optimization analysis completed "
                "with high-priority recommendations."
            ),
        )

    if recommendations:
        return (
            "COMPLETED_WITH_RECOMMENDATIONS",
            (
                "Optimization analysis completed "
                "with non-blocking recommendations."
            ),
        )

    return (
        "PASS",
        (
            "No material optimization issues "
            "were identified by the current "
            "deterministic checks."
        ),
    )


def analyze_optimization(
    workbook_root: str | Path,
) -> dict[str, Any]:
    root = Path(
        workbook_root
    ).resolve()

    model_plan = load_json(
        root
        / "planning"
        / "model_plan.json"
    )

    dax_plan = load_json(
        root
        / "generation"
        / "dax_plan.json"
    )

    visual_plan = load_json(
        root
        / "planning"
        / "visual_plan.json"
    )

    security_plan = load_json(
        root
        / "planning"
        / "security_plan.json"
    )

    runtime_review = load_json(
        root
        / "generation"
        / "runtime_safe_artifact_review.json"
    )

    best_effort_review = load_json(
        root
        / "generation"
        / "best_effort_artifact_review.json"
    )

    workbook_name = get_workbook_name(
        root,
        model_plan,
        visual_plan,
    )

    model_workbook = (
        workbook_for_name(
            model_plan,
            workbook_name,
        )
        or {}
    )

    dax_workbook = (
        workbook_for_name(
            dax_plan,
            workbook_name,
        )
        or {}
    )

    visual_workbook = (
        workbook_for_name(
            visual_plan,
            workbook_name,
        )
        or {}
    )

    recommendations: list[
        dict[str, Any]
    ] = []

    model_summary = inspect_model(
        model_workbook,
        recommendations,
    )

    dax_summary = inspect_dax(
        dax_workbook,
        recommendations,
        visual_workbook,
    )

    visual_summary = inspect_visuals(
        visual_workbook,
        recommendations,
    )

    security_summary = inspect_security(
        security_plan,
        recommendations,
    )

    artifact_summary = (
        inspect_artifact_review(
            runtime_review,
            best_effort_review,
            recommendations,
        )
    )

    recommendations.sort(
        key=lambda item: (
            -PRIORITY_RANK.get(
                item.get(
                    "priority",
                    "LOW",
                ),
                0,
            ),
            item.get(
                "category",
                "",
            ),
            item.get(
                "code",
                "",
            ),
        )
    )

    priority_counts = Counter(
        item.get(
            "priority"
        )
        for item in recommendations
    )

    category_counts = Counter(
        item.get(
            "category"
        )
        for item in recommendations
    )

    blocker_count = sum(
        1
        for item in recommendations
        if item.get(
            "deployment_blocker"
        )
    )

    status, rationale = (
        determine_status(
            recommendations
        )
    )

    report = {
        "analysis_type": (
            "POWER_BI_OPTIMIZATION_ANALYSIS"
        ),
        "generation_status": (
            "COMPLETED"
        ),
        "workbook_name": (
            workbook_name
        ),
        "optimization_status": status,
        "analysis_method": (
            "DETERMINISTIC_BEST_PRACTICE_AND_MIGRATION_REVIEW"
        ),
        "automatic_changes_applied": (
            False
        ),
        "rationale": rationale,
        "summary": {
            "recommendation_count": (
                len(
                    recommendations
                )
            ),
            "high_priority_count": (
                priority_counts.get(
                    "HIGH",
                    0,
                )
            ),
            "medium_priority_count": (
                priority_counts.get(
                    "MEDIUM",
                    0,
                )
            ),
            "low_priority_count": (
                priority_counts.get(
                    "LOW",
                    0,
                )
            ),
            "deployment_blocker_count": (
                blocker_count
            ),
            "category_counts": dict(
                category_counts
            ),
        },
        "model_analysis": (
            model_summary
        ),
        "dax_analysis": (
            dax_summary
        ),
        "visual_analysis": (
            visual_summary
        ),
        "security_analysis": (
            security_summary
        ),
        "artifact_analysis": (
            artifact_summary
        ),
        "recommendations": (
            recommendations
        ),
        "optimization_rules": {
            "business_logic_not_modified": (
                True
            ),
            "review_required_semantics_not_auto_optimized": (
                True
            ),
            "performance_recommendations_require_measurement": (
                True
            ),
            "column_removal_requires_usage_confirmation": (
                True
            ),
            "relationship_changes_require_semantic_validation": (
                True
            ),
        },
    }

    output_path = (
        root
        / "optimization"
        / "optimization_report.json"
    )

    write_json(
        output_path,
        report,
    )

    report[
        "optimization_report_path"
    ] = str(
        output_path
    )

    return report


def print_report(
    report: dict[str, Any],
) -> None:
    summary = (
        report.get(
            "summary"
        )
        or {}
    )

    print()
    print(
        "OPTIMIZATION ANALYZER"
    )

    print(
        "Workbook        :",
        report.get(
            "workbook_name"
        ),
    )

    print(
        "Status          :",
        report.get(
            "optimization_status"
        ),
    )

    print(
        "Recommendations :",
        summary.get(
            "recommendation_count",
            0,
        ),
    )

    print(
        "High priority   :",
        summary.get(
            "high_priority_count",
            0,
        ),
    )

    print(
        "Medium priority :",
        summary.get(
            "medium_priority_count",
            0,
        ),
    )

    print(
        "Low priority    :",
        summary.get(
            "low_priority_count",
            0,
        ),
    )

    print(
        "Review flags    :",
        summary.get(
            "deployment_blocker_count",
            0,
        ),
    )

    print(
        "Changes applied :",
        report.get(
            "automatic_changes_applied"
        ),
    )

    print(
        "Report          :",
        report.get(
            "optimization_report_path"
        ),
    )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python "
            "src/optimization_analyzer.py "
            "<workbook-output-folder>"
        )

        raise SystemExit(1)

    report = (
        analyze_optimization(
            sys.argv[1]
        )
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()