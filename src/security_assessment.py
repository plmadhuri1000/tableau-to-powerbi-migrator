"""Stage 14 - security assessment.

Looks for evidence of row-level security or user filters in the workbook metadata. With no
evidence the status is NOT_ASSESSED: the workbook file alone cannot prove that a Tableau
Server permission model does not exist.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


SECURITY_FUNCTION_PATTERNS = {
    "USERNAME": re.compile(
        r"\bUSERNAME\s*\(",
        re.IGNORECASE,
    ),
    "FULLNAME": re.compile(
        r"\bFULLNAME\s*\(",
        re.IGNORECASE,
    ),
    "USERDOMAIN": re.compile(
        r"\bUSERDOMAIN\s*\(",
        re.IGNORECASE,
    ),
    "ISMEMBEROF": re.compile(
        r"\bISMEMBEROF\s*\(",
        re.IGNORECASE,
    ),
}

SECURITY_TERM_PATTERNS = {
    "USER_FILTER": re.compile(
        r"\buser[\s_-]*filter\b",
        re.IGNORECASE,
    ),
    "ROW_LEVEL_SECURITY": re.compile(
        r"\brow[\s_-]*level[\s_-]*security\b|\brls\b",
        re.IGNORECASE,
    ),
    "ENTITLEMENT": re.compile(
        r"\bentitlement",
        re.IGNORECASE,
    ),
    "SECURITY_TABLE": re.compile(
        r"\bsecurity[\s_-]*(table|mapping|map)\b",
        re.IGNORECASE,
    ),
}

SECURITY_FIELD_NAME_PATTERNS = {
    "USERNAME_FIELD": re.compile(
        r"(^|[\s_\-])(user|username|user name|login|email)"
        r"($|[\s_\-])",
        re.IGNORECASE,
    ),
    "ROLE_FIELD": re.compile(
        r"(^|[\s_\-])(role|roles|group|groups)"
        r"($|[\s_\-])",
        re.IGNORECASE,
    ),
    "ENTITLEMENT_FIELD": re.compile(
        r"(^|[\s_\-])(entitlement|access|permission)"
        r"($|[\s_\-])",
        re.IGNORECASE,
    ),
}

SOURCE_FILTER_KEYS = {
    "source_filters",
    "filters",
    "filter",
    "user_filters",
    "user_filter",
}

HIGH_CONFIDENCE_EVIDENCE_TYPES = {
    "SECURITY_FUNCTION",
    "EXPLICIT_USER_FILTER",
    "EXPLICIT_SECURITY_TERM",
}

MEDIUM_CONFIDENCE_EVIDENCE_TYPES = {
    "SECURITY_FIELD_CANDIDATE",
    "SOURCE_FILTER",
}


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


def normalize_name(
    value: Any,
) -> str:
    if value is None:
        return ""

    return re.sub(
        r"\s+",
        " ",
        str(value).strip(),
    )


def stringify(
    value: Any,
) -> str:
    if value is None:
        return ""

    if isinstance(
        value,
        (str, int, float, bool),
    ):
        return str(value)

    try:
        return json.dumps(
            value,
            ensure_ascii=False,
        )
    except TypeError:
        return str(value)


def truncate(
    value: str,
    limit: int = 500,
) -> str:
    value = value.strip()

    if len(value) <= limit:
        return value

    return (
        value[:limit]
        + "..."
    )


def workbook_name_from_root(
    root: Path,
    canonical: dict[str, Any],
    metadata: dict[str, Any],
) -> str:
    canonical_workbooks = (
        canonical.get(
            "workbooks",
            [],
        )
        or []
    )

    if canonical_workbooks:
        name = canonical_workbooks[
            0
        ].get("name")

        if name:
            return str(name)

    metadata_workbooks = (
        metadata.get(
            "workbooks",
            [],
        )
        or []
    )

    if metadata_workbooks:
        attrs = (
            metadata_workbooks[
                0
            ].get(
                "workbook_attributes",
                {},
            )
            or {}
        )

        name = (
            attrs.get("name")
            or attrs.get("caption")
        )

        if name:
            return str(name)

    return root.name


def add_evidence(
    evidence: list[dict[str, Any]],
    *,
    evidence_type: str,
    code: str,
    source: str,
    location: str,
    value: Any,
    confidence: str,
    notes: str,
) -> None:
    item = {
        "evidence_type": (
            evidence_type
        ),
        "code": code,
        "source": source,
        "location": location,
        "value": truncate(
            stringify(value)
        ),
        "confidence": confidence,
        "notes": notes,
    }

    key = (
        item["evidence_type"],
        item["code"],
        item["source"],
        item["location"],
        item["value"],
    )

    existing_keys = {
        (
            entry.get(
                "evidence_type"
            ),
            entry.get("code"),
            entry.get("source"),
            entry.get("location"),
            entry.get("value"),
        )
        for entry in evidence
    }

    if key not in existing_keys:
        evidence.append(item)


def walk_values(
    value: Any,
    *,
    source: str,
    path: str = "$",
):
    if isinstance(
        value,
        dict,
    ):
        for key, child in (
            value.items()
        ):
            child_path = (
                f"{path}.{key}"
            )

            yield (
                source,
                child_path,
                key,
                child,
            )

            yield from walk_values(
                child,
                source=source,
                path=child_path,
            )

    elif isinstance(
        value,
        list,
    ):
        for index, child in (
            enumerate(value)
        ):
            child_path = (
                f"{path}[{index}]"
            )

            yield (
                source,
                child_path,
                str(index),
                child,
            )

            yield from walk_values(
                child,
                source=source,
                path=child_path,
            )


def scan_security_functions(
    document: dict[str, Any],
    *,
    source: str,
    evidence: list[
        dict[str, Any]
    ],
) -> None:
    for (
        source_name,
        location,
        key,
        value,
    ) in walk_values(
        document,
        source=source,
    ):
        if isinstance(
            value,
            (dict, list),
        ):
            continue

        text = stringify(
            value
        )

        if not text:
            continue

        for (
            function_name,
            pattern,
        ) in (
            SECURITY_FUNCTION_PATTERNS.items()
        ):
            if pattern.search(text):
                add_evidence(
                    evidence,
                    evidence_type=(
                        "SECURITY_FUNCTION"
                    ),
                    code=(
                        f"TABLEAU_"
                        f"{function_name}"
                    ),
                    source=source_name,
                    location=location,
                    value=text,
                    confidence="HIGH",
                    notes=(
                        "A Tableau user/"
                        "membership function "
                        "was found. The "
                        "equivalent Power BI "
                        "security behavior "
                        "requires explicit RLS "
                        "design and validation."
                    ),
                )


def scan_explicit_security_terms(
    document: dict[str, Any],
    *,
    source: str,
    evidence: list[
        dict[str, Any]
    ],
) -> None:
    for (
        source_name,
        location,
        key,
        value,
    ) in walk_values(
        document,
        source=source,
    ):
        key_text = str(
            key
        )

        value_text = stringify(
            value
        )

        combined = (
            key_text
            + " "
            + value_text
        )

        for (
            code,
            pattern,
        ) in (
            SECURITY_TERM_PATTERNS.items()
        ):
            if pattern.search(
                combined
            ):
                evidence_type = (
                    "EXPLICIT_USER_FILTER"
                    if code
                    == "USER_FILTER"
                    else
                    "EXPLICIT_SECURITY_TERM"
                )

                add_evidence(
                    evidence,
                    evidence_type=(
                        evidence_type
                    ),
                    code=code,
                    source=source_name,
                    location=location,
                    value=value,
                    confidence="HIGH",
                    notes=(
                        "Explicit security-"
                        "related metadata was "
                        "found and requires "
                        "Power BI developer "
                        "review."
                    ),
                )


def scan_source_filters(
    metadata: dict[str, Any],
    evidence: list[
        dict[str, Any]
    ],
) -> None:
    workbooks = (
        metadata.get(
            "workbooks",
            [],
        )
        or []
    )

    for workbook_index, workbook in (
        enumerate(workbooks)
    ):
        data_sources = (
            workbook.get(
                "data_sources",
                [],
            )
            or []
        )

        for (
            data_source_index,
            data_source,
        ) in enumerate(
            data_sources
        ):
            filters = (
                data_source.get(
                    "source_filters",
                    [],
                )
                or []
            )

            for (
                filter_index,
                source_filter,
            ) in enumerate(
                filters
            ):
                add_evidence(
                    evidence,
                    evidence_type=(
                        "SOURCE_FILTER"
                    ),
                    code=(
                        "TABLEAU_SOURCE_FILTER"
                    ),
                    source="metadata",
                    location=(
                        "$.workbooks"
                        f"[{workbook_index}]"
                        ".data_sources"
                        f"[{data_source_index}]"
                        ".source_filters"
                        f"[{filter_index}]"
                    ),
                    value=source_filter,
                    confidence="MEDIUM",
                    notes=(
                        "A Tableau datasource "
                        "filter exists. It may "
                        "be a business filter "
                        "rather than security, "
                        "so it must not be "
                        "automatically treated "
                        "as Power BI RLS."
                    ),
                )


def scan_field_candidates(
    canonical: dict[str, Any],
    evidence: list[
        dict[str, Any]
    ],
) -> None:
    workbooks = (
        canonical.get(
            "workbooks",
            [],
        )
        or []
    )

    for workbook_index, workbook in (
        enumerate(workbooks)
    ):
        fields = (
            workbook.get(
                "fields",
                [],
            )
            or []
        )

        for (
            field_index,
            field,
        ) in enumerate(
            fields
        ):
            if not isinstance(
                field,
                dict,
            ):
                continue

            candidate_names = [
                field.get("name"),
                field.get(
                    "caption"
                ),
                field.get(
                    "source_field_name"
                ),
                field.get(
                    "physical_column"
                ),
            ]

            names = [
                normalize_name(
                    value
                )
                for value
                in candidate_names
                if value
            ]

            for name in names:
                for (
                    code,
                    pattern,
                ) in (
                    SECURITY_FIELD_NAME_PATTERNS.items()
                ):
                    if pattern.search(
                        name
                    ):
                        add_evidence(
                            evidence,
                            evidence_type=(
                                "SECURITY_FIELD_CANDIDATE"
                            ),
                            code=code,
                            source="canonical",
                            location=(
                                "$.workbooks"
                                f"[{workbook_index}]"
                                ".fields"
                                f"[{field_index}]"
                            ),
                            value=field,
                            confidence=(
                                "MEDIUM"
                            ),
                            notes=(
                                "A field name "
                                "resembles an "
                                "identity, role, "
                                "or entitlement "
                                "field. This is "
                                "only a candidate "
                                "and must not be "
                                "assumed to be "
                                "security logic."
                            ),
                        )


def scan_calculations(
    canonical: dict[str, Any],
    evidence: list[
        dict[str, Any]
    ],
) -> None:
    workbooks = (
        canonical.get(
            "workbooks",
            [],
        )
        or []
    )

    for workbook_index, workbook in (
        enumerate(workbooks)
    ):
        calculations = (
            workbook.get(
                "calculations",
                [],
            )
            or []
        )

        for (
            calculation_index,
            calculation,
        ) in enumerate(
            calculations
        ):
            if not isinstance(
                calculation,
                dict,
            ):
                continue

            formula = (
                calculation.get(
                    "formula"
                )
                or calculation.get(
                    "source_formula"
                )
                or calculation.get(
                    "raw_formula"
                )
                or ""
            )

            if not formula:
                continue

            for (
                function_name,
                pattern,
            ) in (
                SECURITY_FUNCTION_PATTERNS.items()
            ):
                if pattern.search(
                    str(formula)
                ):
                    add_evidence(
                        evidence,
                        evidence_type=(
                            "SECURITY_FUNCTION"
                        ),
                        code=(
                            f"CALCULATION_"
                            f"{function_name}"
                        ),
                        source="canonical",
                        location=(
                            "$.workbooks"
                            f"[{workbook_index}]"
                            ".calculations"
                            f"[{calculation_index}]"
                        ),
                        value=calculation,
                        confidence="HIGH",
                        notes=(
                            "A Tableau "
                            "calculation uses "
                            "identity or group "
                            "membership logic. "
                            "This is a strong "
                            "RLS/security "
                            "migration signal."
                        ),
                    )


def classify_security_status(
    evidence: list[
        dict[str, Any]
    ],
) -> tuple[str, str]:
    high = [
        item
        for item in evidence
        if (
            item.get(
                "confidence"
            )
            == "HIGH"
        )
    ]

    medium = [
        item
        for item in evidence
        if (
            item.get(
                "confidence"
            )
            == "MEDIUM"
        )
    ]

    if high:
        return (
            "REVIEW_REQUIRED",
            (
                "Explicit Tableau security "
                "or identity-driven evidence "
                "was detected. Power BI RLS "
                "must be designed and "
                "validated by a developer."
            ),
        )

    if medium:
        return (
            "NOT_ASSESSED",
            (
                "Potential security-related "
                "metadata exists, but it is "
                "not sufficient to prove "
                "Tableau security semantics."
            ),
        )

    return (
        "NOT_ASSESSED",
        (
            "No explicit security evidence "
            "was found in the metadata "
            "currently captured by the POC. "
            "Absence of evidence is not "
            "treated as proof that the "
            "workbook has no security."
        ),
    )


def recommended_actions(
    status: str,
    evidence: list[
        dict[str, Any]
    ],
) -> list[
    dict[str, Any]
]:
    actions: list[
        dict[str, Any]
    ] = []

    high_codes = {
        item.get("code")
        for item in evidence
        if item.get(
            "confidence"
        )
        == "HIGH"
    }

    medium_types = {
        item.get(
            "evidence_type"
        )
        for item in evidence
        if item.get(
            "confidence"
        )
        == "MEDIUM"
    }

    if status == "REVIEW_REQUIRED":
        actions.append(
            {
                "priority": "HIGH",
                "action": (
                    "Validate Tableau "
                    "identity/user-filter "
                    "behavior with the "
                    "workbook owner."
                ),
            }
        )

        actions.append(
            {
                "priority": "HIGH",
                "action": (
                    "Design equivalent "
                    "Power BI RLS roles "
                    "using USERPRINCIPALNAME "
                    "or approved identity "
                    "mapping where applicable."
                ),
            }
        )

        actions.append(
            {
                "priority": "HIGH",
                "action": (
                    "Test positive and "
                    "negative security cases "
                    "with representative "
                    "users before deployment."
                ),
            }
        )

    if (
        "SOURCE_FILTER"
        in medium_types
    ):
        actions.append(
            {
                "priority": "MEDIUM",
                "action": (
                    "Confirm whether Tableau "
                    "datasource filters are "
                    "business filters or "
                    "security controls. Do "
                    "not automatically "
                    "convert them to RLS."
                ),
            }
        )

    if any(
        "ISMEMBEROF"
        in str(code)
        for code in high_codes
    ):
        actions.append(
            {
                "priority": "HIGH",
                "action": (
                    "Map Tableau group "
                    "membership semantics to "
                    "the approved Power BI/"
                    "Entra security model."
                ),
            }
        )

    if any(
        token in str(code)
        for code in high_codes
        for token in (
            "USERNAME",
            "FULLNAME",
            "USERDOMAIN",
        )
    ):
        actions.append(
            {
                "priority": "HIGH",
                "action": (
                    "Verify identity-value "
                    "equivalence between "
                    "Tableau user functions "
                    "and Power BI identity "
                    "functions."
                ),
            }
        )

    if status == "NOT_ASSESSED":
        actions.append(
            {
                "priority": "MEDIUM",
                "action": (
                    "Power BI developer must "
                    "confirm whether the "
                    "source Tableau solution "
                    "uses user filters, "
                    "entitlement tables, "
                    "server-side permissions, "
                    "or external security "
                    "rules not represented in "
                    "the workbook metadata."
                ),
            }
        )

    return actions


def build_security_plan(
    workbook_root: str | Path,
) -> dict[str, Any]:
    root = Path(
        workbook_root
    ).resolve()

    metadata_path = (
        root
        / "metadata"
        / "metadata.json"
    )

    canonical_path = (
        root
        / "canonical"
        / "canonical.json"
    )

    model_plan_path = (
        root
        / "planning"
        / "model_plan.json"
    )

    metadata = load_json(
        metadata_path
    )

    canonical = load_json(
        canonical_path
    )

    model_plan = load_json(
        model_plan_path
    )

    evidence: list[
        dict[str, Any]
    ] = []

    if metadata:
        scan_security_functions(
            metadata,
            source="metadata",
            evidence=evidence,
        )

        scan_explicit_security_terms(
            metadata,
            source="metadata",
            evidence=evidence,
        )

        scan_source_filters(
            metadata,
            evidence,
        )

    if canonical:
        scan_security_functions(
            canonical,
            source="canonical",
            evidence=evidence,
        )

        scan_explicit_security_terms(
            canonical,
            source="canonical",
            evidence=evidence,
        )

        scan_calculations(
            canonical,
            evidence,
        )

        scan_field_candidates(
            canonical,
            evidence,
        )

    status, rationale = (
        classify_security_status(
            evidence
        )
    )

    confidence_counts = Counter(
        item.get(
            "confidence"
        )
        for item in evidence
    )

    type_counts = Counter(
        item.get(
            "evidence_type"
        )
        for item in evidence
    )

    workbook_name = (
        workbook_name_from_root(
            root,
            canonical,
            metadata,
        )
    )

    report = {
        "plan_type": (
            "POWER_BI_SECURITY_MIGRATION"
        ),
        "generation_status": (
            "ASSESSMENT_COMPLETE"
        ),
        "workbook_name": (
            workbook_name
        ),
        "security_status": status,
        "rls_generated": False,
        "security_artifact_generated": (
            False
        ),
        "assessment_method": (
            "DETERMINISTIC_SECURITY_EVIDENCE_SCAN"
        ),
        "rationale": rationale,
        "summary": {
            "evidence_count": (
                len(evidence)
            ),
            "high_confidence_evidence_count": (
                confidence_counts.get(
                    "HIGH",
                    0,
                )
            ),
            "medium_confidence_evidence_count": (
                confidence_counts.get(
                    "MEDIUM",
                    0,
                )
            ),
            "security_function_evidence_count": (
                type_counts.get(
                    "SECURITY_FUNCTION",
                    0,
                )
            ),
            "explicit_user_filter_evidence_count": (
                type_counts.get(
                    "EXPLICIT_USER_FILTER",
                    0,
                )
            ),
            "source_filter_evidence_count": (
                type_counts.get(
                    "SOURCE_FILTER",
                    0,
                )
            ),
            "security_field_candidate_count": (
                type_counts.get(
                    "SECURITY_FIELD_CANDIDATE",
                    0,
                )
            ),
        },
        "evidence": evidence,
        "recommended_developer_actions": (
            recommended_actions(
                status,
                evidence,
            )
        ),
        "migration_rules": {
            "security_not_inferred_from_field_names": (
                True
            ),
            "source_filters_not_assumed_to_be_rls": (
                True
            ),
            "rls_requires_explicit_security_evidence": (
                True
            ),
            "human_security_review_required_before_deployment": (
                True
            ),
        },
        "developer_review_required": (
            True
        ),
        "developer_review_reason": (
            "Security requires explicit "
            "validation before deployment, "
            "even when workbook metadata "
            "contains no detected security "
            "rules."
        ),
    }

    if model_plan:
        report[
            "model_plan_available"
        ] = True
    else:
        report[
            "model_plan_available"
        ] = False

    output_path = (
        root
        / "planning"
        / "security_plan.json"
    )

    write_json(
        output_path,
        report,
    )

    report[
        "security_plan_path"
    ] = str(
        output_path
    )

    return report


def print_report(
    report: dict[str, Any],
) -> None:
    summary = report.get(
        "summary",
        {},
    )

    print()
    print(
        "SECURITY ASSESSMENT"
    )

    print(
        "Workbook       :",
        report.get(
            "workbook_name"
        ),
    )

    print(
        "Status         :",
        report.get(
            "security_status"
        ),
    )

    print(
        "Evidence       :",
        summary.get(
            "evidence_count",
            0,
        ),
    )

    print(
        "High confidence:",
        summary.get(
            "high_confidence_evidence_count",
            0,
        ),
    )

    print(
        "Source filters :",
        summary.get(
            "source_filter_evidence_count",
            0,
        ),
    )

    print(
        "RLS generated  :",
        report.get(
            "rls_generated"
        ),
    )

    print(
        "Developer review:",
        report.get(
            "developer_review_required"
        ),
    )

    print(
        "Security plan  :",
        report.get(
            "security_plan_path"
        ),
    )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python "
            "src/security_agent.py "
            "<workbook-output-folder>"
        )

        raise SystemExit(1)

    report = build_security_plan(
        sys.argv[1]
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()

