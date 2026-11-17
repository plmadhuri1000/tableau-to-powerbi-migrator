"""Shared helpers for starting child processes without console windows on Windows."""
from __future__ import annotations

import os
import subprocess
from typing import Any

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def no_window_kwargs() -> dict[str, Any]:
    """Keyword arguments that stop Windows from opening a console window for a child process."""
    if os.name == "nt":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def background_kwargs() -> dict[str, Any]:
    """For long-lived background runs: no console, and a separate process group."""
    if os.name == "nt":
        return {"creationflags": CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP}
    return {}
