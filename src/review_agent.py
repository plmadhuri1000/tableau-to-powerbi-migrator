"""Stage 18 - AI migration review agent.

Performs the final review across all artifacts and proposes review items and a readiness
verdict. Deterministic readiness rules remain the floor for the AI verdict.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from ai_client import call_copilot


READY = "READY"
READY_WITH_REVIEW = "READY_WITH_REVIEW"
BLOCKED = "BLOCKED"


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


def detect_workbook_name(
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


def deterministic_readiness(
    validation: dict[str, Any],
    optimization: dict[str, Any],
    security: dict[str, Any],
    visual_plan: dict[str, Any],
) -> dict[str, Any]:
    validation_status = (
        validation.get(
            "validation_status"
        )
        or "UNKNOWN"
    )

    validation_summary = (
        validation.get(
            "summary",
            {}
        )
        or {}
    )

    validation_errors = int(
        validation_summary.get(
            "error_count",
            0,
        )
        or 0
    )

    validation_blockers = int(
        validation_summary.get(
            "deployment_blocker_count",
            0,
        )
        or 0
    )

    optimization_summary = (
        optimization.get(
            "summary",
            {}
        )
        or {}
    )

    optimization_blockers = int(
        optimization_summary.get(
            "deployment_blocker_count",
            0,
        )
        or 0
    )

    security_status = (
        security.get(
            "security_status"
        )
        or "NOT_ASSESSED"
    )

    visual_workbooks = (
        visual_plan.get(
            "workbooks",
            [],
        )
        or []
    )

    review_visuals = 0
    unsupported_visuals = 0

    for workbook in visual_workbooks:
        for visual in (
            workbook.get(
                "visuals",
                [],
            )
            or []
        ):
            if (
                visual.get("status")
                == "REVIEW_REQUIRED"
            ):
                review_visuals += 1

            if (
                visual.get("status")
                == "UNSUPPORTED"
            ):
                unsupported_visuals += 1

    hard_blockers: list[str] = []
    review_items: list[str] = []

    if (
        validation_status == "FAIL"
        or validation_errors > 0
    ):
        hard_blockers.append(
            "Artifact validation contains "
            "structural or reference errors."
        )

    if unsupported_visuals > 0:
        review_items.append(
            f"{unsupported_visuals} worksheet "
            "visual(s) remain unsupported."
        )

    if review_visuals > 0:
        review_items.append(
            f"{review_visuals} worksheet "
            "visual(s) remain semantically "
            "review-required."
        )

    if validation_blockers > 0:
        review_items.append(
            f"Artifact validation contains "
            f"{validation_blockers} deployment "
            "review blocker(s)."
        )

    if optimization_blockers > 0:
        review_items.append(
            f"Optimization analysis contains "
            f"{optimization_blockers} deployment "
            "review blocker(s)."
        )

    if security_status in {
        "NOT_ASSESSED",
        "REVIEW_REQUIRED",
    }:
        review_items.append(
            "Security requires Power BI "
            "developer validation before "
            "deployment."
        )

    if hard_blockers:
        readiness = BLOCKED

    elif review_items:
        readiness = READY_WITH_REVIEW

    else:
        readiness = READY

    return {
        "readiness": readiness,
        "hard_blockers": (
            hard_blockers
        ),
        "review_items": (
            review_items
        ),
        "facts": {
            "artifact_validation_status": (
                validation_status
            ),
            "artifact_validation_errors": (
                validation_errors
            ),
            "artifact_validation_blockers": (
                validation_blockers
            ),
            "optimization_blockers": (
                optimization_blockers
            ),
            "security_status": (
                security_status
            ),
            "review_required_visual_count": (
                review_visuals
            ),
            "unsupported_visual_count": (
                unsupported_visuals
            ),
        },
    }


def compact_calculation_summary(
    dax_plan: dict[str, Any],
) -> dict[str, Any]:
    generated = 0
    review_required = 0
    unsupported = 0

    names_review_required: list[str] = []

    for workbook in (
        dax_plan.get(
            "workbooks",
            [],
        )
        or []
    ):
        for calculation in (
            workbook.get(
                "calculations",
                [],
            )
            or []
        ):
            status = calculation.get(
                "translation_status"
            )

            if status == "GENERATED":
                generated += 1

            elif status == "UNSUPPORTED":
                unsupported += 1

            else:
                review_required += 1

                name = (
                    calculation.get(
                        "source_calculation_name"
                    )
                    or calculation.get(
                        "target_name"
                    )
                )

                if name:
                    names_review_required.append(
                        str(name)
                    )

    return {
        "generated_count": (
            generated
        ),
        "review_required_count": (
            review_required
        ),
        "unsupported_count": (
            unsupported
        ),
        "review_required_names": (
            names_review_required
        ),
    }


def compact_visual_summary(
    visual_plan: dict[str, Any],
) -> dict[str, Any]:
    visuals = []

    for workbook in (
        visual_plan.get(
            "workbooks",
            [],
        )
        or []
    ):
        for visual in (
            workbook.get(
                "visuals",
                [],
            )
            or []
        ):
            visuals.append(
                {
                    "worksheet": (
                        visual.get(
                            "source_worksheet_name"
                        )
                    ),
                    "target_visual_type": (
                        visual.get(
                            "target_visual_type"
                        )
                    ),
                    "status": (
                        visual.get(
                            "status"
                        )
                    ),
                    "review_reasons": (
                        visual.get(
                            "review_reasons"
                        )
                        or []
                    ),
                }
            )

    return {
        "visual_count": len(
            visuals
        ),
        "visuals": visuals,
    }


def build_ai_context(
    workbook_name: str,
    deterministic: dict[str, Any],
    validation: dict[str, Any],
    optimization: dict[str, Any],
    security: dict[str, Any],
    dax_plan: dict[str, Any],
    visual_plan: dict[str, Any],
    runtime_review: dict[str, Any],
) -> dict[str, Any]:
    return {
        "workbook_name": (
            workbook_name
        ),
        "deterministic_readiness": (
            deterministic
        ),
        "artifact_validation": {
            "status": validation.get(
                "validation_status"
            ),
            "summary": validation.get(
                "summary",
                {},
            ),
            "issues": validation.get(
                "issues",
                [],
            ),
        },
        "optimization": {
            "status": optimization.get(
                "optimization_status"
            ),
            "summary": optimization.get(
                "summary",
                {},
            ),
            "recommendations": (
                optimization.get(
                    "recommendations",
                    [],
                )
            ),
        },
        "security": {
            "status": security.get(
                "security_status"
            ),
            "summary": security.get(
                "summary",
                {},
            ),
            "recommended_actions": (
                security.get(
                    "recommended_developer_actions",
                    [],
                )
            ),
        },
        "dax": (
            compact_calculation_summary(
                dax_plan
            )
        ),
        "visuals": (
            compact_visual_summary(
                visual_plan
            )
        ),
        "runtime_review": {
            "generation_status": (
                runtime_review.get(
                    "generation_status"
                )
            ),
            "dax_runtime_sanitization": (
                runtime_review.get(
                    "dax_runtime_sanitization",
                    {},
                )
            ),
            "visual_runtime_sanitization": (
                runtime_review.get(
                    "visual_runtime_sanitization",
                    {},
                )
            ),
        },
    }


def system_prompt() -> str:
    return """
You are the final migration Review Agent for a Tableau to Power BI
migration accelerator.

Your role is to reason across deterministic migration outputs and produce
a concise Power BI developer review.

IMPORTANT RULES:

1. Deterministic validation facts are authoritative.
2. You MUST NOT override deterministic readiness.
3. If deterministic readiness is BLOCKED, your readiness must be BLOCKED.
4. If deterministic readiness is READY_WITH_REVIEW, you may NOT return READY.
5. If deterministic readiness is READY, you may return READY or
   READY_WITH_REVIEW only when the supplied evidence justifies additional
   human review.
6. Do not claim Tableau and Power BI are semantically equivalent unless the
   supplied evidence proves it.
7. Review-required DAX, visuals, security, relationships, filters and
   optimization findings must remain visible.
8. Do not invent missing facts.
9. Distinguish a deployment blocker from a developer verification item.
10. Focus on what a Power BI developer actually needs to inspect.

Return ONLY valid JSON using this structure:

{
  "readiness": "READY | READY_WITH_REVIEW | BLOCKED",
  "executive_summary": "short summary",
  "migration_strengths": [
    "..."
  ],
  "developer_review_priorities": [
    {
      "priority": "HIGH | MEDIUM | LOW",
      "category": "MODEL | DAX | VISUAL | SECURITY | VALIDATION | PERFORMANCE",
      "title": "...",
      "reason": "...",
      "developer_action": "...",
      "deployment_blocker": true
    }
  ],
  "deployment_recommendation": "...",
  "confidence": 0.0
}

Confidence is confidence in your review reasoning, not migration success
probability.
""".strip()


def user_prompt(
    context: dict[str, Any],
) -> str:
    return (
        "Review the following migration evidence.\n\n"
        + json.dumps(
            context,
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
        parsed = json.loads(
            text
        )

        if isinstance(
            parsed,
            dict,
        ):
            return parsed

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
        parsed = json.loads(
            text[
                start : end + 1
            ]
        )

        if isinstance(
            parsed,
            dict,
        ):
            return parsed

    raise ValueError(
        "AI Review Agent did not return "
        "valid JSON."
    )


def enforce_deterministic_gate(
    ai_review: dict[str, Any],
    deterministic: dict[str, Any],
) -> dict[str, Any]:
    deterministic_status = (
        deterministic[
            "readiness"
        ]
    )

    ai_status = ai_review.get(
        "readiness"
    )

    valid_statuses = {
        READY,
        READY_WITH_REVIEW,
        BLOCKED,
    }

    if ai_status not in valid_statuses:
        ai_status = (
            deterministic_status
        )

    if (
        deterministic_status
        == BLOCKED
    ):
        final_status = BLOCKED

    elif (
        deterministic_status
        == READY_WITH_REVIEW
    ):
        final_status = (
            BLOCKED
            if ai_status == BLOCKED
            else READY_WITH_REVIEW
        )

    else:
        final_status = ai_status

    ai_review[
        "ai_proposed_readiness"
    ] = ai_review.get(
        "readiness"
    )

    ai_review[
        "readiness"
    ] = final_status

    ai_review[
        "deterministic_readiness"
    ] = deterministic_status

    ai_review[
        "deterministic_gate_applied"
    ] = (
        final_status
        != ai_review.get(
            "ai_proposed_readiness"
        )
    )

    return ai_review


def fallback_review(
    deterministic: dict[str, Any],
) -> dict[str, Any]:
    priorities = []

    for item in deterministic.get(
        "hard_blockers",
        [],
    ):
        priorities.append(
            {
                "priority": "HIGH",
                "category": (
                    "VALIDATION"
                ),
                "title": (
                    "Resolve deterministic blocker"
                ),
                "reason": item,
                "developer_action": (
                    "Resolve the blocker and "
                    "rerun validation."
                ),
                "deployment_blocker": (
                    True
                ),
            }
        )

    for item in deterministic.get(
        "review_items",
        [],
    ):
        priorities.append(
            {
                "priority": "HIGH",
                "category": "VALIDATION",
                "title": (
                    "Power BI developer review"
                ),
                "reason": item,
                "developer_action": (
                    "Review and explicitly "
                    "validate this item before "
                    "deployment."
                ),
                "deployment_blocker": (
                    True
                ),
            }
        )

    return {
        "readiness": (
            deterministic[
                "readiness"
            ]
        ),
        "executive_summary": (
            "AI review was unavailable, so "
            "the deterministic migration "
            "readiness result is being used."
        ),
        "migration_strengths": [],
        "developer_review_priorities": (
            priorities
        ),
        "deployment_recommendation": (
            "Complete the listed developer "
            "review items before production "
            "deployment."
        ),
        "confidence": 1.0,
        "ai_status": (
            "FALLBACK_TO_DETERMINISTIC"
        ),
    }


def review_migration(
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

    security = load_json(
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
        )
    )

    deterministic = (
        deterministic_readiness(
            validation,
            optimization,
            security,
            visual_plan,
        )
    )

    context = build_ai_context(
        workbook_name,
        deterministic,
        validation,
        optimization,
        security,
        dax_plan,
        visual_plan,
        runtime_review,
    )

    ai_error = None

    try:
        response = call_copilot(
            system_prompt(),
            user_prompt(
                context
            ),
        )

        ai_review = extract_json(
            response
        )

        ai_review = (
            enforce_deterministic_gate(
                ai_review,
                deterministic,
            )
        )

        ai_review[
            "ai_status"
        ] = "COMPLETED"

    except Exception as exc:
        ai_error = str(exc)

        ai_review = fallback_review(
            deterministic
        )

        ai_review = (
            enforce_deterministic_gate(
                ai_review,
                deterministic,
            )
        )

    report = {
        "review_type": (
            "AI_MIGRATION_REVIEW"
        ),
        "generation_status": (
            "COMPLETED"
        ),
        "workbook_name": (
            workbook_name
        ),
        "readiness": (
            ai_review.get(
                "readiness"
            )
        ),
        "deterministic_assessment": (
            deterministic
        ),
        "ai_review": (
            ai_review
        ),
        "ai_error": (
            ai_error
        ),
        "review_rules": {
            "deterministic_validation_authoritative": (
                True
            ),
            "ai_cannot_promote_blocked_to_ready": (
                True
            ),
            "ai_cannot_remove_review_requirements": (
                True
            ),
            "security_review_preserved": (
                True
            ),
            "human_signoff_required_before_deployment": (
                True
            ),
        },
    }

    output_path = (
        root
        / "review"
        / "migration_review.json"
    )

    write_json(
        output_path,
        report,
    )

    report[
        "review_report_path"
    ] = str(
        output_path
    )

    return report


def print_report(
    report: dict[str, Any],
) -> None:
    ai_review = (
        report.get(
            "ai_review",
            {},
        )
        or {}
    )

    priorities = (
        ai_review.get(
            "developer_review_priorities",
            [],
        )
        or []
    )

    print()
    print(
        "AI REVIEW AGENT"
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
        ai_review.get(
            "ai_status"
        ),
    )

    print(
        "Review items   :",
        len(
            priorities
        ),
    )

    print(
        "Confidence     :",
        ai_review.get(
            "confidence"
        ),
    )

    print(
        "Report         :",
        report.get(
            "review_report_path"
        ),
    )

    if report.get(
        "ai_error"
    ):
        print(
            "AI fallback    :",
            report[
                "ai_error"
            ],
        )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python "
            "src/review_agent.py "
            "<workbook-output-folder>"
        )

        raise SystemExit(1)

    report = review_migration(
        sys.argv[1]
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()