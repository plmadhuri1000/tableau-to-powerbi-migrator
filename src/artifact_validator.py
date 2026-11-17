"""Stage 17 - Power BI artifact validator.

Checks the generated PBIP / TMDL / PBIR files for structure, coverage (tables, pages,
visuals) and name parity with the Tableau source, and records issues with severities.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


VALIDATION_PASS = "PASS"
VALIDATION_REVIEW = "PASS_WITH_REVIEW"
VALIDATION_FAIL = "FAIL"


def load_json(
    path: Path,
) -> dict[str, Any]:
    if not path.exists():
        return {}

    with path.open(
        "r",
        encoding="utf-8",
    ) as handle:
        return json.load(handle)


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


def add_issue(
    issues: list[dict[str, Any]],
    *,
    code: str,
    severity: str,
    category: str,
    message: str,
    object_name: str | None = None,
    deployment_blocker: bool = False,
) -> None:
    item = {
        "code": code,
        "severity": severity,
        "category": category,
        "message": message,
        "object_name": object_name,
        "deployment_blocker": (
            deployment_blocker
        ),
    }

    identity = (
        code,
        category,
        object_name,
        message,
    )

    existing = {
        (
            entry.get("code"),
            entry.get("category"),
            entry.get("object_name"),
            entry.get("message"),
        )
        for entry in issues
    }

    if identity not in existing:
        issues.append(item)


def validate_json_file(
    path: Path,
    issues: list[dict[str, Any]],
    label: str,
) -> dict[str, Any]:
    if not path.exists():
        add_issue(
            issues,
            code="JSON_FILE_MISSING",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                f"Required JSON file is missing: "
                f"{path}"
            ),
            object_name=label,
            deployment_blocker=True,
        )

        return {}

    try:
        payload = load_json(path)
        if not isinstance(payload, dict):
            add_issue(
                issues,
                code="JSON_ROOT_NOT_OBJECT",
                severity="ERROR",
                category="STRUCTURE",
                message=f"Expected JSON object in {path}, got {type(payload).__name__}",
                object_name=label,
                deployment_blocker=True,
            )
            return {}
        return payload

    except Exception as exc:
        add_issue(
            issues,
            code="JSON_PARSE_FAILED",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                f"JSON parsing failed: {exc}"
            ),
            object_name=label,
            deployment_blocker=True,
        )

        return {}


def discover_artifact(
    root: Path,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    artifact_root = (
        root
        / "powerbi_artifact"
    )

    if not artifact_root.exists():
        add_issue(
            issues,
            code="ARTIFACT_FOLDER_MISSING",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "Power BI artifact folder "
                "does not exist."
            ),
            deployment_blocker=True,
        )

        return {}

    pbip_files = list(
        artifact_root.glob(
            "*.pbip"
        )
    )

    report_dirs = list(
        artifact_root.glob(
            "*.Report"
        )
    )

    semantic_dirs = list(
        artifact_root.glob(
            "*.SemanticModel"
        )
    )

    if len(pbip_files) != 1:
        add_issue(
            issues,
            code="PBIP_ENTRY_COUNT_INVALID",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "Expected exactly one PBIP "
                f"entry file, found "
                f"{len(pbip_files)}."
            ),
            deployment_blocker=True,
        )

    if len(report_dirs) != 1:
        add_issue(
            issues,
            code="REPORT_PROJECT_COUNT_INVALID",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "Expected exactly one report "
                f"project, found "
                f"{len(report_dirs)}."
            ),
            deployment_blocker=True,
        )

    if len(semantic_dirs) != 1:
        add_issue(
            issues,
            code="SEMANTIC_PROJECT_COUNT_INVALID",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "Expected exactly one semantic "
                f"model project, found "
                f"{len(semantic_dirs)}."
            ),
            deployment_blocker=True,
        )

    return {
        "artifact_root": (
            artifact_root
        ),
        "pbip_file": (
            pbip_files[0]
            if len(pbip_files) == 1
            else None
        ),
        "report_dir": (
            report_dirs[0]
            if len(report_dirs) == 1
            else None
        ),
        "semantic_dir": (
            semantic_dirs[0]
            if len(semantic_dirs) == 1
            else None
        ),
    }


def validate_pbip(
    pbip_file: Path | None,
    report_dir: Path | None,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not pbip_file:
        return {}

    document = validate_json_file(
        pbip_file,
        issues,
        "PBIP",
    )

    artifacts = (
        document.get(
            "artifacts",
            [],
        )
        or []
    )

    report_paths = []

    for artifact in artifacts:
        report = (
            artifact.get(
                "report"
            )
            if isinstance(
                artifact,
                dict,
            )
            else None
        )

        if isinstance(
            report,
            dict,
        ):
            path = report.get(
                "path"
            )

            if path:
                report_paths.append(
                    str(path)
                )

    if not report_paths:
        add_issue(
            issues,
            code="PBIP_REPORT_REFERENCE_MISSING",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "PBIP file does not reference "
                "a report project."
            ),
            deployment_blocker=True,
        )

    elif report_dir:
        expected = (
            report_dir.name
        )

        if expected not in report_paths:
            add_issue(
                issues,
                code="PBIP_REPORT_REFERENCE_INVALID",
                severity="ERROR",
                category="STRUCTURE",
                message=(
                    f"PBIP references "
                    f"{report_paths}, expected "
                    f"{expected}."
                ),
                deployment_blocker=True,
            )

    return document


def validate_report_reference(
    report_dir: Path | None,
    semantic_dir: Path | None,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not report_dir:
        return {}

    pbir_path = (
        report_dir
        / "definition.pbir"
    )

    document = validate_json_file(
        pbir_path,
        issues,
        "Report definition.pbir",
    )

    dataset_reference = (
        document.get(
            "datasetReference",
            {},
        )
        or {}
    )

    by_path = (
        dataset_reference.get(
            "byPath",
            {},
        )
        or {}
    )

    referenced_path = (
        by_path.get(
            "path"
        )
    )

    if not referenced_path:
        add_issue(
            issues,
            code="SEMANTIC_MODEL_REFERENCE_MISSING",
            severity="ERROR",
            category="STRUCTURE",
            message=(
                "Report project does not "
                "reference a semantic model."
            ),
            deployment_blocker=True,
        )

    elif semantic_dir:
        expected = (
            "../"
            + semantic_dir.name
        )

        if (
            referenced_path
            != expected
        ):
            add_issue(
                issues,
                code="SEMANTIC_MODEL_REFERENCE_INVALID",
                severity="ERROR",
                category="STRUCTURE",
                message=(
                    f"Report references "
                    f"{referenced_path}; "
                    f"expected {expected}."
                ),
                deployment_blocker=True,
            )

    return document


def collect_pages(
    report_dir: Path | None,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not report_dir:
        return {
            "pages": [],
            "visuals": [],
        }

    pages_root = (
        report_dir
        / "definition"
        / "pages"
    )

    metadata_path = (
        pages_root
        / "pages.json"
    )

    pages_metadata = (
        validate_json_file(
            metadata_path,
            issues,
            "pages.json",
        )
    )

    page_order = (
        pages_metadata.get(
            "pageOrder",
            [],
        )
        or []
    )

    page_files = sorted(
        pages_root.glob(
            "*/page.json"
        )
    )

    pages: list[
        dict[str, Any]
    ] = []

    visuals: list[
        dict[str, Any]
    ] = []

    discovered_page_ids = set()

    for page_file in page_files:
        page = validate_json_file(
            page_file,
            issues,
            f"Page {page_file.parent.name}",
        )

        page_id = str(
            page.get(
                "name"
            )
            or page_file.parent.name
        )

        discovered_page_ids.add(
            page_id
        )

        width = page.get(
            "width"
        )

        height = page.get(
            "height"
        )

        if (
            not isinstance(
                width,
                (int, float),
            )
            or width <= 0
            or not isinstance(
                height,
                (int, float),
            )
            or height <= 0
        ):
            add_issue(
                issues,
                code="PAGE_SIZE_INVALID",
                severity="ERROR",
                category="REPORT",
                message=(
                    "Page width/height are "
                    "missing or invalid."
                ),
                object_name=page_id,
                deployment_blocker=True,
            )

        visual_files = sorted(
            (
                page_file.parent
                / "visuals"
            ).glob(
                "*/visual.json"
            )
        )

        page_visual_count = 0

        for visual_file in (
            visual_files
        ):
            visual = (
                validate_json_file(
                    visual_file,
                    issues,
                    (
                        "Visual "
                        + visual_file.parent.name
                    ),
                )
            )

            if not visual:
                continue

            page_visual_count += 1

            visual_type = (
                visual.get(
                    "visual",
                    {},
                )
                .get(
                    "visualType"
                )
            )

            query_state = (
                visual.get(
                    "visual",
                    {},
                )
                .get(
                    "query",
                    {},
                )
                .get(
                    "queryState"
                )
            )

            if not visual_type:
                add_issue(
                    issues,
                    code="VISUAL_TYPE_MISSING",
                    severity="ERROR",
                    category="REPORT",
                    message=(
                        "Generated visual has "
                        "no visualType."
                    ),
                    object_name=(
                        visual_file.parent.name
                    ),
                    deployment_blocker=True,
                )

            queryless_visual_types = {
                "image",
                "textbox",
                "shape",
                "actionButton",
            }

            if not query_state and visual_type not in queryless_visual_types:
                add_issue(
                    issues,
                    code="VISUAL_QUERY_MISSING",
                    severity="ERROR",
                    category="REPORT",
                    message=(
                        "Generated visual has "
                        "no queryState."
                    ),
                    object_name=(
                        visual_file.parent.name
                    ),
                    deployment_blocker=True,
                )

            position = (
                visual.get(
                    "position",
                    {},
                )
                or {}
            )

            for key in (
                "x",
                "y",
                "width",
                "height",
            ):
                value = (
                    position.get(
                        key
                    )
                )

                if not isinstance(
                    value,
                    (int, float),
                ):
                    add_issue(
                        issues,
                        code="VISUAL_POSITION_INVALID",
                        severity="ERROR",
                        category="REPORT",
                        message=(
                            f"Visual position "
                            f"{key} is invalid."
                        ),
                        object_name=(
                            visual_file.parent.name
                        ),
                        deployment_blocker=True,
                    )

            visuals.append(
                {
                    "page_id": page_id,
                    "visual_id": (
                        visual.get(
                            "name"
                        )
                        or visual_file.parent.name
                    ),
                    "visual_type": (
                        visual_type
                    ),
                    "file": str(
                        visual_file
                    ),
                }
            )

        pages.append(
            {
                "page_id": page_id,
                "display_name": (
                    page.get(
                        "displayName"
                    )
                ),
                "visual_count": (
                    page_visual_count
                ),
            }
        )

    for page_id in page_order:
        if (
            page_id
            not in discovered_page_ids
        ):
            add_issue(
                issues,
                code="PAGE_ORDER_REFERENCE_INVALID",
                severity="ERROR",
                category="REPORT",
                message=(
                    f"pages.json references "
                    f"missing page {page_id}."
                ),
                deployment_blocker=True,
            )

    return {
        "pages": pages,
        "visuals": visuals,
        "page_order_count": len(
            page_order
        ),
    }


def parse_tmdl_tables(
    semantic_dir: Path | None,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not semantic_dir:
        return {
            "tables": {},
            "measures": {},
        }

    definition_dir = (
        semantic_dir
        / "definition"
    )

    database_path = (
        definition_dir
        / "database.tmdl"
    )

    model_path = (
        definition_dir
        / "model.tmdl"
    )

    if not database_path.exists():
        add_issue(
            issues,
            code="DATABASE_TMDL_MISSING",
            severity="ERROR",
            category="SEMANTIC_MODEL",
            message=(
                "database.tmdl is missing."
            ),
            deployment_blocker=True,
        )

    if not model_path.exists():
        add_issue(
            issues,
            code="MODEL_TMDL_MISSING",
            severity="ERROR",
            category="SEMANTIC_MODEL",
            message=(
                "model.tmdl is missing."
            ),
            deployment_blocker=True,
        )

    tables_dir = (
        definition_dir
        / "tables"
    )

    table_files = sorted(
        tables_dir.glob(
            "*.tmdl"
        )
    )

    if not table_files:
        add_issue(
            issues,
            code="TABLE_TMDL_MISSING",
            severity="ERROR",
            category="SEMANTIC_MODEL",
            message=(
                "No table TMDL files were "
                "generated."
            ),
            deployment_blocker=True,
        )

    tables: dict[
        str,
        dict[str, Any],
    ] = {}

    measures: dict[
        str,
        str,
    ] = {}

    for table_file in (
        table_files
    ):
        text = (
            table_file.read_text(
                encoding="utf-8"
            )
        )

        table_match = re.search(
            r"(?m)^table\s+(.+?)\s*$",
            text,
        )

        if not table_match:
            add_issue(
                issues,
                code="TABLE_DECLARATION_MISSING",
                severity="ERROR",
                category="SEMANTIC_MODEL",
                message=(
                    "TMDL file does not "
                    "contain a table "
                    "declaration."
                ),
                object_name=(
                    table_file.name
                ),
                deployment_blocker=True,
            )

            continue

        table_name = (
            table_match.group(1)
            .strip()
            .strip("'")
        )

        column_names = []

        for match in re.finditer(
            r"(?m)^\s*column\s+(.+?)\s*$",
            text,
        ):
            column_name = (
                match.group(1)
                .strip()
                .strip("'")
            )

            column_names.append(
                column_name
            )

        measure_names = []

        for match in re.finditer(
            r"(?m)^\s*measure\s+(?:'([^']+)'|([^\s=]+))\s*=",
            text,
        ):
            measure_name = (
                match.group(1)
                or match.group(2)
            )

            measure_names.append(
                measure_name
            )

            measures[
                measure_name
            ] = table_name

        partition_count = len(
            re.findall(
                r"(?m)^\s*partition\s+",
                text,
            )
        )

        if (
            partition_count == 0
            and table_name
            != "MigrationMeasures"
        ):
            add_issue(
                issues,
                code="TABLE_PARTITION_MISSING",
                severity="ERROR",
                category="SEMANTIC_MODEL",
                message=(
                    "Generated semantic table "
                    "has no partition."
                ),
                object_name=table_name,
                deployment_blocker=True,
            )

        tables[
            table_name
        ] = {
            "file": str(
                table_file
            ),
            "columns": (
                column_names
            ),
            "measures": (
                measure_names
            ),
            "partition_count": (
                partition_count
            ),
        }

    return {
        "tables": tables,
        "measures": measures,
    }


def validate_relationships(
    semantic_dir: Path | None,
    semantic_info: dict[str, Any],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    if not semantic_dir:
        return {
            "relationship_count": 0,
        }

    relationship_path = (
        semantic_dir
        / "definition"
        / "relationships.tmdl"
    )

    if not relationship_path.exists():
        return {
            "relationship_count": 0,
        }

    text = (
        relationship_path.read_text(
            encoding="utf-8"
        )
    )

    relationship_blocks = (
        re.split(
            r"(?m)^relationship\s+",
            text,
        )[1:]
    )

    tables = (
        semantic_info.get(
            "tables",
            {}
        )
        or {}
    )

    count = 0

    for block in (
        relationship_blocks
    ):
        count += 1

        from_match = re.search(
            r"(?m)^\s*fromColumn:\s*(.+?)\s*$",
            block,
        )

        to_match = re.search(
            r"(?m)^\s*toColumn:\s*(.+?)\s*$",
            block,
        )

        for label, match in (
            (
                "fromColumn",
                from_match,
            ),
            (
                "toColumn",
                to_match,
            ),
        ):
            if not match:
                add_issue(
                    issues,
                    code="RELATIONSHIP_ENDPOINT_MISSING",
                    severity="ERROR",
                    category="SEMANTIC_MODEL",
                    message=(
                        f"Relationship is "
                        f"missing {label}."
                    ),
                    deployment_blocker=True,
                )

                continue

            reference = (
                match.group(1)
                .strip()
            )

            parts = (
                reference.split(
                    ".",
                    1,
                )
            )

            if len(parts) != 2:
                add_issue(
                    issues,
                    code="RELATIONSHIP_ENDPOINT_INVALID",
                    severity="ERROR",
                    category="SEMANTIC_MODEL",
                    message=(
                        f"Invalid relationship "
                        f"endpoint: {reference}"
                    ),
                    deployment_blocker=True,
                )

                continue

            table_name = (
                parts[0]
                .strip()
                .strip("'")
            )

            column_name = (
                parts[1]
                .strip()
                .strip("'")
            )

            if (
                table_name
                not in tables
            ):
                add_issue(
                    issues,
                    code="RELATIONSHIP_TABLE_MISSING",
                    severity="ERROR",
                    category="SEMANTIC_MODEL",
                    message=(
                        f"Relationship references "
                        f"missing table "
                        f"{table_name}."
                    ),
                    deployment_blocker=True,
                )

            elif (
                column_name
                not in tables[
                    table_name
                ]["columns"]
            ):
                add_issue(
                    issues,
                    code="RELATIONSHIP_COLUMN_MISSING",
                    severity="ERROR",
                    category="SEMANTIC_MODEL",
                    message=(
                        f"Relationship references "
                        f"missing column "
                        f"{table_name}."
                        f"{column_name}."
                    ),
                    deployment_blocker=True,
                )

    return {
        "relationship_count": (
            count
        ),
    }


def validate_plan_coverage(
    root: Path,
    report_info: dict[str, Any],
    semantic_info: dict[str, Any],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    model_plan = load_json(
        root
        / "planning"
        / "model_plan.json"
    )

    visual_plan = load_json(
        root
        / "planning"
        / "visual_plan.json"
    )

    model_workbook = (
        (
            model_plan.get(
                "workbooks",
                [],
            )
            or [{}]
        )[0]
    )

    visual_workbook = (
        (
            visual_plan.get(
                "workbooks",
                [],
            )
            or [{}]
        )[0]
    )

    expected_tables = {
        str(
            table.get(
                "target_table"
            )
        )
        for table in (
            model_workbook.get(
                "tables",
                [],
            )
            or []
        )
        if table.get(
            "target_table"
        )
        and table.get(
            "status"
        )
        == "PLANNED"
    }

    generated_tables = set(
        (
            semantic_info.get(
                "tables",
                {}
            )
            or {}
        ).keys()
    )

    missing_tables = sorted(
        expected_tables
        - generated_tables
    )

    if missing_tables:
        add_issue(
            issues,
            code="PLANNED_TABLES_MISSING",
            severity="ERROR",
            category="COVERAGE",
            message=(
                "Planned semantic-model tables "
                "are missing from the generated "
                "artifact."
            ),
            object_name=", ".join(
                missing_tables
            ),
            deployment_blocker=True,
        )

    expected_visual_count = len(
        visual_workbook.get(
            "visuals",
            [],
        )
        or []
    )

    # Report-level visual JSON also contains generated parameter slicers, while
    # the Tableau visual plan counts worksheets only.  Comparing those raw
    # totals can both hide missing worksheets and create false failures.  The
    # artifact manifest records source worksheet coverage explicitly.
    artifact_manifest = load_json(
        root
        / "powerbi_artifact"
        / "artifact_manifest.json"
    )
    artifact_summary = artifact_manifest.get("summary", {}) or {}
    # Reconcile relationship review records against final worksheet emission.
    # Review records may originate before the emission gate. A stale label
    # must never mask a genuinely emitted disconnected visual or falsely
    # claim that a suppressed worksheet was published.
    final_partition_available = all(
        name in artifact_summary for name in (
            "worksheet_visual_keys_generated",
            "worksheet_visual_preview_keys",
            "worksheet_visual_keys_suppressed",
        )
    )
    emitted_keys = set(map(str, artifact_summary.get("worksheet_visual_keys_generated") or []))
    emitted_keys.update(map(str, artifact_summary.get("worksheet_visual_preview_keys") or []))
    suppressed_keys = set(map(str, artifact_summary.get("worksheet_visual_keys_suppressed") or []))
    for relationship_issue in artifact_manifest.get("review_items", []) or []:
        if not isinstance(relationship_issue, dict):
            continue
        issue_code = relationship_issue.get("code")
        if issue_code not in {
            "VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING",
            "VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING",
        }:
            continue
        visual_key = str(relationship_issue.get("visual_key") or "")
        emitted = issue_code == "VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING"
        if final_partition_available and visual_key:
            if visual_key in emitted_keys:
                emitted = True
            elif visual_key in suppressed_keys:
                emitted = False
            else:
                # A missing worksheet identity is an artifact-accounting defect.
                add_issue(
                    issues,
                    code="RELATIONSHIP_REVIEW_VISUAL_KEY_UNACCOUNTED",
                    severity="ERROR",
                    category="COVERAGE",
                    message=f"Relationship review visual {visual_key} is absent from the final worksheet partition.",
                    object_name=visual_key,
                    deployment_blocker=True,
                )
                continue
        tables = relationship_issue.get("tables") or []
        label = str(relationship_issue.get("source") or visual_key or "unknown worksheet")
        add_issue(
            issues,
            code=("VISUAL_EMITTED_RELATIONSHIP_PATH_MISSING" if emitted
                  else "VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING"),
            severity="ERROR" if emitted else "WARNING",
            category="SEMANTIC_MODEL",
            message=(
                f"Worksheet {label} {'contains' if emitted else 'was withheld from PBIR because it uses'} "
                f"disconnected physical-column tables in emitted TMDL: {', '.join(map(str, tables))}. "
                "Repair the model or visual binding before counting this worksheet as migrated."
            ),
            object_name=label,
            deployment_blocker=emitted,
        )


    raw_generated_visual_count = len(
        report_info.get(
            "visuals",
            [],
        )
        or []
    )

    if "worksheet_visuals_generated" in artifact_summary:
        generated_visual_count = int(
            artifact_summary.get("worksheet_visuals_generated") or 0
        )
        suppressed_visual_count = int(
            artifact_summary.get("worksheet_visuals_suppressed") or 0
        )
        preview_visual_count = int(
            artifact_summary.get("worksheet_visual_previews_generated") or 0
        )
        parameter_control_count = int(
            artifact_summary.get("parameter_controls_generated") or 0
        )
        expected_renderable_visual_count = max(
            0, expected_visual_count - suppressed_visual_count - preview_visual_count
        )
    else:
        # Backward compatibility for older artifacts.
        generated_visual_count = raw_generated_visual_count
        suppressed_visual_count = 0
        preview_visual_count = 0
        parameter_control_count = 0
        expected_renderable_visual_count = expected_visual_count

    # Partial migration is not the same as an invalid Power BI artifact.
    # Preserve strict blocking when not a single worksheet was emitted (native or
    # review-preview). Otherwise require semantic review without treating
    # incomplete coverage as a structural failure.
    if expected_visual_count and suppressed_visual_count:
        nothing_emitted = (generated_visual_count + preview_visual_count == 0)
        add_issue(
            issues,
            code="SOURCE_WORKSHEETS_SUPPRESSED",
            severity="ERROR" if nothing_emitted else "WARNING",
            category="FUNCTIONAL_COVERAGE",
            message=(
                f"{suppressed_visual_count} of {expected_visual_count} source "
                "worksheet visuals were suppressed. Structural validity does "
                "not establish functional dashboard migration."
            ),
            deployment_blocker=nothing_emitted,
        )

    if expected_renderable_visual_count != generated_visual_count:
        add_issue(
            issues,
            code="VISUAL_COVERAGE_MISMATCH",
            severity="ERROR",
            category="COVERAGE",
            message=(
                f"Expected {expected_renderable_visual_count} materialized "
                f"worksheet visuals after {suppressed_visual_count} suppression(s) "
                f"and {preview_visual_count} review-only preview(s); generated "
                f"{generated_visual_count}. Report also contains "
                f"{parameter_control_count} generated parameter control(s)."
            ),
            deployment_blocker=True,
        )

    # Audit the actual PBIR page locations, not just the manifest counts.
    # Preview titles are a backward-compatible indicator for older artifact
    # writers; all new previews carry a separate manifest identity as well.
    report_dir = next(root.glob("powerbi_artifact/*.Report"), None)
    if report_dir is not None:
        preview_on_source_pages = []
        actual_preview_visuals = 0
        for page_path in (report_dir / "definition" / "pages").glob("*/page.json"):
            page_doc = load_json(page_path)
            page_name = str(page_doc.get("displayName") or "")
            is_review_page = page_name.startswith("Review Required - Visual Previews")
            for visual_path in (page_path.parent / "visuals").glob("*/visual.json"):
                visual_doc = load_json(visual_path)
                visual_text = json.dumps(visual_doc, ensure_ascii=False)
                is_preview = any(marker in visual_text for marker in (
                    "PREVIEW - REVIEW REQUIRED", "UNFILTERED PREVIEW - NOT EQUIVALENT",
                    "CALCULATIONS / RANKING OMITTED - NOT EQUIVALENT",
                ))
                if is_preview:
                    actual_preview_visuals += 1
                    if not is_review_page:
                        preview_on_source_pages.append(page_name)
        if preview_on_source_pages:
            add_issue(issues, code="REVIEW_PREVIEW_ON_ORIGINAL_PAGE",
                      severity="ERROR", category="FUNCTIONAL_COVERAGE",
                      message="Review-only previews appeared outside dedicated review pages: "
                              + ", ".join(sorted(set(preview_on_source_pages))),
                      deployment_blocker=True)
        if actual_preview_visuals != preview_visual_count:
            add_issue(issues, code="REVIEW_PREVIEW_MANIFEST_MISMATCH",
                      severity="ERROR", category="FUNCTIONAL_COVERAGE",
                      message=f"PBIR contains {actual_preview_visuals} review-only previews but artifact manifest declares {preview_visual_count}.",
                      deployment_blocker=True)

    expected_dashboard_names = [
        str(item.get("source_dashboard_name") or "")
        for item in (visual_workbook.get("dashboards") or [])
        if isinstance(item, dict) and item.get("source_dashboard_name")
    ]
    generated_page_names = [
        str(item.get("display_name") or "")
        for item in (report_info.get("pages") or [])
        if isinstance(item, dict) and item.get("display_name")
    ]
    generated_page_name_set = set(generated_page_names)
    missing_dashboard_pages = [
        name for name in expected_dashboard_names
        if name not in generated_page_name_set
    ]
    if missing_dashboard_pages:
        add_issue(
            issues,
            code="DASHBOARD_PAGE_MISSING",
            severity="ERROR",
            category="COVERAGE",
            message=(
                "Source Tableau dashboard pages are missing from the generated "
                "Power BI report: " + ", ".join(missing_dashboard_pages)
            ),
            deployment_blocker=True,
        )

    expected_static_zone_count = sum(
        len(((item.get("source_layout") or {}).get("static_zones") or []))
        for item in (visual_workbook.get("dashboards") or [])
        if isinstance(item, dict)
    )
    generated_static_zone_count = int(
        artifact_summary.get("static_zones_generated") or 0
    )
    if generated_static_zone_count < expected_static_zone_count:
        add_issue(
            issues,
            code="DASHBOARD_STATIC_CONTENT_MISSING",
            severity="ERROR",
            category="COVERAGE",
            message=(
                f"Expected {expected_static_zone_count} Tableau static dashboard "
                f"zone(s), but only {generated_static_zone_count} were materialized."
            ),
            deployment_blocker=True,
        )

    review_required_count = sum(
        1
        for visual in (
            visual_workbook.get(
                "visuals",
                [],
            )
            or []
        )
        if visual.get(
            "status"
        )
        == "REVIEW_REQUIRED"
    )

    if review_required_count:
        add_issue(
            issues,
            code="VISUAL_DEVELOPER_REVIEW_REQUIRED",
            severity="WARNING",
            category="REVIEW",
            message=(
                f"{review_required_count} "
                "worksheet visuals remain "
                "semantically review-required "
                "in the source migration plan."
            ),
            deployment_blocker=False,
        )

    return {
        "planned_table_count": len(
            expected_tables
        ),
        "generated_table_count": len(
            generated_tables
        ),
        "missing_table_count": len(
            missing_tables
        ),
        "expected_visual_count": (
            expected_visual_count
        ),
        "expected_renderable_visual_count": (
            expected_renderable_visual_count
        ),
        "generated_visual_count": (
            generated_visual_count
        ),
        "generated_report_visual_count": (
            raw_generated_visual_count
        ),
        "suppressed_visual_count": (
            suppressed_visual_count
        ),
        "parameter_control_count": (
            parameter_control_count
        ),
        "review_required_visual_count": (
            review_required_count
        ),
        "expected_dashboard_page_count": len(expected_dashboard_names),
        "generated_page_count": len(generated_page_names),
        "missing_dashboard_page_count": len(missing_dashboard_pages),
        "missing_dashboard_pages": missing_dashboard_pages,
        "expected_static_zone_count": expected_static_zone_count,
        "generated_static_zone_count": generated_static_zone_count,
    }


def validate_source_materialization(
    root: Path,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    candidates = [
        root
        / "materialized_source_test"
        / "source_manifest.json",
        root
        / "materialized_source"
        / "source_manifest.json",
    ]

    manifest_path = next(
        (
            path
            for path in candidates
            if path.exists()
        ),
        None,
    )

    if not manifest_path:
        add_issue(
            issues,
            code="SOURCE_MANIFEST_MISSING",
            severity="WARNING",
            category="SOURCE",
            message=(
                "No source materialization "
                "manifest was found for row/"
                "column validation."
            ),
            deployment_blocker=False,
        )

        return {
            "manifest_available": (
                False
            ),
        }

    manifest = load_json(
        manifest_path
    )

    summary = (
        manifest.get(
            "summary",
            {},
        )
        or {}
    )

    status = (
        manifest.get(
            "generation_status"
        )
    )

    if status != "MATERIALIZED":
        add_issue(
            issues,
            code="SOURCE_MATERIALIZATION_NOT_READY",
            severity="ERROR",
            category="SOURCE",
            message=(
                "Source materialization is "
                f"{status}, expected "
                "MATERIALIZED."
            ),
            deployment_blocker=True,
        )

    return {
        "manifest_available": True,
        "generation_status": (
            status
        ),
        "hyper_file_count": (
            summary.get(
                "hyper_file_count",
                0,
            )
        ),
        "table_count": (
            summary.get(
                "table_count",
                0,
            )
        ),
        "row_count": (
            summary.get(
                "total_row_count",
                0,
            )
        ),
        "column_count": (
            summary.get(
                "total_column_count",
                0,
            )
        ),
    }


def validate_review_outputs(
    root: Path,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    expected = {
        "security_plan": (
            root
            / "planning"
            / "security_plan.json"
        ),
        "optimization_report": (
            root
            / "optimization"
            / "optimization_report.json"
        ),
        "runtime_review": (
            root
            / "generation"
            / "runtime_safe_artifact_review.json"
        ),
    }

    available = {}

    for name, path in (
        expected.items()
    ):
        available[name] = (
            path.exists()
        )

        if not path.exists():
            add_issue(
                issues,
                code="REVIEW_OUTPUT_MISSING",
                severity="WARNING",
                category="REVIEW",
                message=(
                    f"Expected review output "
                    f"is missing: {path}"
                ),
                object_name=name,
                deployment_blocker=False,
            )

    security_plan = load_json(
        expected[
            "security_plan"
        ]
    )

    if (
        security_plan
        and security_plan.get(
            "security_status"
        )
        in {
            "NOT_ASSESSED",
            "REVIEW_REQUIRED",
        }
    ):
        add_issue(
            issues,
            code="SECURITY_REVIEW_REQUIRED",
            severity="WARNING",
            category="SECURITY",
            message=(
                "Security requires Power BI "
                "developer review before "
                "deployment."
            ),
            # NOT_ASSESSED (no evidence found) is a checklist confirmation, not a
            # hard blocker; only high-confidence evidence (REVIEW_REQUIRED) blocks.
            deployment_blocker=(
                security_plan.get("security_status") == "REVIEW_REQUIRED"
            ),
        )

    optimization = load_json(
        expected[
            "optimization_report"
        ]
    )

    blocker_count = (
        optimization.get(
            "summary",
            {},
        )
        .get(
            "deployment_blocker_count",
            0,
        )
        if optimization
        else 0
    )

    if blocker_count:
        add_issue(
            issues,
            code="OPTIMIZATION_REVIEW_BLOCKERS",
            severity="WARNING",
            category="OPTIMIZATION",
            message=(
                f"Optimization analysis "
                f"contains {blocker_count} "
                f"developer-review blockers."
            ),
            deployment_blocker=True,
        )

    return {
        "outputs": available,
        "optimization_blocker_count": (
            blocker_count
        ),
    }


def determine_status(
    issues: list[dict[str, Any]],
) -> tuple[str, str]:
    errors = [
        issue
        for issue in issues
        if issue.get(
            "severity"
        )
        == "ERROR"
    ]

    review_blockers = [
        issue
        for issue in issues
        if (
            issue.get(
                "deployment_blocker"
            )
            and issue.get(
                "severity"
            )
            != "ERROR"
        )
    ]

    warnings = [
        issue
        for issue in issues
        if issue.get(
            "severity"
        )
        == "WARNING"
    ]

    if errors:
        return (
            VALIDATION_FAIL,
            (
                "Artifact validation failed "
                "because one or more structural "
                "or reference errors were found."
            ),
        )

    if (
        review_blockers
        or warnings
    ):
        return (
            VALIDATION_REVIEW,
            (
                "The generated PBIP passed "
                "deterministic structural "
                "validation but still contains "
                "items requiring Power BI "
                "developer review."
            ),
        )

    return (
        VALIDATION_PASS,
        (
            "The generated PBIP passed all "
            "current deterministic validation "
            "checks."
        ),
    )


def validate_artifact(
    workbook_root: str | Path,
) -> dict[str, Any]:
    root = Path(
        workbook_root
    ).resolve()

    issues: list[
        dict[str, Any]
    ] = []

    artifact = discover_artifact(
        root,
        issues,
    )

    validate_pbip(
        artifact.get(
            "pbip_file"
        ),
        artifact.get(
            "report_dir"
        ),
        issues,
    )

    validate_report_reference(
        artifact.get(
            "report_dir"
        ),
        artifact.get(
            "semantic_dir"
        ),
        issues,
    )

    report_info = collect_pages(
        artifact.get(
            "report_dir"
        ),
        issues,
    )

    semantic_info = (
        parse_tmdl_tables(
            artifact.get(
                "semantic_dir"
            ),
            issues,
        )
    )

    relationship_info = (
        validate_relationships(
            artifact.get(
                "semantic_dir"
            ),
            semantic_info,
            issues,
        )
    )

    coverage = (
        validate_plan_coverage(
            root,
            report_info,
            semantic_info,
            issues,
        )
    )

    source = (
        validate_source_materialization(
            root,
            issues,
        )
    )

    review_outputs = (
        validate_review_outputs(
            root,
            issues,
        )
    )

    status, rationale = (
        determine_status(
            issues
        )
    )

    severity_counts = Counter(
        issue.get(
            "severity"
        )
        for issue in issues
    )

    category_counts = Counter(
        issue.get(
            "category"
        )
        for issue in issues
    )

    deployment_blockers = sum(
        1
        for issue in issues
        if issue.get(
            "deployment_blocker"
        )
    )

    report = {
        "validation_type": (
            "POWER_BI_ARTIFACT_VALIDATION"
        ),
        "validation_status": (
            status
        ),
        "validation_method": (
            "DETERMINISTIC_ARTIFACT_AND_PLAN_VALIDATION"
        ),
        "rationale": (
            rationale
        ),
        "runtime_desktop_validation": {
            "automatically_verified": (
                False
            ),
            "note": (
                "This validator checks the "
                "generated PBIP source artifacts. "
                "Power BI Desktop open/refresh/"
                "render testing remains a "
                "separate runtime validation "
                "gate."
            ),
        },
        "summary": {
            "issue_count": len(
                issues
            ),
            "error_count": (
                severity_counts.get(
                    "ERROR",
                    0,
                )
            ),
            "warning_count": (
                severity_counts.get(
                    "WARNING",
                    0,
                )
            ),
            "info_count": (
                severity_counts.get(
                    "INFO",
                    0,
                )
            ),
            "deployment_blocker_count": (
                deployment_blockers
            ),
            "category_counts": dict(
                category_counts
            ),
            "page_count": len(
                report_info.get(
                    "pages",
                    [],
                )
            ),
            "visual_count": len(
                report_info.get(
                    "visuals",
                    [],
                )
            ),
            "semantic_table_count": len(
                semantic_info.get(
                    "tables",
                    {},
                )
            ),
            "measure_count": len(
                semantic_info.get(
                    "measures",
                    {},
                )
            ),
            "relationship_count": (
                relationship_info.get(
                    "relationship_count",
                    0,
                )
            ),
        },
        "coverage": (
            coverage
        ),
        "source_validation": (
            source
        ),
        "review_output_validation": (
            review_outputs
        ),
        "issues": (
            issues
        ),
        "validation_rules": {
            "pbip_structure_checked": (
                True
            ),
            "report_semantic_reference_checked": (
                True
            ),
            "page_and_visual_json_checked": (
                True
            ),
            "tmdl_tables_checked": (
                True
            ),
            "relationship_endpoints_checked": (
                True
            ),
            "plan_coverage_checked": (
                True
            ),
            "source_manifest_checked": (
                True
            ),
            "review_outputs_checked": (
                True
            ),
            "business_semantic_equivalence_not_assumed": (
                True
            ),
        },
    }

    output_path = (
        root
        / "validation"
        / "artifact_validation.json"
    )

    write_json(
        output_path,
        report,
    )

    report[
        "validation_report_path"
    ] = str(
        output_path
    )

    return report


def print_report(
    report: dict[str, Any],
) -> None:
    summary = (
        report.get(
            "summary",
            {},
        )
        or {}
    )

    print()
    print(
        "ARTIFACT VALIDATOR"
    )

    print(
        "Status         :",
        report.get(
            "validation_status"
        ),
    )

    print(
        "Errors         :",
        summary.get(
            "error_count",
            0,
        ),
    )

    print(
        "Warnings       :",
        summary.get(
            "warning_count",
            0,
        ),
    )

    print(
        "Review flags   :",
        summary.get(
            "deployment_blocker_count",
            0,
        ),
    )

    print(
        "Pages          :",
        summary.get(
            "page_count",
            0,
        ),
    )

    print(
        "Visuals        :",
        summary.get(
            "visual_count",
            0,
        ),
    )

    print(
        "Tables         :",
        summary.get(
            "semantic_table_count",
            0,
        ),
    )

    print(
        "Measures       :",
        summary.get(
            "measure_count",
            0,
        ),
    )

    print(
        "Relationships  :",
        summary.get(
            "relationship_count",
            0,
        ),
    )

    print(
        "Report         :",
        report.get(
            "validation_report_path"
        ),
    )


def main() -> None:
    if len(sys.argv) != 2:
        print(
            "Usage: python "
            "src/artifact_validator.py "
            "<workbook-output-folder>"
        )

        raise SystemExit(1)

    report = validate_artifact(
        sys.argv[1]
    )

    print_report(
        report
    )


if __name__ == "__main__":
    main()