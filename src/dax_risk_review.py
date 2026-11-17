"""Deterministic DAX risk checks on the generated model.

A translation can be marked GENERATED (no review flag) and still be wrong.  The first case
found on a real workbook: a Tableau row-level calculation such as
``IF YEAR([Order Date]) = [Parameters].[Year] THEN [Customer ID] END`` (used inside
``COUNTD(...)``) was translated into a measure that reads
``SELECTEDVALUE('Orders'[Order Date])``.  ``SELECTEDVALUE`` over a data column returns
BLANK whenever more than one value is in context, which is almost always, so the KPI shows
nothing.  Parameter tables (``Parameter_*``) are excluded: reading the selected parameter is
the intended use.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from numerical_parity_validator import _parse_tmdl_measures

_SELECTEDVALUE_COLUMN = re.compile(r"SELECTEDVALUE\(\s*'([^']+)'\[([^\]]+)\]")


def find_selectedvalue_on_data_columns(workbook_root: str | Path) -> dict[str, list[str]]:
    """{measure name: ["Table[Column]", ...]} for measures reading a data column's selected value."""

    found: dict[str, list[str]] = {}
    for name, expression in _parse_tmdl_measures(Path(workbook_root)).items():
        columns = sorted(
            {
                f"{table}[{column}]"
                for table, column in _SELECTEDVALUE_COLUMN.findall(expression)
                if not table.casefold().startswith("parameter")
            }
        )
        if columns:
            found[name] = columns
    return found


def build_dax_risk_items(workbook_root: str | Path) -> list[dict[str, Any]]:
    risky = find_selectedvalue_on_data_columns(workbook_root)
    if not risky:
        return []
    names = sorted(risky)
    detail = "; ".join(f"{name} reads {', '.join(risky[name])}" for name in names)
    return [
        {
            "priority": "HIGH",
            "category": "DAX",
            "title": "Measures read the selected value of a data column",
            "reason": (
                f"{len(names)} measure(s) use SELECTEDVALUE on a data column ({detail}). SELECTEDVALUE returns "
                "blank whenever more than one value is in context, so in a KPI or chart with several rows these "
                "measures will show nothing or the wrong value, even though the translation was not flagged. This "
                "usually comes from a Tableau row-level calculation (IF ... THEN [field] END) that Tableau consumes "
                "inside an aggregate such as COUNTD."
            ),
            "developer_action": (
                "Rewrite each measure as an aggregate over the filtered rows, for example "
                "CALCULATE(DISTINCTCOUNT(Orders[Customer ID]), YEAR(Orders[Order Date]) = "
                "SELECTEDVALUE('Parameter_...'[Value])), and update the measures that use it."
            ),
            "deployment_blocker": False,
            "affected_objects": names,
            "source": "DAX Risk Check",
            "issue_id": "DAX_SELECTEDVALUE_REVIEW",
        }
    ]
