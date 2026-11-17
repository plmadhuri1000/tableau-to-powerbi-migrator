"""Cooperative cancellation and safe workbook-granularity resumption."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path


def stop_requested(stop_file: str | Path | None) -> bool:
    return bool(stop_file) and Path(stop_file).is_file()


def resume_manifest(run_folder: Path, input_files: list[Path]) -> dict:
    """Check previous inputs and outcomes before reusing a run directory."""
    path = run_folder / "run_manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("run_status") == "COMPLETED" or not isinstance(data.get("workbooks"), dict):
        raise ValueError("This run is complete or its manifest is invalid")
    saved = data.get("inputs", [])
    actual_names = [p.name for p in input_files]
    if len(saved) != len(input_files) or [x.get("name") for x in saved] != actual_names:
        raise ValueError("Staged workbooks differ from the original run")
    for original, file in zip(saved, input_files):
        h = hashlib.sha256()
        with file.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        if h.hexdigest() != original.get("sha256"):
            raise ValueError(f"Workbook content changed: {file.name}")
    return data


def unfinished_workbooks(data: dict, input_files: list[Path]) -> list[Path]:
    workbooks = data.get("workbooks", {})
    return [p for p in input_files if workbooks.get(p.stem, {}).get("status") != "COMPLETED"]
