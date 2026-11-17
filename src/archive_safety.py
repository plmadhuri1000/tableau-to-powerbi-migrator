"""Safety checks for Tableau packaged workbooks (.twbx).

The limits are deliberately configurable so large enterprise workbooks can be
accepted without removing protections against zip bombs or runaway extraction.
"""

from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, value)


def _env_float(name: str, default: float, minimum: float = 1.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, value)


@dataclass(frozen=True)
class ArchiveLimits:
    max_members: int
    max_total_uncompressed_bytes: int
    max_single_member_bytes: int
    max_hyper_bytes: int
    max_compression_ratio: float

    @classmethod
    def from_environment(cls) -> "ArchiveLimits":
        mib = 1024 * 1024
        return cls(
            max_members=_env_int(
                "TABLEAU_MIGRATION_MAX_TWBX_MEMBERS", 10000
            ),
            max_total_uncompressed_bytes=_env_int(
                "TABLEAU_MIGRATION_MAX_TWBX_TOTAL_MIB", 4096
            )
            * mib,
            max_single_member_bytes=_env_int(
                "TABLEAU_MIGRATION_MAX_TWBX_MEMBER_MIB", 2048
            )
            * mib,
            max_hyper_bytes=_env_int(
                "TABLEAU_MIGRATION_MAX_HYPER_MIB", 2048
            )
            * mib,
            max_compression_ratio=_env_float(
                "TABLEAU_MIGRATION_MAX_COMPRESSION_RATIO", 200.0
            ),
        )


def is_safe_archive_member(member_name: str) -> bool:
    """Return True only for relative, non-traversing archive member paths."""

    if not isinstance(member_name, str) or not member_name or "\x00" in member_name:
        return False
    # ZIP entries use '/' by convention, but backslashes can be treated as
    # separators when extracted on Windows. Normalize for portable safety.
    path = PurePosixPath(member_name.replace("\\", "/"))
    if path.is_absolute():
        return False
    if ".." in path.parts:
        return False
    # Windows drive/UNC forms are not represented as absolute PurePosixPath paths.
    first = path.parts[0] if path.parts else ""
    if ":" in first or first.startswith("\\"):
        return False
    return True


def validate_archive(
    archive: zipfile.ZipFile,
    *,
    limits: ArchiveLimits | None = None,
) -> dict[str, int | float]:
    """Validate archive paths and resource usage before reading member contents."""

    limits = limits or ArchiveLimits.from_environment()
    members = [item for item in archive.infolist() if not item.is_dir()]

    if len(members) > limits.max_members:
        raise ValueError(
            "TWBX contains too many files: "
            f"{len(members)} > {limits.max_members}."
        )

    total_uncompressed = 0
    max_ratio = 0.0

    for info in members:
        if not is_safe_archive_member(info.filename):
            raise ValueError(
                f"Unsafe path in TWBX package: {info.filename!r}."
            )

        if info.file_size < 0 or info.compress_size < 0:
            raise ValueError(
                f"Invalid ZIP size metadata for {info.filename!r}."
            )

        if info.file_size > limits.max_single_member_bytes:
            raise ValueError(
                "TWBX member exceeds configured size limit: "
                f"{info.filename!r} ({info.file_size} bytes)."
            )

        if (
            info.filename.lower().endswith(".hyper")
            and info.file_size > limits.max_hyper_bytes
        ):
            raise ValueError(
                "Packaged Hyper extract exceeds configured size limit: "
                f"{info.filename!r} ({info.file_size} bytes)."
            )

        total_uncompressed += info.file_size
        if total_uncompressed > limits.max_total_uncompressed_bytes:
            raise ValueError(
                "TWBX total uncompressed size exceeds configured limit: "
                f"{total_uncompressed} bytes."
            )

        if info.file_size > 0:
            compressed = max(info.compress_size, 1)
            ratio = info.file_size / compressed
            max_ratio = max(max_ratio, ratio)
            if ratio > limits.max_compression_ratio:
                raise ValueError(
                    "Suspicious TWBX compression ratio detected for "
                    f"{info.filename!r}: {ratio:.1f}:1."
                )

    return {
        "member_count": len(members),
        "total_uncompressed_bytes": total_uncompressed,
        "max_compression_ratio": max_ratio,
    }
