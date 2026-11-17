"""Tiered deployment gate shared by documentation, parity, sign-off and scoreboard.

Why this exists
---------------
Previously every review concern that was "important" became a binary
``deployment_blocker``.  In practice that meant every workbook ended BLOCKED,
including ones where the security scan simply found *no evidence* (which can
never be cleared by more evidence).  A gate that is always BLOCKED carries no
information.

Tiers
-----
BLOCKER
    Something is demonstrably wrong or high-risk and must be fixed or explicitly
    signed off before runtime validation: a numerical parity mismatch, artifact
    validation errors, a Tableau relationship missing from the model, or security review
    with *high-confidence* evidence.

MUST_REVIEW
    Tableau semantics are not proven equivalent in Power BI (review-gated DAX,
    visuals, relationship semantics, many-to-many relationships) or weaker security evidence exists (for
    example security-looking field names).  A developer must validate or sign
    off, but nothing is known to be wrong.

CHECKLIST
    Hygiene confirmations (for example "confirm with the business owner whether
    RLS is required" when the scan found no security evidence, layout fidelity,
    parameter behaviour).  Always listed, never gating.

Gate status
-----------
BLOCKED         at least one open BLOCKER
REVIEW_PENDING  no open BLOCKER, at least one open MUST_REVIEW
CLEAR_FOR_RUNTIME_VALIDATION
                nothing open in BLOCKER / MUST_REVIEW (checklist may remain)

Sign-offs
---------
A developer records a sign-off per ``issue_id`` in
``<workbook>/review/review_signoff.json`` (see ``review_signoff.py``).  A signed
off item stays visible but no longer gates.  Sign-offs require a name and a note.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TIER_BLOCKER = "BLOCKER"
TIER_MUST_REVIEW = "MUST_REVIEW"
TIER_CHECKLIST = "CHECKLIST"

GATE_BLOCKED = "BLOCKED"
GATE_REVIEW_PENDING = "REVIEW_PENDING"
GATE_CLEAR = "CLEAR_FOR_RUNTIME_VALIDATION"

ALWAYS_BLOCKER_ISSUES = frozenset(
    {
        "NUMERICAL_PARITY_MISMATCH",
        "ARTIFACT_VALIDATION_ERRORS",
        "RELATIONSHIP_NOT_MIGRATED",
    }
)

# Unproven calculation / visual semantics always need a developer decision, whether
# or not an upstream stage happened to raise a blocker flag for them.  (A first real run
# showed CLEAR_FOR_RUNTIME_VALIDATION with 12 of 15 calculations unverified because the
# flag was only set on some workbooks.)
ALWAYS_MUST_REVIEW_ISSUES = frozenset(
    {
        "DAX_SEMANTIC_REVIEW",
        "VISUAL_SEMANTIC_REVIEW",
        "RELATIONSHIP_MANY_TO_MANY",
        "DAX_SELECTEDVALUE_REVIEW",
        "SOURCE_WORKSHEET_COVERAGE_REVIEW",
    }
)

SECURITY_ISSUE = "SECURITY_REVIEW_REQUIRED"

SIGNOFF_RELATIVE_PATH = Path("review") / "review_signoff.json"


def signoff_path(workbook_root: str | Path) -> Path:
    return Path(workbook_root) / SIGNOFF_RELATIVE_PATH


def load_signoffs(workbook_root: str | Path) -> dict[str, dict[str, Any]]:
    """Return ``{issue_id: record}``.  Missing/corrupt file means no sign-offs."""

    path = signoff_path(workbook_root)
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    records = payload.get("signoffs", []) if isinstance(payload, dict) else []
    result: dict[str, dict[str, Any]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        issue_id = str(record.get("issue_id") or "").strip()
        signed_by = str(record.get("signed_off_by") or "").strip()
        note = str(record.get("note") or "").strip()
        # A sign-off without an accountable name and a reason is not a sign-off.
        if issue_id and signed_by and note:
            result[issue_id] = record
    return result


def add_signoff(
    workbook_root: str | Path,
    *,
    issue_id: str,
    signed_off_by: str,
    note: str,
) -> dict[str, Any]:
    issue_id = issue_id.strip()
    signed_off_by = signed_off_by.strip()
    note = note.strip()
    if not issue_id:
        raise ValueError("issue_id is required")
    if not signed_off_by:
        raise ValueError("signed_off_by is required")
    if not note:
        raise ValueError("a sign-off note explaining the decision is required")

    path = signoff_path(workbook_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"schema_version": "1.0", "signoffs": []}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("signoffs"), list):
                payload = existing
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot update existing sign-offs at {path}: {exc}") from exc
        if not isinstance(existing, dict) or not isinstance(existing.get("signoffs"), list):
            raise ValueError(f"Invalid existing sign-off structure at {path}")

    record = {
        "issue_id": issue_id,
        "signed_off_by": signed_off_by,
        "note": note,
        "signed_off_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    payload["signoffs"] = [
        r for r in payload["signoffs"] if not (isinstance(r, dict) and r.get("issue_id") == issue_id)
    ]
    payload["signoffs"].append(record)
    import os
    import tempfile
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            temp_path = Path(handle.name)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return record


def security_context(security_plan: dict[str, Any] | None) -> dict[str, Any]:
    """Reduce a security_plan.json to the three facts the gate needs."""

    plan = security_plan or {}
    summary = plan.get("summary") or {}
    return {
        "status": plan.get("security_status"),
        "evidence_count": int(summary.get("evidence_count", 0) or 0),
        "high_confidence_count": int(summary.get("high_confidence_evidence_count", 0) or 0),
    }


def classify_tier(item: dict[str, Any], *, security: dict[str, Any] | None) -> str:
    """Deterministically assign a tier.  AI-supplied flags never lower a BLOCKER."""

    security = security or {}
    issue_id = str(item.get("issue_id") or item.get("code") or "")
    if issue_id in ALWAYS_BLOCKER_ISSUES:
        return TIER_BLOCKER
    if issue_id == SECURITY_ISSUE:
        # High-confidence evidence (or an explicit REVIEW_REQUIRED status) is a hard
        # blocker; any weaker evidence (for example security-looking field names)
        # must be reviewed; "no evidence found" can never be cleared by more
        # evidence, so it is a checklist confirmation with the business owner.
        if security.get("status") == "REVIEW_REQUIRED" or int(security.get("high_confidence_count", 0) or 0) > 0:
            return TIER_BLOCKER
        if int(security.get("evidence_count", 0) or 0) > 0:
            return TIER_MUST_REVIEW
        return TIER_CHECKLIST
    if issue_id in ALWAYS_MUST_REVIEW_ISSUES:
        return TIER_MUST_REVIEW
    raw = item.get("raw_deployment_blocker")
    if raw is None:
        raw = bool(item.get("deployment_blocker"))
    return TIER_MUST_REVIEW if raw else TIER_CHECKLIST


def finalize_items(
    items: list[dict[str, Any]],
    *,
    security: dict[str, Any] | None,
    signoffs: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Annotate every item with ``tier`` / ``signed_off`` and rewrite the legacy flag.

    ``deployment_blocker`` keeps its historical name but now means *open hard
    blocker* (tier BLOCKER and not signed off).  The original producer flag is
    preserved as ``raw_deployment_blocker`` so this function is idempotent.
    """

    signoffs = signoffs or {}
    for item in items:
        if not isinstance(item, dict):
            continue
        if "raw_deployment_blocker" not in item:
            item["raw_deployment_blocker"] = bool(item.get("deployment_blocker"))
        item["tier"] = classify_tier(item, security=security)
        issue_id = str(item.get("issue_id") or item.get("code") or "")
        record = signoffs.get(issue_id)
        item["signed_off"] = record is not None
        if record is not None:
            item["signoff"] = {
                "signed_off_by": record.get("signed_off_by"),
                "signed_off_at": record.get("signed_off_at"),
                "note": record.get("note"),
            }
        else:
            item.pop("signoff", None)
        item["deployment_blocker"] = item["tier"] == TIER_BLOCKER and not item["signed_off"]
    return items


def compute_gate(items: list[dict[str, Any]]) -> dict[str, Any]:
    def ident(item: dict[str, Any]) -> str:
        return str(item.get("issue_id") or item.get("code") or "UNKNOWN")

    def open_in(tier: str) -> list[dict[str, Any]]:
        return [
            i for i in items if isinstance(i, dict) and i.get("tier") == tier and not i.get("signed_off")
        ]

    blockers = open_in(TIER_BLOCKER)
    must_review = open_in(TIER_MUST_REVIEW)
    checklist = open_in(TIER_CHECKLIST)
    signed = [i for i in items if isinstance(i, dict) and i.get("signed_off")]

    if blockers:
        status = GATE_BLOCKED
    elif must_review:
        status = GATE_REVIEW_PENDING
    else:
        status = GATE_CLEAR

    return {
        "status": status,
        "blocker_count": len(blockers),
        "must_review_count": len(must_review),
        "checklist_count": len(checklist),
        "signed_off_count": len(signed),
        "blocker_issue_ids": [ident(i) for i in blockers],
        "must_review_issue_ids": [ident(i) for i in must_review],
        "checklist_issue_ids": [ident(i) for i in checklist],
        "signed_off_issue_ids": [ident(i) for i in signed],
        "definition": (
            "BLOCKER = demonstrably wrong or high-risk, fix or sign off. "
            "MUST_REVIEW = Tableau semantics not proven equivalent, validate or sign off. "
            "CHECKLIST = confirmations that never gate. "
            "Sign-offs (review/review_signoff.json) keep an item visible but stop it gating."
        ),
    }


def security_from_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    security = (manifest.get("facts") or {}).get("security") or {}
    return {
        "status": security.get("status"),
        "evidence_count": int(security.get("evidence_count", 0) or 0),
        "high_confidence_count": int(security.get("high_confidence_evidence_count", 0) or 0),
    }


def refresh_manifest_gate(
    manifest: dict[str, Any],
    *,
    workbook_root: str | Path,
    security: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recompute tiers, sign-offs and gate on a documentation manifest in place."""

    if security is None:
        security = security_from_manifest(manifest)
    items = manifest.setdefault("review_items", [])
    finalize_items(
        items,
        security=security,
        signoffs=load_signoffs(workbook_root),
    )
    gate = compute_gate(items)
    manifest["review_item_count"] = len(items)
    manifest["deployment_blocker_count"] = gate["blocker_count"]
    manifest["deployment_gate"] = gate
    return gate
