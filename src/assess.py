"""Pre-migration portfolio assessment (no AI, no Power BI generation).

Runs only the deterministic early stages (discovery, metadata, canonical model,
graph, complexity) over every workbook in a folder and writes a triage report:
which workbooks to migrate with automation, which need review, which are
redesign candidates, and which look like retirement candidates.

The retirement flag is a heuristic from workbook content only (no dashboards).
Real usage data lives on Tableau Server / Cloud and is NOT in the file: confirm
before retiring anything.

Usage
-----
    python src/assess.py                      # all workbooks in input/
    python src/assess.py --input D:\\workbooks
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from run_paths import OUTPUT_DIR, PROJECT_ROOT

MANY_FILTERS = 15
MANY_DATA_SOURCES = 3
CSV_FIELDS = [
    "workbook", "status", "size_kb", "worksheets", "dashboards", "data_sources", "physical_tables",
    "relationships", "calculations", "lod", "table_calcs", "parameters", "filters",
    "complexity", "score", "recommendation", "flags",
]


def recommend(row: dict[str, Any]) -> tuple[str, list[str]]:
    flags: list[str] = []
    if row["lod"]:
        flags.append(f"LOD x{row['lod']}")
    if row["table_calcs"]:
        flags.append(f"table calcs x{row['table_calcs']}")
    if row["parameters"]:
        flags.append(f"parameters x{row['parameters']}")
    if row["filters"] >= MANY_FILTERS:
        flags.append(f"many filters ({row['filters']})")
    if row["data_sources"] >= MANY_DATA_SOURCES:
        flags.append(f"{row['data_sources']} data sources")
    flags.append("security not assessable from workbook metadata")

    if row["dashboards"] == 0 and row["worksheets"] <= 1:
        # Retirement remains a candidate only; server-side usage is unknown.
        return "RETIREMENT_CANDIDATE_VERIFY_USAGE", flags
    classification = row["complexity"]
    if classification == "GREEN":
        return "MIGRATE_AUTOMATED", flags
    if classification == "AMBER":
        return "MIGRATE_WITH_REVIEW", flags
    if classification == "RED":
        return "REDESIGN_OR_PHASED_MANUAL_HEAVY", flags
    return "UNCLASSIFIED", flags


def assess_workbook(path: Path) -> dict[str, Any]:
    from canonical_model_builder import build_canonical_model
    from canonical_validator import validate_canonical_model
    from complexity_assessment import assess_complexity
    from discovery import discover_file
    from knowledge_graph_builder import build_knowledge_graph
    from metadata_extractor import extract

    discover_file(path)
    metadata = extract(path)
    canonical = build_canonical_model(metadata)
    validate_canonical_model(metadata, canonical)
    graph = build_knowledge_graph(canonical)
    complexity = assess_complexity(canonical, graph)
    workbook = (complexity.get("workbooks") or [{}])[0]
    scores = workbook.get("scores") or {}
    data_model = scores.get("data_model") or {}
    calcs = scores.get("calculations") or {}
    visuals = scores.get("visuals") or {}
    inter = scores.get("interactions") or {}

    row = {
        "workbook": path.stem,
        "status": "ASSESSED",
        "size_kb": round(path.stat().st_size / 1024),
        "worksheets": int(visuals.get("worksheet_count", 0) or 0),
        "dashboards": int(visuals.get("dashboard_count", 0) or 0),
        "data_sources": int(data_model.get("data_source_count", 0) or 0),
        "physical_tables": int(data_model.get("physical_object_count", 0) or 0),
        "relationships": int(data_model.get("source_relationship_count", 0) or 0),
        "calculations": int(calcs.get("calculation_count", 0) or 0),
        "lod": int(calcs.get("lod_count", 0) or 0),
        "table_calcs": int(calcs.get("table_calculation_count", 0) or 0),
        "parameters": int(inter.get("parameter_count", 0) or 0),
        "filters": int(inter.get("filter_count", 0) or 0),
        "complexity": workbook.get("classification"),
        "score": workbook.get("overall_score"),
    }
    row["recommendation"], flags = recommend(row)
    row["flags"] = "; ".join(flags)
    return row


def assess_folder(input_dir: Path) -> list[dict[str, Any]]:
    files = sorted(p for p in input_dir.iterdir() if p.is_file() and p.suffix.lower() in {".twb", ".twbx"})
    rows: list[dict[str, Any]] = []
    for path in files:
        try:
            rows.append(assess_workbook(path))
        except Exception as exc:  # one bad workbook must not stop the portfolio scan
            rows.append(
                {
                    "workbook": path.stem, "status": f"ERROR: {type(exc).__name__}: {exc}"[:200],
                    "size_kb": round(path.stat().st_size / 1024), "recommendation": "MANUAL_INVESTIGATION",
                    "flags": "assessment failed",
                }
            )
    return rows


def render_markdown(rows: list[dict[str, Any]], input_dir: Path) -> str:
    lines = [
        "# Tableau portfolio assessment",
        "",
        f"Input: `{input_dir}` - {len(rows)} workbook(s). No AI was used; counts are deterministic.",
        "",
        "| Workbook | Complexity | Sheets | Dashboards | Calcs | LOD | Table calcs | Params | Filters | Recommendation |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['workbook']} | {r.get('complexity', '-')} | {r.get('worksheets', '-')} | "
            f"{r.get('dashboards', '-')} | {r.get('calculations', '-')} | {r.get('lod', '-')} | "
            f"{r.get('table_calcs', '-')} | {r.get('parameters', '-')} | {r.get('filters', '-')} | "
            f"{r['recommendation']} |"
        )
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["recommendation"]] = counts.get(r["recommendation"], 0) + 1
    lines += ["", "## Summary", ""]
    for key, value in sorted(counts.items()):
        lines.append(f"- {key}: {value}")
    lines += [
        "",
        "## Notes",
        "",
        "- Complexity classes come from the POC heuristic in complexity_assessment.py; calibrate the "
        "thresholds against real effort before quoting them as estimates.",
        "- Security (RLS, user filters, Server permissions) cannot be assessed from the workbook file; "
        "confirm with each business owner.",
        "- RETIREMENT_CANDIDATE_VERIFY_USAGE only means the file has no dashboard; check Tableau "
        "Server usage statistics before retiring.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-migration Tableau portfolio assessment")
    parser.add_argument("--input", default=str(PROJECT_ROOT / "input"), help="folder of .twb/.twbx files")
    args = parser.parse_args(argv)

    input_dir = Path(args.input)
    if not input_dir.is_dir():
        print(f"Input folder not found: {input_dir}")
        return 2
    rows = assess_folder(input_dir)
    out = OUTPUT_DIR / f"assessment_{datetime.now():%Y%m%d_%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "portfolio_assessment.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    with (out / "portfolio_assessment.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    text = render_markdown(rows, input_dir)
    (out / "portfolio_assessment.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
