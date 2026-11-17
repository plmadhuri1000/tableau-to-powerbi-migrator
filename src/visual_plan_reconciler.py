"""Standalone maintenance utility (not one of the 20 pipeline stages).

Re-evaluates worksheet visual statuses in ``planning/visual_plan.json`` of the newest run
folder, in place.
"""

import json
import os
import tempfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_ROOT = PROJECT_ROOT / "output"


def load_json(path):
    with path.open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def save_json(path, data):
    """Write a replacement only when it is complete; retain the old file on errors."""
    path = Path(path)
    serialized = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(serialized)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def get_latest_run_folder():
    run_folders = sorted(
        [
            path
            for path in OUTPUT_ROOT.iterdir()
            if path.is_dir()
        ],
        key=lambda path: path.name,
        reverse=True,
    )

    if not run_folders:
        raise FileNotFoundError(
            "No output run folders were found."
        )

    return run_folders[0]


def reconcile_visual(
    visual,
):
    ai_status = visual.get(
        "ai_status"
    )

    status = visual.get(
        "status"
    )

    reasons = visual.get("review_reasons", [])
    if not isinstance(reasons, list):
        return False
    review_reasons = list(reasons)

    # AI may recommend reviewing an unsupported visual, but must never
    # override *any* deterministic unsupported finding.  Restrict the
    # downgrade to the absence of substantive blocking reasons.
    blocking_reasons = [
        str(reason) for reason in review_reasons
        if str(reason) and str(reason) !=
        "AI_UNSUPPORTED_REQUIRES_DETERMINISTIC_CONFIRMATION"
    ]
    deterministic_unsupported = bool(blocking_reasons)

    if (
        status == "UNSUPPORTED"
        and ai_status == "UNSUPPORTED"
        and not deterministic_unsupported
    ):
        visual[
            "status"
        ] = "REVIEW_REQUIRED"

        marker = (
            "AI_UNSUPPORTED_REQUIRES_"
            "DETERMINISTIC_CONFIRMATION"
        )

        if marker not in review_reasons:
            review_reasons.append(
                marker
            )

        visual[
            "review_reasons"
        ] = review_reasons

        return True

    return False


def build_visual_status_lookup(
    visuals,
):
    lookup = {}
    duplicates = set()
    for visual in visuals:
        if not isinstance(visual, dict):
            continue
        key = visual.get("visual_key")
        if not isinstance(key, str) or not key.strip():
            continue
        if key in lookup:
            duplicates.add(key)
        lookup[key] = visual.get("status")
    # A duplicated key is ambiguous, never propagate its arbitrary last status.
    for key in duplicates:
        lookup[key] = "REVIEW_REQUIRED"
    return lookup


def reconcile_dashboards(
    dashboards,
    visual_status_lookup,
):
    for dashboard in dashboards:
        dashboard_visuals = dashboard.get(
            "visuals",
            [],
        )

        for dashboard_visual in dashboard_visuals:
            visual_key = (
                dashboard_visual.get(
                    "visual_key"
                )
            )

            if (
                visual_key
                in visual_status_lookup
            ):
                dashboard_visual[
                    "status"
                ] = visual_status_lookup[
                    visual_key
                ]

        statuses = [
            visual.get(
                "status"
            )
            for visual in dashboard_visuals
        ]

        if "UNSUPPORTED" in statuses:
            dashboard[
                "status"
            ] = "REVIEW_REQUIRED"

        elif (
            "REVIEW_REQUIRED"
            in statuses
        ):
            dashboard[
                "status"
            ] = "REVIEW_REQUIRED"

        elif statuses:
            dashboard[
                "status"
            ] = "PLANNED"


def calculate_summary(
    visuals,
    dashboards,
    existing_summary,
):
    planned = sum(
        1
        for visual in visuals
        if visual.get(
            "status"
        ) == "PLANNED"
    )

    review_required = sum(
        1
        for visual in visuals
        if visual.get(
            "status"
        ) == "REVIEW_REQUIRED"
    )

    unsupported = sum(
        1
        for visual in visuals
        if visual.get(
            "status"
        ) == "UNSUPPORTED"
    )

    review_dashboards = sum(
        1
        for dashboard in dashboards
        if dashboard.get(
            "status"
        ) == "REVIEW_REQUIRED"
    )

    summary = dict(
        existing_summary
        or {}
    )

    summary[
        "worksheet_count"
    ] = len(
        visuals
    )

    summary[
        "planned_visual_count"
    ] = planned

    summary[
        "review_required_visual_count"
    ] = review_required

    summary[
        "unsupported_visual_count"
    ] = unsupported

    summary[
        "dashboard_count"
    ] = len(
        dashboards
    )

    summary[
        "review_required_dashboard_count"
    ] = review_dashboards

    return summary


def reconcile_workbook(
    workbook,
):
    visuals = workbook.get(
        "visuals",
        [],
    )

    dashboards = workbook.get(
        "dashboards",
        [],
    )

    changed = 0

    for visual in visuals:
        if reconcile_visual(
            visual
        ):
            changed += 1

    visual_status_lookup = (
        build_visual_status_lookup(
            visuals
        )
    )

    reconcile_dashboards(
        dashboards,
        visual_status_lookup,
    )

    workbook[
        "summary"
    ] = calculate_summary(
        visuals,
        dashboards,
        workbook.get(
            "summary",
            {},
        ),
    )

    return changed


def reconcile_plan(
    visual_plan,
):
    total_changed = 0

    for workbook in visual_plan.get(
        "workbooks",
        [],
    ):
        total_changed += (
            reconcile_workbook(
                workbook
            )
        )

    all_visuals = []
    all_dashboards = []

    for workbook in visual_plan.get(
        "workbooks",
        [],
    ):
        all_visuals.extend(
            workbook.get(
                "visuals",
                [],
            )
        )

        all_dashboards.extend(
            workbook.get(
                "dashboards",
                [],
            )
        )

    visual_plan[
        "summary"
    ] = calculate_summary(
        all_visuals,
        all_dashboards,
        visual_plan.get(
            "summary",
            {},
        ),
    )

    return total_changed


def main():
    import sys

    if len(sys.argv) < 2:
        raise SystemExit("usage: visual_plan_reconciler.py <run folder>  (earlier runs are not used)")
    run_folder = Path(sys.argv[1])
    if not run_folder.is_dir():
        raise SystemExit(f"Run folder does not exist: {run_folder}")

    workbook_folders = [
        path
        for path in run_folder.iterdir()
        if path.is_dir()
    ]

    print("=" * 72)
    print(
        "VISUAL PLAN RECONCILIATION"
    )
    print("=" * 72)
    print(
        f"Run folder       : {run_folder}"
    )

    processed = 0

    for workbook_folder in workbook_folders:
        visual_plan_path = (
            workbook_folder
            / "planning"
            / "visual_plan.json"
        )

        if not visual_plan_path.exists():
            continue

        visual_plan = load_json(
            visual_plan_path
        )

        changed = reconcile_plan(
            visual_plan
        )

        save_json(
            visual_plan_path,
            visual_plan,
        )

        summary = visual_plan.get(
            "summary",
            {},
        )

        print()
        print(
            f"Workbook         : "
            f"{workbook_folder.name}"
        )
        print(
            f"Statuses changed : {changed}"
        )
        print(
            "Visuals planned  : "
            f"{summary.get(
                'planned_visual_count',
                0,
            )}"
        )
        print(
            "Review required  : "
            f"{summary.get(
                'review_required_visual_count',
                0,
            )}"
        )
        print(
            "Unsupported      : "
            f"{summary.get(
                'unsupported_visual_count',
                0,
            )}"
        )
        print(
            f"Output           : "
            f"{visual_plan_path}"
        )

        processed += 1

    print()
    print("=" * 72)
    print(
        "RECONCILIATION COMPLETE"
    )
    print("=" * 72)
    print(
        f"Processed        : {processed}"
    )


if __name__ == "__main__":
    main()