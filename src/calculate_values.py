"""Calculate each calculation's value on the Tableau side and on the Power BI (DAX) side.

Run this on one workbook folder from a run.  It uses the same checks as stage 20 and prints
one row per calculation: the Tableau value, the DAX value, the verdict and the reason.

    python src/calculate_values.py "output/<run>/<workbook>"

It also rewrites validation/numerical_parity.json in that folder, exactly as stage 20 does.
Nothing from other runs is read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from numerical_parity_validator import validate_numerical_parity


def _show(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.6f}".rstrip("0").rstrip(".")
    return str(value)


def rows_for(payload: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    checks = payload.get("calculation_checks") or []
    if not isinstance(checks, list):
        raise ValueError("calculation_checks must be a list")
    for item in checks:
        if not isinstance(item, dict):
            raise ValueError("calculation_checks entries must be objects")
        source = item.get("source_evaluation") or {}
        dax = item.get("target_static_evaluation") or {}
        rows.append(
            {
                "calculation": str(item.get("target_name")),
                "tableau": _show(source.get("value")),
                "dax": _show(dax.get("value")),
                "verdict": str(item.get("verdict", "NOT_EVALUABLE")),
                "reason": str(item.get("verdict_reason") or item.get("reason") or ""),
            }
        )
    return rows


def render(rows: list[dict[str, str]]) -> str:
    width = max([len(r["calculation"]) for r in rows] + [11])
    lines = [f"{'CALCULATION'.ljust(width)}  {'TABLEAU':>18}  {'POWER BI (DAX)':>18}  VERDICT / REASON"]
    lines.append("-" * (width + 60))
    for r in rows:
        lines.append(
            f"{r['calculation'][:width].ljust(width)}  {r['tableau']:>18}  {r['dax']:>18}  "
            f"{r['verdict']} / {r['reason'][:70]}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calculate values from the Tableau side and the Power BI side")
    parser.add_argument("workbook_dir", help="one workbook folder inside a run")
    args = parser.parse_args(argv)

    folder = Path(args.workbook_dir)
    if not (folder / "generation" / "dax_plan.json").exists():
        parser.error(f"not a workbook folder (no generation/dax_plan.json): {folder}")

    payload = validate_numerical_parity(folder)
    rows = rows_for(payload)
    print(render(rows))
    verdicts = (payload.get("summary") or {}).get("verdicts") or {}
    print()
    print("Verdicts: " + ", ".join(f"{k}={v}" for k, v in verdicts.items()))
    print(f"Written: {folder / 'validation' / 'numerical_parity.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
