"""Load the reviewable Tableau-to-DAX pattern table.

The table is plain JSON (standard library only).  Each entry is one calculation form with its
DAX equivalent, its status and a hand-checked example.  Statuses:

TABLEAU_SIDE_CHECKED  the Tableau side is checked against hand-computed values; the DAX text is NOT executed
NEEDS_REVIEW  the form is known, but no check can confirm it yet
FORBIDDEN     the form must never be translated as a measure
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

LIBRARY_PATH = Path(__file__).resolve().parent / "mapping" / "tableau_dax_patterns.json"
STATUSES = ("TABLEAU_SIDE_CHECKED", "NEEDS_REVIEW", "FORBIDDEN")


def load_patterns(path: Path = LIBRARY_PATH) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("patterns", []), list):
        raise ValueError("pattern library must contain a patterns list")
    patterns = payload.get("patterns", [])
    seen = set()
    for entry in patterns:
        if not isinstance(entry, dict):
            raise ValueError("pattern library entries must be objects")
        pattern_id = entry.get("id")
        if not isinstance(pattern_id, str) or not pattern_id.strip():
            raise ValueError("pattern id must be a nonempty string")
        if pattern_id in seen:
            raise ValueError(f"duplicate pattern id: {pattern_id}")
        seen.add(pattern_id)
        missing = {"id", "tableau", "dax", "status"} - set(entry)
        if missing:
            raise ValueError(f"pattern {entry.get('id')} is missing {sorted(missing)}")
        if entry["status"] not in STATUSES:
            raise ValueError(f"pattern {entry['id']} has unknown status {entry['status']}")
    return patterns


def render_examples(patterns: list[dict[str, Any]] | None = None) -> str:
    """Text block for a prompt: only validated and forbidden forms, as worked examples."""

    lines = []
    for entry in patterns if patterns is not None else load_patterns():
        if entry["status"] == "TABLEAU_SIDE_CHECKED":
            lines.append(f"Tableau: {entry['tableau']}\nDAX: {entry['dax']}")
        elif entry["status"] == "FORBIDDEN":
            lines.append(f"Never translate as a measure: {entry['tableau']}\nReason: {entry.get('note', '')}")
    return "\n\n".join(lines)
