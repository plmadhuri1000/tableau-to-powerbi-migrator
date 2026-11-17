"""Review items for Tableau relationships that were not migrated cleanly.

The artifact generator records every relationship decision in
``powerbi_artifact/artifact_manifest.json``.  Those records used to stay in the manifest,
so a workbook whose relationships were skipped still read "topology migrated" in the
review.  A missing relationship is serious: any visual that combines fields from the
unrelated tables returns wrong or repeated values, or shows "can't determine
relationships".  This module turns the records into two explicit items:

* ``RELATIONSHIP_NOT_MIGRATED``  (BLOCKER)      a Tableau relationship is absent from the model
* ``RELATIONSHIP_MANY_TO_MANY``  (MUST_REVIEW)  a many-to-many relationship was created because
                                                 neither side has unique keys
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

NOT_MIGRATED_CODES = frozenset(
    {
        "RELATIONSHIP_NO_UNIQUE_SIDE",
        "RELATIONSHIP_TOPOLOGY_NOT_MATERIALIZED",
        "COMPOSITE_RELATIONSHIP_REVIEW",
        "RELATIONSHIP_COLUMN_PAIR_REVIEW",
        "RELATIONSHIP_ENDPOINT_MISSING",
        "RELATIONSHIP_TABLE_NOT_MATERIALIZED",
        "RELATIONSHIP_COLUMN_NOT_MATERIALIZED",
        "RELATIONSHIP_DATA_PROFILE_FAILED",
    }
)
MANY_TO_MANY_CODE = "RELATIONSHIP_MANY_TO_MANY_REVIEW"


def _records(workbook_root: str | Path) -> list[dict[str, Any]]:
    path = Path(workbook_root) / "powerbi_artifact" / "artifact_manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(manifest, dict):
            return []
    except (OSError, ValueError):
        return []
    return [r for r in manifest.get("review_items") or [] if isinstance(r, dict)]


_EMITTED = re.compile(r"A many-to-many relationship (.+?) was emitted")


def _relationship_label(record: dict[str, Any]) -> str:
    """'FactTable.Key <-> DimTable.Key' when the message names it, else the id."""

    match = _EMITTED.search(str(record.get("message") or ""))
    return match.group(1) if match else str(record.get("source"))


def build_relationship_items(workbook_root: str | Path) -> list[dict[str, Any]]:
    records = _records(workbook_root)
    items: list[dict[str, Any]] = []

    missing = [r for r in records if r.get("code") in NOT_MIGRATED_CODES]
    if missing:
        details = "; ".join(f"{r.get('source')}: {r.get('message')}" for r in missing)
        items.append(
            {
                "priority": "HIGH",
                "category": "MODEL",
                "title": "Tableau relationships were not migrated",
                "reason": (
                    f"{len(missing)} Tableau relationship(s) are missing from the Power BI model, so visuals "
                    "that combine fields from the unrelated tables return wrong or repeated values or show "
                    f"\"can't determine relationships\". Details: {details}"
                ),
                "developer_action": (
                    "Inspect each endpoint's duplicate-key and blank-key profiles in artifact_manifest.json. "
                    "Where duplicates have conflicting attributes, validate the business grain or a composite key; "
                    "do not drop conflicting rows. Where duplicate attributes are identical, verify that "
                    "deduplication preserves the intended dimension grain before using it. For truly many-to-many "
                    "semantics, design and validate a bridge and its filter paths. Re-run relationship and visual "
                    "validation before relying on charts that combine these tables."
                ),
                "deployment_blocker": True,
                "affected_objects": sorted({_relationship_label(r) for r in missing}),
                "source": "Artifact Generation",
                "issue_id": "RELATIONSHIP_NOT_MIGRATED",
            }
        )

    many = [r for r in records if r.get("code") == MANY_TO_MANY_CODE]
    if many:
        details = " | ".join(f"{r.get('source')}: {r.get('message')}" for r in many)
        items.append(
            {
                "priority": "HIGH",
                "category": "MODEL",
                "title": "Many-to-many relationships were created",
                "reason": (
                    f"{len(many)} relationship(s) join tables whose key columns both contain duplicates, "
                    "which Power BI cannot model as one-to-many. They were created as many-to-many, filtering in "
                    "both directions like Tableau relationships, so visuals can filter across the tables. "
                    f"A row whose key repeats matches every row that shares the key. {details}"
                ),
                "developer_action": (
                    "Check each relationship in Model view and confirm the repeated keys are expected "
                    "(for example one key shared by two different members). Where a dimension should have one "
                    "row per key, de-duplicate it in Power Query and change the relationship to one-to-many. "
                    "Bidirectional filtering can make totals depend on the filter path; if a total looks wrong, "
                    "set the direction to single."
                ),
                "deployment_blocker": False,
                "affected_objects": sorted({_relationship_label(r) for r in many}),
                "source": "Artifact Generation",
                "issue_id": "RELATIONSHIP_MANY_TO_MANY",
            }
        )
    return items
