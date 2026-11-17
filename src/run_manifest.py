"""Persistent execution manifest for migration runs.

The manifest is intentionally written after every state transition. If a run is
manually stopped, the last written file shows RUNNING plus the active workbook/stage
instead of making an incomplete output directory look like a pipeline failure.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _replace_with_retry(source: Path, target: Path, attempts: int = 12, delay: float = 0.5) -> None:
    """Rename a temporary file over the target, retrying while Windows holds the target.

    Another program (an editor, a sync client or a virus scanner) can briefly lock the manifest.
    A refused rename must not stop the migration, so the rename is retried and, as a last resort,
    the content is written directly to the target.
    """

    import time

    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 1:
        raise ValueError("attempts must be a positive integer")
    if not isinstance(delay, (int, float)) or delay < 0 or not __import__("math").isfinite(delay):
        raise ValueError("delay must be a finite nonnegative number")
    for attempt in range(attempts):
        try:
            source.replace(target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                break
            time.sleep(delay)
    # Preserve the documented Windows fallback after exhausting rename retries.
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


def _atomic_json_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            temp_name = handle.name
        _replace_with_retry(Path(temp_name), path)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


class RunManifest:
    def __init__(
        self,
        run_folder: str | Path,
        input_files: Iterable[str | Path],
        *,
        total_stages: int,
    ) -> None:
        self.run_folder = Path(run_folder).resolve()
        self.path = self.run_folder / "run_manifest.json"
        self.total_stages = total_stages

        inputs = []
        for raw_path in input_files:
            path = Path(raw_path).resolve()
            inputs.append(
                {
                    "name": path.name,
                    "path": str(path),
                    "size_bytes": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )

        self.data: dict[str, Any] = {
            "schema_version": "1.0",
            "run_status": "RUNNING",
            "started_at": _utc_now(),
            "finished_at": None,
            "total_stages": total_stages,
            "pid": os.getpid(),
            "inputs": inputs,
            "workbooks": {},
            "summary": {
                "input_workbook_count": len(inputs),
                "completed_workbook_count": 0,
                "failed_workbook_count": 0,
            },
        }
        self._write()

    @classmethod
    def reopen(cls, run_folder: str | Path, data: dict[str, Any]) -> "RunManifest":
        """Preserve finished workbook records and their original evidence."""
        obj = cls.__new__(cls)
        obj.run_folder = Path(run_folder).resolve()
        obj.path = obj.run_folder / "run_manifest.json"
        obj.total_stages = int(data["total_stages"])
        obj.data = data
        obj.data["run_status"] = "RUNNING"
        obj.data["finished_at"] = None
        obj.data["pid"] = os.getpid()
        obj._write()
        return obj

    @classmethod
    def reopen(cls, run_folder: str | Path, data: dict[str, Any]) -> "RunManifest":
        """Preserve finished workbook records and their original evidence."""
        obj = cls.__new__(cls)
        obj.run_folder = Path(run_folder).resolve()
        obj.path = obj.run_folder / "run_manifest.json"
        obj.total_stages = int(data["total_stages"])
        obj.data = data
        obj.data["run_status"] = "RUNNING"
        obj.data["finished_at"] = None
        obj.data["pid"] = os.getpid()
        obj._write()
        return obj

    def _write(self) -> None:
        _atomic_json_write(self.path, self.data)

    def start_workbook(
        self,
        workbook_name: str,
        input_path: str | Path,
        output_folder: str | Path,
    ) -> None:
        self.data["workbooks"][workbook_name] = {
            "status": "RUNNING",
            "input_path": str(Path(input_path).resolve()),
            "output_folder": str(Path(output_folder).resolve()),
            "started_at": _utc_now(),
            "finished_at": None,
            "current_stage": None,
            "completed_stages": [],
            "error": None,
        }
        self._write()

    def stage_started(
        self,
        workbook_name: str,
        stage_number: int,
        stage_name: str,
    ) -> None:
        workbook = self.data["workbooks"].get(workbook_name)
        if not workbook:
            return

        previous = workbook.get("current_stage")
        if previous and previous.get("status") == "RUNNING":
            previous = dict(previous)
            previous["status"] = "COMPLETED"
            previous["finished_at"] = _utc_now()
            workbook["completed_stages"].append(previous)

        workbook["current_stage"] = {
            "number": stage_number,
            "name": stage_name,
            "status": "RUNNING",
            "started_at": _utc_now(),
            "finished_at": None,
        }
        self._write()

    def complete_workbook(self, workbook_name: str) -> None:
        workbook = self.data["workbooks"].get(workbook_name)
        if not workbook:
            return

        current = workbook.get("current_stage")
        if current and current.get("status") == "RUNNING":
            current = dict(current)
            current["status"] = "COMPLETED"
            current["finished_at"] = _utc_now()
            workbook["completed_stages"].append(current)

        workbook["current_stage"] = None
        workbook["status"] = "COMPLETED"
        workbook["finished_at"] = _utc_now()
        workbook["error"] = None
        self._refresh_summary()
        self._write()

    def fail_workbook(self, workbook_name: str, error: BaseException) -> None:
        workbook = self.data["workbooks"].get(workbook_name)
        if not workbook:
            return

        current = workbook.get("current_stage")
        if current and current.get("status") == "RUNNING":
            current = dict(current)
            current["status"] = "FAILED"
            current["finished_at"] = _utc_now()
            workbook["current_stage"] = current

        workbook["status"] = "FAILED"
        workbook["finished_at"] = _utc_now()
        workbook["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
        self._refresh_summary()
        self._write()

    def _refresh_summary(self) -> None:
        workbooks = self.data["workbooks"].values()
        self.data["summary"]["completed_workbook_count"] = sum(
            1 for workbook in workbooks if workbook.get("status") == "COMPLETED"
        )
        self.data["summary"]["failed_workbook_count"] = sum(
            1 for workbook in self.data["workbooks"].values()
            if workbook.get("status") == "FAILED"
        )


    def set_ai_summary(self, summary: dict[str, Any]) -> None:
        """Persist aggregate AI provenance without storing prompt contents."""
        self.data["ai"] = dict(summary)
        self._write()

    def finish_run(self) -> None:
        self._refresh_summary()
        failed = self.data["summary"]["failed_workbook_count"]
        completed = self.data["summary"]["completed_workbook_count"]
        expected = self.data["summary"]["input_workbook_count"]

        if failed:
            status = "COMPLETED_WITH_FAILURES"
        elif completed == expected:
            status = "COMPLETED"
        else:
            status = "INCOMPLETE"

        self.data["run_status"] = status
        self.data["finished_at"] = _utc_now()
        self._write()
