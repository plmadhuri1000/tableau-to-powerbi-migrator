"""Record developer sign-offs and re-evaluate the tiered deployment gate.

Examples
--------
    python src/review_signoff.py --list
    python src/review_signoff.py --workbook <workbook> --issue DAX_SEMANTIC_REVIEW \
        --by "A. Developer" --note "Validated all 21 measures against Tableau on the dashboard"

``--run`` defaults to the newest run in output/.  A sign-off needs an accountable
name and a note; the item stays visible in the developer review but stops gating.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import sys
from pathlib import Path
from typing import Any

import review_gate
from run_paths import resolve_workbook_dir


def _load(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def _atomic_text(path: Path, content: str) -> None:
    """Replace sign-off outputs without exposing partially written files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temp_name = handle.name
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def regenerate_gate_outputs(workbook_dir: str | Path) -> dict[str, Any]:
    """Recompute tiers/gate from the documentation manifest and rewrite outputs."""

    workbook_dir = Path(workbook_dir)
    manifest_path = workbook_dir / "documentation" / "documentation_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing {manifest_path}; run the pipeline through Stage 19 first.")
    manifest = _load(manifest_path)
    gate = review_gate.refresh_manifest_gate(manifest, workbook_root=workbook_dir)
    _atomic_text(manifest_path, json.dumps(manifest, indent=2))

    # Re-render the developer review so signed-off items show correctly.  This is
    # best-effort: the gate in the manifest is authoritative either way.
    try:
        from documentation_agent import render_developer_review

        # Always write inside this workbook folder: the manifest stores absolute
        # paths from the machine that ran the pipeline, which may not exist here.
        review_path = workbook_dir / "documentation" / "powerbi_developer_review.md"
        text = render_developer_review(
            str(manifest.get("workbook_name") or workbook_dir.name),
            str(manifest.get("readiness") or "UNKNOWN"),
            manifest.get("review_items", []),
            manifest.get("narrative") or {},
        )
        _atomic_text(review_path, text)
    except Exception as exc:  # pragma: no cover - cosmetic regeneration only
        print(f"Note: developer review markdown was not regenerated ({exc}).")
    return gate


def print_items(manifest: dict[str, Any]) -> None:
    gate = manifest.get("deployment_gate", {})
    print(f"Deployment gate: {gate.get('status')}")
    print(
        f"  blockers={gate.get('blocker_count')}  must_review={gate.get('must_review_count')}  "
        f"checklist={gate.get('checklist_count')}  signed_off={gate.get('signed_off_count')}"
    )
    print()
    print(f"{'ISSUE ID':32} {'TIER':12} {'SIGNED':7} TITLE")
    for item in manifest.get("review_items", []):
        print(
            f"{str(item.get('issue_id') or item.get('code')):32} "
            f"{str(item.get('tier')):12} "
            f"{'yes' if item.get('signed_off') else 'no':7} "
            f"{item.get('title')}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sign off review items and re-evaluate the deployment gate")
    parser.add_argument("--run", help="run folder (default: newest in output/)")
    parser.add_argument("--workbook", help="workbook folder name inside the run")
    parser.add_argument("--list", action="store_true", help="list review items and the gate")
    parser.add_argument("--issue", help="issue_id to sign off (see --list)")
    parser.add_argument("--by", dest="signed_by", help="your name")
    parser.add_argument("--note", help="why this is acceptable / what you validated")
    args = parser.parse_args(argv)

    if not args.run:
        parser.error("--run is required: name the run folder to sign off in (earlier runs are not used)")
    run_dir = Path(args.run)
    workbook_dir = resolve_workbook_dir(run_dir, args.workbook)

    if args.issue:
        if not args.signed_by or not args.note:
            parser.error("--issue requires --by and --note")
        review_gate.add_signoff(
            workbook_dir, issue_id=args.issue, signed_off_by=args.signed_by, note=args.note
        )
        regenerate_gate_outputs(workbook_dir)
        print(f"Signed off {args.issue} for {workbook_dir.name}.")
    else:
        regenerate_gate_outputs(workbook_dir)

    manifest = _load(workbook_dir / "documentation" / "documentation_manifest.json")
    print_items(manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
