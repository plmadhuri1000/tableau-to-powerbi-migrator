"""Stage 11 - source materialization.

Reads packaged Hyper extracts into CSV tables under ``materialized_source/`` so the
generated project and the numerical parity check have the workbook's own data.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from tableauhyperapi import Connection, HyperProcess, Telemetry

from archive_safety import is_safe_archive_member, validate_archive


MANIFEST_FILE_NAME = "source_manifest.json"


def _safe_name(value: str) -> str:
    value = str(value).strip()
    value = re.sub(r'[<>:"/\\|?*]', "_", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value or "unnamed"


def _unquote_identifier(value: Any) -> str:
    text = str(value).strip()

    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        text = text[1:-1].replace('""', '"')

    return text


def _parse_table_reference(table_reference: Any) -> tuple[str | None, str]:
    text = str(table_reference).strip()

    quoted_parts = re.findall(r'"((?:[^"]|"")*)"', text)

    if quoted_parts:
        parts = [part.replace('""', '"') for part in quoted_parts]

        if len(parts) >= 2:
            return parts[-2], parts[-1]

        return None, parts[-1]

    bracketed = re.findall(r"\[([^\]]*)\]", text)
    if bracketed:
        # [schema].[table] form: the brackets delimit the parts, so a dot inside a part is kept.
        if len(bracketed) >= 2:
            return bracketed[-2].strip(), bracketed[-1].strip()
        return None, bracketed[-1].strip()

    pieces = [piece.strip() for piece in text.split(".") if piece.strip()]

    if len(pieces) >= 2:
        return pieces[-2], pieces[-1]

    return None, pieces[-1] if pieces else text


def _prepare_output_directory(output_dir: Path) -> tuple[Path, Path]:
    raw_hyper_dir = output_dir / "raw_hyper"
    tables_dir = output_dir / "tables"

    for directory in (raw_hyper_dir, tables_dir):
        if directory.exists():
            shutil.rmtree(directory)

        directory.mkdir(parents=True, exist_ok=True)

    output_dir.mkdir(parents=True, exist_ok=True)

    return raw_hyper_dir, tables_dir


def _safe_archive_member(member_name: str) -> bool:
    return is_safe_archive_member(member_name)


def _extract_packaged_hyper_files(
    twbx_path: Path,
    raw_hyper_dir: Path,
) -> list[dict[str, Any]]:
    extracted: list[dict[str, Any]] = []

    with zipfile.ZipFile(twbx_path, "r") as archive:
        validate_archive(archive)
        members = [
            info.filename
            for info in archive.infolist()
            if not info.is_dir() and info.filename.lower().endswith(".hyper")
        ]

        for member in members:
            if not _safe_archive_member(member):
                continue

            original_name = PurePosixPath(member).name

            path_hash = hashlib.sha1(
                member.encode("utf-8")
            ).hexdigest()[:10]

            destination_name = (
                f"{path_hash}__{_safe_name(original_name)}"
            )

            destination = raw_hyper_dir / destination_name

            # Stream the extract to disk instead of loading a potentially large
            # Hyper file into memory. Archive limits are validated before this.
            with archive.open(member, "r") as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)

            extracted.append(
                {
                    "archive_member": member,
                    "hyper_path": destination,
                }
            )

    return extracted


def _use_direct_hyper_file(
    hyper_path: Path,
    raw_hyper_dir: Path,
) -> list[dict[str, Any]]:
    destination = raw_hyper_dir / _safe_name(hyper_path.name)

    shutil.copy2(hyper_path, destination)

    return [
        {
            "archive_member": None,
            "hyper_path": destination,
        }
    ]


def _column_metadata(table_definition: Any) -> list[dict[str, str]]:
    columns: list[dict[str, str]] = []

    for column in table_definition.columns:
        columns.append(
            {
                "name": _unquote_identifier(column.name),
                "hyper_type": str(column.type),
            }
        )

    return columns


def _csv_file_name(
    hyper_index: int,
    schema_name: str,
    table_name: str,
) -> str:
    schema_part = _safe_name(schema_name or "default")
    table_part = _safe_name(table_name)

    return f"{hyper_index:02d}__{schema_part}__{table_part}.csv"


def _export_table_to_csv(
    connection: Connection,
    table_reference: Any,
    output_file: Path,
    columns: list[dict[str, str]],
) -> int:
    row_count = 0

    with output_file.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as csv_file:
        writer = csv.writer(csv_file)

        writer.writerow(
            [column["name"] for column in columns]
        )

        query = f"SELECT * FROM {table_reference}"

        with connection.execute_query(query) as result:
            for row in result:
                writer.writerow(list(row))
                row_count += 1

    return row_count


def _inspect_and_export_hyper(
    hyper_entry: dict[str, Any],
    hyper_index: int,
    tables_dir: Path,
) -> dict[str, Any]:
    hyper_path: Path = hyper_entry["hyper_path"]

    hyper_result: dict[str, Any] = {
        "archive_member": hyper_entry.get("archive_member"),
        "materialized_hyper_file": str(hyper_path),
        "tables": [],
    }

    with HyperProcess(
        Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU
    ) as hyper:
        with Connection(
            endpoint=hyper.endpoint,
            database=hyper_path,
        ) as connection:
            schemas = connection.catalog.get_schema_names()

            for schema in schemas:
                schema_name = _unquote_identifier(schema)

                table_names = connection.catalog.get_table_names(
                    schema
                )

                for table_reference in table_names:
                    parsed_schema, table_name = (
                        _parse_table_reference(table_reference)
                    )

                    actual_schema = (
                        parsed_schema or schema_name
                    )

                    table_definition = (
                        connection.catalog.get_table_definition(
                            table_reference
                        )
                    )

                    columns = _column_metadata(
                        table_definition
                    )

                    csv_name = _csv_file_name(
                        hyper_index,
                        actual_schema,
                        table_name,
                    )

                    csv_path = tables_dir / csv_name

                    row_count = _export_table_to_csv(
                        connection=connection,
                        table_reference=table_reference,
                        output_file=csv_path,
                        columns=columns,
                    )

                    hyper_result["tables"].append(
                        {
                            "schema": actual_schema,
                            "physical_table_name": table_name,
                            "hyper_table_reference": str(
                                table_reference
                            ),
                            "csv_file": str(csv_path),
                            "row_count": row_count,
                            "column_count": len(columns),
                            "columns": columns,
                        }
                    )

    return hyper_result


def _build_summary(
    hyper_files: list[dict[str, Any]],
) -> dict[str, int]:
    table_count = 0
    total_rows = 0
    total_columns = 0

    for hyper_file in hyper_files:
        for table in hyper_file.get("tables", []):
            table_count += 1
            total_rows += table.get("row_count", 0)
            total_columns += table.get("column_count", 0)

    return {
        "hyper_file_count": len(hyper_files),
        "table_count": table_count,
        "total_row_count": total_rows,
        "total_column_count": total_columns,
    }


def _write_manifest(
    manifest: dict[str, Any],
    output_dir: Path,
) -> Path:
    manifest_path = output_dir / MANIFEST_FILE_NAME

    manifest_path.write_text(
        json.dumps(
            manifest,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return manifest_path


def materialize_sources(
    input_file: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    input_path = Path(input_file).resolve()
    output_path = Path(output_dir).resolve()

    if not input_path.exists():
        raise FileNotFoundError(
            f"Input file not found: {input_path}"
        )

    raw_hyper_dir, tables_dir = (
        _prepare_output_directory(output_path)
    )

    suffix = input_path.suffix.lower()

    manifest: dict[str, Any] = {
        "materialization_type": "TABLEAU_SOURCE_MATERIALIZATION",
        "input_file": str(input_path),
        "input_type": suffix.lstrip(".").upper(),
        "generation_status": "NOT_STARTED",
        "hyper_files": [],
        "summary": {
            "hyper_file_count": 0,
            "table_count": 0,
            "total_row_count": 0,
            "total_column_count": 0,
        },
        "review_items": [],
    }

    try:
        if suffix == ".twbx":
            hyper_entries = _extract_packaged_hyper_files(
                input_path,
                raw_hyper_dir,
            )

            if not hyper_entries:
                manifest["generation_status"] = (
                    "REVIEW_REQUIRED"
                )

                manifest["review_items"].append(
                    {
                        "code": "NO_PACKAGED_HYPER_SOURCE",
                        "message": (
                            "The Tableau package does not contain "
                            "a Hyper extract. A supported live or "
                            "external connection must be handled "
                            "by a connector-specific source adapter."
                        ),
                    }
                )

                _write_manifest(
                    manifest,
                    output_path,
                )

                return manifest

        elif suffix == ".hyper":
            hyper_entries = _use_direct_hyper_file(
                input_path,
                raw_hyper_dir,
            )

        elif suffix == ".twb":
            manifest["generation_status"] = (
                "REVIEW_REQUIRED"
            )

            manifest["review_items"].append(
                {
                    "code": "TWB_EXTERNAL_SOURCE_REQUIRED",
                    "message": (
                        "A TWB file does not package its source "
                        "data. The source connection must be "
                        "handled by a connector-specific source "
                        "adapter."
                    ),
                }
            )

            _write_manifest(
                manifest,
                output_path,
            )

            return manifest

        else:
            raise ValueError(
                "Supported inputs are .twb, .twbx, and .hyper"
            )

        hyper_results: list[dict[str, Any]] = []

        for index, entry in enumerate(
            hyper_entries,
            start=1,
        ):
            hyper_results.append(
                _inspect_and_export_hyper(
                    hyper_entry=entry,
                    hyper_index=index,
                    tables_dir=tables_dir,
                )
            )

        manifest["hyper_files"] = hyper_results
        manifest["summary"] = _build_summary(
            hyper_results
        )

        if manifest["summary"]["table_count"] == 0:
            manifest["generation_status"] = (
                "REVIEW_REQUIRED"
            )

            manifest["review_items"].append(
                {
                    "code": "NO_HYPER_TABLES_FOUND",
                    "message": (
                        "Hyper files were found, but no physical "
                        "tables were available for materialization."
                    ),
                }
            )

        else:
            manifest["generation_status"] = "MATERIALIZED"

        _write_manifest(
            manifest,
            output_path,
        )

        return manifest

    except Exception as exc:
        manifest["generation_status"] = "FAILED"

        manifest["review_items"].append(
            {
                "code": "SOURCE_MATERIALIZATION_FAILED",
                "message": str(exc),
            }
        )

        _write_manifest(
            manifest,
            output_path,
        )

        raise


def print_summary(manifest: dict[str, Any]) -> None:
    summary = manifest.get("summary", {})

    print()
    print("SOURCE MATERIALIZATION")
    print(
        "Status       :",
        manifest.get("generation_status"),
    )
    print(
        "Hyper files  :",
        summary.get("hyper_file_count", 0),
    )
    print(
        "Tables       :",
        summary.get("table_count", 0),
    )
    print(
        "Rows         :",
        summary.get("total_row_count", 0),
    )
    print(
        "Columns      :",
        summary.get("total_column_count", 0),
    )

    review_items = manifest.get(
        "review_items",
        [],
    )

    if review_items:
        print("Review items :")

        for item in review_items:
            print(
                " -",
                item.get("code"),
                ":",
                item.get("message"),
            )


def main() -> None:
    if len(sys.argv) != 3:
        print(
            "Usage: python src/source_materializer.py "
            "<tableau-input> <output-directory>"
        )
        raise SystemExit(1)

    manifest = materialize_sources(
        input_file=sys.argv[1],
        output_dir=sys.argv[2],
    )

    print_summary(manifest)


if __name__ == "__main__":
    main()