"""Accelerator scoreboard: the same KPIs on every run, comparable across runs.

Reads only artifacts already written by the pipeline (no AI, no recomputation of
migration logic) and writes ``scoreboard.json`` / ``scoreboard.md`` into the run
folder plus an append-only ``output/scoreboard_history.csv``.

KPI definitions (all percentages are of a stated denominator)
------------------------------------------------------------
auto_dax_pct          calculations whose DAX was generated with no review flag
                      / all Tableau calculations
auto_visual_pct       worksheets planned as Power BI visuals with no review flag
                      / all worksheets
verified_calc_pct     calculations numerically verified (static match that is not
                      review-gated, OR runtime match) / all Tableau calculations
runtime_verified      calculations matched against real Power BI execution
mismatches            numerical mismatches (data, static or runtime)
gate                  BLOCKED / REVIEW_PENDING / CLEAR_FOR_RUNTIME_VALIDATION plus
                      open blocker / must-review / checklist counts

Usage
-----
    python src/scoreboard.py                       # newest run
    python src/scoreboard.py --run output/<ts>
    python src/scoreboard.py --compare older/scoreboard.json   # exit 1 on regression
    python src/scoreboard.py --effort effort_log.csv           # add manual-vs-accelerator hours
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from run_paths import workbook_dirs

GATE_RANK = {"BLOCKED": 2, "REVIEW_PENDING": 1, "CLEAR_FOR_RUNTIME_VALIDATION": 0}
REGRESSION_TOLERANCE_PCT = 0.5
HISTORY_FIELDS = [
    "run_id", "workbook", "complexity", "calculations", "auto_dax_pct", "auto_visual_pct",
    "verified_calc_pct", "runtime_verified", "mismatches", "gate", "blockers", "must_review",
    "checklist", "signed_off",
]


def _load(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def _pct(numerator: int | float, denominator: int | float) -> float | None:
    if not denominator:
        return None
    return round(100.0 * numerator / denominator, 1)


def _first_workbook(payload: dict[str, Any]) -> dict[str, Any]:
    workbooks = payload.get("workbooks") or []
    return workbooks[0] if workbooks else {}


def workbook_scores(workbook_dir: Path) -> dict[str, Any]:
    complexity = _first_workbook(_load(workbook_dir / "assessment" / "complexity.json"))
    dax = _load(workbook_dir / "generation" / "dax_plan.json").get("summary") or {}
    visual = _load(workbook_dir / "planning" / "visual_plan.json").get("summary") or {}
    parity = _load(workbook_dir / "validation" / "numerical_parity.json")
    artifact = _load(workbook_dir / "validation" / "artifact_validation.json").get("summary") or {}
    final_manifest = _load(workbook_dir / "powerbi_artifact" / "artifact_manifest.json").get("summary") or {}
    docs = _load(workbook_dir / "documentation" / "documentation_manifest.json")
    gate = docs.get("deployment_gate") or {}
    sanitization = (
        _load(workbook_dir / "generation" / "runtime_safe_artifact_review.json").get("visual_runtime_sanitization") or {}
    )
    bindings_removed = len(sanitization.get("calculation_bindings_removed") or []) + len(
        sanitization.get("field_bindings_removed") or []
    )

    # Early-stage failures have no visual or DAX plan. The source inventory
    # remains authoritative for the denominator; never report 0/0 or 0%.
    metadata = _load(workbook_dir / "metadata" / "metadata.json")
    discovery = _load(workbook_dir / "metadata" / "discovery.json")
    source_workbooks = metadata.get("workbooks") or discovery.get("workbooks") or []
    discovered_worksheets = sum(len(w.get("worksheets") or []) for w in source_workbooks)
    discovered_calculations = sum(
        len(ds.get("calculated_fields") or [])
        for w in source_workbooks for ds in (w.get("data_sources") or [])
    )
    source_manifest = _load(workbook_dir / "materialized_source" / "source_manifest.json")
    source_status = source_manifest.get("generation_status")
    artifact_exists = (workbook_dir / "powerbi_artifact" / "artifact_manifest.json").exists()
    incomplete_reason = None
    if not artifact_exists:
        if source_status == "REVIEW_REQUIRED":
            items = source_manifest.get("review_items") or []
            incomplete_reason = ", ".join(str(item.get("code")) for item in items if item.get("code")) or "SOURCE_REVIEW_REQUIRED"
        elif not (workbook_dir / "planning" / "visual_plan.json").exists():
            incomplete_reason = "VISUAL_PLAN_NOT_GENERATED"
        else:
            incomplete_reason = "ARTIFACT_NOT_GENERATED"

    calc_total = int(dax.get("calculation_count", 0) or 0)
    dax_generated = int(dax.get("generated_count", 0) or 0)
    visual_total = int(visual.get("worksheet_count", 0) or discovered_worksheets)
    visual_planned = int(visual.get("planned_visual_count", 0) or 0)
    visual_review = int(visual.get("review_required_count", 0) or 0)

    verified: set[str] = set()
    runtime_verified: set[str] = set()
    for check in parity.get("calculation_checks", []):
        if check.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"}:
            verified.add(str(check.get("target_name")))
    runtime = parity.get("power_bi_runtime_validation") or {}
    for check in runtime.get("checks", []):
        if check.get("status") in {"MATCH", "MATCH_WITH_ROUNDING"}:
            runtime_verified.add(str(check.get("target_name")))
    verified |= runtime_verified
    psum = parity.get("summary") or {}

    return {
        "workbook": workbook_dir.name,
        "complexity": complexity.get("classification"),
        "complexity_score": complexity.get("overall_score"),
        "readiness": docs.get("readiness"),
        "calculations": calc_total,
        "dax_generated": dax_generated,
        "dax_review_required": int(dax.get("review_required_count", 0) or 0),
        "auto_dax_pct": _pct(dax_generated, calc_total),
        "worksheets": visual_total,
        "artifact_generated": artifact_exists,
        "incomplete_reason": incomplete_reason,
        "source_calculations_discovered": discovered_calculations,
        "visuals_planned": visual_planned,
        "visuals_generated_final": int(final_manifest.get("worksheet_visuals_generated", 0) or 0),
        "visual_previews_final": int(final_manifest.get("worksheet_visual_previews_generated", 0) or 0),
        "visuals_suppressed_final": int(final_manifest.get("worksheet_visuals_suppressed", 0) or 0),
        "visuals_review_required": visual_review,
        "auto_visual_pct": _pct(max(visual_planned - visual_review, 0), visual_total),
        "visual_bindings_removed": bindings_removed,
        "visuals_sanitized": len(sanitization.get("visuals_sanitized") or []),
        "calculations_verified": len(verified),
        "verified_calc_pct": _pct(len(verified), calc_total),
        "runtime_verified": len(runtime_verified),
        "runtime_checked": bool(psum.get("runtime_checked")),
        "parity_status": psum.get("status"),
        "mismatches": int(psum.get("total_mismatch_count", 0) or 0),
        "artifact": {
            "pages": artifact.get("page_count"),
            "visuals": artifact.get("visual_count"),
            "tables": artifact.get("table_count"),
            "measures": artifact.get("measure_count"),
            "relationships": artifact.get("relationship_count"),
            "errors": artifact.get("error_count"),
        },
        "gate": gate.get("status") or "UNKNOWN",
        "blockers": gate.get("blocker_count"),
        "must_review": gate.get("must_review_count"),
        "checklist": gate.get("checklist_count"),
        "signed_off": gate.get("signed_off_count"),
        "blocker_issue_ids": gate.get("blocker_issue_ids", []),
        "must_review_issue_ids": gate.get("must_review_issue_ids", []),
    }


def effort_summary(path: Path) -> dict[str, Any]:
    """Columns: workbook, method (manual|accelerator), hours, notes."""

    totals: dict[str, dict[str, float]] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            name = (row.get("workbook") or "").strip()
            method = (row.get("method") or "").strip().lower()
            try:
                hours = float(row.get("hours") or "")
            except ValueError:
                continue
            if name and method in {"manual", "accelerator"}:
                totals.setdefault(name, {"manual": 0.0, "accelerator": 0.0})[method] += hours
    rows = []
    for name, t in sorted(totals.items()):
        if t["manual"] > 0 and t["accelerator"] > 0:
            rows.append(
                {
                    "workbook": name,
                    "manual_hours": t["manual"],
                    "accelerator_hours": t["accelerator"],
                    "hours_saved": round(t["manual"] - t["accelerator"], 2),
                    "saved_pct": _pct(t["manual"] - t["accelerator"], t["manual"]),
                }
            )
    return {"workbooks": rows}


def build_scoreboard(run_dir: str | Path, effort_path: str | Path | None = None) -> dict[str, Any]:
    run_dir = Path(run_dir)
    rows = [workbook_scores(d) for d in workbook_dirs(run_dir)]
    manifest = _load(run_dir / "run_manifest.json")
    ai = manifest.get("ai") or manifest.get("ai_summary") or {}
    board: dict[str, Any] = {
        "schema_version": "1.0",
        "run_id": run_dir.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workbook_count": len(rows),
        "workbooks": rows,
        "ai": ai,
        "totals": {
            "calculations": sum(r["calculations"] for r in rows),
            "calculations_verified": sum(r["calculations_verified"] for r in rows),
            "runtime_verified": sum(r["runtime_verified"] for r in rows),
            "mismatches": sum(r["mismatches"] for r in rows),
            "dax_generated": sum(r["dax_generated"] for r in rows),
        },
    }
    t = board["totals"]
    t["auto_dax_pct"] = _pct(t["dax_generated"], t["calculations"])
    t["verified_calc_pct"] = _pct(t["calculations_verified"], t["calculations"])
    board["blocking"] = blocking_patterns(run_dir)
    if effort_path and Path(effort_path).exists():
        board["effort"] = effort_summary(Path(effort_path))
    return board


def _fmt(value: Any, suffix: str = "") -> str:
    return "-" if value is None else f"{value}{suffix}"


def blocking_patterns(run_dir: str | Path) -> dict[str, Any]:
    """Count not-converted calculations by pattern across every workbook in the run.

    Uses the same per-calculation data as the migration summary, so the
    breakdown matches what the workbook documentation reports.
    """
    from migration_summary import build_summary_data, workbook_dirs

    counts: dict[str, int] = {}
    total = 0
    failed: list[str] = []
    for folder in workbook_dirs(run_dir):
        try:
            data = build_summary_data(folder)
        except Exception:
            failed.append(folder.name)
            continue
        for calc in data["migrated"]["calculations"]:
            if calc.get("status") != "Not converted":
                continue
            kind = str(calc.get("kind") or "UNKNOWN")
            counts[kind] = counts.get(kind, 0) + 1
            total += 1
    ordered = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
    return {"total": total, "by_kind": ordered, "unreadable_workbooks": failed}


def _headline(board: dict[str, Any]) -> list[str]:
    t = board["totals"]
    confirmed = f"{t['calculations_verified']} of {t['calculations']} calculations ({_fmt(t['verified_calc_pct'], '%')})"
    converted = (
        f"{t['dax_generated']} of {t['calculations']} calculations have DAX generated with no review flag "
        f"({_fmt(t['auto_dax_pct'], '%')})"
    )
    return [
        "## Headline",
        "",
        f"- **Confirmed to match Tableau:** {confirmed}. Runtime checks in Power BI: {t['runtime_verified']}.",
        f"- **Auto-generated DAX (not proven correct):** {converted}.",
        "",
    ]


def _blocking_section(blocking: dict[str, Any]) -> list[str]:
    if not blocking["total"]:
        return []
    lines = [
        "",
        "## What blocks conversion",
        "",
        f"{blocking['total']} calculations are marked not converted. Fixing the largest pattern first gives the most progress.",
        "",
        "| Pattern | Calculations not converted |",
        "|---|---:|",
    ]
    for kind, count in blocking["by_kind"].items():
        lines.append(f"| {kind} | {count} |")
    if blocking["unreadable_workbooks"]:
        lines += ["", "Not counted (could not be read): " + ", ".join(blocking["unreadable_workbooks"])]
    return lines + [""]


def render_markdown(board: dict[str, Any]) -> str:
    lines = [
        f"# Accelerator scoreboard - run {board['run_id']}",
        "",
        *_headline(board),
        "## Reading the Portfolio Results",
        "",
        "This scoreboard is generated from the workbooks present in this run; it does not assume",
        "a fixed workbook inventory or outcome. Counts reflect available evidence, not AI estimates.",
        "Generated worksheet coverage counts ordinary source-worksheet visuals, excluding",
        "review-only previews; totals cannot establish correct DAX, filters or layout on their own.",
        "Missing or failed workbook processing should be interpreted as incomplete, never as zero risk.",
        "",
        "## Workbook Outcomes",
        "",
        "| Workbook | Complexity | Calcs | Auto DAX | Generated worksheets | Review previews | Suppressed | Dropped bindings | Verified calcs | Runtime verified | Mismatches | Gate | Blockers / Must-review / Checklist | Outcome |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for r in board["workbooks"]:
        lines.append(
            f"| {r['workbook']} | {_fmt(r['complexity'])} | {r['calculations']} | "
            f"{_fmt(r['auto_dax_pct'], '%')} | {r.get('visuals_generated_final', 0)} / {r['worksheets']} | "
            f"{r.get('visual_previews_final', 0)} | {r.get('visuals_suppressed_final', 0)} | "
            f"{r['visual_bindings_removed']} | "
            f"{r['calculations_verified']} ({_fmt(r['verified_calc_pct'], '%')}) | "
            f"{r['runtime_verified']} | {r['mismatches']} | {r['gate']} | "
            f"{_fmt(r['blockers'])} / {_fmt(r['must_review'])} / {_fmt(r['checklist'])} | "
            f"{r.get('incomplete_reason') or 'ARTIFACT_GENERATED'} |"
        )
    t = board["totals"]
    lines += _blocking_section(board.get("blocking") or {"total": 0})
    lines += [
        f"**Portfolio:** {t['calculations']} calculations, {t['dax_generated']} auto-generated "
        f"({_fmt(t['auto_dax_pct'], '%')}), {t['calculations_verified']} numerically verified "
        f"({_fmt(t['verified_calc_pct'], '%')}), {t['runtime_verified']} verified against real Power BI "
        f"execution, {t['mismatches']} mismatches.",
        "",
        "Definitions: *Auto DAX* = generated with no review flag / all calculations. "
        "*Verified* = static match not review-gated, or runtime match, / all calculations. "
        "*Generated worksheets* counts normal materialized visuals (not runtime parity). "
        "*Review previews* are diagnostic and excluded from migration success. "
        "*Dropped bindings* counts fields/calculations "
        "removed from visuals because Power BI could not use them (for example text measures as "
        "chart values or colours): each one is a place the visual differs from Tableau. "
        "A verified match proves the grand-total context only. *Runtime verified* needs the "
        "runtime_parity.py harness; zero means Power BI execution has not been compared yet.",
    ]
    lines += [
        "",
        "## Verification and Release Interpretation",
        "",
        "1. Reconcile worksheet inventory with ordinary native visuals and separately count previews.",
        "2. Inspect dropped bindings and calculation blockers before relying on dashboard results.",
        "3. Compare numerical results in relevant filter contexts; a static match alone is limited evidence.",
        "4. Test the PBIP in Power BI Desktop before claiming runtime parity or deployment readiness.",
        "5. Record developer dispositions for blockers, must-review items and security findings.",
        "",
        "Figures under the optional effort section are estimates supplied to the scoreboard,",
        "not measured time savings unless an independent time study was performed.",
    ]
    if board.get("effort", {}).get("workbooks"):
        lines += ["", "## Effort (manual vs accelerator)", "",
                  "| Workbook | Manual h | Accelerator h | Saved h | Saved % |", "|---|---:|---:|---:|---:|"]
        for e in board["effort"]["workbooks"]:
            lines.append(
                f"| {e['workbook']} | {e['manual_hours']} | {e['accelerator_hours']} | "
                f"{e['hours_saved']} | {_fmt(e['saved_pct'], '%')} |"
            )
    return "\n".join(lines) + "\n"


def append_history(board: dict[str, Any], history_path: Path) -> None:
    existing: set[tuple[str, str]] = set()
    if history_path.exists():
        with history_path.open(newline="", encoding="utf-8") as handle:
            existing = {(r["run_id"], r["workbook"]) for r in csv.DictReader(handle)}
    new_file = not history_path.exists()
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HISTORY_FIELDS)
        if new_file:
            writer.writeheader()
        for r in board["workbooks"]:
            if (board["run_id"], r["workbook"]) in existing:
                continue
            writer.writerow({
                "run_id": board["run_id"], "workbook": r["workbook"], "complexity": r["complexity"],
                "calculations": r["calculations"], "auto_dax_pct": r["auto_dax_pct"],
                "auto_visual_pct": r["auto_visual_pct"], "verified_calc_pct": r["verified_calc_pct"],
                "runtime_verified": r["runtime_verified"], "mismatches": r["mismatches"], "gate": r["gate"],
                "blockers": r["blockers"], "must_review": r["must_review"], "checklist": r["checklist"],
                "signed_off": r["signed_off"],
            })


def compare(current: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Return human-readable regressions of ``current`` against ``baseline``."""

    base = {r["workbook"]: r for r in baseline.get("workbooks", [])}
    problems: list[str] = []
    for r in current.get("workbooks", []):
        b = base.get(r["workbook"])
        if not b:
            continue
        for key in ("auto_dax_pct", "auto_visual_pct", "verified_calc_pct"):
            if r[key] is not None and b.get(key) is not None and r[key] < b[key] - REGRESSION_TOLERANCE_PCT:
                problems.append(f"{r['workbook']}: {key} fell {b[key]} -> {r[key]}")
        if r["mismatches"] > b.get("mismatches", 0):
            problems.append(f"{r['workbook']}: mismatches rose {b.get('mismatches', 0)} -> {r['mismatches']}")
        if GATE_RANK.get(r["gate"], 0) > GATE_RANK.get(b.get("gate"), 0):
            problems.append(f"{r['workbook']}: gate worsened {b.get('gate')} -> {r['gate']}")
    return problems


def generate(run_dir: str | Path, effort_path: str | Path | None = None, keep_history: bool = False) -> dict[str, Any]:
    """Write this run's scoreboard.  Earlier runs are not read; history is written only on request."""

    run_dir = Path(run_dir)
    board = build_scoreboard(run_dir, effort_path)
    (run_dir / "scoreboard.json").write_text(json.dumps(board, indent=2), encoding="utf-8")
    (run_dir / "scoreboard.md").write_text(render_markdown(board), encoding="utf-8")
    if keep_history:
        append_history(board, run_dir.parent / "scoreboard_history.csv")
    return board


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the accelerator scoreboard for a run")
    parser.add_argument("--run", help="run folder (default: newest in output/)")
    parser.add_argument("--compare", help="baseline scoreboard.json; exit 1 on regression")
    parser.add_argument("--effort", help="effort_log.csv (workbook,method,hours,notes)")
    parser.add_argument("--history", action="store_true", help="also append this run to scoreboard_history.csv")
    args = parser.parse_args(argv)

    if not args.run:
        parser.error("--run is required: name the run folder to report on (earlier runs are not used)")
    run_dir = Path(args.run)
    board = generate(run_dir, args.effort, keep_history=args.history)
    print(render_markdown(board))
    print(f"Written: {run_dir / 'scoreboard.md'}")
    if args.compare:
        problems = compare(board, json.loads(Path(args.compare).read_text(encoding="utf-8")))
        if problems:
            print("\nREGRESSIONS:")
            for p in problems:
                print(f"  - {p}")
            return 1
        print("\nNo regressions against the baseline.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
