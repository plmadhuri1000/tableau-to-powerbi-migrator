"""Detached pipeline supervisor: preserve subprocess exit status across UI restarts.

Called by run_control, not a pipeline stage.  A run receipt is always written
atomically after the child process exits.  The UI must not infer success from a
log line that merely says that execution reached the final stage.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone


def atomic_json(path: Path, payload: dict) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def supervise(command: list[str], result: Path) -> int:
    if not command:
        raise ValueError("Missing pipeline command")
    try:
        completed = subprocess.run(command, check=False)
        code = completed.returncode
        status = "SUCCEEDED" if code == 0 else ("CANCELLED" if code == 130 else "FAILED")
        detail = None
    except (OSError, ValueError) as exc:
        code, status, detail = 127, "FAILED", str(exc)
        print(f"Pipeline could not start: {exc}", file=sys.stderr, flush=True)
    atomic_json(result, {
        "state": status,
        "exit_code": code,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "error": detail,
    })
    return code


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    return supervise(command, args.result)


if __name__ == "__main__":
    sys.exit(main())
