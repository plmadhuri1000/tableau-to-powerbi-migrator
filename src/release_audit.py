"""Generic, read-only post-migration release evidence audit.

Does not invent Desktop or Tableau verification. Runs against any timestamped
output folder and records source worksheet conservation and independent gates.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def audit(workbook: Path) -> dict[str, Any]:
    plan = read_json(workbook / "planning" / "visual_plan.json")
    artifact = read_json(workbook / "powerbi_artifact" / "artifact_manifest.json")
    validation = read_json(workbook / "validation" / "artifact_validation.json")
    parity = read_json(workbook / "validation" / "numerical_parity.json")
    summary = artifact.get("summary") or {}
    visuals = plan.get("visuals") or []
    source_keys = [str(v.get("visual_key") or "").strip() for v in visuals if isinstance(v, dict)]
    keys = set(source_keys)
    generated = set(summary.get("worksheet_visual_keys_generated") or [])
    preview = set(summary.get("worksheet_visual_preview_keys") or [])
    suppressed = set(summary.get("worksheet_visual_keys_suppressed") or [])
    overlapping = sorted((generated & preview) | (generated & suppressed) | (preview & suppressed))
    missing = sorted(keys - generated - preview - suppressed)
    extra = sorted((generated | preview | suppressed) - keys)
    counts = Counter(source_keys)
    duplicate = sorted(key for key, count in counts.items() if count > 1)
    absent = not plan or not artifact or not validation or not parity
    visual_gate = "PASS" if not (absent or overlapping or missing or extra or duplicate or "" in keys) else "FAIL"
    validation_status = validation.get("validation_status", "NOT_ASSESSED")
    parity_summary = parity.get("summary") or {}
    runtime = parity_summary.get("runtime_checked") is True
    runtime_gate = "EVIDENCE_PRESENT_REVIEW_REQUIRED" if runtime else "NOT_VERIFIED"
    # A successful static audit is never a license to claim Desktop fidelity.
    eligible = (visual_gate == "PASS" and validation_status == "PASS"
                and parity_summary.get("calculation_mismatches", 0) == 0
                and runtime)
    return {
        "workbook": workbook.name,
        "status": "RUNTIME_REVIEW_REQUIRED" if eligible else "NOT_RELEASE_VERIFIED",
        "visual_conservation": {
            "status": visual_gate, "source": len(source_keys),
            "generated": len(generated), "preview_only": len(preview),
            "suppressed": len(suppressed), "missing": missing,
            "unrecognized": extra, "overlap": overlapping, "duplicates": duplicate,
        },
        "artifact_static_validation": validation_status,
        "numerical_parity_status": parity_summary.get("status", "NOT_ASSESSED"),
        "runtime_evidence": runtime_gate,
        "desktop_open_refresh_render": "NOT_VERIFIED_BY_THIS_TOOL",
        "note": "A passed conservation check proves classification coverage, not that visuals render or match Tableau.",
    }


def write_report(workbook: Path) -> dict[str, Any]:
    report = audit(workbook)
    folder = workbook / "documentation"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "release_audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    v = report["visual_conservation"]
    content = [f"# Migration evidence audit — {workbook.name}", "",
               f"Overall: **{report['status']}**", "",
               f"Worksheet identities: {v['source']} source, {v['generated']} generated, "
               f"{v['preview_only']} preview-only, {v['suppressed']} suppressed.",
               f"Worksheet classification gate: **{v['status']}**", "",
               f"Artifact static validation: **{report['artifact_static_validation']}**",
               f"Numerical parity status: **{report['numerical_parity_status']}**",
               f"Runtime evidence: **{report['runtime_evidence']}**",
               "Desktop open/refresh/render: **NOT VERIFIED HERE**", "",
               report["note"], ""]
    for field in ("missing", "unrecognized", "overlap", "duplicates"):
        if v[field]:
            content.append(f"- {field}: {', '.join(v[field])}")
    (folder / "release_audit.md").write_text("\n".join(content), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only migration release evidence audit")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--workbook", type=Path)
    group.add_argument("--run", type=Path)
    args = parser.parse_args()
    if args.workbook:
        workbooks = [args.workbook]
    else:
        from run_paths import workbook_dirs
        workbooks = workbook_dirs(args.run)
    if not workbooks:
        parser.error("No workbook folders found")
    reports = [write_report(folder) for folder in workbooks]
    for report in reports:
        print(f"{report['workbook']}: {report['status']} "
              f"(visual conservation: {report['visual_conservation']['status']})")
    return 1 if any(r["visual_conservation"]["status"] != "PASS" for r in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main())
