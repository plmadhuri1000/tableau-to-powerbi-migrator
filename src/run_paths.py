"""Small helpers for locating run / workbook folders produced by main.py."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output"


def find_latest_run(output_dir: str | Path = OUTPUT_DIR) -> Path:
    """Newest ``output/<timestamp>`` folder that contains a run_manifest.json."""

    output_dir = Path(output_dir)
    candidates = sorted(
        p for p in output_dir.glob("*") if p.is_dir() and (p / "run_manifest.json").exists()
    )
    if not candidates:
        raise FileNotFoundError(f"No completed run folder found under {output_dir}")
    return candidates[-1]


def workbook_dirs(run_dir: str | Path) -> list[Path]:
    """Per-workbook output folders inside a run folder."""

    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Run directory does not exist: {run_dir}")
    return sorted(
        p
        for p in run_dir.iterdir()
        if p.is_dir() and p.name != "ai" and ((p / "canonical").exists() or (p / "documentation").exists())
    )


def resolve_workbook_dir(run_dir: str | Path, workbook: str | None = None) -> Path:
    folders = workbook_dirs(run_dir)
    if workbook:
        for folder in folders:
            if folder.name == workbook:
                return folder
        names = ", ".join(f.name for f in folders) or "(none)"
        raise FileNotFoundError(f"Workbook '{workbook}' not found in {run_dir}. Available: {names}")
    if len(folders) == 1:
        return folders[0]
    names = ", ".join(f.name for f in folders) or "(none)"
    raise ValueError(f"Several workbooks in {run_dir}; pass --workbook. Available: {names}")
