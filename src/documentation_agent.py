"""Stage 19 - documentation agent.

Consolidates review findings from every stage into one de-duplicated list, assigns each a
tier through ``review_gate`` and writes the migration documentation, the Power BI developer
review and the documentation manifest.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from ai_client import call_copilot
import review_gate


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


def write_text(
    path: Path,
    text: str,
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        text.rstrip() + "\n",
        encoding="utf-8",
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


def detect_workbook_name(
    root: Path,
    model_plan: dict[str, Any],
    visual_plan: dict[str, Any],
    review: dict[str, Any],
) -> str:
    if review.get(
        "workbook_name"
    ):
        return str(
            review[
                "workbook_name"
            ]
        )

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


def workbook_for_name(
    document: dict[str, Any],
    workbook_name: str,
) -> dict[str, Any]:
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

    return {}


def count_statuses(
    items: list[dict[str, Any]],
    key: str,
) -> dict[str, int]:
    counts: dict[str, int] = {}

    for item in items:
        value = str(
            item.get(
                key,
                "UNKNOWN",
            )
        )

        counts[value] = (
            counts.get(
                value,
                0,
            )
            + 1
        )

    return counts


def collect_migration_facts(
    root: Path,
    workbook_name: str,
    model_plan: dict[str, Any],
    dax_plan: dict[str, Any],
    visual_plan: dict[str, Any],
    security_plan: dict[str, Any],
    optimization: dict[str, Any],
    validation: dict[str, Any],
    review: dict[str, Any],
    runtime_review: dict[str, Any],
) -> dict[str, Any]:
    model_workbook = (
        workbook_for_name(
            model_plan,
            workbook_name,
        )
    )

    dax_workbook = (
        workbook_for_name(
            dax_plan,
            workbook_name,
        )
    )

    visual_workbook = (
        workbook_for_name(
            visual_plan,
            workbook_name,
        )
    )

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

    calculations = (
        dax_workbook.get(
            "calculations",
            [],
        )
        or []
    )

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

    validation_summary = (
        validation.get(
            "summary",
            {},
        )
        or {}
    )

    optimization_summary = (
        optimization.get(
            "summary",
            {},
        )
        or {}
    )

    review_ai = (
        review.get(
            "ai_review",
            {},
        )
        or {}
    )

    runtime_dax = (
        runtime_review.get(
            "dax_runtime_sanitization",
            {},
        )
        or {}
    )

    runtime_visual = (
        runtime_review.get(
            "visual_runtime_sanitization",
            {},
        )
        or {}
    )

    artifact_root = (
        root
        / "powerbi_artifact"
    )

    pbip_files = list(
        artifact_root.glob(
            "*.pbip"
        )
    )

    return {
        "workbook_name": (
            workbook_name
        ),
        "readiness": (
            review.get(
                "readiness"
            )
            or review_ai.get(
                "readiness"
            )
            or "UNKNOWN"
        ),
        "model": {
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
            "table_statuses": (
                count_statuses(
                    tables,
                    "status",
                )
            ),
            "relationship_statuses": (
                count_statuses(
                    relationships,
                    "status",
                )
            ),
            "parameter_statuses": (
                count_statuses(
                    parameters,
                    "status",
                )
            ),
        },
        "dax": {
            "calculation_count": len(
                calculations
            ),
            "translation_statuses": (
                count_statuses(
                    calculations,
                    "translation_status",
                )
            ),
        },
        "visuals": {
            "worksheet_count": len(
                visuals
            ),
            "dashboard_count": len(
                dashboards
            ),
            "visual_statuses": (
                count_statuses(
                    visuals,
                    "status",
                )
            ),
        },
        "artifact": {
            "pbip_present": bool(
                pbip_files
            ),
            "pbip_path": (
                str(
                    pbip_files[0]
                )
                if pbip_files
                else None
            ),
            "page_count": (
                validation_summary.get(
                    "page_count",
                    0,
                )
            ),
            "visual_count": (
                validation_summary.get(
                    "visual_count",
                    0,
                )
            ),
            "semantic_table_count": (
                validation_summary.get(
                    "semantic_table_count",
                    0,
                )
            ),
            "measure_count": (
                validation_summary.get(
                    "measure_count",
                    0,
                )
            ),
            "relationship_count": (
                validation_summary.get(
                    "relationship_count",
                    0,
                )
            ),
        },
        "validation": {
            "status": (
                validation.get(
                    "validation_status"
                )
                or "UNKNOWN"
            ),
            "error_count": (
                validation_summary.get(
                    "error_count",
                    0,
                )
            ),
            "warning_count": (
                validation_summary.get(
                    "warning_count",
                    0,
                )
            ),
            "deployment_blocker_count": (
                validation_summary.get(
                    "deployment_blocker_count",
                    0,
                )
            ),
            "issues": (
                validation.get(
                    "issues",
                    [],
                )
                or []
            ),
        },
        "security": {
            "status": (
                security_plan.get(
                    "security_status"
                )
                or "NOT_ASSESSED"
            ),
            "evidence_count": (
                security_plan.get(
                    "summary",
                    {},
                ).get(
                    "evidence_count",
                    0,
                )
            ),
            "high_confidence_evidence_count": (
                security_plan.get(
                    "summary",
                    {},
                ).get(
                    "high_confidence_evidence_count",
                    0,
                )
            ),
            "rls_generated": (
                security_plan.get(
                    "rls_generated",
                    False,
                )
            ),
        },
        "optimization": {
            "status": (
                optimization.get(
                    "optimization_status"
                )
                or "UNKNOWN"
            ),
            "recommendation_count": (
                optimization_summary.get(
                    "recommendation_count",
                    0,
                )
            ),
            "high_priority_count": (
                optimization_summary.get(
                    "high_priority_count",
                    0,
                )
            ),
            "medium_priority_count": (
                optimization_summary.get(
                    "medium_priority_count",
                    0,
                )
            ),
            "low_priority_count": (
                optimization_summary.get(
                    "low_priority_count",
                    0,
                )
            ),
            "deployment_blocker_count": (
                optimization_summary.get(
                    "deployment_blocker_count",
                    0,
                )
            ),
        },
        "runtime_review": {
            "generation_status": (
                runtime_review.get(
                    "generation_status"
                )
            ),
            "dax_rewrites": len(
                runtime_dax.get(
                    "rewritten",
                    [],
                )
                or []
            ),
            "dax_deferred": len(
                runtime_dax.get(
                    "deferred",
                    [],
                )
                or []
            ),
            "visual_bindings_removed": len(
                runtime_visual.get(
                    "calculation_bindings_removed",
                    [],
                )
                or []
            ),
        },
        "review": {
            "confidence": (
                review_ai.get(
                    "confidence"
                )
            ),
            "review_item_count": len(
                review_ai.get(
                    "developer_review_priorities",
                    [],
                )
                or []
            ),
        },
    }



def _canonical_review_topic(item: dict[str, Any]) -> str:
    category = normalize(item.get("category"))
    title = normalize(item.get("title"))
    reason = normalize(item.get("reason"))
    text = " ".join([category, title, reason])

    if any(token in text for token in ("security", "rls", "entitlement", "user filter")):
        return "SECURITY_REVIEW_REQUIRED"

    if "dashboard" in text and any(
        token in text for token in ("layout", "pixel", "responsive")
    ):
        return "DASHBOARD_LAYOUT_REVIEW"

    if any(token in text for token in ("relationship", "cardinality", "filter direction")):
        return "MODEL_RELATIONSHIP_REVIEW"

    if any(token in text for token in ("dax", "calculation", "measure")):
        return "DAX_SEMANTIC_REVIEW"

    if any(token in text for token in ("visual", "worksheet", "chart", "binding")):
        return "VISUAL_SEMANTIC_REVIEW"

    if "power bi desktop" in text or all(
        token in text for token in ("refresh", "render")
    ):
        return "POWERBI_RUNTIME_VALIDATION"

    cleaned_category = re.sub(r"[^a-z0-9]+", "_", category).strip("_") or "review"
    cleaned_title = re.sub(r"[^a-z0-9]+", "_", title).strip("_") or "item"
    return f"{cleaned_category}_{cleaned_title}".upper()


def _deduplicate_review_items(
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge the same actionable review concern across deterministic and AI sources."""

    priority_rank = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
    source_rank = {
        "Artifact Validator": 4,
        "Security Assessment": 4,
        "Optimization Analyzer": 3,
        "AI Review Agent": 1,
    }
    merged: dict[str, dict[str, Any]] = {}

    for original in items:
        item = dict(original)
        issue_id = _canonical_review_topic(item)
        item["issue_id"] = issue_id
        item["sources"] = [item.get("source")] if item.get("source") else []
        item["evidence"] = [
            {
                "source": item.get("source"),
                "reason": item.get("reason"),
                "developer_action": item.get("developer_action"),
            }
        ]
        item["_source_rank"] = source_rank.get(str(item.get("source")), 0)

        existing = merged.get(issue_id)
        if existing is None:
            merged[issue_id] = item
            continue

        if priority_rank.get(str(item.get("priority")), 0) > priority_rank.get(
            str(existing.get("priority")), 0
        ):
            existing["priority"] = item.get("priority")

        existing["deployment_blocker"] = bool(
            existing.get("deployment_blocker") or item.get("deployment_blocker")
        )
        existing["affected_objects"] = sorted(
            {
                str(value)
                for value in (
                    (existing.get("affected_objects") or [])
                    + (item.get("affected_objects") or [])
                )
                if value
            }
        )
        existing["sources"] = sorted(
            {
                str(value)
                for value in (existing.get("sources") or []) + (item.get("sources") or [])
                if value
            }
        )
        existing["evidence"].extend(item.get("evidence") or [])

        # Prefer deterministic evidence as the displayed reason/action while preserving
        # all evidence in the structured list above.
        if item["_source_rank"] > existing.get("_source_rank", 0):
            for key in ("category", "title", "reason", "developer_action", "source"):
                existing[key] = item.get(key)
            existing["_source_rank"] = item["_source_rank"]

    result = list(merged.values())
    for item in result:
        item.pop("_source_rank", None)
        item["source"] = ", ".join(item.get("sources") or [])

    result.sort(
        key=lambda item: (
            -priority_rank.get(str(item.get("priority", "LOW")), 0),
            str(item.get("category", "")),
            str(item.get("title", "")),
        )
    )
    return result

def collect_review_items(
    validation: dict[str, Any],
    optimization: dict[str, Any],
    security_plan: dict[str, Any],
    review: dict[str, Any],
) -> list[dict[str, Any]]:
    items: list[
        dict[str, Any]
    ] = []

    seen: set[
        tuple[str, str, str]
    ] = set()

    def add_item(
        *,
        priority: str,
        category: str,
        title: str,
        reason: str,
        action: str,
        deployment_blocker: bool,
        affected_objects: list[str] | None = None,
        source: str,
    ) -> None:
        affected_objects = (
            affected_objects
            or []
        )

        identity = (
            normalize(category),
            normalize(title),
            normalize(reason),
        )

        if identity in seen:
            return

        seen.add(
            identity
        )

        items.append(
            {
                "priority": (
                    priority
                ),
                "category": (
                    category
                ),
                "title": (
                    title
                ),
                "reason": (
                    reason
                ),
                "developer_action": (
                    action
                ),
                "deployment_blocker": (
                    deployment_blocker
                ),
                "affected_objects": (
                    affected_objects
                ),
                "source": source,
            }
        )

    review_ai = (
        review.get(
            "ai_review",
            {},
        )
        or {}
    )

    for item in (
        review_ai.get(
            "developer_review_priorities",
            [],
        )
        or []
    ):
        add_item(
            priority=str(
                item.get(
                    "priority",
                    "MEDIUM",
                )
            ),
            category=str(
                item.get(
                    "category",
                    "REVIEW",
                )
            ),
            title=str(
                item.get(
                    "title",
                    "Developer review",
                )
            ),
            reason=str(
                item.get(
                    "reason",
                    "",
                )
            ),
            action=str(
                item.get(
                    "developer_action",
                    "Review before deployment.",
                )
            ),
            deployment_blocker=bool(
                item.get(
                    "deployment_blocker",
                    False,
                )
            ),
            affected_objects=[
                str(value)
                for value in (
                    item.get(
                        "affected_objects",
                        [],
                    )
                    or []
                )
            ],
            source="AI Review Agent",
        )

    for issue in (
        validation.get(
            "issues",
            [],
        )
        or []
    ):
        if issue.get("code") == "OPTIMIZATION_REVIEW_BLOCKERS":
            continue

        if not (
            issue.get(
                "deployment_blocker"
            )
            or issue.get(
                "severity"
            )
            in {
                "ERROR",
                "WARNING",
            }
        ):
            continue

        add_item(
            priority=(
                "HIGH"
                if issue.get(
                    "deployment_blocker"
                )
                else "MEDIUM"
            ),
            category=str(
                issue.get(
                    "category",
                    "VALIDATION",
                )
            ),
            title=str(
                issue.get(
                    "code",
                    "Validation review",
                )
            ),
            reason=str(
                issue.get(
                    "message",
                    "",
                )
            ),
            action=(
                "Resolve or explicitly validate "
                "this item before production "
                "deployment."
            ),
            deployment_blocker=bool(
                issue.get(
                    "deployment_blocker",
                    False,
                )
            ),
            affected_objects=(
                [
                    str(
                        issue.get(
                            "object_name"
                        )
                    )
                ]
                if issue.get(
                    "object_name"
                )
                else []
            ),
            source="Artifact Validator",
        )

    for recommendation in (
        optimization.get(
            "recommendations",
            [],
        )
        or []
    ):
        if not (
            recommendation.get(
                "deployment_blocker"
            )
            or recommendation.get(
                "priority"
            )
            == "HIGH"
        ):
            continue

        add_item(
            priority=str(
                recommendation.get(
                    "priority",
                    "MEDIUM",
                )
            ),
            category=str(
                recommendation.get(
                    "category",
                    "OPTIMIZATION",
                )
            ),
            title=str(
                recommendation.get(
                    "title",
                    recommendation.get(
                        "code",
                        "Optimization review",
                    ),
                )
            ),
            reason=str(
                recommendation.get(
                    "rationale",
                    "",
                )
            ),
            action=str(
                recommendation.get(
                    "developer_action",
                    "Review before deployment.",
                )
            ),
            deployment_blocker=bool(
                recommendation.get(
                    "deployment_blocker",
                    False,
                )
            ),
            affected_objects=[
                str(value)
                for value in (
                    recommendation.get(
                        "affected_objects",
                        [],
                    )
                    or []
                )
            ],
            source="Optimization Analyzer",
        )

    if (
        security_plan.get(
            "security_status"
        )
        in {
            "NOT_ASSESSED",
            "REVIEW_REQUIRED",
        }
    ):
        add_item(
            priority="HIGH",
            category="SECURITY",
            title=(
                "Complete Power BI security review"
            ),
            reason=(
                "Security cannot be considered "
                "complete from the available "
                "Tableau workbook metadata."
            ),
            action=(
                "Confirm Tableau user filters, "
                "permissions, entitlement logic, "
                "and whether Power BI RLS is "
                "required before deployment."
            ),
            deployment_blocker=(
                review_gate.security_context(security_plan)["status"] == "REVIEW_REQUIRED"
            ),
            affected_objects=[],
            source="Security Assessment",
        )

    priority_order = {
        "HIGH": 3,
        "MEDIUM": 2,
        "LOW": 1,
    }

    items.sort(
        key=lambda item: (
            -priority_order.get(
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
                "title",
                "",
            ),
        )
    )

    return _deduplicate_review_items(items)


def system_prompt() -> str:
    return """
You are the Documentation Agent for a Tableau to Power BI migration
accelerator.

You receive factual migration evidence that has already been produced by
deterministic validators, planners, analyzers, and the final Review Agent.

Your job is ONLY to write clear documentation narrative.

Rules:

1. Do not change any counts, statuses, readiness values, or blockers.
2. Do not claim semantic equivalence unless the facts explicitly prove it.
3. Do not claim security is complete when status is NOT_ASSESSED or
   REVIEW_REQUIRED.
4. Do not claim production readiness when readiness is READY_WITH_REVIEW
   or BLOCKED.
5. Do not invent Power BI artifacts, validations, calculations, visuals,
   relationships, or test results.
6. Distinguish generated artifacts from developer-review requirements.
7. Explain that best-effort review items require Power BI developer
   validation.
8. Use professional language suitable for a technical manager and Power BI
   developer.
9. Be concise.
10. Return only valid JSON.

Return this structure:

{
  "executive_summary": "...",
  "migration_scope_summary": "...",
  "artifact_summary": "...",
  "validation_summary": "...",
  "security_summary": "...",
  "optimization_summary": "...",
  "developer_review_summary": "...",
  "deployment_summary": "..."
}
""".strip()


def user_prompt(
    facts: dict[str, Any],
) -> str:
    return (
        "Write documentation narrative using "
        "only these migration facts:\n\n"
        + json.dumps(
            facts,
            indent=2,
            ensure_ascii=False,
        )
    )


def extract_json(
    value: Any,
) -> dict[str, Any]:
    if isinstance(
        value,
        dict,
    ):
        return value

    text = str(
        value or ""
    ).strip()

    if text.startswith(
        "```"
    ):
        text = re.sub(
            r"^```(?:json)?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )

        text = re.sub(
            r"\s*```$",
            "",
            text,
        )

    try:
        result = json.loads(
            text
        )

        if isinstance(
            result,
            dict,
        ):
            return result

    except json.JSONDecodeError:
        pass

    start = text.find(
        "{"
    )

    end = text.rfind(
        "}"
    )

    if (
        start >= 0
        and end > start
    ):
        result = json.loads(
            text[
                start : end + 1
            ]
        )

        if isinstance(
            result,
            dict,
        ):
            return result

    raise ValueError(
        "Documentation Agent did not "
        "return valid JSON."
    )


def fallback_narrative(
    facts: dict[str, Any],
) -> dict[str, str]:
    readiness = facts.get(
        "readiness",
        "UNKNOWN",
    )

    artifact = (
        facts.get(
            "artifact",
            {},
        )
        or {}
    )

    validation = (
        facts.get(
            "validation",
            {},
        )
        or {}
    )

    security = (
        facts.get(
            "security",
            {},
        )
        or {}
    )

    optimization = (
        facts.get(
            "optimization",
            {},
        )
        or {}
    )

    return {
        "executive_summary": (
            f"The migration readiness is "
            f"{readiness}. The Power BI "
            "artifact was generated and the "
            "remaining review items require "
            "Power BI developer validation."
        ),
        "migration_scope_summary": (
            "The pipeline processed the "
            "Tableau workbook through model, "
            "calculation, visual, security, "
            "optimization, and validation "
            "stages."
        ),
        "artifact_summary": (
            f"The generated artifact contains "
            f"{artifact.get('page_count', 0)} "
            f"page(s), "
            f"{artifact.get('visual_count', 0)} "
            f"visual(s), "
            f"{artifact.get('semantic_table_count', 0)} "
            f"semantic table(s), and "
            f"{artifact.get('measure_count', 0)} "
            f"measure(s)."
        ),
        "validation_summary": (
            f"Artifact validation status is "
            f"{validation.get('status')}, with "
            f"{validation.get('error_count', 0)} "
            f"error(s) and "
            f"{validation.get('warning_count', 0)} "
            f"warning(s)."
        ),
        "security_summary": (
            f"Security status is "
            f"{security.get('status')}. "
            "Security must be explicitly "
            "validated before deployment."
        ),
        "optimization_summary": (
            f"Optimization analysis produced "
            f"{optimization.get('recommendation_count', 0)} "
            f"recommendation(s)."
        ),
        "developer_review_summary": (
            "The generated artifact contains "
            "review-required semantics that "
            "must be reconciled against Tableau."
        ),
        "deployment_summary": (
            "Deployment should occur only after "
            "the documented developer-review "
            "and sign-off items are completed."
        ),
    }


def generate_narrative(
    facts: dict[str, Any],
) -> tuple[
    dict[str, Any],
    str | None,
]:
    try:
        response = call_copilot(
            system_prompt(),
            user_prompt(
                facts
            ),
        )

        narrative = extract_json(
            response
        )

        return (
            narrative,
            None,
        )

    except Exception as exc:
        return (
            fallback_narrative(
                facts
            ),
            str(exc),
        )


def render_migration_documentation(
    workbook_name: str,
    facts: dict[str, Any],
    narrative: dict[str, Any],
) -> str:
    model = (
        facts.get(
            "model",
            {},
        )
        or {}
    )

    dax = (
        facts.get(
            "dax",
            {},
        )
        or {}
    )

    visuals = (
        facts.get(
            "visuals",
            {},
        )
        or {}
    )

    artifact = (
        facts.get(
            "artifact",
            {},
        )
        or {}
    )

    validation = (
        facts.get(
            "validation",
            {},
        )
        or {}
    )

    security = (
        facts.get(
            "security",
            {},
        )
        or {}
    )

    optimization = (
        facts.get(
            "optimization",
            {},
        )
        or {}
    )

    lines = [
        f"# Tableau to Power BI Migration Documentation",
        "",
        f"**Workbook:** {workbook_name}",
        "",
        f"**Migration readiness:** `{facts.get('readiness', 'UNKNOWN')}`",
        "",
        "## Executive Summary",
        "",
        str(
            narrative.get(
                "executive_summary",
                "",
            )
        ),
        "",
        "## Migration Scope",
        "",
        str(
            narrative.get(
                "migration_scope_summary",
                "",
            )
        ),
        "",
        "| Migration object | Count |",
        "|---|---:|",
        (
            f"| Source/target tables | "
            f"{model.get('table_count', 0)} |"
        ),
        (
            f"| Mapped fields | "
            f"{model.get('field_count', 0)} |"
        ),
        (
            f"| Relationships | "
            f"{model.get('relationship_count', 0)} |"
        ),
        (
            f"| Parameters | "
            f"{model.get('parameter_count', 0)} |"
        ),
        (
            f"| Tableau calculations | "
            f"{dax.get('calculation_count', 0)} |"
        ),
        (
            f"| Tableau worksheets | "
            f"{visuals.get('worksheet_count', 0)} |"
        ),
        (
            f"| Tableau dashboards | "
            f"{visuals.get('dashboard_count', 0)} |"
        ),
        "",
        "## How to Interpret This Migration",
        "",
        "This report describes the current workbook and run only. Inventory counts describe source objects;",
        "generated counts describe files or objects emitted by the accelerator; and verification",
        "counts describe evidence of correctness. These three types of metrics are not interchangeable.",
        "A generated worksheet visual is a native report artifact, not proof of visual or numeric parity.",
        "Review-only previews are diagnostic aids and must never be counted as successful conversions.",
        "A missing or unassessed check means evidence is unavailable, not that the check passed.",
        "",
        "### Processing and Evidence Flow",
        "",
        "1. Tableau discovery extracts workbook inventory, dependencies, relationships and interactions.",
        "2. Planning and AI translation propose the model, DAX calculations and visual mappings.",
        "3. Deterministic review enforces calculation semantics, field bindings and artifact safety.",
        "4. Generation writes the Power BI project, with unsupported objects withheld or review-gated.",
        "5. Static validation checks the produced files; numerical and Desktop runtime parity are separate gates.",
        "6. Documentation summarizes measured results, unresolved risks and developer decisions.",
        "",
        "## Generated Power BI Artifact",
        "",
        str(
            narrative.get(
                "artifact_summary",
                "",
            )
        ),
        "",
        "| Artifact item | Result |",
        "|---|---:|",
        (
            f"| PBIP generated | "
            f"{'Yes' if artifact.get('pbip_present') else 'No'} |"
        ),
        (
            f"| Report pages | "
            f"{artifact.get('page_count', 0)} |"
        ),
        (
            f"| Generated visuals | "
            f"{artifact.get('visual_count', 0)} |"
        ),
        (
            f"| Generated worksheet visuals (not parity verified) | "
            f"{artifact.get('worksheet_generated', 0)} |"
        ),
        (
            f"| Review-only worksheet previews (not migrated) | "
            f"{artifact.get('worksheet_preview', 0)} |"
        ),
        (
            f"| Suppressed source worksheets | "
            f"{artifact.get('worksheet_suppressed', 0)} |"
        ),
        (
            f"| Semantic-model tables | "
            f"{artifact.get('semantic_table_count', 0)} |"
        ),
        (
            f"| Measures | "
            f"{artifact.get('measure_count', 0)} |"
        ),
        (
            f"| Relationships | "
            f"{artifact.get('relationship_count', 0)} |"
        ),
        "",
            "### Worksheet Coverage Interpretation",
            "",
            "A *generated* worksheet is one with a normal native Power BI visual backed by the emitted report.",
            "A *preview* is a review-only visual and is excluded from generated worksheet coverage.",
            "A *suppressed* worksheet has no ordinary native representation in the generated report.",
            "Where the source worksheet count is known, the generation coverage is the number of",
            "generated source worksheets divided by that source count; it is not a parity score.",
            "Missing fields, calculations, filters, sort context or unsupported marks can reduce fidelity",
            "even when a visual exists. Verify actual PBIR definitions and semantic bindings.",
            "",
            "## Calculation Migration",
        "",
        "DAX translation statuses:",
        "",
    ]

    for (
        status,
        count,
    ) in sorted(
        (
            dax.get(
                "translation_statuses",
                {},
            )
            or {}
        ).items()
    ):
        lines.append(
            f"- **{status}:** {count}"
        )

    lines.extend(
        [
            "",
            "## Visual Migration",
            "",
        ]
    )

    for (
        status,
        count,
    ) in sorted(
        (
            visuals.get(
                "visual_statuses",
                {},
            )
            or {}
        ).items()
    ):
        lines.append(
            f"- **{status}:** {count}"
        )

    lines.extend(
        [
            "",
            "Review-required visuals may be "
            "present in the generated PBIP as "
            "best-effort implementations. Their "
            "business semantics remain subject "
            "to developer validation.",
            "",
            "### Visual Fidelity and Interactions",
            "",
            "Compare axis roles, aggregation grain, sorting, top-N logic, parameter controls, legends,",
            "formatting, drill behavior, dashboard actions and filter context with the source design.",
            "For table calculations, verify Tableau partitioning and addressing across selections.",
            "For FIXED/INCLUDE/EXCLUDE expressions, verify filter precedence and relationship effects.",
            "A visual that renders but drops a critical binding should remain review-required.",
            "",
            "## Validation",
            "",
            str(
                narrative.get(
                    "validation_summary",
                    "",
                )
            ),
            "",
            "| Validation metric | Result |",
            "|---|---:|",
            (
                f"| Status | "
                f"{validation.get('status', 'UNKNOWN')} |"
            ),
            (
                f"| Errors | "
                f"{validation.get('error_count', 0)} |"
            ),
            (
                f"| Warnings | "
                f"{validation.get('warning_count', 0)} |"
            ),
            (
                f"| Artifact-validator blocker signals | "
                f"{validation.get('deployment_blocker_count', 0)} |"
            ),
            "",
            "The deterministic validator checks "
            "the generated PBIP source structure, "
            "references, coverage, semantic-model "
            "objects, and review outputs. Power BI "
            "Desktop runtime behavior remains a "
            "separate validation/sign-off gate.",
            "",
            "## Security",
            "",
            str(
                narrative.get(
                    "security_summary",
                    "",
                )
            ),
            "",
            f"- Security status: **{security.get('status', 'NOT_ASSESSED')}**",
            (
                f"- Security evidence count: "
                f"**{security.get('evidence_count', 0)}**"
            ),
            (
                f"- RLS generated automatically: "
                f"**{'Yes' if security.get('rls_generated') else 'No'}**"
            ),
            "",
            "Absence of detected security evidence "
            "must not be interpreted as proof that "
            "the source Tableau solution has no "
            "security requirements.",
            "",
            "## Optimization",
            "",
            str(
                narrative.get(
                    "optimization_summary",
                    "",
                )
            ),
            "",
            "| Priority | Count |",
            "|---|---:|",
            (
                f"| High | "
                f"{optimization.get('high_priority_count', 0)} |"
            ),
            (
                f"| Medium | "
                f"{optimization.get('medium_priority_count', 0)} |"
            ),
            (
                f"| Low | "
                f"{optimization.get('low_priority_count', 0)} |"
            ),
            (
                f"| Optimization blocker signals | "
                f"{optimization.get('deployment_blocker_count', 0)} |"
            ),
            "",
            "Optimization recommendations do not "
            "automatically alter business logic.",
            "",
            "## Evidence and Machine-Readable Reports",
            "",
            "- `documentation/documentation_manifest.json` records the documented facts, review items,",
            "  provenance of narrative generation and gate decisions. Its fact fields are authoritative",
            "  over prose if a summary disagrees.",
            "- `review/migration_review.json` holds the AI-assisted risk assessment. AI confidence is not",
            "  an accuracy or numerical-parity certificate; review recommendations remain advisory.",
            "- `optimization/optimization_report.json` holds prioritized model, DAX and report recommendations.",
            "  Recommendations are not automatically applied; only explicitly identified blocker signals",
            "  should participate in the deployment decision.",
            "- `validation/artifact_validation.json` records structural checks, severity and specific errors.",
            "  Static success does not establish that Power BI Desktop can refresh or render every visual.",
            "- `documentation/numerical_parity_report.md`, when present, separates static evidence from",
            "  real Power BI execution. A calculation marked not evaluable has not been proven equivalent.",
            "- `documentation/summary.md` and `documentation/workbook_summary.xlsx`, when generated,",
            "  provide decision-oriented and worksheet-level views of the same migration outcome.",
            "",
            "## Developer Review",
            "",
            str(
                narrative.get(
                    "developer_review_summary",
                    "",
                )
            ),
            "",
            (
                "See `powerbi_developer_review.md` "
                "for the detailed review checklist."
            ),
            "",
            "## Deployment",
            "",
            str(
                narrative.get(
                    "deployment_summary",
                    "",
                )
            ),
            "",
            (
                f"Current readiness: "
                f"**{facts.get('readiness', 'UNKNOWN')}**"
            ),
            "",
            "A `.pbix` may be produced from the "
            "generated PBIP using Power BI Desktop "
            "after the required developer review "
            "and validation activities are complete.",
        ]
    )

    return "\n".join(
        lines
    )


def render_developer_review(
    workbook_name: str,
    readiness: str,
    review_items: list[
        dict[str, Any]
    ],
    narrative: dict[str, Any],
) -> str:
    gate = review_gate.compute_gate(review_items)

    lines = [
        "# Power BI Developer Review",
        "",
        f"**Workbook:** {workbook_name}",
        "",
        f"**Migration readiness:** `{readiness}`",
        "",
        (
            f"**Review items:** "
            f"{len(review_items)}"
        ),
        "",
        (
            f"**Deployment gate:** `{gate['status']}` - "
            f"{gate['blocker_count']} blocker(s), "
            f"{gate['must_review_count']} must-review, "
            f"{gate['checklist_count']} checklist, "
            f"{gate['signed_off_count']} signed off"
        ),
        "",
        "## Purpose",
        "",
        str(
            narrative.get(
                "developer_review_summary",
                (
                    "This document lists the "
                    "remaining Power BI developer "
                    "review activities."
                ),
            )
        ),
        "",
        "The generated Power BI artifact contains "
        "both automatically migrated content and "
        "best-effort implementations. Items in "
        "this document must be reviewed before "
        "production deployment.",
        "",
        "## Review Tiers and Decision Rules",
        "",
        "- **BLOCKER:** resolve the technical issue or provide a traceable authorized disposition",
        "  before deployment; changing a label alone is not remediation.",
        "- **MUST_REVIEW:** inspect the affected calculation, filter, visual or security behavior",
        "  and record the evidence and reviewer decision.",
        "- **CHECKLIST:** complete the normal functional and operational acceptance checks.",
        "- **Signed off:** indicates a recorded approval, not that the underlying source was changed.",
        "",
        "For each issue, inspect the affected source object, compare its Power BI implementation,",
        "document actual-versus-expected behavior, identify the corrective action and capture",
        "reviewer evidence. Never interpret an absent validation result as a pass.",
        "",
        "## Review Summary",
        "",
        "| # | Priority | Category | Item | Tier | Signed off |",
        "|---:|---|---|---|---|---|",
    ]

    for index, item in enumerate(
        review_items,
        start=1,
    ):
        tier = str(item.get("tier", "CHECKLIST"))
        signed = "Yes" if item.get("signed_off") else "No"

        title = str(
            item.get(
                "title",
                "Developer review",
            )
        ).replace(
            "|",
            "/",
        )

        lines.append(
            f"| {index} | "
            f"{item.get('priority', 'MEDIUM')} | "
            f"{item.get('category', 'REVIEW')} | "
            f"{title} | "
            f"{tier} | "
            f"{signed} |"
        )

    lines.extend(
        [
            "",
            "## Detailed Review Items",
            "",
        ]
    )

    for index, item in enumerate(
        review_items,
        start=1,
    ):
        lines.extend(
            [
                (
                    f"### {index}. "
                    f"{item.get('title', 'Developer review')}"
                ),
                "",
                (
                    f"**Priority:** "
                    f"{item.get('priority', 'MEDIUM')}"
                ),
                "",
                (
                    f"**Category:** "
                    f"{item.get('category', 'REVIEW')}"
                ),
                "",
                (
                    f"**Tier:** {item.get('tier', 'CHECKLIST')} "
                    f"(issue id `{item.get('issue_id', '')}`)"
                ),
                "",
                (
                    "**Signed off:** "
                    + (
                        f"Yes - {item['signoff'].get('signed_off_by')}: "
                        f"{item['signoff'].get('note')}"
                        if item.get("signed_off")
                        else "No"
                    )
                ),
                "",
                (
                    f"**Source:** "
                    f"{item.get('source', 'Migration pipeline')}"
                ),
                "",
                "**Reason**",
                "",
                str(
                    item.get(
                        "reason",
                        "",
                    )
                ),
                "",
                "**Developer action**",
                "",
                str(
                    item.get(
                        "developer_action",
                        "",
                    )
                ),
                "",
            ]
        )

        affected = (
            item.get(
                "affected_objects",
                [],
            )
            or []
        )

        if affected:
            lines.append(
                "**Affected objects**"
            )

            lines.append(
                ""
            )

            for value in affected:
                lines.append(
                    f"- {value}"
                )

            lines.append(
                ""
            )

        lines.extend(
            [
                "- [ ] Reviewed",
                "- [ ] Validated against Tableau",
                "- [ ] Power BI implementation approved",
                "",
            ]
        )

    lines.extend(
        [
            "## Suggested Review Procedure",
            "",
            "1. Open the generated PBIP in a supported Power BI Desktop environment and confirm refresh.",
            "2. Reconcile source tables, keys, row counts and relationship propagation.",
            "3. Test calculated values at grand-total and grouped/filter/parameter contexts.",
            "4. Compare each source worksheet with the actual native visual, not with its AI plan.",
            "5. Confirm dashboard interactions, filtering, selections, tooltips and sorting.",
            "6. Review data security, refresh credentials, access roles and performance.",
            "7. Re-run static validation and capture runtime parity evidence where available.",
            "8. Resolve or explicitly disposition open issues with the approver and supporting evidence.",
            "",
            "## Final Sign-off Checklist",
            "",
            "- [ ] Data refresh completed successfully",
            "- [ ] Source and Power BI totals reconciled",
            "- [ ] Relationship cardinality and filter direction validated",
            "- [ ] Review-required DAX validated",
            "- [ ] Tableau LOD/table-calculation behavior validated",
            "- [ ] Parameter behavior validated",
            "- [ ] Deferred filters implemented or explicitly accepted",
            "- [ ] Dashboard layout and visual fidelity reviewed",
            "- [ ] Power BI security/RLS requirements confirmed",
            "- [ ] Performance reviewed with representative data volume",
            "- [ ] Business owner sign-off completed",
            "- [ ] Power BI developer sign-off completed",
            "",
            "## Deployment Decision",
            "",
            (
                f"Current migration status: "
                f"**{readiness}**"
            ),
            "",
            (
                "Production deployment should proceed "
                "only after all required blocker items "
                "are resolved or explicitly approved."
            ),
        ]
    )

    return "\n".join(
        lines
    )


def _worksheets_not_materialized(root: Path) -> list[str]:
    """Worksheets the generator could not turn into a visual (from artifact_manifest.json)."""

    try:
        manifest = json.loads(
            (root / "powerbi_artifact" / "artifact_manifest.json").read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        return []
    names: list[str] = []
    for record in manifest.get("review_items") or []:
        if record.get("code") == "VISUAL_BINDING_NOT_MATERIALIZED":
            name = str(record.get("source"))
            if name not in names:
                names.append(name)
    return names


def generate_documentation(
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

    optimization = load_json(
        root
        / "optimization"
        / "optimization_report.json"
    )

    validation = load_json(
        root
        / "validation"
        / "artifact_validation.json"
    )

    review = load_json(
        root
        / "review"
        / "migration_review.json"
    )

    runtime_review = load_json(
        root
        / "generation"
        / "runtime_safe_artifact_review.json"
    )

    workbook_name = (
        detect_workbook_name(
            root,
            model_plan,
            visual_plan,
            review,
        )
    )

    facts = collect_migration_facts(
        root,
        workbook_name,
        model_plan,
        dax_plan,
        visual_plan,
        security_plan,
        optimization,
        validation,
        review,
        runtime_review,
    )

    # Final artifact, not the AI plan, owns generated/preview/suppressed counts.
    final_artifact_summary = (
        load_json(root / "powerbi_artifact" / "artifact_manifest.json").get("summary") or {}
    )
    facts.setdefault("artifact", {}).update({
        "worksheet_generated": int(final_artifact_summary.get("worksheet_visuals_generated", 0) or 0),
        "worksheet_preview": int(final_artifact_summary.get("worksheet_visual_previews_generated", 0) or 0),
        "worksheet_suppressed": int(final_artifact_summary.get("worksheet_visuals_suppressed", 0) or 0),
    })

    review_items = (
        collect_review_items(
            validation,
            optimization,
            security_plan,
            review,
        )
    )

    # Incomplete worksheet coverage needs an explicit review decision even when
    # no artifact error exists. Do not turn that alone into a deployment blocker.
    coverage_issues = [
        issue for issue in (validation.get("issues") or [])
        if issue.get("code") == "SOURCE_WORKSHEETS_SUPPRESSED"
        and str(issue.get("severity") or "").upper() != "ERROR"
    ]
    if coverage_issues and not any(
        item.get("issue_id") == "SOURCE_WORKSHEET_COVERAGE_REVIEW"
        for item in review_items
    ):
        review_items.append({
            "priority": "MEDIUM",
            "category": "FUNCTIONAL_COVERAGE",
            "title": "Some Tableau worksheets were not converted",
            "reason": "; ".join(str(issue.get("message") or "") for issue in coverage_issues),
            "developer_action": "Inspect withheld worksheets and verify migrated dashboards before deployment.",
            "deployment_blocker": False,
            "affected_objects": [],
            "source": "Artifact Validator",
            "issue_id": "SOURCE_WORKSHEET_COVERAGE_REVIEW",
        })

    validation_errors = [
        issue
        for issue in (validation.get("issues") or [])
        if str(issue.get("severity")).upper() == "ERROR"
    ]
    error_count = int((validation.get("summary") or {}).get("error_count", 0) or 0)
    if error_count > 0:
        details = "; ".join(
            f"{issue.get('code')}: {issue.get('message')}" for issue in validation_errors
        ) or "see validation/artifact_validation.json"
        not_materialized = _worksheets_not_materialized(root)
        if not_materialized:
            details += (
                " Worksheets that were not materialized: "
                + ", ".join(not_materialized)
                + " (a supported visual type or a complete binding was unavailable)."
            )
        review_items.insert(
            0,
            {
                "priority": "HIGH",
                "category": "VALIDATION",
                "title": "Artifact validation reported errors",
                "reason": f"Artifact validation reported {error_count} error(s): {details}",
                "developer_action": (
                    "Open validation/artifact_validation.json and resolve each ERROR. If an error is "
                    "acceptable (for example a Tableau legend helper sheet that Power BI does not need), "
                    "sign it off with a note."
                ),
                "deployment_blocker": True,
                "affected_objects": not_materialized,
                "source": "Artifact Validator",
                "issue_id": "ARTIFACT_VALIDATION_ERRORS",
            },
        )

    if error_count > 0:
        summarized_codes = {str(issue.get("code")) for issue in validation_errors}
        review_items[:] = [
            item for item in review_items if str(item.get("title")) not in summarized_codes
        ]

    try:
        runtime_review = json.loads(
            (root / "generation" / "runtime_safe_artifact_review.json").read_text(encoding="utf-8-sig")
        )
        helpers = runtime_review.get("helper_sheets_without_data") or []
    except (OSError, ValueError):
        helpers = []
    if helpers and not any(item.get("issue_id") == "LEGEND_HELPER_SHEETS" for item in review_items):
        review_items.append(
            {
                "priority": "LOW",
                "category": "VISUAL",
                "title": "Legend or helper sheets were not migrated as visuals",
                "reason": (
                    f"{', '.join(helpers)} contain only a text label and no numbers or shelves, so they were not "
                    "created as Power BI visuals. Tableau uses such sheets as legends or labels."
                ),
                "developer_action": (
                    "Confirm the information is shown elsewhere (for example in the visual titles or a legend). "
                    "If it is needed, add a card or text box with the same label."
                ),
                "deployment_blocker": False,
                "affected_objects": helpers,
                "source": "Visual Fidelity Check",
                "issue_id": "LEGEND_HELPER_SHEETS",
            }
        )

    try:
        from relationship_review import build_relationship_items

        for relationship_item in build_relationship_items(root):
            if not any(
                item.get("issue_id") == relationship_item["issue_id"] for item in review_items
            ):
                review_items.append(relationship_item)
    except Exception:
        pass  # the generator's own records remain in artifact_manifest.json

    try:
        from dax_risk_review import build_dax_risk_items

        for risk_item in build_dax_risk_items(root):
            if not any(item.get("issue_id") == risk_item["issue_id"] for item in review_items):
                review_items.append(risk_item)
    except Exception:
        pass  # advisory check; never fail documentation over it

    try:
        from color_encoding_review import build_color_encoding_item

        color_item = build_color_encoding_item(root)
        if color_item is not None and not any(
            item.get("issue_id") == color_item["issue_id"] for item in review_items
        ):
            review_items.append(color_item)
    except Exception:
        pass  # advisory item only; never fail documentation over it

    review_gate.finalize_items(
        review_items,
        security=review_gate.security_context(security_plan),
        signoffs=review_gate.load_signoffs(root),
    )

    narrative, ai_error = (
        generate_narrative(
            facts
        )
    )

    documentation_dir = (
        root
        / "documentation"
    )

    migration_doc_path = (
        documentation_dir
        / "migration_documentation.md"
    )

    developer_review_path = (
        documentation_dir
        / "powerbi_developer_review.md"
    )

    manifest_path = (
        documentation_dir
        / "documentation_manifest.json"
    )

    migration_document = (
        render_migration_documentation(
            workbook_name,
            facts,
            narrative,
        )
    )

    developer_review_document = (
        render_developer_review(
            workbook_name,
            str(
                facts.get(
                    "readiness",
                    "UNKNOWN",
                )
            ),
            review_items,
            narrative,
        )
    )

    write_text(
        migration_doc_path,
        migration_document,
    )

    write_text(
        developer_review_path,
        developer_review_document,
    )

    manifest = {
        "documentation_type": (
            "TABLEAU_TO_POWER_BI_MIGRATION_DOCUMENTATION"
        ),
        "generation_status": (
            "COMPLETED"
        ),
        "workbook_name": (
            workbook_name
        ),
        "readiness": (
            facts.get(
                "readiness"
            )
        ),
        "ai_status": (
            "COMPLETED"
            if ai_error is None
            else "FALLBACK_TO_DETERMINISTIC"
        ),
        "ai_error": (
            ai_error
        ),
        "review_item_count": (
            len(
                review_items
            )
        ),
        "deployment_blocker_count": (
            review_gate.compute_gate(review_items)["blocker_count"]
        ),
        "deployment_gate": review_gate.compute_gate(review_items),
        "documents": {
            "migration_documentation": (
                str(
                    migration_doc_path
                )
            ),
            "powerbi_developer_review": (
                str(
                    developer_review_path
                )
            ),
        },
        "facts": facts,
        "review_items": (
            review_items
        ),
        "narrative": (
            narrative
        ),
        "documentation_rules": {
            "deterministic_facts_authoritative": (
                True
            ),
            "ai_used_for_narrative_only": (
                True
            ),
            "review_items_not_removed_by_ai": (
                True
            ),
            "security_review_preserved": (
                True
            ),
            "readiness_not_changed_by_documentation": (
                True
            ),
        },
    }

    write_json(
        manifest_path,
        manifest,
    )

    manifest[
        "manifest_path"
    ] = str(
        manifest_path
    )

    return manifest


def print_report(
    report: dict[str, Any],
) -> None:
    documents = (
        report.get(
            "documents",
            {},
        )
        or {}
    )

    print()
    print(
        "DOCUMENTATION AGENT"
    )

    print(
        "Workbook       :",
        report.get(
            "workbook_name"
        ),
    )

    print(
        "Readiness      :",
        report.get(
            "readiness"
        ),
    )

    print(
        "AI status      :",
        report.get(
            "ai_status"
        ),
    )

    print(
        "Review items   :",
        report.get(
            "review_item_count",
            0,
        ),
    )

    print(
        "Deploy blockers:",
        report.get(
            "deployment_blocker_count",
            0,
        ),
    )

    _gate = report.get("deployment_gate") or {}
    print(
        "Deployment gate:",
        f"{_gate.get('status', 'UNKNOWN')} "
        f"({_gate.get('blocker_count', 0)} blocker, "
        f"{_gate.get('must_review_count', 0)} must-review, "
        f"{_gate.get('checklist_count', 0)} checklist, "
        f"{_gate.get('signed_off_count', 0)} signed off)",
    )

    print(
        "Migration doc  :",
        documents.get(
            "migration_documentation"
        ),
    )

    print(
        "Developer doc  :",
        documents.get(
            "powerbi_developer_review"
        ),
    )

    print(
        "Manifest       :",
        report.get(
            "manifest_path"
        ),
    )

    if report.get(
        "ai_error"
    ):
        print(
            "AI fallback    :",
            report.get(
                "ai_error"
            ),
        )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python "
            "src/documentation_agent.py "
            "<workbook-output-folder>"
        )

        raise SystemExit(1)

    report = (
        generate_documentation(
            sys.argv[1]
        )
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()