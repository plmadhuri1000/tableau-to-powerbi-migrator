"""Power BI project writer.

Writes the .pbip project - the TMDL semantic model and the PBIR report pages, visuals,
dashboard layout and packaged images - from the finalized model, DAX and visual plans.
Invoked through the runtime-safe builder (Stage 15).
"""

from __future__ import annotations



import base64

import csv

import gzip

import hashlib

import json

import math

import os

import re

import struct

import secrets

import shutil

import sys

import uuid

from copy import deepcopy

from decimal import Decimal, InvalidOperation

from pathlib import Path, PureWindowsPath

from typing import Any





ARTIFACT_DIR = "powerbi_artifact"

PLATFORM_SCHEMA = (

    "https://developer.microsoft.com/json-schemas/fabric/"

    "gitIntegration/platformProperties/2.0.0/schema.json"

)

from visual_type_contract import PBIR_VISUAL_TYPES
from semantic_binding_contract import aggregate_index, verified_measure_target
from visual_aggregate_recovery import materialize_visual_period_aggregates
from topn_semantic_recovery import enrich_topn_evidence, recover_rank_measure
from tableau_topn_set_recovery import recover_topn_set_columns, bind_recovered_topn_sets
from kpi_text_recovery import recover_kpi_text_measures, bind_recovered_kpi_text
from tableau_field_parameter_recovery import (
    identify_field_parameters, field_parameter_tmdl,
    bind_field_parameter_visuals, field_parameter_query_state,
)
from tableau_group_recovery import recover_categorical_groups, bind_recovered_groups
from tableau_fixed_lod_recovery import recover_fixed_countd_bins, bind_recovered_fixed_lod
from tableau_countd_binding import make_countd_measures

VISUAL_TYPES = dict(PBIR_VISUAL_TYPES)

CHART_TYPES = {

    "clusteredBarChart",

    "clusteredColumnChart",

    "lineChart",

    "pieChart",

    "donutChart",

    "areaChart",

    "scatterChart",

    "filledMap",

    "lineClusteredColumnComboChart",

}


# Generic layout-safety thresholds. These are intentionally based on
# geometry and migration metadata, never workbook/worksheet names.
LAYOUT_RELOCATION_COVERAGE = 0.60
LAYOUT_REFLOW_PAIR_OVERLAP = 0.50

# Small and medium Tableau extracts are embedded into the generated Power
# Query so that a PBIP remains usable after its output folder is moved or
# unzipped on another machine. Larger extracts stay as files to avoid creating
# very large TMDL files; those are reported for a one-time path configuration.
INLINE_CSV_MAX_BYTES = 8 * 1024 * 1024
INLINE_CSV_CHUNK_CHARS = 12000






class ArtifactGenerationError(RuntimeError):

    pass





def load_json(path: Path) -> dict[str, Any]:

    if not path.exists():

        raise ArtifactGenerationError(f"Required file not found: {path}")

    try:

        value = json.loads(path.read_text(encoding="utf-8"))

    except json.JSONDecodeError as exc:

        raise ArtifactGenerationError(f"Invalid JSON in {path}: {exc}") from exc

    if not isinstance(value, dict):

        raise ArtifactGenerationError(f"Expected JSON object in {path}")

    return value





def save_json(path: Path, value: dict[str, Any]) -> None:

    path.parent.mkdir(parents=True, exist_ok=True)

    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")





def first_workbook(document: dict[str, Any], label: str) -> dict[str, Any]:

    items = document.get("workbooks")

    if not isinstance(items, list) or not items or not isinstance(items[0], dict):

        raise ArtifactGenerationError(f"{label} has no valid workbook entry")

    return items[0]





def safe_name(value: Any) -> str:
    text = re.sub(r'[<>:"/\\|?*]', "_", str(value or "").strip())
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")

    return text or "PowerBI_Migration"





def norm(value: Any) -> str:

    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()





def smart_visual_title_case(value: Any) -> str:

    """Clean obviously machine-generated lowercase titles conservatively."""

    text = re.sub(r"\s+", " ", str(value or "").strip())
    if not text:
        return text

    letters = [char for char in text if char.isalpha()]
    if not letters or not all(char.islower() for char in letters):
        return text

    minor_words = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to"}
    acronyms = {"kpi": "KPI", "cy": "CY", "py": "PY", "ytd": "YTD", "mtd": "MTD"}
    words = text.split(" ")
    cleaned: list[str] = []
    for index, word in enumerate(words):
        key = word.casefold()
        if key in acronyms:
            cleaned.append(acronyms[key])
        elif index > 0 and key in minor_words:
            cleaned.append(key)
        else:
            cleaned.append(word[:1].upper() + word[1:])
    return " ".join(cleaned)


def _axis_title_parts(axis: dict[str, Any]) -> tuple[str | None, str | None]:

    field_name = str(axis.get("field_name") or "").strip()
    aggregation = str(axis.get("aggregation_token") or "").strip().lower()
    if not field_name:
        return None, None

    if aggregation in {"sum", "avg", "min", "max", "count", "cnt"}:
        label = {
            "sum": "Sum of",
            "avg": "Average",
            "min": "Minimum",
            "max": "Maximum",
            "count": "Count of",
            "cnt": "Count of",
        }[aggregation]
        return f"{label} {field_name}", None

    date_base = re.sub(r"\s+Date$", "", field_name, flags=re.IGNORECASE).strip()
    date_base = date_base or field_name
    if aggregation in {"yr", "year"}:
        return None, f"{date_base} Year"
    if aggregation in {"tmn", "month"}:
        return None, f"{date_base} Month"
    if aggregation in {"qtr", "quarter"}:
        return None, f"{date_base} Quarter"

    return None, field_name


def derived_visual_title(visual: dict[str, Any]) -> str | None:

    """Derive a useful title when Tableau exposes only a generic sheet name."""

    evidence = visual.get("source_visual_evidence") or {}
    measure_label: str | None = None
    category_label: str | None = None

    for axis_key in ("row_axis", "column_axis"):
        measure, category = _axis_title_parts(evidence.get(axis_key) or {})
        measure_label = measure_label or measure
        category_label = category_label or category

    if not measure_label:
        for mark in evidence.get("mark_encodings") or []:
            source = str(mark.get("source_column") or "")
            match = re.search(
                r"\[(sum|avg|min|max|count|cnt):([^:\]]+):",
                source,
                flags=re.IGNORECASE,
            )
            if not match:
                continue
            aggregation = match.group(1).lower()
            field_name = match.group(2).strip()
            label = {
                "sum": "Sum of",
                "avg": "Average",
                "min": "Minimum",
                "max": "Maximum",
                "count": "Count of",
                "cnt": "Count of",
            }[aggregation]
            measure_label = f"{label} {field_name}"
            break

    if measure_label and category_label:
        return f"{measure_label} by {category_label}"
    return measure_label or category_label


def visual_title(visual: dict[str, Any]) -> str:

    # Source-facing Tableau worksheet names are immutable migration evidence.
    # Preserve them exactly, including capitalization and generic names such
    # as "Sheet 1".  Only fall back to a generated title when a source
    # worksheet name genuinely does not exist.
    source_name = visual.get("source_worksheet_name")
    if isinstance(source_name, str) and source_name:
        return source_name

    candidate = str(visual.get("target_title") or "Migrated Visual")
    return candidate


def tid(value: Any) -> str:

    text = str(value)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        return text

    return "'" + text.replace("'", "''") + "'"





def text_value(value: Any) -> str:

    return '"' + str(value).replace('"', '""') + '"'





def literal(value: Any) -> str:

    return "'" + str(value).replace("'", "''") + "'"





def hex_id() -> str:

    return secrets.token_hex(10)





def lineage() -> str:

    return str(uuid.uuid4())





def tmdl_type(value: Any) -> str:

    value = str(value or "string").strip().casefold()

    if value in {"integer", "int", "int64", "whole", "bigint"}:

        return "int64"

    if value in {"real", "float", "double", "decimal", "number", "numeric"}:

        return "double"

    if value in {"date", "datetime", "date-time", "timestamp"}:

        return "dateTime"

    if value in {"boolean", "bool", "logical"}:

        return "boolean"

    return "string"





def m_type(value: Any) -> str:

    value = str(value or "string").strip().casefold()

    if value in {"integer", "int", "int64", "whole", "bigint"}:

        return "Int64.Type"

    if value in {"real", "float", "double", "decimal", "number", "numeric"}:

        return "type number"

    if value == "date":

        return "type date"

    if value in {"datetime", "date-time", "timestamp"}:

        return "type datetime"

    if value in {"boolean", "bool", "logical"}:

        return "type logical"

    return "type text"





PBIR_SCHEMAS = {
    "pages": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/pagesMetadata/1.1.0/schema.json",
    "page": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/page/2.1.0/schema.json",
    "visual": "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/visualContainer/2.12.0/schema.json",
}


def discover_template(root: Path) -> tuple[Path, Path, dict[str, str]]:

    pbips = sorted(root.glob("*.pbip"))

    if not pbips:

        raise ArtifactGenerationError(f"No PBIP template found in {root}")

    pbip = root / "StarterTemplate.pbip" if (root / "StarterTemplate.pbip").exists() else pbips[0]

    doc = load_json(pbip)

    report_rel = next(

        (a.get("report", {}).get("path") for a in doc.get("artifacts", []) if isinstance(a, dict) and a.get("report")),

        None,

    )

    if not report_rel:

        raise ArtifactGenerationError("Template PBIP does not reference a report")

    report = (root / report_rel).resolve()

    pbir = load_json(report / "definition.pbir")

    sem_rel = pbir.get("datasetReference", {}).get("byPath", {}).get("path")

    if not sem_rel:

        raise ArtifactGenerationError("Template report does not reference a semantic model")

    semantic = (report / sem_rel).resolve()

    # Schema versions are fixed here, so the template needs no sample page or visual.
    schemas = dict(PBIR_SCHEMAS)

    return report, semantic, schemas





def find_source_manifest(workbook_dir: Path) -> tuple[Path, dict[str, Any]]:

    preferred = [

        workbook_dir / "materialized_source" / "source_manifest.json",

        workbook_dir / "materialized_source_test" / "source_manifest.json",

    ]

    candidates = preferred + sorted(workbook_dir.glob("**/source_manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)

    seen: set[Path] = set()

    for path in candidates:

        path = path.resolve()

        if path in seen or not path.exists():

            continue

        seen.add(path)

        doc = load_json(path)

        if doc.get("generation_status") == "MATERIALIZED":

            return path, doc

    raise ArtifactGenerationError("No successful source_manifest.json found")





def manifest_tables(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:

    result: dict[str, dict[str, Any]] = {}

    for hyper in manifest.get("hyper_files", []):

        for table in hyper.get("tables", []) if isinstance(hyper, dict) else []:

            if isinstance(table, dict) and table.get("physical_table_name"):

                result[str(table["physical_table_name"])] = table

    return result







def _manifest_table_entries(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for hyper in manifest.get("hyper_files", []):
        if not isinstance(hyper, dict):
            continue
        for table in hyper.get("tables", []) or []:
            if isinstance(table, dict):
                entries.append(table)
    return entries


def _table_column_names(table: dict[str, Any]) -> set[str]:
    return {
        norm(column.get("name"))
        for column in table.get("columns", []) or []
        if isinstance(column, dict) and column.get("name")
    }


def _planned_source_columns(
    planned_fields: list[dict[str, Any]],
    source_object_id: Any,
) -> set[str]:
    sid = str(source_object_id or "")
    return {
        norm(field.get("source_physical_column"))
        for field in planned_fields
        if isinstance(field, dict)
        and str(field.get("source_object_id") or "") == sid
        and field.get("source_physical_column")
    }


def _source_name_aliases(item: dict[str, Any]) -> set[str]:
    aliases: set[str] = set()
    for raw in (
        item.get("source_object_id"),
        item.get("source_object_name"),
        item.get("source_physical_table"),
        item.get("target_table"),
    ):
        text = str(raw or "").strip()
        if not text:
            continue
        aliases.add(norm(text))
        # Tableau physical-table evidence can be serialized as ['Sheet$'].
        cleaned = text.strip("[]").strip().strip("'\"")
        cleaned = cleaned.rstrip("$")
        if cleaned:
            aliases.add(norm(cleaned))
    return {alias for alias in aliases if alias}


def match_materialized_table(
    planned_table: dict[str, Any],
    planned_fields: list[dict[str, Any]],
    source_manifest: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Match a planned Tableau object to a materialized Hyper table.

    Tableau extracts often rename the physical source table to generic Hyper
    names such as Extract.Extract.  Therefore source-object ids or original
    Excel sheet names are not reliable materialization keys.  Prefer exact
    lineage/name matches when available, then use deterministic column-overlap
    evidence.  Ambiguous candidates are never guessed.
    """
    candidates = _manifest_table_entries(source_manifest)
    if not candidates:
        return None, None

    aliases = _source_name_aliases(planned_table)
    expected_columns = _planned_source_columns(
        planned_fields,
        planned_table.get("source_object_id"),
    )

    ranked: list[tuple[float, int, dict[str, Any], str]] = []
    for table in candidates:
        table_aliases = {
            norm(table.get("physical_table_name")),
            norm(table.get("schema")),
            norm(table.get("hyper_table_reference")),
        }
        exact_name = bool(aliases & {x for x in table_aliases if x})
        actual_columns = _table_column_names(table)
        overlap = expected_columns & actual_columns
        coverage = (
            len(overlap) / len(expected_columns)
            if expected_columns
            else 0.0
        )
        precision = (
            len(overlap) / len(actual_columns)
            if actual_columns
            else 0.0
        )
        # Exact names dominate.  Otherwise column coverage is authoritative;
        # precision breaks ties when one extract contains extra helper columns.
        score = (100.0 if exact_name else 0.0) + coverage * 10.0 + precision
        method = "NAME" if exact_name else "COLUMN_OVERLAP"
        ranked.append((score, len(overlap), table, method))

    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best_score, best_overlap, best, method = ranked[0]
    second_score = ranked[1][0] if len(ranked) > 1 else -1.0

    if method == "NAME":
        return best, method

    # A single packaged extract with strong field coverage is common when the
    # original Tableau connection was Excel/CSV and Hyper renamed it Extract.
    coverage = (
        best_overlap / len(expected_columns)
        if expected_columns
        else 0.0
    )
    unique_best = len(ranked) == 1 or best_score > second_score + 0.25
    if expected_columns and coverage >= 0.70 and unique_best:
        return best, method

    return None, None


def source_file(manifest_path: Path, raw: Any) -> Path:
    """Resolve paths saved in a materialization manifest across machines.

    Older Windows runs stored absolute Windows paths in source_manifest.json.
    When that run is moved to another folder or OS, keep the original path only
    if it still exists; otherwise locate the bundled CSV by basename.
    """
    raw_text = str(raw or "")
    path = Path(raw_text)

    # Prefer this workbook's own materialized copy.  A saved absolute path may point into an
    # earlier run folder, so it is used only when this run has no copy of the file.
    windows_name = PureWindowsPath(raw_text).name
    basename = windows_name or path.name
    candidates = [
        manifest_path.parent / "tables" / basename,
        manifest_path.parent / basename,
    ]
    candidates.extend(manifest_path.parent.glob(f"**/{basename}"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()

    if path.exists():
        return path.resolve()

    # Preserve the old behavior for diagnostics when the file is genuinely
    # absent; the caller reports a materialized-CSV-missing review item.
    return path if path.is_absolute() else (manifest_path.parent / path).resolve()





def parameter_values(parameter: dict[str, Any]) -> list[Any]:

    allowed = parameter.get("allowed_values")

    if isinstance(allowed, list) and allowed:

        return allowed

    if isinstance(allowed, dict):

        for key in ("values", "members", "items"):

            if isinstance(allowed.get(key), list) and allowed[key]:

                return allowed[key]

    rng = parameter.get("range")

    if isinstance(rng, dict):

        def pick(keys: tuple[str, ...]) -> Any:

            return next((rng[k] for k in keys if rng.get(k) is not None), None)

        lo = pick(("min", "minimum", "min_value", "start"))

        hi = pick(("max", "maximum", "max_value", "end"))

        step = pick(("step", "step_size", "increment")) or 1

        if lo is not None and hi is not None:

            try:

                cur, end, inc = Decimal(str(lo)), Decimal(str(hi)), Decimal(str(step))

            except InvalidOperation:

                cur = end = inc = Decimal(0)

            values: list[Any] = []

            while inc > 0 and cur <= end and len(values) < 1000:

                values.append(int(cur) if cur == cur.to_integral_value() else float(cur))

                cur += inc

            if values:

                return values

    return [parameter["default_value"]] if parameter.get("default_value") is not None else []





def m_scalar(value: Any, datatype: Any) -> str:

    kind = tmdl_type(datatype)

    if value is None:

        return "null"

    if kind == "boolean":

        return "true" if (value is True or str(value).casefold() == "true") else "false"

    if kind in {"int64", "double"}:

        return str(value)

    return text_value(value)





def measure_lines(measure: dict[str, Any]) -> list[str]:

    name = tid(measure["target_name"])

    description = str(measure.get("description") or "").replace("\r", " ").replace("\n", " ").strip()
    description_lines = [f"\t\tdescription: {description}"] if description else []

    expr = str(measure["dax_expression"]).strip().replace("\r\n", "\n").replace("\r", "\n")

    if "\n" not in expr:

        return [f"\tmeasure {name} = {expr}", *description_lines, f"\t\tlineageTag: {lineage()}", ""]

    lines = [f"\tmeasure {name} ="]

    lines += [f"\t\t\t{line}" for line in expr.split("\n")]

    lines += [*description_lines, f"\t\tlineageTag: {lineage()}", ""]

    return lines






def _compact_column_key(value: Any) -> str:
    """Normalize a column name for safe fallback matching."""
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


UNBOUND_SOURCE_COLUMNS: list[dict[str, Any]] = []


def resolve_csv_field_sources(
    fields: list[dict[str, Any]],
    csv_path: Path,
) -> list[dict[str, Any]]:
    """
    Resolve every planned source column to the exact header that exists
    in the materialized CSV.

    Exact header matches are preferred. If the plan contains a harmless
    naming variation such as ``PostalCode`` while the CSV contains
    ``Customer Key``, a unique normalized/compact match is used. Ambiguous
    or missing mappings fail artifact generation instead of producing a
    PBIP that Power BI Desktop cannot load.
    """
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = next(reader)
        except StopIteration as exc:
            raise ArtifactGenerationError(
                f"Materialized CSV has no header row: {csv_path}"
            ) from exc

    headers = [str(header).lstrip("\ufeff") for header in headers]
    exact = set(headers)

    normalized: dict[str, list[str]] = {}
    compact: dict[str, list[str]] = {}
    for header in headers:
        normalized.setdefault(norm(header), []).append(header)
        compact.setdefault(_compact_column_key(header), []).append(header)

    resolved_fields: list[dict[str, Any]] = []

    for field in fields:
        source = field.get("source_physical_column")
        if not source:
            resolved_fields.append(deepcopy(field))
            continue

        requested = str(source)

        if requested in exact:
            actual = requested
        else:
            normal_matches = normalized.get(norm(requested), [])
            compact_matches = compact.get(_compact_column_key(requested), [])

            if len(normal_matches) == 1:
                actual = normal_matches[0]
            elif len(compact_matches) == 1:
                actual = compact_matches[0]
            elif not (normal_matches or compact_matches):
                # Planned column is not in the extract at all: leave it out of the model and
                # report it for review, rather than stopping the whole workbook.
                UNBOUND_SOURCE_COLUMNS.append({
                    "code": "PLANNED_SOURCE_COLUMN_MISSING",
                    "source": f"{csv_path.name}: {requested}",
                    "message": (
                        f"Planned column {requested!r} is not in the extracted data for "
                        f"{csv_path.name}, so it was left out of the Power BI model. "
                        "Check whether the Tableau field comes from a different source."
                    ),
                })
                continue
            else:
                candidates = normal_matches or compact_matches
                detail = f" Candidates: {candidates}." if candidates else ""
                raise ArtifactGenerationError(
                    "Planned source column does not resolve uniquely to "
                    f"the materialized CSV header: {requested!r} in "
                    f"{csv_path}.{detail}"
                )

        updated = deepcopy(field)
        updated["source_physical_column"] = actual

        if actual != requested:
            updated["source_column_resolution"] = {
                "planned": requested,
                "materialized": actual,
            }

        resolved_fields.append(updated)

    return resolved_fields



def calculated_column_lines(calculation: dict[str, Any]) -> list[str]:
    """Emit a DAX calculated column instead of misclassifying it as a measure."""

    name = tid(calculation["target_name"])
    expr = str(calculation["dax_expression"]).strip().replace("\r\n", "\n").replace("\r", "\n")
    datatype = tmdl_type(calculation.get("datatype"))
    summarize = (
        "sum"
        if str(calculation.get("role") or "").casefold() == "measure"
        and datatype in {"int64", "double"}
        else "none"
    )
    if "\n" not in expr:
        lines = [f"\tcolumn {name} = {expr}"]
    else:
        lines = [f"\tcolumn {name} ="]
        lines += [f"\t\t\t{line}" for line in expr.split("\n")]
    lines += [
        f"\t\tdataType: {datatype}",
        f"\t\tlineageTag: {lineage()}",
        f"\t\tsummarizeBy: {summarize}",
        "",
        "\t\tannotation SummarizationSetBy = Automatic",
        "",
    ]
    return lines


def _csv_power_query_source(csv_path: Path, review: list[dict[str, Any]] | None = None) -> list[str]:
    """Return a portable Power Query Csv.Document source when reasonably small.

    Power Query's File.Contents requires a machine-specific absolute path. The
    old generator wrote the current build machine's path into TMDL, which made
    generated PBIP projects fail after being moved to another folder or PC.
    Embedding compressed CSV bytes avoids that dependency for normal POC-sized
    extracts. Large files retain the file-based mode with an explicit review
    item so the path limitation is visible rather than silently hidden.
    """
    raw = csv_path.read_bytes()
    if len(raw) <= INLINE_CSV_MAX_BYTES:
        encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii")
        chunks = [encoded[i:i + INLINE_CSV_CHUNK_CHARS] for i in range(0, len(encoded), INLINE_CSV_CHUNK_CHARS)]
        lines = [
            "\t\t\t    Source = Csv.Document(",
            "\t\t\t        Binary.Decompress(",
            "\t\t\t            Binary.FromText(",
        ]
        for index, chunk in enumerate(chunks):
            suffix = " &" if index < len(chunks) - 1 else ","
            lines.append(f'\t\t\t                "{chunk}"{suffix}')
        lines += [
            "\t\t\t                BinaryEncoding.Base64",
            "\t\t\t            ),",
            "\t\t\t            Compression.GZip",
            "\t\t\t        ),",
            "\t\t\t        [Delimiter=\",\", Encoding=65001, QuoteStyle=QuoteStyle.Csv]",
            "\t\t\t    ),",
        ]
        return lines

    if review is not None:
        review.append({
            "code": "LARGE_EXTRACT_PATH_REQUIRES_CONFIGURATION",
            "source": csv_path.name,
            "message": (
                f"Extract is {len(raw):,} bytes, above the {INLINE_CSV_MAX_BYTES:,}-byte "
                "inline limit. The generated Power Query uses a local file path; "
                "update it to the target machine's extract location before refresh."
            ),
        })
    return [
        f'\t\t\t    Source = Csv.Document(File.Contents({text_value(str(csv_path.resolve()))}), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),'
    ]


def csv_table_tmdl(
    table: str,
    fields: list[dict[str, Any]],
    csv_path: Path,
    measures: list[dict[str, Any]],
    review: list[dict[str, Any]] | None = None,
    date_parts: list[dict[str, Any]] | None = None,
    calculated_columns: list[dict[str, Any]] | None = None,
) -> str:

    fields = resolve_csv_field_sources(fields, csv_path)

    lines = [f"table {tid(table)}", f"\tlineageTag: {lineage()}", ""]

    for field in fields:

        target = field.get("target_field_name")

        source = field.get("source_physical_column")

        if not target or not source:

            continue

        summarize = "sum" if str(field.get("role") or "").casefold() == "measure" and tmdl_type(field.get("datatype")) in {"int64", "double"} else "none"

        lines += [

            f"\tcolumn {tid(target)}",

            f"\t\tdataType: {tmdl_type(field.get('datatype'))}",

            f"\t\tlineageTag: {lineage()}",

            f"\t\tsummarizeBy: {summarize}",

            f"\t\tsourceColumn: {text_value(source)}",

            "",

            "\t\tannotation SummarizationSetBy = Automatic",

            "",

        ]

    date_parts = date_parts or []
    existing_columns = {str(f.get("target_field_name")) for f in fields if f.get("target_field_name")}
    target_to_physical = {
        str(field.get("target_field_name")): str(field.get("source_physical_column"))
        for field in fields
        if field.get("target_field_name") and field.get("source_physical_column")
    }
    usable_date_parts: list[dict[str, Any]] = []
    for request in date_parts:
        helper = str(request.get("helper_column") or "")
        source_column = str(request.get("source_column") or "")
        physical_column = target_to_physical.get(source_column)
        if (
            not helper
            or not source_column
            or not physical_column
            or helper in existing_columns
        ):
            continue
        prepared_request = dict(request)
        prepared_request["source_physical_column"] = physical_column
        usable_date_parts.append(prepared_request)
        existing_columns.add(helper)
        lines += [
            f"\tcolumn {tid(helper)}",
            f"\t\tdataType: {tmdl_type(request.get('datatype'))}",
            "\t\tisHidden",
            f"\t\tlineageTag: {lineage()}",
            "\t\tsummarizeBy: none",
            f"\t\tsourceColumn: {text_value(helper)}",
            "",
            "\t\tannotation SummarizationSetBy = Automatic",
            "",
        ]

    for calculation in calculated_columns or []:

        lines += calculated_column_lines(calculation)

    for measure in measures:

        lines += measure_lines(measure)

    selected = ", ".join(text_value(f["source_physical_column"]) for f in fields if f.get("source_physical_column"))

    typed = ", ".join("{" + text_value(f["source_physical_column"]) + ", " + m_type(f.get("datatype")) + "}" for f in fields if f.get("source_physical_column"))

    query_lines = [
        f"\tpartition {tid(table + '_Partition')} = m",
        "\t\tmode: import",
        "\t\tsource =",
        "\t\t\tlet",
        *_csv_power_query_source(csv_path, review),
        "\t\t\t    Promoted = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
        f"\t\t\t    Selected = Table.SelectColumns(Promoted, {{{selected}}}, MissingField.UseNull),",
        f"\t\t\t    Typed = Table.TransformColumnTypes(Selected, {{{typed}}})," if usable_date_parts else f"\t\t\t    Typed = Table.TransformColumnTypes(Selected, {{{typed}}})",
    ]

    previous_step = "Typed"
    for index, request in enumerate(usable_date_parts, start=1):
        step = f"DatePart{index}"
        helper = text_value(str(request["helper_column"]))
        source_column = text_value(str(request["source_physical_column"]))
        kind = str(request.get("kind") or "")
        if kind == "YEAR":
            expression = f"if v = null then null else Date.Year(Date.From(v))"
            output_type = "Int64.Type"
        elif kind == "MONTH_OF_YEAR":
            expression = f"if v = null then null else Date.Month(Date.From(v))"
            output_type = "Int64.Type"
        elif kind == "MONTH_START":
            # The model declares date-part columns as dateTime, so the query must return a datetime
            # too.  A date here is converted at refresh, which can leave a visual empty.
            expression = f"if v = null then null else DateTime.From(Date.StartOfMonth(Date.From(v)))"
            output_type = "type datetime"
        elif kind == "WEEK_START":
            # Preview-level ISO week start; Tableau's workbook-configurable
            # week-start setting must still be checked for semantic parity.
            expression = "if v = null then null else DateTime.From(Date.StartOfWeek(Date.From(v), Day.Monday))"
            output_type = "type datetime"
        else:
            continue
        suffix = "," if index < len(usable_date_parts) else ""
        query_lines.append(
            f"\t\t\t    {step} = Table.AddColumn({previous_step}, {helper}, each let v = Record.Field(_, {source_column}) in {expression}, {output_type}){suffix}"
        )
        previous_step = step

    query_lines += [
        "\t\t\tin",
        f"\t\t\t    {previous_step}",
        "",
        "\tannotation PBI_ResultType = Table",
        "",
    ]
    lines += query_lines

    return "\n".join(lines)





def parameter_table_tmdl(parameter: dict[str, Any], measures: list[dict[str, Any]]) -> str:

    table = str(parameter["target_table"])

    column = str(parameter["target_column"])

    rows = ", ".join("{" + m_scalar(v, parameter.get("datatype")) + "}" for v in parameter_values(parameter))

    lines = [

        f"table {tid(table)}",

        f"\tlineageTag: {lineage()}",

        "",

        f"\tcolumn {tid(column)}",

        f"\t\tdataType: {tmdl_type(parameter.get('datatype'))}",

        f"\t\tlineageTag: {lineage()}",

        "\t\tsummarizeBy: none",

        f"\t\tsourceColumn: {text_value(column)}",

        "",

        "\t\tannotation SummarizationSetBy = Automatic",

        "",

    ]

    for measure in measures:

        lines += measure_lines(measure)

    lines += [

        f"\tpartition {tid(table + '_Partition')} = m",

        "\t\tmode: import",

        "\t\tsource =",

        "\t\t\tlet",

        f"\t\t\t    Source = #table({{{text_value(column)}}}, {{{rows}}}),",

        f"\t\t\t    Typed = Table.TransformColumnTypes(Source, {{{{{text_value(column)}, {m_type(parameter.get('datatype'))}}}}})",

        "\t\t\tin",

        "\t\t\t    Typed",

        "",

        "\tannotation PBI_ResultType = Table",

        "",

    ]

    return "\n".join(lines)





def measures_table_tmdl(table: str, measures: list[dict[str, Any]]) -> str:

    anchor = "_MeasureAnchor"

    lines = [

        f"table {tid(table)}",

        f"\tlineageTag: {lineage()}",

        "",

        f"\tcolumn {anchor}",

        "\t\tdataType: string",

        "\t\tisHidden",

        f"\t\tlineageTag: {lineage()}",

        "\t\tsummarizeBy: none",

        f"\t\tsourceColumn: {text_value(anchor)}",

        "",

        "\t\tannotation SummarizationSetBy = Automatic",

        "",

    ]

    for measure in measures:

        lines += measure_lines(measure)

    lines += [

        f"\tpartition {tid(table + '_Partition')} = m",

        "\t\tmode: import",

        "\t\tsource =",

        f"\t\t\t#table({{{text_value(anchor)}}}, {{{{{text_value('MigrationMeasures')}}}}})",

        "",

        "\tannotation PBI_ResultType = Table",

        "",

    ]

    return "\n".join(lines)





def write_model(path: Path, tables: list[str]) -> None:

    lines = [

        "model Model",

        "\tculture: en-US",

        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",

        "\tsourceQueryCulture: en-US",

        "\tvalueFilterBehavior: independent",

        "\tdataAccessOptions",

        "\t\tlegacyRedirects",

        "\t\treturnErrorValuesAsNull",

        "",

        "annotation __PBI_TimeIntelligenceEnabled = 1",

        "",

        f"annotation PBI_QueryOrder = {json.dumps(tables, ensure_ascii=False)}",

        "",

        'annotation PBI_ProTooling = ["DevMode"]',

        "",

    ]

    lines += [f"ref table {tid(name)}" for name in tables]

    lines += ["", "ref cultureInfo en-US", ""]

    path.write_text("\n".join(lines), encoding="utf-8")





def prepare_project(workbook_name: str, out: Path, template_report: Path, template_semantic: Path) -> tuple[Path, Path, Path]:

    if out.exists():

        shutil.rmtree(out)

    out.mkdir(parents=True)

    stem = safe_name(workbook_name)

    report = out / f"{stem}.Report"

    semantic = out / f"{stem}.SemanticModel"

    pbip = out / f"{stem}.pbip"

    shutil.copytree(template_report, report)

    shutil.copytree(template_semantic, semantic)

    for pbi in (report / ".pbi", semantic / ".pbi"):

        if pbi.exists():

            shutil.rmtree(pbi)

    save_json(pbip, {

        "$schema": "https://developer.microsoft.com/json-schemas/fabric/pbip/pbipProperties/1.0.0/schema.json",

        "version": "1.0",

        "artifacts": [{"report": {"path": report.name}}],

        "settings": {"enableAutoRecovery": True},

    })

    pbir = load_json(template_report / "definition.pbir")

    pbir["datasetReference"] = {"byPath": {"path": f"../{semantic.name}"}}

    save_json(report / "definition.pbir", pbir)

    # Local/offline PBIP is the default. Fabric ``.platform`` files are Git/
    # service metadata and are not required to open a PBIP in Power BI Desktop.
    # Keeping them out of ordinary migration output avoids unnecessary cloud
    # coupling.  They can be explicitly enabled for deployment packaging.
    fabric_metadata = str(
        os.getenv("TABLEAU_MIGRATION_FABRIC_METADATA", "")
    ).strip().casefold() in {"1", "true", "yes", "on"}

    for path, kind in ((report / ".platform", "Report"), (semantic / ".platform", "SemanticModel")):
        if fabric_metadata:
            save_json(path, {
                "$schema": PLATFORM_SCHEMA,
                "metadata": {"type": kind, "displayName": workbook_name},
                "config": {"version": "2.0", "logicalId": str(uuid.uuid4())},
            })
        elif path.exists():
            path.unlink()

    return pbip, report, semantic







def _planned_column_source(

    planned_fields: list[dict[str, Any]],

    target_table: str,

    target_column: str,

) -> str | None:

    for field in planned_fields:

        if (

            str(field.get("target_table") or "") == target_table

            and str(field.get("target_field_name") or "") == target_column

            and field.get("source_physical_column")

        ):

            return str(field["source_physical_column"])

    return None





def _blank_key_rows(csv_path: Path, source_column: str) -> int:
    """Rows whose key is blank. Blank keys often mean corrupt source rows (values shifted between columns)."""
    count = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if not str(row.get(source_column) or "").strip():
                count += 1
    return count


def _blank_key_note(table: str, csv_path: Path, source_column: str) -> str:
    blanks = _blank_key_rows(csv_path, source_column)
    if not blanks:
        return ""
    return (
        f" {table}.{source_column} has {blanks} row(s) with a blank key; these are often corrupt "
        "source rows, so repair or remove them in the source before re-running."
    )


def _csv_column_is_unique(csv_path: Path, source_column: str) -> tuple[bool, int, int]:
    """Profile candidate one-side keys without accepting blanks or empty data.

    A single blank is unique according to ``set`` but does not establish a
    trustworthy dimension key. An empty extract likewise proves no cardinality.
    Maintain the original tuple contract for existing callers.
    """
    keys: set[str] = set()
    rows = 0
    blank = False
    duplicate = False
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if source_column not in (reader.fieldnames or []):
            return False, 0, 0
        for row in reader:
            rows += 1
            value = str(row.get(source_column) or "").strip()
            if not value:
                blank = True
            if value in keys:
                duplicate = True
            keys.add(value)
    return (rows > 0 and not blank and not duplicate), rows, len(keys)



def _relationship_key_profile(csv_path: Path, source_column: str) -> dict[str, int | bool]:
    """Describe relationship-key risks without changing source data or grain.

    Duplicate nonblank keys, blanks and missing columns must remain explicit:
    they cannot prove safe one-side cardinality.
    """
    from collections import Counter

    counts: Counter[str] = Counter()
    rows = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if source_column not in (reader.fieldnames or []):
            return {"column_found": False, "rows": 0, "blank_rows": 0,
                    "distinct_nonblank": 0, "duplicate_nonblank_rows": 0,
                    "duplicate_nonblank_keys": 0}
        for row in reader:
            rows += 1
            counts[str(row.get(source_column) or "").strip()] += 1
    return {
        "column_found": True,
        "rows": rows,
        "blank_rows": counts.get("", 0),
        "distinct_nonblank": sum(1 for key in counts if key),
        "duplicate_nonblank_rows": sum(n - 1 for key, n in counts.items() if key and n > 1),
        "duplicate_nonblank_keys": sum(1 for key, n in counts.items() if key and n > 1),
    }


def _relationship_duplicate_grain_profile(csv_path: Path, source_column: str) -> dict[str, Any]:
    """Read-only check whether a repeated key represents conflicting attributes.

    Never deduplicate source rows automatically: even identical attributes may
    represent meaningful fact-grain rows.  Samples are bounded to avoid leaking
    full source records into migration reports.
    """
    from collections import defaultdict

    per_key: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    key_counts: dict[str, int] = defaultdict(int)
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        if source_column not in columns:
            return {"column_found": False, "classification": "MISSING_KEY_COLUMN"}
        attrs = [c for c in columns if c != source_column]
        for row in reader:
            key = str(row.get(source_column) or "").strip()
            if not key:
                continue
            key_counts[key] += 1
            per_key[key].add(tuple(str(row.get(c) or "") for c in attrs))
    duplicates = [k for k, n in key_counts.items() if n > 1]
    conflicts = [k for k in duplicates if len(per_key[k]) > 1]
    return {
        "column_found": True,
        "duplicate_keys": len(duplicates),
        "conflicting_attribute_keys": len(conflicts),
        "identical_attribute_duplicate_keys": len(duplicates) - len(conflicts),
        "classification": ("CONFLICTING_ATTRIBUTES" if conflicts else
                           "IDENTICAL_ATTRIBUTES_ONLY" if duplicates else "UNIQUE_NONBLANK_KEYS"),
        "conflicting_key_samples": sorted(conflicts)[:5],
        "non_key_column_count": len(attrs),
    }


def _relationship_key_overlap(foreign_csv: Path, foreign_column: str,
                              dimension_csv: Path, dimension_column: str) -> dict[str, int | bool]:
    """Read-only FK coverage check; never infer cardinality or create relationships.

    Only comparisons of exactly normalized CSV key text are counted. This is a
    diagnostic, not proof of equivalent Tableau join/null semantics.
    """
    def values(path: Path, column: str) -> list[str] | None:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if column not in (reader.fieldnames or []):
                return None
            return [str(row.get(column) or "").strip() for row in reader]
    left = values(foreign_csv, foreign_column)
    right = values(dimension_csv, dimension_column)
    if left is None or right is None:
        return {"columns_found": False, "foreign_rows": len(left or []),
                "unmatched_nonblank_rows": 0, "unmatched_nonblank_keys": 0}
    known = {v for v in right if v}
    unmatched = [v for v in left if v and v not in known]
    return {"columns_found": True, "foreign_rows": len(left),
            "unmatched_nonblank_rows": len(unmatched),
            "unmatched_nonblank_keys": len(set(unmatched))}


def _relationship_endpoint(table: str, column: str) -> str:

    return f"{tid(table)}.{tid(column)}"





def write_relationships(

    path: Path,

    relationships: list[dict[str, Any]],

    planned_fields: list[dict[str, Any]],

    sources: dict[str, Path],

    materialized_tables: set[str],

    review: list[dict[str, Any]],
    bridge_tables_dir: Path | None = None,
    bridge_data_dir: Path | None = None,
    bridge_table_names: list[str] | None = None,
) -> int:

    lines: list[str] = []

    generated = 0



    for rel in relationships:

        if not isinstance(rel, dict):

            continue



        rel_id = str(rel.get("source_relationship_id") or f"relationship_{generated + 1}")

        pairs = rel.get("column_pairs") or []

        first_table = str(rel.get("target_first_table") or "")

        second_table = str(rel.get("target_second_table") or "")



        if rel.get("physical_resolution_status") != "RESOLVED" or rel.get("topology_mapping_status") != "PLANNED":

            review.append({

                "code": "RELATIONSHIP_TOPOLOGY_NOT_MATERIALIZED",

                "source": rel_id,

                "message": "Source relationship topology is not deterministically resolved.",

            })

            continue



        if rel.get("composite_relationship") or len(pairs) != 1:

            review.append({

                "code": "COMPOSITE_RELATIONSHIP_REVIEW",

                "source": rel_id,

                "message": "Only resolved single-column relationships are materialized automatically.",

            })

            continue



        pair = pairs[0] if isinstance(pairs[0], dict) else {}

        if pair.get("operator") != "=" or pair.get("resolution_status") != "RESOLVED":

            review.append({

                "code": "RELATIONSHIP_COLUMN_PAIR_REVIEW",

                "source": rel_id,

                "message": "Relationship column pair is not a resolved equality mapping.",

            })

            continue



        first_column = str(pair.get("first_object_column") or "")

        second_column = str(pair.get("second_object_column") or "")



        if not first_table or not second_table or not first_column or not second_column:

            review.append({

                "code": "RELATIONSHIP_ENDPOINT_MISSING",

                "source": rel_id,

                "message": "Target relationship endpoint table or column is missing.",

            })

            continue



        if first_table not in materialized_tables or second_table not in materialized_tables:

            review.append({

                "code": "RELATIONSHIP_TABLE_NOT_MATERIALIZED",

                "source": rel_id,

                "message": f"Relationship references an unavailable table: {first_table} / {second_table}.",

            })

            continue



        first_source_column = _planned_column_source(planned_fields, first_table, first_column)

        second_source_column = _planned_column_source(planned_fields, second_table, second_column)

        if not first_source_column or not second_source_column:

            review.append({

                "code": "RELATIONSHIP_COLUMN_NOT_MATERIALIZED",

                "source": rel_id,

                "message": "Relationship target columns could not be traced to materialized source columns.",

            })

            continue



        try:

            first_unique, first_rows, first_distinct = _csv_column_is_unique(

                sources[first_table], first_source_column

            )

            second_unique, second_rows, second_distinct = _csv_column_is_unique(

                sources[second_table], second_source_column

            )

        except Exception as exc:

            review.append({

                "code": "RELATIONSHIP_DATA_PROFILE_FAILED",

                "source": rel_id,

                "message": str(exc),

            })

            continue



        # A regular Power BI relationship needs a deterministic one-side.

        # We use source data uniqueness only; AI is not allowed to guess this.

        many_to_many = False

        if second_unique and not first_unique:

            from_table, from_column = first_table, first_column

            to_table, to_column = second_table, second_column

        elif first_unique and not second_unique:

            from_table, from_column = second_table, second_column

            to_table, to_column = first_table, first_column

        elif first_unique and second_unique:

            # Both sides can serve as the one-side. Preserve source endpoint order

            # but keep the semantic ambiguity visible for later Review Agent output.

            from_table, from_column = first_table, first_column

            to_table, to_column = second_table, second_column

            review.append({

                "code": "RELATIONSHIP_BOTH_SIDES_UNIQUE_REVIEW",

                "source": rel_id,

                "message": (

                    f"Both endpoints are unique ({first_rows}/{first_distinct}, "

                    f"{second_rows}/{second_distinct}); source endpoint order was preserved."

                ),

            })

        else:
            # Duplicate keys on both endpoints are not evidence that Tableau's
            # logical relationship can safely become a bidirectional physical
            # many-to-many relationship. Tableau resolves joins at query grain;
            # Power BI's cross-filter graph can multiply or distort measures.
            # Retain the source mapping as a deploy blocker instead of creating
            # an apparently valid but numerically unsafe relationship.
            left_profile = _relationship_key_profile(sources[first_table], first_source_column)
            right_profile = _relationship_key_profile(sources[second_table], second_source_column)
            left_grain = _relationship_duplicate_grain_profile(sources[first_table], first_source_column)
            right_grain = _relationship_duplicate_grain_profile(sources[second_table], second_source_column)
            # A separate, single-direction distinct-key lookup can represent
            # two repeated-key tables without collapsing any original rows.
            # This is deliberately restricted to clean nonblank equality keys.
            # It creates a navigable graph, NOT an assertion of filter parity.
            left_clean = not left_profile.get("blank_rows") and first_rows > 0
            right_clean = not right_profile.get("blank_rows") and second_rows > 0
            bridge_allowed = (
                bridge_tables_dir is not None and bridge_data_dir is not None
                and bridge_table_names is not None and left_clean and right_clean
                and first_table != second_table
            )
            if bridge_allowed:
                with sources[first_table].open("r", encoding="utf-8-sig", newline="") as handle:
                    left_keys = {str(r.get(first_source_column) or "").strip() for r in csv.DictReader(handle)}
                with sources[second_table].open("r", encoding="utf-8-sig", newline="") as handle:
                    right_keys = {str(r.get(second_source_column) or "").strip() for r in csv.DictReader(handle)}
                overlap_keys = left_keys & right_keys
                # Match the exact source type; Power BI cannot join integer
                # columns to a text-only bridge. Never guess coercion.
                endpoint_types = [
                    str(next((f.get("datatype") or "string" for f in planned_fields
                              if f.get("target_table") == tab and f.get("target_field_name") == col), "string")).lower()
                    for tab, col in ((first_table, first_column), (second_table, second_column))
                ]
                bridge_dtype = endpoint_types[0]
                compatible = (
                    endpoint_types[0] == endpoint_types[1]
                    and bridge_dtype in {"string", "text", "integer", "int", "int64"}
                )
                if bridge_dtype in {"integer", "int", "int64"}:
                    compatible = compatible and all(
                        key.lstrip("-").isdigit() for key in left_keys | right_keys
                    )
                bridge_allowed = (
                    bool(overlap_keys) and "" not in left_keys and "" not in right_keys
                    and all(v == v.strip() for v in left_keys | right_keys)
                    and compatible
                )
            if bridge_allowed:
                bridge_name = "RelKey_" + hashlib.sha1(
                    (first_table + "\0" + first_column + "\0" + second_table + "\0" + second_column).encode("utf-8")
                ).hexdigest()[:12]
                if bridge_name not in materialized_tables and bridge_name not in bridge_table_names:
                    bridge_csv = bridge_data_dir / (bridge_name + ".csv")
                    with bridge_csv.open("w", encoding="utf-8", newline="") as handle:
                        writer = csv.writer(handle)
                        writer.writerow(["RelationshipKey"])
                        writer.writerows(([key] for key in sorted(left_keys | right_keys)))
                    bridge_fields = [{
                        "target_table": bridge_name,
                        "target_field_name": "RelationshipKey",
                        "source_physical_column": "RelationshipKey",
                        "datatype": bridge_dtype,
                        "status": "PLANNED",
                    }]
                    (bridge_tables_dir / (safe_name(bridge_name) + ".tmdl")).write_text(
                        csv_table_tmdl(bridge_name, bridge_fields, bridge_csv, [], review),
                        encoding="utf-8",
                    )
                    bridge_table_names.append(bridge_name)
                    for table_name, column_name in ((first_table, first_column), (second_table, second_column)):
                        lines.extend([
                            f"relationship {lineage()}",
                            f"\tfromColumn: {_relationship_endpoint(table_name, column_name)}",
                            f"\ttoColumn: {_relationship_endpoint(bridge_name, 'RelationshipKey')}",
                            "",
                        ])
                        generated += 1
                    review.append({
                        "code": "RELATIONSHIP_DISTINCT_KEY_BRIDGE_REVIEW",
                        "source": rel_id,
                        "bridge_table": bridge_name,
                        "source_tables": [first_table, second_table],
                        "source_keys": [first_column, second_column],
                        "key_count": len(left_keys | right_keys),
                        "matching_key_count": len(overlap_keys),
                        "message": "Two single-direction links through a distinct-key lookup were generated without modifying source rows. Filter-direction and aggregate parity require Power BI review; source-side selections do not automatically cross-filter the other repeated-key table.",
                    })
                    continue
            review.append({
                "code": "RELATIONSHIP_NO_UNIQUE_SIDE",
                "first_endpoint_profile": left_profile,
                "second_endpoint_profile": right_profile,
                "first_endpoint_duplicate_grain": left_grain,
                "second_endpoint_duplicate_grain": right_grain,
                "candidate_remedies": [
                    "Check whether duplicate dimension keys have identical attributes before considering deduplication.",
                    "Check null or blank relationship keys and source grain.",
                    "If many-to-many is genuinely required, explicitly review bridge/grain and filter direction.",
                    "If duplicate keys have conflicting attributes, do not deduplicate on that key; validate a composite business key or create a curated dimension.",
                    "A distinct-key bridge is only a candidate after visual grain and filter-path checks; never connect unrelated datasource groups.",
                ],
                "source": rel_id,
                "message": (
                    f"Neither relationship endpoint has unique keys: "
                    f"{first_table}.{first_column} ({first_rows} rows, "
                    f"{first_distinct} distinct); {second_table}.{second_column} "
                    f"({second_rows} rows, {second_distinct} distinct). "
                    "No relationship was emitted. Verify business keys and "
                    "aggregation grain; use a validated bridge/dimension model "
                    "or an explicitly approved many-to-many design."
                    + _blank_key_note(first_table, sources[first_table], first_source_column)
                    + _blank_key_note(second_table, sources[second_table], second_source_column)
                ),
            })
            continue

        # Do not silently hide dangling/blank foreign keys in generated models.
        # This is not an automatic blocker for a valid one-side key, but it
        # requires developer review of unmatched-key behavior.
        if from_table in sources:
            foreign_profile = _relationship_key_profile(
                sources[from_table],
                first_source_column if from_table == first_table else second_source_column,
            )
            if foreign_profile.get("blank_rows", 0):
                review.append({
                    "code": "RELATIONSHIP_FOREIGN_KEY_BLANKS_REVIEW",
                    "source": rel_id,
                    "profile": foreign_profile,
                    "message": "Foreign-side relationship key contains blank values; verify Tableau null-key behavior.",
                })

        # A valid one-side key does not guarantee matching fact-side keys.
        # Surface orphaned business keys rather than silently returning a
        # structurally valid but incorrectly filtering semantic model.
        try:
            overlap = _relationship_key_overlap(
                sources[from_table],
                first_source_column if from_table == first_table else second_source_column,
                sources[to_table],
                first_source_column if to_table == first_table else second_source_column,
            )
            if not overlap["columns_found"] or overlap["unmatched_nonblank_rows"]:
                review.append({
                    "code": "RELATIONSHIP_FOREIGN_KEYS_UNMATCHED_REVIEW",
                    "source": rel_id,
                    "overlap": overlap,
                    "message": "Relationship foreign keys include unmatched values or a missing key column; verify expected Tableau behavior.",
                })
        except (OSError, UnicodeError, csv.Error) as exc:
            review.append({
                "code": "RELATIONSHIP_KEY_OVERLAP_PROFILE_FAILED",
                "source": rel_id,
                "message": str(exc),
            })

        lines.append(f"relationship {lineage()}")
        if many_to_many:
            lines.append("\tfromCardinality: many")
        lines.append(f"\tfromColumn: {_relationship_endpoint(from_table, from_column)}")
        if many_to_many:
            lines.append("\ttoCardinality: many")
            lines.append("\tcrossFilteringBehavior: bothDirections")
        lines += [
            f"\ttoColumn: {_relationship_endpoint(to_table, to_column)}",
            "",
        ]

        generated += 1



        if rel.get("target_semantics_status") != "PLANNED":

            review.append({

                "code": "RELATIONSHIP_SEMANTICS_REVIEW_RETAINED",

                "source": rel_id,

                "message": (

                    "Relationship topology was materialized from resolved source endpoints; "

                    "explicit target cardinality/filter/active semantics remain review-gated."

                ),

            })



    if lines:

        path.write_text("\n".join(lines), encoding="utf-8")

    elif path.exists():

        path.unlink()



    return generated



DATE_GRAIN_TOKENS = {
    "yr": {"suffix": "TableauYear", "datatype": "integer", "kind": "YEAR"},
    # Discrete Tableau month (Jan..Dec, pooled across years) versus the
    # continuous month truncation below.
    "mn": {"suffix": "TableauMonthOfYear", "datatype": "integer", "kind": "MONTH_OF_YEAR"},
    "tmn": {"suffix": "TableauMonth", "datatype": "date", "kind": "MONTH_START"},
    "wk": {"suffix": "TableauWeek", "datatype": "date", "kind": "WEEK_START"},
    "week": {"suffix": "TableauWeek", "datatype": "date", "kind": "WEEK_START"},
}


def collect_date_part_requests(
    visual_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """Collect high-confidence Tableau date grains used by report visuals.

    Tableau stores common date shelf semantics in token prefixes.  ``yr`` is a
    year date part and ``tmn`` is a continuous month truncation.  Materializing
    these as helper columns avoids silently plotting daily data in Power BI.
    """

    requests: dict[tuple[str, str, str], dict[str, Any]] = {}

    for visual in visual_plan.get("visuals", []):
        if not isinstance(visual, dict):
            continue

        context_fields = {
            str(item.get("source_field_id")): item
            for item in (visual.get("target_context") or {}).get("fields", [])
            if isinstance(item, dict) and item.get("source_field_id")
        }
        evidence = visual.get("source_visual_evidence") or {}

        def add_request(source_field_id: str | None, token: str | None) -> None:
            grain = DATE_GRAIN_TOKENS.get(str(token or "").casefold())
            field = context_fields.get(str(source_field_id)) if source_field_id else None
            if not grain or not field:
                return
            table = field.get("target_table")
            column = field.get("target_column")
            datatype = str(field.get("source_datatype") or "").casefold()
            if not table or not column or datatype not in {"date", "datetime", "date-time", "timestamp"}:
                return

            helper = f"{column}__{grain['suffix']}"
            key = (str(table), str(column), "wk" if str(token).casefold() == "week" else str(token).casefold())
            requests[key] = {
                "target_table": str(table),
                "source_column": str(column),
                "aggregation_token": "wk" if str(token).casefold() == "week" else str(token).casefold(),
                "helper_column": helper,
                "datatype": grain["datatype"],
                "kind": grain["kind"],
            }

        for shelf in ("rows", "columns"):
            for raw in shelf_items(evidence.get(shelf)):
                parsed = shelf_ref(raw)
                if parsed:
                    add_request(parsed[0], parsed[1])

        for source_filter in evidence.get("filters", []) or []:
            if not isinstance(source_filter, dict):
                continue
            binding = source_filter.get("binding") or {}
            add_request(
                binding.get("source_field_id"),
                binding.get("aggregation_token"),
            )

    return list(requests.values())


def build_semantic_model(

    semantic: Path,

    model: dict[str, Any],

    dax: dict[str, Any],

    manifest_path: Path,

    source_manifest: dict[str, Any],

    review: list[dict[str, Any]],

    visual_plan: dict[str, Any] | None = None,
    metadata_doc: dict[str, Any] | None = None,

) -> dict[str, Any]:

    tables_dir = semantic / "definition" / "tables"

    data_dir = semantic / "Data"

    shutil.rmtree(tables_dir, ignore_errors=True)

    shutil.rmtree(data_dir, ignore_errors=True)

    tables_dir.mkdir(parents=True)

    data_dir.mkdir(parents=True)

    source_index = manifest_tables(source_manifest)

    date_part_requests = collect_date_part_requests(visual_plan or {})
    date_parts_by_table: dict[str, list[dict[str, Any]]] = {}
    date_part_map: dict[tuple[str, str, str], dict[str, str]] = {}
    for request in date_part_requests:
        table_name = str(request["target_table"])
        date_parts_by_table.setdefault(table_name, []).append(request)
        date_part_map[(
            table_name,
            str(request["source_column"]),
            str(request["aggregation_token"]),
        )] = {
            "table": table_name,
            "column": str(request["helper_column"]),
            "datatype": str(request["datatype"]),
        }



    planned_tables = [x for x in model.get("tables", []) if isinstance(x, dict) and x.get("status") == "PLANNED"]

    planned_fields = [x for x in model.get("field_mappings", []) if isinstance(x, dict) and x.get("status") == "PLANNED"]

    sources: dict[str, Path] = {}

    source_tables: list[str] = []



    for item in planned_tables:

        sid, target = item.get("source_object_id"), item.get("target_table")

        entry = source_index.get(str(sid)) if sid else None
        match_method = "SOURCE_OBJECT_ID" if entry else None
        if entry is None:
            entry, match_method = match_materialized_table(
                item,
                planned_fields,
                source_manifest,
            )

        if not sid or not target or not entry:

            review.append({"code": "SOURCE_TABLE_NOT_MATERIALIZED", "source": item.get("source_object_name"), "message": "Planned table could not be matched unambiguously to a materialized source table using source lineage, name, or column-overlap evidence."})

            continue

        if match_method == "COLUMN_OVERLAP":
            review.append({
                "code": "SOURCE_TABLE_MATCHED_BY_COLUMN_LINEAGE",
                "source": item.get("source_object_name"),
                "message": (
                    "The packaged Hyper extract used a different physical table "
                    "name; the source table was matched deterministically from "
                    "its planned physical-column lineage."
                ),
            })

        src = source_file(manifest_path, entry.get("csv_file"))

        if not src.exists():

            review.append({"code": "MATERIALIZED_CSV_MISSING", "source": item.get("source_object_name"), "message": str(src)})

            continue

        dest = data_dir / f"{safe_name(target)}__{hashlib.sha1(str(sid).encode()).hexdigest()[:8]}.csv"

        shutil.copy2(src, dest)

        sources[str(target)] = dest

        source_tables.append(str(target))



    source_norms = {norm(x) for x in source_tables}

    parameters: list[dict[str, Any]] = []

    parameter_by_id: dict[str, dict[str, Any]] = {}

    for p in model.get("parameter_mappings", []):

        if not isinstance(p, dict):

            continue

        if p.get("status") == "PLANNED" and p.get("target_binding_status") == "PLANNED" and p.get("target_table") and p.get("target_column") and parameter_values(p):

            if norm(p["target_table"]) in source_norms:

                review.append({"code": "PARAMETER_TABLE_NAME_COLLISION", "source": p.get("source_parameter_name"), "message": str(p["target_table"])})

                continue

            parameters.append(p)

            if p.get("source_parameter_id"):

                parameter_by_id[str(p["source_parameter_id"])] = p

        else:

            review.append({"code": "PARAMETER_REVIEW_GATE", "source": p.get("source_parameter_name"), "message": "Parameter binding or values are not fully planned."})



    valid_tables = set(source_tables) | {str(p["target_table"]) for p in parameters}

    measures: list[dict[str, Any]] = []
    calculated_columns: list[dict[str, Any]] = []

    model_label_map = readable_calculation_label_map(dax.get("calculations", []))
    dax_calculations = [
        rename_calculation_for_model(c, model_label_map) for c in dax.get("calculations", [])
    ]

    for c in dax_calculations:
        if (
            not isinstance(c, dict)
            or c.get("translation_status") != "GENERATED"
            or not c.get("dax_expression")
        ):
            continue

        if str(c.get("validation_status") or "").upper() in {"FAIL", "FAILED", "INVALID", "ERROR", "REVIEW_REQUIRED", "BLOCKED", "PENDING", "SKIPPED"}:
            review.append({
                "code": "DAX_VALIDATION_NOT_APPROVED",
                "source": c.get("source_calculation_name"),
                "message": "Unverified DAX calculation is not materialized or bound to PBIR visuals.",
            })
            continue

        object_type = str(c.get("planned_target_object_type") or "").upper()

        if object_type == "CALCULATED_COLUMN":
            target_table = str(c.get("target_table") or "")
            if not target_table or target_table not in valid_tables:
                review.append({
                    "code": "DAX_CALCULATED_COLUMN_TARGET_NOT_MATERIALIZED",
                    "source": c.get("source_calculation_name"),
                    "message": target_table or "Calculated column has no resolved target table.",
                })
                continue
            calculated_columns.append(c)
            continue

        if object_type == "REVIEW_REQUIRED":
            recovered_measure = validated_review_measure_candidate(c)
            if recovered_measure is not None:
                c = recovered_measure
                object_type = "MEASURE"

        if object_type == "PARAMETER_DEPENDENT" and parameter_dependent_measure_is_validated(c):
            # The DAX resolver has already validated this candidate and
            # promoted it (artifact_dax_available). Its parameter plumbing is
            # carried by the disconnected parameter tables it references, so it
            # is materialized as a measure rather than silently discarded.
            object_type = "MEASURE"

        if object_type != "MEASURE":
            review.append({
                "code": "DAX_OBJECT_TYPE_DEFERRED",
                "source": c.get("source_calculation_name"),
                "message": "Only explicitly planned measures and calculated columns are materialized; unresolved object types stay review-gated.",
            })
            continue

        if c.get("target_table") and str(c["target_table"]) not in valid_tables:
            review.append({
                "code": "DAX_TARGET_TABLE_NOT_MATERIALIZED",
                "source": c.get("source_calculation_name"),
                "message": str(c["target_table"]),
            })
            continue

        measures.append(c)

    plan_calculation_names = {
        str(c.get("target_name") or "").strip()
        for c in dax_calculations
        if isinstance(c, dict) and str(c.get("target_name") or "").strip()
    }
    measures, stranded_review = prune_measures_with_unmaterialized_references(
        measures, plan_calculation_names
    )
    review.extend(stranded_review)

    # Review-only suggestions become REVIEW - measures in the model. They are never bound to
    # visuals automatically, and they are dropped (with a review item) if they reference
    # anything that is not in the model.
    suggestion_measures = review_only_suggestion_measures(dax_calculations)
    if suggestion_measures:
        combined, stranded_suggestions = prune_measures_with_unmaterialized_references(
            measures + suggestion_measures, plan_calculation_names
        )
        kept_names = {m.get("target_name") for m in combined}
        measures = measures + [m for m in suggestion_measures if m["target_name"] in kept_names]
        review.extend(stranded_suggestions)

    # Reconstruct explicit Tableau categorical groups as calculated columns.
    # This uses only source-authorized bin membership and the uniquely bound
    # physical grouping column; no AI-generated categorical assignments.
    reserved_group_columns = {
        (str(f.get("target_table")), str(f.get("target_field_name")))
        for f in planned_fields if f.get("target_table") and f.get("target_field_name")
    } | {
        (str(c.get("target_table")), str(c.get("target_name")))
        for c in calculated_columns + measures if c.get("target_table") and c.get("target_name")
    }
    occupied_source_ids = {
        str(c.get("source_calculation_id")) for c in calculated_columns + measures
        if c.get("source_calculation_id")
    }
    recovered_groups = recover_categorical_groups(
        metadata_doc or {}, planned_fields, set(source_tables), reserved_group_columns
    )
    recovered_groups = [g for g in recovered_groups
                        if str(g['source_calculation_id']) not in occupied_source_ids]
    calculated_columns.extend(recovered_groups)
    recovered_fixed_lod = recover_fixed_countd_bins(
        metadata_doc or {}, planned_fields, set(source_tables), reserved_group_columns
    )
    recovered_fixed_lod = [c for c in recovered_fixed_lod
                           if str(c['source_calculation_id']) not in occupied_source_ids]
    calculated_columns.extend(recovered_fixed_lod)

    # Reconstruct Tableau top/bottom sets only when the exact membership is
    # computable from the source materialization and the original group
    # definition includes an explicit ranking field and count.
    recovered_topn_sets = recover_topn_set_columns(
        metadata_doc or {}, planned_fields, sources, set(source_tables), reserved_group_columns
    )
    recovered_topn_sets = [item for item in recovered_topn_sets
                           if str(item['source_calculation_id']) not in occupied_source_ids]
    calculated_columns.extend(recovered_topn_sets)

    # Recover aggregate measures at explicit Tableau shelf/Measure Names usage
    # sites, not by pretending a row-level IF is a reusable scalar measure.
    # The exact-period translator proves table, date, metric and parameter
    # lineage before a measure can enter PBIR semantic bindings.
    recovered_aggregates = materialize_visual_period_aggregates(
        dax_calculations, (visual_plan or {}).get("visuals") or [], measures,
        planned_fields=planned_fields,
    )
    if recovered_aggregates:
        measures.extend(recovered_aggregates)

    # Reconstruct an exact source-authored text KPI only when every nested
    # aggregate and display-label dependency is deterministically translatable.
    recovered_kpi_measures, recovered_kpi_visual_keys = recover_kpi_text_measures(
        dax_calculations, (visual_plan or {}).get("visuals") or [], planned_fields, measures
    )
    measures.extend(recovered_kpi_measures)

    # Tableau CASE-based category selectors are dynamic fields, not static
    # calculated columns. Emit native Power BI field parameters only when the
    # complete source CASE choices, model fields, and pcto measure are known.
    field_parameter_specs = identify_field_parameters(
        dax_calculations, (visual_plan or {}).get("visuals") or [],
        planned_fields, parameters, measures, set(source_tables)
    )
    selected_field_parameters = {}
    existing_measure_names = {str(m.get("target_name") or "").casefold() for m in measures}
    for spec in field_parameter_specs.values():
        if spec["pct_measure_name"].casefold() in existing_measure_names:
            continue
        measures.append({
            "target_name": spec["pct_measure_name"],
            "target_table": None,
            "dax_expression": (
                f"DIVIDE([{spec['measure_name']}], "
                f"CALCULATE([{spec['measure_name']}], "
                f"ALLSELECTED({tid(spec['value_table'])})))"
            ),
            "role": "measure", "planned_target_object_type": "MEASURE",
            "validation_status": "PASS", "translation_status": "GENERATED",
            "_internal_field_parameter_visual_key": spec["visual_key"],
        })
        selected_field_parameters[spec["visual_key"]] = spec
        existing_measure_names.add(spec["pct_measure_name"].casefold())
    field_parameter_specs = selected_field_parameters

    # Tableau Top-N by a parameter-selected aggregate cannot be encoded as a
    # PBIR TopN subquery sorted by a DAX measure (Desktop rejects it). Emit a
    # validated worksheet-specific RANKX helper and filter it as an Advanced
    # measure comparison. This preserves the source-authored count and sort.
    topn_helper_specs = []
    for visual in (visual_plan or {}).get("visuals") or []:
        if not isinstance(visual, dict) or visual.get("status") != "PLANNED":
            continue
        candidate = recover_rank_measure(visual, measures, planned_fields, set(source_tables))
        if candidate:
            topn_helper_specs.append(candidate)
            measures.append(candidate["measure"])

    # Bind Tableau COUNTD physical pills to DAX DISTINCTCOUNTNOBLANK,
    # not an implicit Power BI DistinctCount (which includes blanks).
    countd_helpers, physical_countd_map = make_countd_measures(
        visual_plan or {}, planned_fields, set(source_tables), reserved_group_columns
    )
    measures.extend(countd_helpers)

    reference_specs = constant_reference_line_specs(visual_plan or {})
    for spec in reference_specs:
        measures.append({
            "target_name": spec["target_name"],
            "dax_expression": spec["dax_expression"],
            "target_table": None,
            "role": "measure",
            "artifact_generation_review_required": False,
            "_internal_reference_visual_key": spec["visual_key"],
            "_internal_reference_value": spec["value"],
        })

    param_names = {str(p["target_table"]) for p in parameters}
    reserved = set(source_tables) | param_names
    measure_table = None

    if any(not m.get("target_table") for m in measures):
        measure_table = "MigrationMeasures"
        while norm(measure_table) in {norm(x) for x in reserved}:
            measure_table = "_" + measure_table
        reserved.add(measure_table)

    grouped_measures: dict[str, list[dict[str, Any]]] = {name: [] for name in reserved}
    grouped_columns: dict[str, list[dict[str, Any]]] = {name: [] for name in source_tables}
    calc_map: dict[str, dict[str, Any]] = {}
    duplicate_source_ids: set[str] = set()
    reference_line_map: dict[str, list[dict[str, Any]]] = {}

    for c in calculated_columns:
        table = str(c["target_table"])
        grouped_columns.setdefault(table, []).append(c)
        if c.get("source_calculation_id"):
            source_id = str(c["source_calculation_id"])
            if source_id in calc_map:
                duplicate_source_ids.add(source_id)
            calc_map[source_id] = {
                "table": table,
                "name": str(c["target_name"]),
                "object_type": "CALCULATED_COLUMN",
                "role": c.get("role"),
                "dax_expression": c.get("dax_expression"),
                "source_formula": c.get("source_formula"),
            }

    for m in measures:
        table = str(m.get("target_table") or measure_table)
        grouped_measures.setdefault(table, []).append(m)
        if m.get("source_calculation_id"):
            source_id = str(m["source_calculation_id"])
            if source_id in calc_map:
                duplicate_source_ids.add(source_id)
            calc_map[source_id] = {
                "table": table,
                "name": str(m["target_name"]),
                "object_type": "MEASURE",
                "role": m.get("role"),
                "dax_expression": m.get("dax_expression"),
                "source_formula": m.get("source_formula"),
                "translation_status": m.get("translation_status"),
                "validation_status": m.get("validation_status"),
            }
        ref_visual_key = str(m.get("_internal_reference_visual_key") or "")
        if ref_visual_key:
            reference_line_map.setdefault(ref_visual_key, []).append({
                "table": table,
                "name": str(m["target_name"]),
                "value": m.get("_internal_reference_value"),
            })

    for source_id in duplicate_source_ids:
        calc_map.pop(source_id, None)
        review.append({
            "code": "DAX_DUPLICATE_SOURCE_CALCULATION_ID",
            "source": source_id,
            "message": "Multiple emitted targets claim the same Tableau calculation; PBIR semantic binding is withheld.",
        })

    # Use the same verified aggregate contract as Stage 13. Reject duplicate
    # aggregate identities instead of selecting an arbitrary DAX measure.
    aggregate_calc_map = aggregate_index(
        [{**target, "translation_status": "GENERATED", "validation_status": target.get("validation_status")}
         for target in calc_map.values()
         if target.get("object_type") == "MEASURE"],
        require_target=True,
    )

    table_order: list[str] = []
    column_count = 0

    for table in source_tables:
        fields = [
            f for f in planned_fields
            if str(f.get("target_table")) == table
            and f.get("target_field_name")
            and f.get("source_physical_column")
        ]

        if not fields:
            review.append({"code": "TABLE_HAS_NO_PLANNED_COLUMNS", "source": table, "message": "Table skipped."})
            continue

        (tables_dir / f"{safe_name(table)}.tmdl").write_text(
            csv_table_tmdl(
                table,
                fields,
                sources[table],
                grouped_measures.get(table, []),
                review,
                date_parts=date_parts_by_table.get(table, []),
                calculated_columns=grouped_columns.get(table, []),
            ),
            encoding="utf-8",
        )

        table_order.append(table)
        column_count += (
            len(fields)
            + len(date_parts_by_table.get(table, []))
            + len(grouped_columns.get(table, []))
        )

    for p in parameters:
        table = str(p["target_table"])
        field_parameter_spec = next(
            (x for x in field_parameter_specs.values()
             if x["parameter_table"] == table), None
        )
        parameter_doc = (
            field_parameter_tmdl(
                p, field_parameter_spec["entries"], grouped_measures.get(table, []),
                measure_lines, tid, lineage,
            ) if field_parameter_spec else
            parameter_table_tmdl(p, grouped_measures.get(table, []))
        )
        (tables_dir / f"{safe_name(table)}.tmdl").write_text(
            parameter_doc,
            encoding="utf-8",
        )
        table_order.append(table)

    if measure_table:
        (tables_dir / f"{safe_name(measure_table)}.tmdl").write_text(
            measures_table_tmdl(measure_table, grouped_measures[measure_table]),
            encoding="utf-8",
        )
        table_order.append(measure_table)


    bridge_table_names: list[str] = []
    relationship_count = write_relationships(
        semantic / "definition" / "relationships.tmdl",
        model.get("relationships", []),
        planned_fields,
        sources,
        set(table_order),
        review,
        bridge_tables_dir=tables_dir,
        bridge_data_dir=data_dir,
        bridge_table_names=bridge_table_names,
    )
    table_order.extend(bridge_table_names)
    column_count += len(bridge_table_names)

    write_model(semantic / "definition" / "model.tmdl", table_order)

    return {

        "tables": table_order,
        "_source_paths": sources,
        "_planned_fields": planned_fields,

        "source_tables": set(source_tables),

        "parameters": parameter_by_id,

        "calc_map": calc_map,
        "recovered_groups": recovered_groups,
        "recovered_fixed_lod": recovered_fixed_lod,
        "recovered_topn_sets": recovered_topn_sets,
        "recovered_kpi_visual_keys": sorted(recovered_kpi_visual_keys),
        "field_parameter_specs": field_parameter_specs,
        "field_parameter_measure_table": measure_table,
        "aggregate_calc_map": aggregate_calc_map,
        "physical_countd_map": physical_countd_map,

        "reference_line_map": reference_line_map,
        "topn_helper_map": {
            str(spec["visual_key"]): {
                "filter_key": spec["filter_key"],
                "table": str(spec["measure"].get("target_table") or measure_table),
                "name": spec["target_name"],
            }
            for spec in topn_helper_specs
        },

        "date_part_map": date_part_map,

        "columns": column_count,

        "calculated_columns": len(calculated_columns),

        "measures": len(measures),

        "parameter_count": len(parameters),

        "relationship_count": relationship_count,
        "emitted_relationship_edges": _emitted_relationship_edges(
            semantic / "definition" / "relationships.tmdl"
        ),

    }





def shelf_items(value: Any) -> list[str]:

    if value is None:

        return []

    if isinstance(value, list):
        return [str(x) for x in value]

    text = str(value)
    # Tableau can store multiple shelf pills inside a parenthesized expression
    # such as ``([sum:Sales] + [usr:Cumulative %])``. Extract the individual
    # datasource-qualified references so combo/multi-measure visuals retain
    # every encoded field instead of treating the whole expression as one
    # unresolved token.
    refs = re.findall(r"\[[^\]]+\]\.\[[^\]]+\]", text)
    return refs or [text]





def shelf_ref(token: str) -> tuple[str, str | None] | None:
    m = re.match(r"^\[[^\]]+\]\.\[([^\]]+)\]$", token.strip())
    if not m:

        return None

    parts = m.group(1).split(":")

    usr_index = next(
        (index for index, part in enumerate(parts) if part.lower() == "usr"),
        None,
    )
    if usr_index is not None and len(parts) > usr_index + 1:
        # Preserve the outer aggregation/derivation token while resolving the
        # user-calculation identity that follows ``usr``.
        return f"[{parts[usr_index + 1]}]", parts[0]

    if len(parts) >= 3:

        return f"[{':'.join(parts[1:-1])}]", parts[0]

    if len(parts) == 2:

        return f"[{parts[1]}]", parts[0]

    return f"[{parts[0]}]", None





def context_bindings(visual: dict[str, Any]) -> list[tuple[dict[str, Any], str | None]]:

    ctx = visual.get("target_context") or {}

    out: list[tuple[dict[str, Any], str | None]] = []

    for key, kind in (("fields", "field"), ("calculations", "calculation"), ("parameters", "parameter")):

        for item in ctx.get(key, []):

            if isinstance(item, dict):

                x = deepcopy(item)

                x["_kind"] = kind

                out.append((x, None))

    return out





def _normalize_evidence_binding(binding: dict[str, Any]) -> dict[str, Any] | None:
    """Convert canonical visual evidence into the target-context binding shape.

    AI-generated ``target_context`` is useful, but it is not allowed to be the
    only source of truth for report materialization.  The canonical visual
    evidence already contains resolved source/target bindings for shelves and
    filters.  Normalizing those bindings gives report generation a deterministic
    fallback when an AI response omits a field that Tableau actually used on a
    mark (for example AVG(Discount) on a text mark).
    """

    if not isinstance(binding, dict):
        return None

    kind = str(binding.get("binding_kind") or "").strip().upper()
    if kind == "FIELD":
        table = binding.get("target_table")
        column = binding.get("target_column")
        if not table or not column:
            return None
        return {
            "_kind": "field",
            "source_id": binding.get("source_id"),
            "source_field_id": binding.get("source_field_id"),
            "source_field_name": binding.get("field_name"),
            "source_datatype": binding.get("source_datatype"),
            "source_role": binding.get("source_role"),
            "target_table": table,
            "target_column": column,
            "target_reference": binding.get("target_reference"),
            "mapping_status": "PLANNED",
        }

    if kind == "CALCULATION":
        calculation_id = (
            binding.get("source_calculation_id")
            or binding.get("source_field_id")
        )
        if not calculation_id:
            return None
        return {
            "_kind": "calculation",
            "source_id": binding.get("source_id"),
            "source_calculation_id": calculation_id,
            "source_field_id": binding.get("source_field_id"),
            "source_calculation_name": binding.get("target_name")
            or binding.get("field_name"),
            "source_role": binding.get("source_role"),
            "source_datatype": binding.get("source_datatype"),
            "translation_status": binding.get("translation_status"),
        }

    if kind == "PARAMETER":
        parameter_id = (
            binding.get("source_parameter_id")
            or binding.get("source_field_id")
        )
        if not parameter_id:
            return None
        return {
            "_kind": "parameter",
            "source_id": binding.get("source_id"),
            "source_parameter_id": parameter_id,
        }

    return None


def _evidence_bindings(visual: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = visual.get("source_visual_evidence") or {}
    candidates: list[dict[str, Any]] = []

    for key in ("row_axis", "column_axis"):
        item = evidence.get(key)
        if isinstance(item, dict):
            candidates.append(item)

    for encoding in evidence.get("mark_encodings", []) or []:
        if not isinstance(encoding, dict):
            continue
        explicit_binding = encoding.get("binding")
        if isinstance(explicit_binding, dict):
            candidates.append(explicit_binding)

    for source_filter in evidence.get("filters", []) or []:
        if not isinstance(source_filter, dict):
            continue
        binding = source_filter.get("binding")
        if isinstance(binding, dict):
            candidates.append(binding)
        for member_binding in source_filter.get("member_bindings", []) or []:
            if isinstance(member_binding, dict):
                candidates.append(member_binding)

    out: list[dict[str, Any]] = []
    for candidate in candidates:
        normalized = _normalize_evidence_binding(candidate)
        if normalized:
            out.append(normalized)
    return out


def binding_index(visual: dict[str, Any]) -> dict[Any, dict[str, Any]]:
    """Resolve source-qualified fields, giving canonical evidence precedence.

    Canonical worksheet evidence is authoritative for a physical field's
    Power BI table/column. AI context may *enrich* the matching binding, or
    supply a binding absent from canonical evidence, but may not replace a
    contradictory source target. Conflicting records within one provenance
    are ambiguous and withheld. Legacy unscoped lookup is available only
    when the source identity is genuinely unique.
    """
    canonical = list(_evidence_bindings(visual))
    contextual = [item for item, _ in context_bindings(visual)]
    records: dict[tuple[str, str], dict[str, Any]] = {}
    provenance: dict[tuple[str, str], str] = {}
    ambiguous: set[tuple[str, str]] = set()

    def identity(item: dict[str, Any]) -> tuple[Any, ...]:
        kind = str(item.get("_kind") or "").lower()
        if kind == "field":
            return (kind, str(item.get("target_table") or ""),
                    str(item.get("target_column") or ""))
        if kind == "calculation":
            # A canonical calculation need not yet have a target measure.
            # Its identity is its Tableau field, not the proposed AI name.
            return (kind,)
        return (kind,)

    for source_kind, items in (("canonical", canonical), ("context", contextual)):
        for item in items:
            source = str(item.get("source_id") or "")
            for name in ("source_field_id", "source_calculation_id", "source_parameter_id"):
                field_id = item.get(name)
                if not field_id:
                    continue
                key = (source, str(field_id))
                if key in ambiguous:
                    continue
                existing = records.get(key)
                if existing is None:
                    records[key] = dict(item)
                    provenance[key] = source_kind
                    continue
                if identity(existing) != identity(item):
                    if provenance[key] == "canonical" and source_kind == "context":
                        # A conflicting AI target cannot override source evidence.
                        continue
                    ambiguous.add(key)
                    records.pop(key, None)
                    continue
                # Only enrich missing metadata. Keep the source identity,
                # target binding and validated canonical evidence unchanged.
                for prop, value in item.items():
                    if prop not in existing or existing[prop] in (None, ""):
                        existing[prop] = value

    index: dict[Any, dict[str, Any]] = dict(records)
    ids: dict[str, set[str]] = {}
    for source, field_id in records:
        ids.setdefault(field_id, set()).add(source)
    for (source, field_id), item in records.items():
        if len(ids[field_id]) == 1 and not any(
            ambiguous_key[1] == field_id for ambiguous_key in ambiguous
        ):
            index[field_id] = item
    return index


def source_shelf_binding(index: dict[Any, dict[str, Any]], token: str | None) -> tuple[dict[str, Any], str | None] | None:
    """Resolve an explicit Tableau shelf/mark pill in its own data source."""
    parsed = shelf_ref(str(token or ""))
    if not parsed:
        return None
    match = re.match(r"^\[([^\]]+)\]\.\[", str(token or "").strip())
    source = match.group(1) if match else ""
    item = index.get((source, parsed[0]))
    if item is None and source:
        # Accept historical unscoped evidence only if it was recorded with
        # an empty namespace. Never bind an explicit source B token to a
        # similarly named field from source A.
        item = index.get(("", parsed[0]))
    if item is None and not source:
        item = index.get(parsed[0])
    return (item, parsed[1]) if item is not None else None


def shelf_bindings(visual: dict[str, Any], shelf: str) -> list[tuple[dict[str, Any], str | None]]:

    idx = binding_index(visual)

    result = []

    for token in shelf_items((visual.get("source_visual_evidence") or {}).get(shelf)):

        resolved = source_shelf_binding(idx, token)

        if resolved:

            result.append(resolved)

    return result


def mark_bindings(
    visual: dict[str, Any],
    channels: tuple[str, ...] | None = None,
) -> list[tuple[dict[str, Any], str | None]]:
    """Resolve Marks-card references against the visual target context.

    Tableau worksheets can put the value that actually drives a mark on Size,
    Angle, or Color while rows/columns contain dimensions or Tableau special
    fields.  These references are stronger visual evidence than the complete
    worksheet dependency list.
    """

    idx = binding_index(visual)
    allowed = {channel.upper() for channel in channels} if channels else None
    result: list[tuple[dict[str, Any], str | None]] = []

    evidence = visual.get("source_visual_evidence") or {}
    encodings = list(evidence.get("mark_encodings", []) or [])

    if channels:
        priority = {
            channel.upper(): index
            for index, channel in enumerate(channels)
        }
        encodings.sort(
            key=lambda item: priority.get(
                str((item or {}).get("channel") or "").upper(),
                len(priority),
            )
        )

    for encoding in encodings:
        if not isinstance(encoding, dict):
            continue

        channel = str(encoding.get("channel") or "").upper()
        if allowed is not None and channel not in allowed:
            continue

        resolved = source_shelf_binding(idx, encoding.get("source_column"))
        if resolved:
            result.append(resolved)

    return result





def is_axis_scaffold_calculation(binding: dict[str, Any]) -> bool:
    """Identify Tableau calculations used only to position/scale marks.

    Tableau authors often place constant MIN/MAX pills or a WINDOW_MAX(measure)
    multiplier on an axis to reserve canvas space.  Those pills are layout
    scaffolding, not business series.  When another quantitative mark exists,
    Power BI should prefer the mark value rather than render the scaffold as a
    bar/line.  The rule is formula-driven and workbook-independent.
    """
    if str(binding.get("_kind") or "").casefold() != "calculation":
        return False

    formula = " ".join(str(binding.get("source_formula") or "").split())
    if not formula:
        return False

    if re.fullmatch(
        r"(?:MIN|MAX)\s*\(\s*[-+]?\d+(?:\.\d+)?\s*\)",
        formula,
        flags=re.IGNORECASE,
    ):
        return True

    if re.fullmatch(r"[-+]?\d+(?:\.\d+)?", formula):
        return True

    if re.fullmatch(
        r"WINDOW_MAX\s*\(.*\)\s*\*\s*[-+]?\d+(?:\.\d+)?",
        formula,
        flags=re.IGNORECASE,
    ):
        return True

    return False


def is_measure(binding: dict[str, Any], aggregation: str | None) -> bool:

    if binding.get("_kind") == "calculation":
        # Tableau dimensions can be calculations (bins, groups, labels).
        # Treat them as categorical unless source/model evidence says they are
        # quantitative measures.  This prevents dimension calculations such as
        # Age (bin) from becoming a chart value merely because they are DAX.
        role = str(binding.get("source_role") or "").casefold()
        if role == "dimension":
            return False
        return True

    if binding.get("_kind") == "field":

        role_is_measure = (
            str(binding.get("source_role") or "").casefold() == "measure"
        )

        aggregation_is_measure = (
            bool(aggregation)
            and str(aggregation).casefold() in (set(AGGREGATION_FUNCTIONS) | {"ctd", "cntd"})
        )

        # Tableau shelf tokens such as yr/tmn/mn are date derivations, not
        # numeric aggregations.  Treat only known aggregation functions as
        # evidence that a dimension-like field belongs in a value bucket.
        return role_is_measure or aggregation_is_measure

    return False





def column_projection(
    table: str,
    column: str,
    aggregation: str | bool | None,
) -> dict[str, Any]:
    """Create a PBIR column/aggregation projection preserving Tableau agg."""

    token: str | None
    if aggregation is True:
        token = "sum"
    elif aggregation in {False, None, ""}:
        token = None
    else:
        token = str(aggregation).strip().casefold()

    function = AGGREGATION_FUNCTIONS.get(token) if token else None

    if function is not None:
        field = {
            "Aggregation": {
                "Expression": {
                    "Column": {
                        "Expression": {
                            "SourceRef": {"Entity": table}
                        },
                        "Property": column,
                    }
                },
                "Function": function,
            }
        }
        label_map = {
            0: "Sum",
            1: "Average",
            2: "DistinctCount",
            3: "Min",
            4: "Max",
            5: "Count",
            6: "Median",
            7: "StandardDeviation",
            8: "Variance",
        }
        label = label_map.get(function, "Aggregate")
        qref = f"{label}({table}.{column})"
        native = f"{label} of {column}"
    else:
        field = {
            "Column": {
                "Expression": {
                    "SourceRef": {"Entity": table}
                },
                "Property": column,
            }
        }
        qref = f"{table}.{column}"
        native = column

    return {
        "field": field,
        "queryRef": qref,
        "nativeQueryRef": native,
    }



def projection(binding: dict[str, Any], aggregation: str | None, semantic: dict[str, Any]) -> dict[str, Any] | None:

    kind = binding.get("_kind")

    if kind == "field":

        table, column = binding.get("target_table"), binding.get("target_column")

        if binding.get("mapping_status") != "PLANNED" or not table or not column or str(table) not in semantic["tables"]:

            return None

        date_token = str(aggregation or "").strip().casefold()
        if date_token == "week":
            date_token = "wk"
        date_part = (semantic.get("date_part_map") or {}).get(
            (str(table), str(column), date_token)
        )
        if date_part:
            return column_projection(
                str(date_part["table"]),
                str(date_part["column"]),
                None,
            )

        if date_token in {"ctd", "countd"}:
            countd_target = (semantic.get("physical_countd_map") or {}).get((str(table), str(column)))
            if countd_target:
                return {"field": {"Measure": {"Expression": {"SourceRef": {"Entity": countd_target["table"]}},
                                               "Property": countd_target["name"]}},
                        "queryRef": f"{countd_target['table']}.{countd_target['name']}",
                        "nativeQueryRef": countd_target["name"]}
            # Never substitute implicit DISTINCTCOUNT: it would count blanks
            # that Tableau COUNTD explicitly excludes.
            return None

        aggregation_token: str | bool | None = None
        if aggregation and str(aggregation).casefold() in AGGREGATION_FUNCTIONS:
            aggregation_token = str(aggregation)
        elif str(binding.get("source_role") or "").casefold() == "measure":
            aggregation_token = "sum"

        return column_projection(
            str(table),
            str(column),
            aggregation_token,
        )

    if kind == "calculation":

        source_id = str(binding.get("source_calculation_id") or "")
        token = str(aggregation or "").strip().casefold()
        canonical_aggregate = {
            "ctd": "countd", "countd": "countd", "distinctcount": "countd",
            "sum": "sum", "avg": "avg", "min": "min", "max": "max",
            "cnt": "count", "count": "count",
        }.get(token)
        aggregate_target = (
            (semantic.get("aggregate_calc_map") or {}).get((source_id, canonical_aggregate))
            if canonical_aggregate else None
        )
        if aggregate_target:
            return {
                "field": {"Measure": {"Expression": {"SourceRef": {"Entity": aggregate_target["table"]}},
                                       "Property": aggregate_target["name"]}},
                "queryRef": f"{aggregate_target['table']}.{aggregate_target['name']}",
                "nativeQueryRef": aggregate_target["name"],
            }

        target = semantic["calc_map"].get(source_id)

        if not target:
            return None

        if str(target.get("object_type") or "").upper() == "CALCULATED_COLUMN":
            aggregation_token: str | bool | None = None
            if aggregation and str(aggregation).casefold() in AGGREGATION_FUNCTIONS:
                aggregation_token = str(aggregation)
            elif str(target.get("role") or binding.get("source_role") or "").casefold() == "measure":
                aggregation_token = "sum"
            return column_projection(
                str(target["table"]),
                str(target["name"]),
                aggregation_token,
            )

        return {
            "field": {"Measure": {"Expression": {"SourceRef": {"Entity": target["table"]}}, "Property": target["name"]}},
            "queryRef": f"{target['table']}.{target['name']}",
            "nativeQueryRef": target["name"],
        }

    if kind == "parameter":

        p = semantic["parameters"].get(str(binding.get("source_parameter_id")))

        return column_projection(str(p["target_table"]), str(p["target_column"]), False) if p else None

    return None





def unique_projections(items: list[dict[str, Any]]) -> list[dict[str, Any]]:

    seen, out = set(), []

    for item in items:

        key = item.get("queryRef")

        if key not in seen:

            seen.add(key)

            out.append(item)

    return out





AGGREGATION_FUNCTIONS = {

    "sum": 0,

    "avg": 1,

    "average": 1,

    "distinctcount": 2,

    "countd": 2,

    "min": 3,

    "max": 4,

    "count": 5,

    "countnonnull": 5,

    "median": 6,

    "stddev": 7,

    "standarddeviation": 7,

    "variance": 8,

    "var": 8,

}





def filter_numeric_literal(value: Any, datatype: Any = None) -> dict[str, Any]:

    try:

        number = Decimal(str(value))

    except (InvalidOperation, ValueError, TypeError) as exc:

        raise ArtifactGenerationError(f"Invalid numeric filter bound: {value}") from exc



    dtype = str(datatype or "").strip().casefold()

    if dtype in {"integer", "int", "int64", "whole", "bigint"} and number == number.to_integral_value():

        encoded = f"{int(number)}L"

    else:

        encoded = f"{format(number, 'f')}D"

    return {"Literal": {"Value": encoded}}





def filter_column_expression(table_ref: str, column: str, aggregation_token: Any = None) -> dict[str, Any] | None:

    column_expr = {

        "Column": {

            "Expression": {"SourceRef": table_ref},

            "Property": str(column),

        }

    }

    token = str(aggregation_token or "none").strip().casefold()

    if token in {"", "none", "attr"}:

        return column_expr

    function = AGGREGATION_FUNCTIONS.get(token)

    if function is None:

        return None

    return {

        "Aggregation": {

            "Expression": column_expr,

            "Function": function,

        }

    }





def build_quantitative_range_filter(source_filter: dict[str, Any]) -> dict[str, Any] | None:

    if source_filter.get("filter_class") != "quantitative":

        return None

    if source_filter.get("included_values") != "in-range":

        return None

    if source_filter.get("target_strategy") != "POWER_BI_ADVANCED_FILTER":

        return None

    if source_filter.get("migration_status") != "PLANNED":

        return None



    binding = source_filter.get("binding") or {}

    if binding.get("binding_kind") != "FIELD" or binding.get("binding_status") != "PLANNED":

        return None

    if binding.get("special_field"):

        return None



    table = binding.get("target_table")

    column = binding.get("target_column")

    minimum = source_filter.get("minimum")

    maximum = source_filter.get("maximum")

    if not table or not column or minimum is None or maximum is None:

        return None



    aggregate_token = binding.get("aggregation_token")

    field_expr = filter_column_expression({"Entity": str(table)}, str(column), aggregate_token)

    condition_expr = filter_column_expression({"Source": "f"}, str(column), aggregate_token)

    if field_expr is None or condition_expr is None:

        return None



    try:

        lower = filter_numeric_literal(minimum, binding.get("source_datatype"))

        upper = filter_numeric_literal(maximum, binding.get("source_datatype"))

    except ArtifactGenerationError:

        return None



    return {

        "name": hex_id(),

        "field": field_expr,

        "type": "Advanced",

        "filter": {

            "Version": 2,

            "From": [{"Name": "f", "Entity": str(table), "Type": 0}],

            "Where": [

                {

                    "Condition": {

                        "Between": {

                            "Expression": condition_expr,

                            "LowerBound": lower,

                            "UpperBound": upper,

                        }

                    }

                }

            ],

        },

    }


def filter_member_literal(value: Any, datatype: Any = None) -> dict[str, Any] | None:
    """Encode a scalar value for a PBIR categorical In filter."""

    if isinstance(value, bool):
        return {"Literal": {"Value": "true" if value else "false"}}

    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        try:
            return filter_numeric_literal(value, datatype)
        except ArtifactGenerationError:
            return None

    if value is None:
        return None

    return {"Literal": {"Value": literal(value)}}


def build_categorical_basic_filter(source_filter: dict[str, Any], semantic: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if source_filter.get("filter_class") != "categorical":
        return None

    if source_filter.get("target_strategy") != "POWER_BI_BASIC_FILTER":
        return None

    if source_filter.get("migration_status") != "PLANNED":
        return None

    binding = source_filter.get("binding") or {}
    if binding.get("binding_kind") != "FIELD" or binding.get("binding_status") != "PLANNED":
        return None

    if binding.get("special_field"):
        return None

    table = binding.get("target_table")
    column = binding.get("target_column")
    datatype = binding.get("source_datatype")

    date_token = str(binding.get("aggregation_token") or "").strip().casefold()
    if date_token == "week":
        date_token = "wk"
    if semantic and table and column and date_token in DATE_GRAIN_TOKENS:
        date_part = (semantic.get("date_part_map") or {}).get(
            (str(table), str(column), date_token)
        )
        if date_part:
            table = date_part.get("table")
            column = date_part.get("column")
            datatype = date_part.get("datatype")

    members = source_filter.get("members") or []

    if not table or not column or not members:
        return None

    values = []
    for member in members:
        encoded = filter_member_literal(member, datatype)
        if encoded is None:
            return None
        values.append([encoded])

    field_expr = {
        "Column": {
            "Expression": {"SourceRef": {"Entity": str(table)}},
            "Property": str(column),
        }
    }

    condition_expr = {
        "Column": {
            "Expression": {"SourceRef": {"Source": "f"}},
            "Property": str(column),
        }
    }

    return {
        "name": hex_id(),
        "field": field_expr,
        "type": "Categorical",
        "filter": {
            "Version": 2,
            "From": [{"Name": "f", "Entity": str(table), "Type": 0}],
            "Where": [
                {
                    "Condition": {
                        "In": {
                            "Expressions": [condition_expr],
                            "Values": values,
                        }
                    }
                }
            ],
        },
    }





def semantic_measure_target(
    binding: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, str] | None:
    """Resolve a PBIR filter to one verified measure, never by arbitrary alias.

    An explicit source id is authoritative: if present but unresolved, do not
    silently bind to an identically named measure from another calculation.
    """
    calc_map = semantic.get("calc_map") or {}
    ids = [str(binding[k]) for k in ("source_calculation_id", "source_field_id")
           if binding.get(k) is not None and str(binding[k]).strip()]
    if ids:
        matches = [calc_map[id_] for id_ in dict.fromkeys(ids) if id_ in calc_map]
        if len(matches) != 1:
            return None
        return matches[0] if verified_measure_target(matches[0]) else None

    wanted = norm(binding.get("target_measure_name") or binding.get("target_name") or binding.get("field_name"))
    if not wanted:
        return None
    matches = [target for target in calc_map.values()
               if norm(target.get("name")) == wanted and verified_measure_target(target)]
    unique = {(str(target.get("table")), str(target.get("name"))) for target in matches}
    return matches[0] if len(matches) == 1 and len(unique) == 1 else None


def dax_returns_numeric_flag(expression: Any) -> bool:
    """True when a measure's DAX ends in ``IF(<condition>, 1, 0)``.

    Tableau boolean calculations are sometimes translated to a 1/0 flag.  A
    Power BI measure filter must compare against the same type the measure
    returns: ``= true`` never matches a numeric 1/0 measure, so the filter would
    silently not restrict anything.
    """

    text = re.sub(r"\s+", "", str(expression or ""))
    if not text:
        return False
    tail = re.split(r"RETURN", text, flags=re.IGNORECASE)[-1]
    return bool(re.match(r"IF\(.*,1,0\)$", tail, flags=re.IGNORECASE))


def build_calculation_scalar_filter(
    source_filter: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, Any] | None:
    """Materialize a simple calculation filter as a measure comparison.

    This is used for review-safe Tableau boolean/scalar filters such as
    ``<calculation> = TRUE`` or a top/bottom rank predicate.  Compound
    calculation filter semantics remain deferred.
    """
    if source_filter.get("filter_class") != "categorical":
        return None
    if source_filter.get("target_strategy") != "POWER_BI_ADVANCED_FILTER":
        return None
    if source_filter.get("migration_status") != "PLANNED":
        return None

    binding = source_filter.get("binding") or {}
    if binding.get("binding_kind") != "CALCULATION":
        return None
    if not binding.get("artifact_dax_available"):
        return None

    members = source_filter.get("members") or []
    if len(members) != 1:
        return None

    target = semantic_measure_target(binding, semantic)
    if not target:
        return None

    table = str(target.get("table") or "")
    measure = str(target.get("name") or "")
    if not table or not measure:
        return None

    member = members[0]
    if isinstance(member, bool) and dax_returns_numeric_flag(target.get("dax_expression")):
        # The measure returns 1/0, so filter on 1/0 rather than true/false.
        right = filter_member_literal(1 if member else 0, "integer")
    else:
        right = filter_member_literal(member, binding.get("source_datatype"))
    if right is None:
        return None

    field_expr = {
        "Measure": {
            "Expression": {"SourceRef": {"Entity": table}},
            "Property": measure,
        }
    }
    condition_expr = {
        "Measure": {
            "Expression": {"SourceRef": {"Source": "m"}},
            "Property": measure,
        }
    }

    return {
        "name": hex_id(),
        "field": field_expr,
        "type": "Advanced",
        "filter": {
            "Version": 2,
            "From": [{"Name": "m", "Entity": table, "Type": 0}],
            "Where": [
                {
                    "Condition": {
                        "Comparison": {
                            "ComparisonKind": 0,
                            "Left": condition_expr,
                            "Right": right,
                        }
                    }
                }
            ],
        },
    }



def build_calculation_numeric_range_filter(
    source_filter: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, Any] | None:
    """Compile a numeric Tableau range on a verified DAX measure.

    Do not drop the filter if the measure cannot be bound or the bounds are
    invalid.  A measure filter is intentionally review-gated by the calling
    runtime builder until Tableau/Power BI filter-context parity is checked.
    """
    if not (
        source_filter.get("filter_class") == "quantitative"
        and source_filter.get("included_values") == "in-range"
        and source_filter.get("target_strategy") == "POWER_BI_ADVANCED_FILTER"
        and source_filter.get("migration_status") in {"PLANNED", "REVIEW_REQUIRED"}
    ):
        return None
    if (source_filter.get("migration_status") == "REVIEW_REQUIRED"
            and source_filter.get("review_reason") != "FILTER_CALCULATION_REVIEW_REQUIRED"):
        return None
    binding = source_filter.get("binding") or {}
    if binding.get("binding_kind") != "CALCULATION" or not binding.get("artifact_dax_available"):
        return None
    target = semantic_measure_target(binding, semantic)
    if not target or not target.get("table") or not target.get("name"):
        return None
    try:
        lower_decimal = Decimal(str(source_filter.get("minimum")))
        upper_decimal = Decimal(str(source_filter.get("maximum")))
        if not (lower_decimal.is_finite() and upper_decimal.is_finite() and lower_decimal <= upper_decimal):
            return None
        lower = filter_numeric_literal(lower_decimal, binding.get("source_datatype"))
        upper = filter_numeric_literal(upper_decimal, binding.get("source_datatype"))
    except (ArtifactGenerationError, InvalidOperation, ValueError, TypeError):
        return None
    table, measure = str(target["table"]), str(target["name"])
    field_expr = {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": measure}}
    condition_expr = {"Measure": {"Expression": {"SourceRef": {"Source": "m"}}, "Property": measure}}
    return {
        "name": hex_id(), "field": field_expr, "type": "Advanced",
        "filter": {"Version": 2,
                   "From": [{"Name": "m", "Entity": table, "Type": 0}],
                   "Where": [{"Condition": {"Between": {
                       "Expression": condition_expr, "LowerBound": lower, "UpperBound": upper,
                   }}}]},
    }


def is_unselected_dashboard_action_filter(source_filter: dict[str, Any]) -> bool:
    """Recognize an *unselected* Tableau action filter, not a fixed predicate.

    An action-only filter carries a dynamic dashboard interaction; absent a
    selection it imposes no fixed row restriction. We may reproduce the
    default view, but must separately flag the missing interactive behavior.
    """
    if not isinstance(source_filter, dict):
        return False
    if str(source_filter.get("filter_class") or "").casefold() != "categorical":
        return False
    if not source_filter.get("action_filter"):
        return False
    if source_filter.get("included_values") not in (None, "", "all"):
        return False
    if source_filter.get("members") or source_filter.get("minimum") is not None or source_filter.get("maximum") is not None:
        return False
    groups = source_filter.get("group_filters") or []
    return bool(groups) and all(
        isinstance(group, dict)
        and str(group.get("function") or "").casefold() == "level-members"
        and group.get("member") in (None, "")
        and bool(group.get("action_filter"))
        for group in groups
    )


def is_noop_tableau_filter(source_filter: dict[str, Any]) -> bool:
    """Return True when Tableau serialized an explicit *All* filter.

    Tableau often writes a categorical ``level-members`` filter with no
    selected members simply to preserve the worksheet filter shelf/UI state.
    It does not restrict rows. Treating that metadata as an unmaterializable
    filter creates false developer-review warnings and, worse, encourages a
    later implementation to invent filtering that was never present.
    """
    if str(source_filter.get("filter_class") or "").casefold() != "categorical":
        return False
    if source_filter.get("action_filter"):
        return False
    if source_filter.get("included_values") not in (None, "", "all"):
        return False
    if source_filter.get("members"):
        return False

    groups = [
        item for item in (source_filter.get("group_filters") or [])
        if isinstance(item, dict)
    ]
    if not groups:
        return False
    # Tableau serializes unrestricted `level-members` filters inside
    # structural `order` and `end` wrappers. Neither wrapper selects rows.
    # Actual top/bottom membership or ranking evidence must still block the
    # no-op shortcut; require an explicit empty level-members node and reject
    # every unknown function/member/action payload.
    structural = {"level-members", "order", "end"}
    functions = {str(item.get("function") or "").strip().casefold() for item in groups}
    return (
        "level-members" in functions
        and functions.issubset(structural)
        and all(
            item.get("member") in (None, "")
            and not item.get("action_filter")
            and not any(item.get(name) not in (None, "") for name in (
                "count", "end", "units", "direction", "expression", "value", "top", "bottom"
            ))
            for item in groups
        )
    )


def build_source_topn_filter(source_filter: dict[str, Any], visual: dict[str, Any],
                             semantic: dict[str, Any]) -> dict[str, Any] | None:
    """Compile *source-authored* Tableau Top/Bottom-N into a PBIR visual filter.

    No AI guesses: the category must be the actual filtered shelf field and
    the numeric order expression must resolve to one physical field on that
    same table. The latter restriction intentionally excludes cross-table
    rankings without proven relationship/filter paths, INDEX partitions,
    calculations and unsupported ties/aggregation semantics.
    """
    if not isinstance(source_filter, dict) or not isinstance(visual, dict):
        return None
    if (source_filter.get("filter_class") != "categorical"
            or source_filter.get("target_strategy") != "POWER_BI_BASIC_FILTER"
            or source_filter.get("migration_status") != "PLANNED"
            or source_filter.get("members") or source_filter.get("action_filter")):
        return None
    groups = source_filter.get("group_filters") or []
    if not isinstance(groups, list) or not groups or any(not isinstance(g, dict) for g in groups):
        return None
    ends = [g for g in groups if str(g.get("function") or "").casefold() == "end"]
    orders = [g for g in groups if str(g.get("function") or "").casefold() == "order"]
    levels = [g for g in groups if str(g.get("function") or "").casefold() == "level-members"]
    if (len(ends) != 1 or len(orders) != 1 or len(levels) != 1
            or len(groups) != 3 or any(g.get("action_filter") for g in groups)):
        return None
    end, order = ends[0], orders[0]
    count_text = str(end.get("count") or "").strip()
    if not count_text.isdecimal():
        return None
    count = int(count_text)
    if count <= 0 or count > 100000 or str(end.get("units") or "records").lower() != "records":
        return None
    end_kind = str(end.get("end") or "").lower()
    direction = str(order.get("direction") or "").upper()
    if end_kind not in {"top", "bottom"} or direction not in {"ASC", "DESC"}:
        return None
    # Source Top/Bottom and the authored sort must point in the same direction.
    if (end_kind == "top") != (direction == "DESC"):
        return None
    binding = source_filter.get("binding") or {}
    if (binding.get("binding_kind") != "FIELD" or binding.get("binding_status") != "PLANNED"
            or binding.get("special_field") or binding.get("aggregation_token") not in {None, "none"}):
        return None
    table, column = str(binding.get("target_table") or ""), str(binding.get("target_column") or "")
    source_id = str(binding.get("source_id") or "")
    field_id = str(binding.get("source_field_id") or "")
    if not table or not column or table not in semantic.get("tables", []) or not source_id or not field_id:
        return None
    # The ranking category must really occur on the visual's row/column axis.
    evidence = visual.get("source_visual_evidence") or {}
    axes = list(evidence.get("row_axis_components") or []) + list(evidence.get("column_axis_components") or [])
    if not any(isinstance(a, dict) and a.get("source_id") == source_id
               and a.get("source_field_id") == field_id for a in axes):
        return None
    if str(levels[0].get("level") or "").strip("[]").split(":")[-1].lower() not in {
        field_id.strip("[]").casefold(), str(binding.get("field_name") or "").casefold(),
    }:
        # The Tableau filter level may be a token such as none:Category:nk.
        level_token = str(levels[0].get("level") or "").strip("[]").split(":")
        if len(level_token) < 2 or level_token[1].casefold() != field_id.strip("[]").casefold():
            return None
    expression = str(order.get("expression") or "").strip()
    match = re.fullmatch(r"(SUM|AVG|MIN|MAX)\s*\(\s*\[([^\]]+)\]\s*\)", expression, re.IGNORECASE)
    if not match:
        return None
    aggregation, target_source_field = match.group(1).lower(), "[" + match.group(2) + "]"
    candidates = [item for item in (visual.get("target_context") or {}).get("fields") or []
                  if isinstance(item, dict) and item.get("source_id") == source_id
                  and item.get("source_field_id") == target_source_field
                  and item.get("target_table") == table
                  and item.get("mapping_status") == "PLANNED"
                  and str(item.get("source_datatype") or "").casefold() in {"integer", "real", "number", "float", "decimal", "double"}
                  and item.get("target_column")]
    if len(candidates) != 1:
        return None
    measure_column = str(candidates[0]["target_column"])
    function = AGGREGATION_FUNCTIONS.get(aggregation)
    if function is None:
        return None
    alias = "t"
    expr = lambda name: {"Column": {"Expression": {"SourceRef": {"Source": alias}}, "Property": name}}
    # Microsoft PBIR Top-N structure uses an In condition against a ranked
    # subquery. Do not use bare VisualTopN: some Desktop versions render it
    # as an empty chart despite passing schema validation.
    query = {
        "Version": 2,
        "From": [{"Name": alias, "Entity": table, "Type": 0}],
        "Select": [{**expr(column), "Name": "field"}],
        "OrderBy": [{"Direction": 2 if direction == "DESC" else 1,
                     "Expression": {"Aggregation": {"Expression": expr(measure_column), "Function": function}}}],
        "Top": count,
    }
    return {
        "name": hex_id(),
        "field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}},
        "type": "TopN",
        "howCreated": "User",
        "filter": {
            "Version": 2,
            "From": [
                {"Name": "subquery", "Expression": {"Subquery": {"Query": query}}, "Type": 2},
                {"Name": alias, "Entity": table, "Type": 0},
            ],
            "Where": [{"Condition": {"In": {"Expressions": [expr(column)],
                                         "Table": {"SourceRef": {"Source": "subquery"}}}}}],
        },
    }


def recover_verified_scalar_filter_visuals(
    visual_plan: dict[str, Any], semantic: dict[str, Any]
) -> dict[str, Any]:
    """Re-evaluate a narrow stale review gate *after* the measure is emitted.

    An AI plan can mark a numeric Tableau KPI filter REVIEW_REQUIRED before
    its DAX measure is generated. Once the final semantic model actually
    contains the exact measure, preserve the quantitative range and allow a
    single-measure KPI to be emitted. This never promotes mixed marks, table
    calculations, unresolved axes, ranking or arbitrary review reasons.
    """
    from copy import deepcopy
    result = deepcopy(visual_plan)
    for visual in result.get("visuals") or []:
        if not isinstance(visual, dict):
            continue
        if (visual.get("status") != "REVIEW_REQUIRED"
                or set(visual.get("review_reasons") or []) != {"FILTER_CALCULATION_REVIEW_REQUIRED"}
                or str(visual.get("target_visual_type") or "") not in {"MULTI_ROW_CARD", "CARD"}):
            continue
        evidence = visual.get("source_visual_evidence") or {}
        if (evidence.get("rows") or evidence.get("columns")
                or evidence.get("reference_lines") or evidence.get("computed_sorts")
                or evidence.get("compound_row_axis") or evidence.get("compound_column_axis")
                or len(set(str(m).casefold() for m in evidence.get("mark_classes") or [])) > 1):
            continue
        source_filters = evidence.get("filters") or []
        if not isinstance(source_filters, list) or len(source_filters) != 1:
            continue
        source_filter = source_filters[0]
        if (not isinstance(source_filter, dict)
                or source_filter.get("review_reason") != "FILTER_CALCULATION_REVIEW_REQUIRED"):
            continue
        generated = build_calculation_numeric_range_filter(source_filter, semantic)
        if generated is None:
            continue
        # Require the source's filtered measure to be actually displayed on
        # the same KPI, not merely present among tooltip/context dependencies.
        binding = source_filter.get("binding") or {}
        source_id = str(binding.get("source_calculation_id") or binding.get("source_field_id") or "")
        if not source_id:
            continue
        displayed = [item for item in (visual.get("target_context") or {}).get("calculations") or []
                     if isinstance(item,dict) and str(item.get("source_calculation_id") or "") == source_id
                     and item.get("artifact_dax_available") is True]
        if len(displayed) != 1:
            continue
        source_filter["migration_status"] = "PLANNED"
        source_filter["review_reason"] = None
        visual["status"] = "PLANNED"
        visual["review_reasons"] = []
        visual["review_notes"] = []
        visual["review_resolution"] = {
            "status": "RESOLVED", "method": "VALIDATED_NUMERIC_MEASURE_FILTER",
            "blockers": [],
        }
        visual["developer_review_required"] = False
    return result



def recover_verified_primary_axis_charts(
    visual_plan: dict[str, Any], semantic: dict[str, Any]
) -> dict[str, Any]:
    """Recover an actual, strictly bound native chart after model emission.

    A visual plan can be review-gated by a calculation that is present only in
    the Tableau *context* or its mark label, even though the actual numerical
    axis was subsequently translated and validated. Recover the chart only
    when its two physical shelves unambiguously identify one category and one
    verified emitted measure. Never infer fields from contextual dependencies,
    drop filters, or convert a complex/layered Tableau chart. Optional labels
    not reproduced remain explicitly documented for developer review; this is
    native *chart coverage*, not a claim of full Tableau presentation parity.
    """
    from copy import deepcopy
    result = deepcopy(visual_plan)
    for visual in result.get("visuals") or []:
        if not isinstance(visual, dict) or visual.get("status") != "REVIEW_REQUIRED":
            continue
        if visual.get("target_visual_type") not in {"CLUSTERED_BAR_CHART", "CLUSTERED_COLUMN_CHART"}:
            continue
        if set(visual.get("review_reasons") or []) != {"AXIS_CALCULATION_REVIEW_REQUIRED"}:
            continue
        evidence = visual.get("source_visual_evidence") or {}
        if not isinstance(evidence, dict) or any(evidence.get(k) for k in (
            "filters", "reference_lines", "computed_sorts", "compound_row_axis", "compound_column_axis"
        )):
            continue
        if set(str(mark).strip().casefold() for mark in evidence.get("mark_classes") or []) - {"automatic"}:
            continue
        rows = evidence.get("row_axis_components") or []
        columns = evidence.get("column_axis_components") or []
        if not isinstance(rows, list) or not isinstance(columns, list) or len(rows) != 1 or len(columns) != 1:
            continue
        axes = [rows[0], columns[0]]
        if any(not isinstance(axis, dict) or not axis.get("raw_expression") for axis in axes):
            continue
        if any(str(evidence.get(key) or "").strip() != str(axis["raw_expression"]).strip()
               for key, axis in (("rows", rows[0]), ("columns", columns[0]))):
            continue
        kinds = [str(axis.get("binding_kind") or "").upper() for axis in axes]
        if sorted(kinds) != ["CALCULATION", "FIELD"]:
            continue
        cat = axes[kinds.index("FIELD")]
        value = axes[kinds.index("CALCULATION")]
        if (cat.get("binding_status") != "PLANNED" or
            str(cat.get("source_datatype") or "").casefold() not in {"string", "text", "date", "datetime"} or
            value.get("artifact_dax_available") is not True or
            value.get("binding_status") != "PLANNED"):
            continue
        cat_binding = _normalize_evidence_binding(cat)
        value_binding = _normalize_evidence_binding(value)
        if not cat_binding or not value_binding:
            continue
        cat_projection = projection(cat_binding, cat.get("aggregation_token"), semantic)
        measure_projection = projection(value_binding, value.get("aggregation_token"), semantic)
        if (not cat_projection or not measure_projection or
            "Column" not in cat_projection.get("field", {}) or
            "Measure" not in measure_projection.get("field", {})):
            continue
        source_calc_id = str(value.get("source_field_id") or "")
        emitted = (semantic.get("calc_map") or {}).get(source_calc_id)
        if (not emitted or not verified_measure_target(emitted) or
            not str(emitted.get("dax_expression") or "").strip() or
            str(measure_projection.get("nativeQueryRef")) != str(emitted.get("name"))):
            continue
        # The encodings can contain an optional Tableau label that has not
        # been translated. Do not pretend it is present, or count label parity.
        encodings = evidence.get("mark_encodings") or []
        if not isinstance(encodings, list) or any(
            not isinstance(enc, dict) or str(enc.get("channel") or "").upper() not in {"COLOR", "TEXT", "LABEL"}
            for enc in encodings
        ):
            continue
        if any(str(enc.get("channel") or "").upper() == "COLOR" and
               str(enc.get("source_column") or "").strip() != str(cat.get("raw_expression") or "").strip()
               for enc in encodings):
            continue
        label_review = any(str(enc.get("channel") or "").upper() in {"TEXT", "LABEL"}
                           for enc in encodings)
        visual["status"] = "PLANNED"
        visual["review_reasons"] = []
        visual["artifact_generation_status"] = "GENERATED_WITH_REVIEW" if label_review else "GENERATED"
        visual["developer_review_required"] = label_review
        visual["_source_label_review_required"] = label_review
        visual["review_resolution"] = {
            "status": "RESOLVED_MAIN_AXES_WITH_LABEL_REVIEW" if label_review else "RESOLVED",
            "method": "VERIFIED_EMITTED_SHELF_MEASURE_AND_SOURCE_CATEGORY",
            "blockers": ["TABLEAU_TEXT_LABEL_NOT_TRANSLATED"] if label_review else [],
        }
    return result


def visual_filter_config(
    visual: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, Any] | None:

    filters = (visual.get("source_visual_evidence") or {}).get("filters") or []

    if not filters:

        return {}



    generated: list[dict[str, Any]] = []
    noop_seen = False

    for source_filter in filters:

        if not isinstance(source_filter, dict):

            return None

        if is_noop_tableau_filter(source_filter) or is_unselected_dashboard_action_filter(source_filter):
            noop_seen = True
            continue

        # Tableau's Measure Names filter selects displayed series. It is not
        # a data-row predicate. Represent selection through complete projected
        # Measure Values roles; do not emit an invalid Power BI basic filter.
        source_binding = source_filter.get("binding") or {}
        if str(source_binding.get("special_field") or "").casefold() == "measure names":
            if source_filter.get("members") or source_filter.get("member_bindings"):
                members = measure_names_bindings(visual)
                if complete_explicit_measure_projections(members, semantic) is None:
                    return None
            else:
                # Unrestricted Measure Names may be used without a fixed
                # selection; actual series are resolved from the visual roles.
                if source_filter.get("included_values") not in (None, "", "all"):
                    return None
            noop_seen = True
            continue

        # Dynamic Tableau Top-N: a source-verified rank helper is a numeric
        # measure whose 1/0 result exactly selects the source rank threshold.
        # Avoid an unsupported Measure OrderBy in PBIR TopN subqueries.
        target_filter = None
        helper = (semantic.get("topn_helper_map") or {}).get(str(visual.get("visual_key") or ""))
        if (helper and helper.get("filter_key") == source_filter.get("filter_key")
                and any(str(g.get("function") or "").lower() == "end"
                        for g in source_filter.get("group_filters") or []
                        if isinstance(g, dict))):
            t, name = str(helper.get("table") or ""), str(helper.get("name") or "")
            if t in semantic.get("tables", []) and name:
                field = {"Measure": {"Expression": {"SourceRef": {"Entity": t}}, "Property": name}}
                left = {"Measure": {"Expression": {"SourceRef": {"Source": "m"}}, "Property": name}}
                target_filter = {
                    "name": hex_id(), "field": field, "type": "Advanced",
                    "filter": {"Version": 2,
                               "From": [{"Name": "m", "Entity": t, "Type": 0}],
                               "Where": [{"Condition": {"Comparison": {
                                   "ComparisonKind": 0, "Left": left,
                                   "Right": {"Literal": {"Value": "1L"}},
                               }}}]},
                }
        if target_filter is None:
            target_filter = build_source_topn_filter(source_filter, visual, semantic)
        if target_filter is None and any(
            str(group.get("function") or "").casefold() == "end"
            for group in source_filter.get("group_filters") or []
            if isinstance(group, dict)
        ):
            # The source contains a true Top-N condition. Never replace it
            # with a plain basic filter or an All-members predicate.
            return None

        if target_filter is None:
            target_filter = build_quantitative_range_filter(source_filter)

        if target_filter is None:
            target_filter = build_categorical_basic_filter(source_filter, semantic)

        if target_filter is None:
            target_filter = build_calculation_scalar_filter(
                source_filter,
                semantic,
            )
        if target_filter is None:
            target_filter = build_calculation_numeric_range_filter(source_filter, semantic)

        if target_filter is None:

            return None

        generated.append(target_filter)



    # Preserve a truthy filterConfig for an explicit Tableau *All* shelf
    # filter.  This records that the source filter was intentionally handled
    # while applying no row restriction in Power BI.
    if generated or noop_seen:
        return {"filters": generated}
    return {}





def all_materializable_bindings(

    visual: dict[str, Any],

    semantic: dict[str, Any],

) -> list[dict[str, Any]]:

    return unique_projections(

        [

            p

            for binding, aggregation in context_bindings(visual)

            if binding.get("_kind") != "parameter"

            and (p := projection(binding, aggregation, semantic))

        ]

    )





def review_mark_chart_fallback(
    visual: dict[str, Any],
    semantic: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    """Prefer a useful native chart over a generic review table when safe.

    Tableau custom Shape/path constructions frequently use a table calculation
    only to position marks, while a categorical field plus a displayed measure
    still carries the business meaning.  If the positional axis cannot be
    reproduced, a simple bar chart of that explicit Marks-card measure is a
    more faithful review fallback than exposing helper calculations in a table.
    The custom-shape semantics remain review-required.
    """
    evidence = visual.get("source_visual_evidence") or {}
    marks = {
        str(item or "").strip().casefold()
        for item in evidence.get("mark_classes", []) or []
        if str(item or "").strip()
    }
    if "shape" not in marks:
        return None

    category_items = [
        x for x in shelf_bindings(visual, "columns") + shelf_bindings(visual, "rows")
        if not is_measure(*x)
    ]
    if not category_items:
        category_items = [
            x for x in mark_bindings(visual, ("SHAPE", "DETAIL", "COLOR"))
            if not is_measure(*x)
        ]

    # Prefer Size/Angle first because those channels normally carry mark
    # magnitude.  If a custom-shape worksheet uses an unresolved Tableau
    # calculation on Size, fall back to a displayed Text/Label measure.
    # Helper measures such as Rank/Index/Path are intentionally de-prioritized
    # when another materializable business measure is present.
    value_items = [
        x
        for x in mark_bindings(visual, ("SIZE", "ANGLE", "TEXT", "LABEL"))
        if is_measure(*x)
        and not is_axis_scaffold_calculation(x[0])
        and projection(x[0], x[1], semantic) is not None
    ]

    def helper_like(binding: dict[str, Any]) -> bool:
        candidates = [
            binding.get("field_name"),
            binding.get("source_field_name"),
            binding.get("target_column"),
            binding.get("target_measure_name"),
            binding.get("target_name"),
        ]
        words = {
            re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()
            for value in candidates
            if str(value or "").strip()
        }
        helper_tokens = {
            "rank", "index", "path", "row", "rows", "column", "columns",
            "x", "y", "x axis", "y axis", "path bin",
        }
        return any(word in helper_tokens for word in words)

    preferred_values = [
        item for item in value_items if not helper_like(item[0])
    ]
    if preferred_values:
        value_items = preferred_values

    # The first source category may be a Tableau-only bin, hierarchy helper,
    # or parameter which cannot become a PBIR projection.  Never let such a
    # field conceal a *later, explicitly authored* categorical shelf field.
    # We retain source order and never infer a category from datasource fields.
    category_p = []
    for binding, aggregation in category_items:
        if is_axis_scaffold_calculation(binding):
            continue
        mapped = projection(binding, aggregation, semantic)
        if mapped is not None:
            category_p = unique_projections([mapped])
            break

    value_p = unique_projections(
        [p for b, a in value_items[:1] if (p := projection(b, a, semantic))]
    )
    if not category_p or not value_p:
        return None

    return (
        "clusteredBarChart",
        {
            "Category": {"projections": category_p},
            "Y": {"projections": value_p},
        },
    )



def review_explicit_layered_kpi_card(
    visual: dict[str, Any], semantic: dict[str, Any]
) -> dict[str, Any] | None:
    """Review-only KPI card for explicitly selected Measure Values layers.

    A compound axis by itself does not identify the visible business values.
    Require a Tableau Measure Names member list; never choose values from
    tooltip, LOD, or dependency inventories. Incomplete member resolution
    invalidates the whole card rather than silently dropping a KPI.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict) or not (
        evidence.get("compound_row_axis") or evidence.get("compound_column_axis")
    ):
        return None
    marks = {str(m).strip().casefold() for m in evidence.get("mark_classes") or []}
    if not ("line" in marks and ("circle" in marks or "text" in marks)):
        return None
    axes = " ".join(str(evidence.get(k) or "") for k in ("rows", "columns"))
    if "multiple values" not in axes.casefold() and "measure values" not in axes.casefold():
        return None
    members = measure_names_bindings(visual)
    if not 2 <= len(members) <= 6:
        return None
    projections = complete_explicit_measure_projections(members, semantic)
    return {"Values": {"projections": projections}} if projections else None


def review_line_circle_overlay_preview(
    visual: dict[str, Any], semantic: dict[str, Any]
) -> tuple[str, dict[str, Any]] | None:
    """Offer a labelled *review preview* for simple Tableau line + circle layers.

    A Circle layer may encode a separate dual-axis calculation or highlight,
    not merely Power BI line markers. Only preview a single explicit source
    value against a single explicit category; never guess a secondary value,
    use unrelated dependency context, or claim Tableau visual parity.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return None
    marks = {
        str(mark or "").strip().casefold()
        for mark in evidence.get("mark_classes") or []
        if str(mark or "").strip().casefold() not in {"", "automatic"}
    }
    if marks != {"line", "circle"}:
        return None
    if evidence.get("compound_row_axis") or evidence.get("compound_column_axis"):
        return None
    axes = shelf_bindings(visual, "rows") + shelf_bindings(visual, "columns")
    # An explicit Measure Values axis can represent independent lines and
    # circles. Without pane-specific series ownership it is not a safe overlay.
    axis_text = f"{evidence.get('rows') or ''} {evidence.get('columns') or ''}".casefold()
    if "measure values" in axis_text or "multiple values" in axis_text:
        return None
    categories = unique_projections([
        p for b, a in axes
        if not is_measure(b, a) and not is_axis_scaffold_calculation(b)
        and (p := projection(b, a, semantic))
    ])
    values = unique_projections([
        p for b, a in axes
        if is_measure(b, a) and not is_axis_scaffold_calculation(b)
        and (p := projection(b, a, semantic))
    ])
    # One category and one value are necessary, but not evidence that the
    # Circle encodes the same value. This is explicitly a review-only preview.
    if len(categories) != 1 or len(values) != 1:
        return None
    return "lineChart", {
        "Category": {"projections": categories},
        "Y": {"projections": values},
    }


def review_table_fallback_state(

    visual: dict[str, Any],

    semantic: dict[str, Any],

) -> dict[str, Any] | None:

    # Even in developer-review mode, prefer the Tableau shelves/Marks card
    # over the complete dependency inventory. This keeps custom-shape/table-
    # calculation worksheets inspectable without exposing unrelated helper
    # fields and implementation scaffolds as if they were business columns.
    explicit = table_query_state(visual, semantic)
    if explicit:
        return explicit

    values = all_materializable_bindings(visual, semantic)

    return {"Values": {"projections": values}} if values else None





GEO_LEVELS = (
    ("country", 0), ("state", 1), ("province", 1), ("county", 2),
    ("city", 3), ("postal", 4), ("zip", 4),
)


def geo_level_rank(label: Any) -> int | None:
    text = str(label or "").casefold()
    for token, rank in GEO_LEVELS:
        if token in text:
            return rank
    return None


GEO_ROLE_RANK = {"country": 0, "state": 1, "county": 2, "city": 3, "zipcode": 4}


def geo_roles_from_metadata(metadata_doc: dict[str, Any]) -> dict[str, int]:
    """{field name: level rank} from Tableau's own geographic semantic roles.

    This is language-independent: a column named "Land" or "Bundesland" is still
    recognised because Tableau recorded its role as Country / State.
    """

    from model_enrichment import collect_field_properties

    roles: dict[str, int] = {}
    for name, props in collect_field_properties(metadata_doc or {}).items():
        match = re.match(r"\s*\[([^\]]+)\]", str(props.get("semantic_role") or ""))
        if match and match.group(1).casefold() in GEO_ROLE_RANK:
            roles[name] = GEO_ROLE_RANK[match.group(1).casefold()]
    return roles


def finest_geo_items(
    items: list[tuple[dict[str, Any], str | None]],
    roles: dict[str, int] | None = None,
) -> list[tuple[dict[str, Any], str | None]]:
    """Keep only the finest geographic level of a map's location fields.

    Country + State in one Power BI location bucket forms a hierarchy that renders at
    the top level (one polygon for the whole country).  Tableau draws the finest
    level, so keep that one; the column's dataCategory (set from the Tableau
    semantic role) keeps ambiguous names unambiguous.  The level comes from Tableau's
    semantic role when known (``roles``) and from the column name only as a fallback.
    """

    def label(binding: dict[str, Any]) -> Any:
        for key in ("target_name", "field_name", "source_field_name", "column", "name", "target_column"):
            if binding.get(key):
                return binding[key]
        return ""

    def level(binding: dict[str, Any]) -> int | None:
        if roles:
            for key in ("source_field_name", "target_column", "target_name", "field_name", "column", "name"):
                bare = str(binding.get(key) or "").strip("[]")
                if bare in roles:
                    return roles[bare]
        return geo_level_rank(label(binding))

    ranked = [(level(b), (b, a)) for b, a in items]
    levels = {r for r, _ in ranked if r is not None}
    if len(levels) < 2:
        return items
    finest = max(levels)
    return [item for r, item in ranked if r is None or r == finest]


def table_query_state(
    visual: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, Any] | None:
    """Build a table from explicit Tableau shelf/Marks evidence first.

    Tableau text tables often keep the displayed quantitative value on the
    Marks card instead of Rows/Columns.  Falling back directly to the complete
    dependency context loses the source aggregation and can produce a table
    with headers but no useful values.
    """

    ordered = (
        [
            item for item in shelf_bindings(visual, "rows")
            if not is_axis_scaffold_calculation(item[0])
        ]
        + [
            item for item in shelf_bindings(visual, "columns")
            if not is_axis_scaffold_calculation(item[0])
        ]
        + mark_bindings(
            visual,
            ("TEXT", "LABEL", "DETAIL", "SIZE", "ANGLE"),
        )
    )

    # A Tableau text table built on Measure Names / Measure Values shows exactly the
    # measures listed in its Measure Names filter.  Without this, the fallback below
    # dumps every field in the worksheet's dependency context into the table.
    explicit_measures = measure_names_bindings(visual)
    if explicit_measures:
        ordered = [item for item in ordered if not is_measure(*item)] + explicit_measures

    projections = unique_projections(
        [
            projection_item
            for binding, aggregation in ordered
            if (
                projection_item := projection(
                    binding,
                    aggregation,
                    semantic,
                )
            )
        ]
    )

    if not projections:
        projections = all_materializable_bindings(
            visual,
            semantic,
        )

    return (
        {"Values": {"projections": projections}}
        if projections
        else None
    )



def measure_names_bindings(
    visual: dict[str, Any],
) -> list[tuple[dict[str, Any], str | None]]:
    """Resolve Tableau Measure Names/Measure Values into explicit bindings."""

    evidence = visual.get("source_visual_evidence") or {}
    result: list[tuple[dict[str, Any], str | None]] = []

    preserved_members = evidence.get("measure_names_member_bindings") or []
    for member in preserved_members:
        if not isinstance(member, dict):
            continue
        normalized = _normalize_evidence_binding(member)
        if not normalized:
            continue
        parsed = shelf_ref(str(member.get("raw_expression") or ""))
        aggregation = parsed[1] if parsed else member.get("aggregation_token")
        result.append((normalized, aggregation))

    if result:
        return result

    for source_filter in evidence.get("filters", []) or []:
        if not isinstance(source_filter, dict):
            continue
        binding = source_filter.get("binding") or {}
        if str(binding.get("special_field") or "").casefold() != "measure names":
            continue
        for member in source_filter.get("member_bindings", []) or []:
            if not isinstance(member, dict):
                continue
            normalized = _normalize_evidence_binding(member)
            if not normalized:
                continue
            parsed = shelf_ref(str(member.get("raw_expression") or ""))
            aggregation = parsed[1] if parsed else member.get("aggregation_token")
            result.append((normalized, aggregation))
    return result



def complete_explicit_measure_projections(
    members: list[tuple[dict[str, Any], str | None]],
    semantic: dict[str, Any],
) -> list[dict[str, Any]] | None:
    """Resolve an authored Measure Names selection without dropping members.

    A partial KPI or table can look plausible yet omit one of Tableau's
    explicitly selected measures. Reject unresolved, scaffold, non-measure and
    duplicate targets as one unit. The caller may still generate an explicitly
    labelled diagnostic through a separate source-only pathway.
    """
    if not members:
        return None
    projections = []
    for binding, aggregation in members:
        if not isinstance(binding, dict):
            return None
        # Some earlier plans omit _kind/source_role but retain an explicit
        # calculated Measure Names member ID. Never override a stated
        # dimension role; accept only this narrow legacy evidence shape.
        legacy_measure = (
            not binding.get("_kind") and not binding.get("source_role")
            and bool(binding.get("source_calculation_id") or binding.get("target_reference")
                     or (binding.get("field_name") and str(aggregation or "").casefold() in AGGREGATION_FUNCTIONS))
        )
        # A Tableau dimension calculation can legitimately be a quantitative
        # visual series when its *usage* is COUNTD/COUNT (for example, distinct
        # customers by period). Its source role describes the row expression,
        # not the aggregate value placed on the visual. Require the exact
        # generated aggregate mapping; never promote the dimension itself.
        token = str(aggregation or "").strip().casefold()
        canonical = {"ctd": "countd", "cnt": "count", "distinctcount": "countd"}.get(token, token)
        dimension_count_aggregate = (
            binding.get("_kind") == "calculation"
            and str(binding.get("source_role") or "").casefold() == "dimension"
            and canonical in {"count", "countd"}
            and isinstance((semantic.get("aggregate_calc_map") or {}).get(
                (str(binding.get("source_calculation_id") or ""), canonical)
            ), dict)
        )
        if not (is_measure(binding, aggregation) or legacy_measure or dimension_count_aggregate):
            return None
        if is_axis_scaffold_calculation(binding):
            return None
        status = str(binding.get("binding_status") or "").upper()
        if status in {"UNRESOLVED", "REVIEW_REQUIRED", "FAILED"}:
            # Source metadata may retain the *row-level* review status even
            # after the aggregate at this explicit Measure Names usage point
            # has been materialized. Only a matching, validated aggregate
            # measure may override that stale row-level status.
            source_id = str(binding.get("source_calculation_id") or "")
            token = str(aggregation or "").strip().casefold()
            canonical = {"ctd": "countd", "cnt": "count", "distinctcount": "countd"}.get(token, token)
            aggregate = (semantic.get("aggregate_calc_map") or {}).get((source_id, canonical))
            if not (binding.get("_kind") == "calculation"
                    and canonical in {"sum", "avg", "min", "max", "count", "countd"}
                    and isinstance(aggregate, dict)
                    and aggregate.get("table") in (semantic.get("tables") or {})
                    and aggregate.get("name")):
                return None
        projected = projection(binding, aggregation, semantic)
        if not projected or not (projected.get("queryRef") or projected.get("field")):
            return None
        projections.append(projected)
    # PBIR can encode projection identity as a queryRef or the full field
    # expression. unique_projections() only keys by queryRef and would
    # collapse distinct field-only projections into one.
    identities = [
        str(item.get("queryRef")) if item.get("queryRef") else
        json.dumps(item["field"], sort_keys=True, default=str)
        for item in projections
    ]
    if len(set(identities)) != len(members):
        return None
    return projections


def _meaningful_name_tokens(value: Any) -> set[str]:
    words = set(re.findall(r"[a-z0-9]+", str(value or "").casefold()))
    stop = {
        "sum", "avg", "average", "of", "by", "the", "a", "an", "total",
        "sales", "profit", "count", "value", "values", "calculation",
        "year", "yearly", "month", "monthly", "customer", "customers",
    }
    return {word for word in words if word not in stop and len(word) > 2}


def visual_sort_definition(
    visual: dict[str, Any],
    semantic: dict[str, Any],
) -> dict[str, Any] | None:
    """Emit sort only if computed-sort evidence resolves unambiguously.

    Tableau may describe several computed sorts (including hidden layers).
    Choosing the first successful one can silently reorder the wrong marks.
    A single unique target sort is safe to emit; conflicting or unresolvable
    authored sorts are left for review rather than guessed.
    """
    evidence = visual.get("source_visual_evidence") or {}
    source_sorts = [s for s in evidence.get("computed_sorts", []) or [] if isinstance(s, dict)]
    if not source_sorts:
        return None
    resolved: list[dict[str, Any]] = []
    for item in source_sorts:
        direction = str(item.get("direction") or "").strip().upper()
        if direction not in {"ASC", "DESC"}:
            return None
        using = item.get("using_binding") or {}
        binding = _normalize_evidence_binding(using)
        if not binding:
            return None
        proj = projection(binding, using.get("aggregation_token"), semantic)
        if not proj or not isinstance(proj.get("field"), dict):
            return None
        resolved.append({
            "field": proj["field"],
            "direction": "Ascending" if direction == "ASC" else "Descending",
        })
    unique = {json.dumps(s, sort_keys=True) for s in resolved}
    if len(unique) != 1:
        return None
    return {"sort": [resolved[0]], "isDefaultSort": True}


def constant_reference_line_specs(visual_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect constant Tableau reference lines as internal helper measures."""
    specs: list[dict[str, Any]] = []
    seen: set[tuple[str, float]] = set()
    for visual in visual_plan.get("visuals", []) or []:
        if not isinstance(visual, dict):
            continue
        # At present we materialize constant reference lines as an additional
        # Y2 series only for Power BI combo charts. Do not create orphan helper
        # measures for visuals where no safe PBIR analytics mapping is emitted.
        if str(visual.get("target_visual_type") or "") != "LINE_AND_CLUSTERED_COLUMN_CHART":
            continue
        visual_key = str(visual.get("visual_key") or "")
        evidence = visual.get("source_visual_evidence") or {}
        for idx, line in enumerate(evidence.get("reference_lines", []) or []):
            if not isinstance(line, dict):
                continue
            if str(line.get("formula") or "").casefold() != "constant":
                continue
            try:
                value = float(line.get("value"))
            except (TypeError, ValueError):
                continue
            key = (visual_key, value)
            if key in seen:
                continue
            seen.add(key)
            pct = value * 100.0
            if abs(pct - round(pct)) < 1e-9:
                value_label = f"{int(round(pct))}%"
            else:
                value_label = f"{pct:.2f}%".rstrip("0").rstrip(".")
            target_name = f"__Reference {value_label} {visual_key or idx+1}"
            specs.append(
                {
                    "visual_key": visual_key,
                    "target_name": target_name,
                    "dax_expression": repr(value),
                    "value": value,
                    "source_reference_line": line,
                }
            )
    return specs


def registered_image_visual_json(
    zone: dict[str, Any],
    pos: dict[str, Any],
    schema: str,
    asset_registry: dict[str, dict[str, str]],
) -> dict[str, Any] | None:
    asset_path = str(zone.get("asset_path") or "").strip()
    asset = asset_registry.get(asset_path)
    if not asset:
        return None
    vid = hex_id()
    display_name = asset.get("display_name") or Path(asset_path).name
    item_name = asset.get("item_name")
    if not item_name:
        return None
    return {
        "$schema": schema,
        "name": vid,
        "position": {
            "x": float(pos["x"]),
            "y": float(pos["y"]),
            "z": int(pos["z"]),
            "height": float(pos["height"]),
            "width": float(pos["width"]),
            "tabOrder": int(pos["tabOrder"]),
        },
        "visual": {
            "visualType": "image",
            "objects": {
                "general": [{"properties": {}}],
                "image": [
                    {
                        "properties": {
                            "sourceFile": {
                                "image": {
                                    "name": {
                                        "expr": {
                                            "Literal": {"Value": literal(display_name)}
                                        }
                                    },
                                    "url": {
                                        "expr": {
                                            "ResourcePackageItem": {
                                                "PackageName": "RegisteredResources",
                                                "PackageType": 1,
                                                "ItemName": item_name,
                                            }
                                        }
                                    },
                                    "scaling": {
                                        "expr": {"Literal": {"Value": literal("Fit")}}
                                    },
                                }
                            }
                        }
                    }
                ],
            },
            "visualContainerObjects": {
                "title": [
                    {
                        "properties": {
                            "show": {"expr": {"Literal": {"Value": "false"}}}
                        }
                    }
                ]
            },
            "drillFilterOtherVisuals": True,
        },
    }


def static_text_visual_json(
    zone: dict[str, Any],
    pos: dict[str, Any],
    schema: str,
) -> dict[str, Any] | None:
    """Materialize a Tableau dashboard text zone as a PBIR text box."""
    text = str(zone.get("title_text") or "").strip()
    runs = [item for item in (zone.get("text_runs") or []) if isinstance(item, dict)]
    if not text and not runs:
        return None

    text_runs: list[dict[str, Any]] = []
    for run in runs:
        value = str(run.get("text") or "")
        if not value:
            continue
        style: dict[str, Any] = {}
        font_size = str(run.get("fontsize") or "").strip()
        if font_size:
            style["fontSize"] = font_size + ("pt" if font_size.replace(".", "", 1).isdigit() else "")
        font_name = str(run.get("fontname") or "").strip()
        if font_name:
            style["fontFamily"] = font_name
        color = str(run.get("fontcolor") or "").strip()
        if color:
            style["color"] = color
        if str(run.get("bold") or "").strip().casefold() in {"true", "1", "yes"}:
            style["fontWeight"] = "bold"
        if str(run.get("italic") or "").strip().casefold() in {"true", "1", "yes"}:
            style["fontStyle"] = "italic"
        if str(run.get("underline") or "").strip().casefold() in {"true", "1", "yes"}:
            style["textDecoration"] = "underline"
        item: dict[str, Any] = {"value": value}
        if style:
            item["textStyle"] = style
        text_runs.append(item)

    from unsafe_dax_guard import strip_parameter_references

    text_runs = [
        {**run, "value": strip_parameter_references(str(run.get("value", "")))} for run in text_runs
    ]
    text_runs = [run for run in text_runs if run.get("value")]
    if not text_runs:
        text_runs = [{"value": text}]

    vid = hex_id()
    return {
        "$schema": schema,
        "name": vid,
        "position": {
            "x": float(pos["x"]),
            "y": float(pos["y"]),
            "z": int(pos["z"]),
            "height": float(pos["height"]),
            "width": float(pos["width"]),
            "tabOrder": int(pos["tabOrder"]),
        },
        "visual": {
            "visualType": "textbox",
            "objects": {
                "general": [
                    {
                        "properties": {
                            "paragraphs": [
                                {
                                    "textRuns": text_runs,
                                    "horizontalTextAlignment": "left",
                                }
                            ]
                        }
                    }
                ]
            },
            "drillFilterOtherVisuals": True,
        },
    }


def mapped_image_for_coordinate_scaffold(
    visual: dict[str, Any],
    metadata_doc: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Find a Tableau mapped image whose X/Y fields drive a scaffold sheet.

    Mapped images are datasource-level Tableau metadata.  When a full-page
    worksheet is nothing but constant X/Y coordinates and those exact fields
    are the mapped-image anchors, the image is the real dashboard background
    and the worksheet itself is only the canvas used to display it.
    """
    if not metadata_doc:
        return None
    evidence = visual.get("source_visual_evidence") or {}
    shelf_text = " ".join(str(evidence.get(key) or "") for key in ("rows", "columns"))
    if not shelf_text:
        return None

    def token(value: Any) -> str:
        result = str(value or "").strip()
        if result.startswith("[") and result.endswith("]"):
            result = result[1:-1]
        return result

    for workbook in metadata_doc.get("workbooks", []) or []:
        for datasource in workbook.get("data_sources", []) or []:
            for mapped in datasource.get("mapped_images", []) or []:
                if not isinstance(mapped, dict):
                    continue
                mapping = mapped.get("mapping") or {}
                x_token = token(mapping.get("x"))
                y_token = token(mapping.get("y"))
                asset_path = str(mapped.get("asset_path") or "").strip()
                if not x_token or not y_token or not asset_path:
                    continue
                if x_token in shelf_text and y_token in shelf_text:
                    return mapped
    return None


def image_payload_dimensions(payload: bytes) -> tuple[int, int] | None:
    """Read common raster image dimensions without an external dependency."""
    if len(payload) >= 24 and payload.startswith(b"\x89PNG\r\n\x1a\n"):
        width, height = struct.unpack(">II", payload[16:24])
        return (int(width), int(height)) if width and height else None

    if len(payload) >= 10 and payload[:6] in {b"GIF87a", b"GIF89a"}:
        width, height = struct.unpack("<HH", payload[6:10])
        return (int(width), int(height)) if width and height else None

    if len(payload) >= 4 and payload[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(payload):
            if payload[index] != 0xFF:
                index += 1
                continue
            marker_byte = payload[index + 1]
            index += 2
            if marker_byte in {0xD8, 0xD9}:
                continue
            if index + 2 > len(payload):
                break
            segment_length = int.from_bytes(payload[index:index + 2], "big")
            if segment_length < 2 or index + segment_length > len(payload):
                break
            if marker_byte in {
                0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
            } and segment_length >= 7:
                height = int.from_bytes(payload[index + 3:index + 5], "big")
                width = int.from_bytes(payload[index + 5:index + 7], "big")
                return (width, height) if width and height else None
            index += segment_length

    return None


def packaged_asset_dimensions(
    metadata_doc: dict[str, Any] | None,
    member_path: str | None,
) -> tuple[int, int] | None:
    if not metadata_doc or not member_path:
        return None
    wanted = str(member_path).replace("\\", "/").casefold()
    for asset in metadata_doc.get("packaged_assets", []) or []:
        if not isinstance(asset, dict):
            continue
        candidate = str(asset.get("member_path") or "").replace("\\", "/").casefold()
        if candidate != wanted:
            continue
        encoded = str(asset.get("base64") or "").strip()
        if not encoded:
            return None
        try:
            return image_payload_dimensions(base64.b64decode(encoded, validate=True))
        except Exception:
            return None
    return None


def register_dashboard_assets(
    report: Path,
    metadata_doc: dict[str, Any],
    review: list[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    """Write Tableau packaged bitmap assets into PBIR RegisteredResources."""
    registry: dict[str, dict[str, str]] = {}
    assets = metadata_doc.get("packaged_assets", []) or []
    if not assets:
        return registry

    resources_dir = report / "StaticResources" / "RegisteredResources"
    resources_dir.mkdir(parents=True, exist_ok=True)
    report_json_path = report / "definition" / "report.json"
    report_doc = load_json(report_json_path)
    packages = report_doc.setdefault("resourcePackages", [])
    package = next(
        (
            item for item in packages
            if isinstance(item, dict) and item.get("name") == "RegisteredResources"
        ),
        None,
    )
    if package is None:
        package = {
            "name": "RegisteredResources",
            "type": "RegisteredResources",
            "items": [],
        }
        packages.append(package)
    package_items = package.setdefault("items", [])

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        member_path = str(asset.get("member_path") or "").strip()
        encoded = str(asset.get("base64") or "").strip()
        if not member_path or not encoded:
            continue
        try:
            payload = base64.b64decode(encoded, validate=True)
        except Exception:
            review.append({
                "code": "DASHBOARD_ASSET_DECODE_FAILED",
                "source": member_path,
                "message": "Packaged Tableau dashboard asset could not be decoded.",
            })
            continue
        original = Path(member_path).name or "dashboard-image.bin"
        stem = Path(original).stem
        suffix = Path(original).suffix
        digest = hashlib.sha256(payload).hexdigest()[:12]

        # Keep PBIR registered-resource filenames compact.  On Windows the
        # generated project can already have a deep path; a descriptive Tableau
        # image name can otherwise push the final file path to the legacy
        # MAX_PATH boundary (260 characters) and Path.write_bytes() raises
        # FileNotFoundError even though RegisteredResources exists.
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "asset"
        max_registered_len = 40
        stem_budget = max(1, max_registered_len - len(digest) - len(suffix) - 1)
        compact_stem = safe_stem[:stem_budget].rstrip("._-") or "asset"
        registered = f"{compact_stem}_{digest}{suffix}"

        target_path = resources_dir / registered
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(payload)
        if not any(
            isinstance(item, dict) and item.get("name") == registered
            for item in package_items
        ):
            package_items.append(
                {"name": registered, "path": registered, "type": "Image"}
            )
        registry[member_path] = {
            "item_name": registered,
            "display_name": original,
        }

    save_json(report_json_path, report_doc)
    return registry


def _emitted_relationship_edges(path: Path) -> list[tuple[str, str]]:
    """Read the *emitted* TMDL graph, not source relationships proposed by AI."""
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    edges = []
    for block in re.split(r"(?m)^relationship\s+", text)[1:]:
        endpoints = []
        for label in ("fromColumn", "toColumn"):
            found = re.search(rf"(?m)^\s*{label}:\s*([^\r\n]+)", block)
            if not found:
                break
            value = found.group(1).strip()
            table = value.split(".", 1)[0].strip().strip("'\"")
            endpoints.append(table)
        if len(endpoints) == 2 and all(endpoints):
            edges.append((endpoints[0], endpoints[1]))
    return edges


def _query_projection_tables(state: dict[str, Any]) -> set[str]:
    """Return every physical source table used by emitted PBIR projections.

    Aggregated columns are nested beneath Aggregation.Expression.Column. An
    audit that looks only at top-level Columns silently misses these tables
    and can permit a chart across unrelated physical tables. Measure objects
    intentionally remain excluded because their DAX uses model filter context.
    """
    result: set[str] = set()
    if not isinstance(state, dict):
        return result

    def visit_expression(node: Any) -> None:
        if not isinstance(node, dict):
            return
        for kind, value in node.items():
            if kind == "Measure":
                continue
            if kind == "Column" and isinstance(value, dict):
                source = value.get("Expression") or {}
                if isinstance(source, dict):
                    ref = source.get("SourceRef") or {}
                    entity = ref.get("Entity") if isinstance(ref, dict) else None
                    if entity:
                        result.add(str(entity))
            if isinstance(value, dict):
                visit_expression(value)
            elif isinstance(value, list):
                for child in value:
                    visit_expression(child)

    for role in state.values():
        if not isinstance(role, dict):
            continue
        for item in role.get("projections") or []:
            if isinstance(item, dict):
                visit_expression(item.get("field"))
    return result


def _connected_visual_tables(state: dict[str, Any], semantic: dict[str, Any]) -> bool:
    tables = _query_projection_tables(state)
    # Standalone parameter selectors legitimately use disconnected tables.
    parameter_names = {
        str(v.get("target_table")) for v in (semantic.get("parameters") or {}).values()
        if isinstance(v, dict) and v.get("target_table")
    }
    tables.difference_update(parameter_names)
    if len(tables) < 2:
        return True
    graph: dict[str, set[str]] = {}
    for left, right in semantic.get("emitted_relationship_edges") or []:
        graph.setdefault(left, set()).add(right)
        graph.setdefault(right, set()).add(left)
    start = next(iter(tables))
    seen, pending = set(), [start]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(graph.get(current, set()) - seen)
    return tables <= seen


def layered_marks_issue(visual: dict[str, Any], pbir_type: str | None) -> str | None:
    """Prevent accidental loss of authored, heterogeneous marks layers.

    The resolver and writer use the same evidence, but writer-level protection
    also covers best-effort/direct artifact paths that skip review resolution.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return None
    marks = {
        str(item).strip().casefold()
        for item in evidence.get("mark_classes") or []
        if str(item).strip() and str(item).strip().casefold() != "automatic"
    }
    if len(marks) < 2:
        return None
    if marks == {"bar", "line"} and pbir_type == "lineClusteredColumnComboChart":
        return None
    return "MIXED_MARK_LAYERS_REQUIRE_EXPLICIT_RECONSTRUCTION"


def explicit_layered_trend_preview_state(
    visual: dict[str, Any], semantic: dict[str, Any]
) -> dict[str, Any] | None:
    """Preview a layered Tableau trend using its *exact* selected measure series.

    Unsupported marker/highlight layers are deliberately not interpreted as
    equivalent: this route is review-only. Exact aggregate DAX is required for
    every selected source measure. Explicit Tableau action filters may be
    included only in their unselected default state.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return None
    marks = {str(value).strip().casefold() for value in evidence.get("mark_classes") or []
             if str(value).strip().casefold() not in {"", "automatic"}}
    if marks != {"line", "circle"}:
        return None
    if "multiple values" not in str(evidence.get("rows") or "").casefold():
        return None
    for source_filter in evidence.get("filters") or []:
        if not isinstance(source_filter, dict):
            return None
        binding = source_filter.get("binding") or {}
        if str(binding.get("special_field") or "").casefold() == "measure names":
            continue
        if not (is_unselected_dashboard_action_filter(source_filter) or is_noop_tableau_filter(source_filter)):
            return None
    axis = evidence.get("column_axis") or {}
    if (str(axis.get("binding_kind") or "").upper() != "FIELD"
            or str(axis.get("source_datatype") or "").casefold()
            not in {"date", "datetime", "timestamp"}):
        return None
    normalized_axis = _normalize_evidence_binding(axis)
    category = projection(normalized_axis, axis.get("aggregation_token"), semantic) if normalized_axis else None
    if not category:
        return None
    members = measure_names_bindings(visual)
    if not 2 <= len(members) <= 8:
        return None
    values = []
    aggregate_map = semantic.get("aggregate_calc_map") or {}
    for binding, aggregation in members:
        if binding.get("_kind") != "calculation":
            return None
        canonical_agg = {"ctd":"countd", "cnt":"count"}.get(str(aggregation or "").casefold(),str(aggregation or "").casefold())
        if (str(binding.get("source_calculation_id") or ""), canonical_agg) not in aggregate_map:
            return None
        projected = projection(binding, aggregation, semantic)
        if not projected or "Measure" not in projected.get("field", {}):
            return None
        values.append(projected)
    if len(unique_projections(values)) != len(values):
        return None
    return {"Category": {"projections": [category]}, "Y": {"projections": values}}


def _exact_additive_compound_tokens(expression: str) -> list[str]:
    """Read an authored Tableau compound shelf, never a numerical formula.

    Tableau encodes nested combined axes with parentheses and '+' between
    fully qualified field pills. Reject other operators, text, or partial
    expressions instead of guessing which measures belong to the chart.
    """
    pill = re.compile(r"\[[^\]\r\n]+\]\.\[[^\]\r\n]+\]")
    tokens = pill.findall(expression)
    if not 2 <= len(tokens) <= 8:
        return []
    skeleton = pill.sub("@", expression)
    if re.search(r"[^\s@+()]", skeleton):
        return []
    parts = re.findall(r"@|[()+]", skeleton)
    if "".join(parts) != re.sub(r"\s+", "", skeleton):
        return []
    cursor = 0

    def parse_term():
        nonlocal cursor
        if cursor >= len(parts):
            return False
        if parts[cursor] == "@":
            cursor += 1
            return True
        if parts[cursor] != "(":
            return False
        cursor += 1
        if not parse_expression() or cursor >= len(parts) or parts[cursor] != ")":
            return False
        cursor += 1
        return True

    def parse_expression():
        nonlocal cursor
        if not parse_term():
            return False
        while cursor < len(parts) and parts[cursor] == "+":
            cursor += 1
            if not parse_term():
                return False
        return True

    return tokens if parse_expression() and cursor == len(parts) else []


def exact_compound_aggregate_trend_state(
    visual: dict[str, Any], semantic: dict[str, Any]
) -> dict[str, Any] | None:
    """Recover a review-only native trend from explicitly combined measure pills.

    This does not interpret arbitrary Tableau arithmetic as separate series.
    Only a two-or-more-pill ``(SUM([A]) + SUM([B]))`` shelf with an exact
    generated aggregate measure for *every* pill, one dated category axis,
    and no active filters qualifies. Styling/annotation layers are not claimed
    to be equivalent. No names or workbook-specific business rules are used.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return None
    marks = {
        str(item).strip().casefold()
        for item in evidence.get("mark_classes") or []
        if str(item).strip().casefold() not in {"", "automatic"}
    }
    if marks and marks != {"line"}:
        return None
    if evidence.get("filters"):
        # Do not silently remove interactive/static filters for a chart.
        return None
    rows = str(evidence.get("rows") or "").strip()
    tokens = _exact_additive_compound_tokens(rows)
    if not tokens:
        return None
    components = evidence.get("row_axis_components") or []
    if not isinstance(components, list) or len(components) != len(tokens):
        return None
    values: list[dict[str, Any]] = []
    for token, component in zip(tokens, components):
        if not isinstance(component, dict) or str(component.get("raw_expression") or "").strip() != token:
            return None
        if str(component.get("binding_kind") or "").upper() != "CALCULATION":
            return None
        aggr = str(component.get("aggregation_token") or "").casefold()
        if aggr not in {"sum", "avg", "min", "max", "ctd", "countd", "count"}:
            return None
        binding = _normalize_evidence_binding(component)
        if not binding:
            return None
        projected = projection(binding, aggr, semantic)
        # In this path only a verified aggregate measure, never a fallback
        # data column or stale AI target name, is permitted.
        if not projected or "Measure" not in projected.get("field", {}):
            return None
        if (str(component.get("source_field_id") or ""),
            {"ctd": "countd"}.get(aggr, aggr)) not in (semantic.get("aggregate_calc_map") or {}):
            return None
        values.append(projected)
    distinct_values = unique_projections(values)
    if len(distinct_values) != len(tokens):
        return None
    axis = evidence.get("column_axis") or {}
    if str(axis.get("binding_kind") or "").upper() != "FIELD":
        return None
    if str(axis.get("source_datatype") or "").casefold() not in {"date", "datetime", "timestamp"}:
        return None
    category_binding = _normalize_evidence_binding(axis)
    if category_binding is None:
        return None
    category = projection(category_binding, axis.get("aggregation_token"), semantic)
    if category is None:
        return None
    return {"Category": {"projections": [category]}, "Y": {"projections": distinct_values}}


def query_state(visual: dict[str, Any], pbir_type: str, semantic: dict[str, Any]) -> dict[str, Any] | None:

    if visual.get("_field_parameter_spec"):
        spec = visual["_field_parameter_spec"]
        measure_table = semantic.get("field_parameter_measure_table")
        if not measure_table or pbir_type not in {"clusteredBarChart", "clusteredColumnChart"}:
            return None
        def percent_projection(x):
            name = str(x["pct_measure_name"])
            return {
                "field": {"Measure": {"Expression": {"SourceRef": {"Entity": measure_table}},
                                      "Property": name}},
                "queryRef": f"{measure_table}.{name}",
                "nativeQueryRef": name,
            }
        return field_parameter_query_state(spec, column_projection, percent_projection)

    if pbir_type == "lineChart" and visual.get("_compound_series_review_preview"):
        return (exact_compound_aggregate_trend_state(visual, semantic)
                or explicit_layered_trend_preview_state(visual, semantic))

    if pbir_type == "tableEx":
        state = table_query_state(visual, semantic)
        if state and visual.get("_visual_grain_labels"):
            labels = visual["_visual_grain_labels"]
            for item in state.get("Values", {}).get("projections", []):
                field_name = str(item.get("nativeQueryRef") or "")
                if field_name in labels:
                    item["displayName"] = labels[field_name]
        return state

    if pbir_type == "multiRowCard":
        explicit = measure_names_bindings(visual)
        if not explicit:
            # Marks > Text/Label is the strongest evidence for what a Tableau
            # KPI/text sheet actually displays.  Worksheet dependency context
            # often also contains invisible constant/scaffold calculations used
            # only for pane positioning; emitting every contextual measure made
            # those helpers appear as extra Power BI card values.
            explicit = [
                x for x in mark_bindings(visual, ("TEXT", "LABEL"))
                if is_measure(*x)
            ]
        if not explicit:
            explicit = [
                x for x in shelf_bindings(visual, "rows") + shelf_bindings(visual, "columns")
                if is_measure(*x)
            ]
        if not explicit:
            explicit = [
                x for x in context_bindings(visual)
                if x[0].get("_kind") != "parameter" and is_measure(*x)
            ]
        # Measure Names is an exact source selection: no partial cards.
        if measure_names_bindings(visual):
            values = complete_explicit_measure_projections(explicit, semantic)
        else:
            values = unique_projections(
                [p for b, a in explicit if (p := projection(b, a, semantic))]
            )
        return {"Values": {"projections": values}} if values else None

    if pbir_type == "pivotTable":
        cols = shelf_bindings(visual, "columns")
        rows = shelf_bindings(visual, "rows")
        fallback = [
            x for x in context_bindings(visual)
            if x[0].get("_kind") != "parameter"
        ]

        row_items = [x for x in rows if not is_measure(*x)]
        column_items = [x for x in cols if not is_measure(*x)]
        value_items = [x for x in rows + cols if is_measure(*x)]

        if not row_items:
            row_items = [x for x in fallback if not is_measure(*x)]

        if not value_items:
            mark_values = [
                x for x in mark_bindings(
                    visual,
                    ("TEXT", "LABEL", "SIZE", "ANGLE", "COLOR"),
                )
                if is_measure(*x) and projection(x[0], x[1], semantic) is not None
            ]
            if mark_values:
                value_items = mark_values
            else:
                value_items = [
                    x for x in fallback
                    if is_measure(*x) and projection(x[0], x[1], semantic) is not None
                ]

        row_p = unique_projections(
            [p for b, a in row_items if (p := projection(b, a, semantic))]
        )
        column_p = unique_projections(
            [p for b, a in column_items if (p := projection(b, a, semantic))]
        )
        value_p = unique_projections(
            [p for b, a in value_items if (p := projection(b, a, semantic))]
        )

        state: dict[str, Any] = {}
        if row_p:
            state["Rows"] = {"projections": row_p}
        if column_p:
            state["Columns"] = {"projections": column_p}
        if value_p:
            state["Values"] = {"projections": value_p}
        return state or None

    if pbir_type == "scatterChart":
        cols = shelf_bindings(visual, "columns")
        rows = shelf_bindings(visual, "rows")

        x_items = [x for x in cols if is_measure(*x)]
        y_items = [x for x in rows if is_measure(*x)]
        if not x_items or not y_items:
            quantitative = [
                x for x in context_bindings(visual)
                if x[0].get("_kind") != "parameter" and is_measure(*x)
            ]
            if not x_items and quantitative:
                x_items = quantitative[:1]
            if not y_items and len(quantitative) > 1:
                y_items = quantitative[1:2]

        x_p = unique_projections(
            [p for b, a in x_items[:1] if (p := projection(b, a, semantic))]
        )
        y_p = unique_projections(
            [p for b, a in y_items[:1] if (p := projection(b, a, semantic))]
        )
        if not x_p or not y_p or x_p[0]["queryRef"] == y_p[0]["queryRef"]:
            # One quantitative field must not fabricate both scatter axes.
            # The calling review path may create an explicitly labelled preview.
            return None

        state: dict[str, Any] = {
            "X": {"projections": x_p},
            "Y": {"projections": y_p},
        }

        size_items = [
            x for x in mark_bindings(visual, ("SIZE",))
            if is_measure(*x)
        ]
        size_p = unique_projections(
            [p for b, a in size_items[:1] if (p := projection(b, a, semantic))]
        )
        if size_p:
            state["Size"] = {"projections": size_p}

        # Tableau commonly uses Text/Detail to define the individual scatter
        # marks. Prefer those categorical fields as Power BI's Category.
        category_items = [
            x for x in mark_bindings(visual, ("DETAIL", "TEXT", "LABEL"))
            if not is_measure(*x)
        ]
        category_p = unique_projections(
            [p for b, a in category_items if (p := projection(b, a, semantic))]
        )
        if category_p:
            state["Category"] = {"projections": category_p}

        # Only use a true categorical column as a series. Aggregate-dependent
        # string measures (for example Profit/Loss labels) cannot safely drive
        # a Power BI legend and remain a developer-review semantic.
        series_items = [
            x for x in mark_bindings(visual, ("COLOR",))
            if not is_measure(*x)
        ]
        series_p = unique_projections(
            [p for b, a in series_items if (p := projection(b, a, semantic))]
        )
        if series_p:
            state["Series"] = {"projections": series_p}

        return state

    if pbir_type == "lineClusteredColumnComboChart":
        cols = shelf_bindings(visual, "columns")
        rows = shelf_bindings(visual, "rows")
        ordered = cols + rows
        category_items = [x for x in ordered if not is_measure(*x)]
        value_items = [x for x in rows + cols if is_measure(*x)]
        # Tableau can place a synthetic Measure Values token on an axis.
        # Its authored Measure Names membership, not contextual dependencies,
        # identifies the measures chosen for this visual.
        axis_tokens = shelf_items((visual.get("source_visual_evidence") or {}).get("rows")) + shelf_items(
            (visual.get("source_visual_evidence") or {}).get("columns")
        )
        explicit_series = None
        if any("measure values" in token.casefold() or "multiple values" in token.casefold()
               for token in axis_tokens):
            selected = measure_names_bindings(visual)
            if selected:
                # A combination chart must preserve the entire authored set.
                # Omitting a measure can silently change a Tableau comparison.
                explicit_series = complete_explicit_measure_projections(selected, semantic)
                if explicit_series is None:
                    return None
                value_items = selected

        if not category_items:
            category_items = [
                x for x in context_bindings(visual)
                if x[0].get("_kind") != "parameter" and not is_measure(*x)
            ]

        category_p = unique_projections(
            [p for b, a in category_items[:1] if (p := projection(b, a, semantic))]
        )
        value_p = (explicit_series if explicit_series is not None else unique_projections(
            [p for b, a in value_items if (p := projection(b, a, semantic))]
        ))
        # A combo needs independent column and line measures. One measure
        # duplicated into both roles would invent a second Tableau layer.
        if not category_p or len(value_p) < 2 or len({
            str(item.get("queryRef") or "") for item in value_p
        }) < 2:
            return None

        state: dict[str, Any] = {
            "Category": {"projections": category_p},
            "Y": {"projections": value_p[:1]},
        }
        if len(value_p) > 1:
            state["Y2"] = {"projections": value_p[1:]}

        helper_targets = (semantic.get("reference_line_map") or {}).get(
            str(visual.get("visual_key") or ""),
            [],
        )
        if helper_targets:
            y2 = state.setdefault("Y2", {"projections": []})
            existing = list(y2.get("projections") or [])
            for target in helper_targets:
                table = str(target.get("table") or "")
                name = str(target.get("name") or "")
                if not table or not name:
                    continue
                existing.append({
                    "field": {
                        "Measure": {
                            "Expression": {"SourceRef": {"Entity": table}},
                            "Property": name,
                        }
                    },
                    "queryRef": f"{table}.{name}",
                    "nativeQueryRef": name,
                    "active": True,
                })
            y2["projections"] = unique_projections(existing)
        return state

    if pbir_type == "filledMap":
        # Tableau generated latitude/longitude fields are implementation
        # details. Prefer explicit geographic LOD/Detail bindings such as
        # Country and State for a Power BI filled map.
        location_items = [
            x for x in mark_bindings(visual, ("LOD", "DETAIL"))
            if not is_measure(*x)
        ]
        if not location_items:
            location_items = [
                x for x in context_bindings(visual)
                if x[0].get("_kind") != "parameter" and not is_measure(*x)
            ]

        value_items = [
            x for x in mark_bindings(visual, ("COLOR", "SIZE"))
            if is_measure(*x)
        ]
        if not value_items:
            value_items = [
                x for x in context_bindings(visual)
                if x[0].get("_kind") != "parameter" and is_measure(*x)
            ][:1]

        location_p = unique_projections(
            [p for b, a in finest_geo_items(location_items, semantic.get("geo_roles")) if (p := projection(b, a, semantic))]
        )
        value_p = unique_projections(
            [p for b, a in value_items[:1] if (p := projection(b, a, semantic))]
        )
        if not location_p:
            return None

        state: dict[str, Any] = {
            "Category": {"projections": location_p},
        }
        if value_p:
            # Filled-map color saturation/gradient is represented as a value
            # role. Keep the source measure explicit for reviewability.
            state["Gradient"] = {"projections": value_p}
        return state

    if pbir_type not in CHART_TYPES:
        return None

    cols = shelf_bindings(visual, "columns")
    rows = shelf_bindings(visual, "rows")
    ordered = cols + rows
    cats = [x for x in ordered if not is_measure(*x)]
    vals = [
        x for x in rows + cols
        if is_measure(*x) and not is_axis_scaffold_calculation(x[0])
    ]
    fallback = [
        x for x in context_bindings(visual)
        if x[0].get("_kind") != "parameter"
    ]

    # Marks-card Color/Detail is authoritative category evidence when Tableau
    # has no Rows/Columns dimension (common for pie charts).
    if not cats:
        mark_categories = [
            x for x in mark_bindings(visual, ("COLOR", "DETAIL"))
            if not is_measure(*x) and projection(x[0], x[1], semantic) is not None
        ]
        cats = mark_categories or [x for x in fallback if not is_measure(*x)]

    # Prefer the quantitative mark that actually drives the Tableau mark.
    # TEXT is included because Tableau often labels pies/matrices with the
    # same measure that determines mark magnitude. Color is intentionally not
    # a value fallback because it is frequently a categorical legend.
    if not vals:
        mark_values = [
            x for x in mark_bindings(
                visual,
                ("ANGLE", "SIZE", "TEXT", "LABEL"),
            )
            if is_measure(*x) and projection(x[0], x[1], semantic) is not None
        ]
        if mark_values:
            vals = mark_values[:1]
        else:
            # Measure Names is an explicit Tableau selection; dependency
            # context is not. Prefer the selected measures over an arbitrary
            # first contextual calculation (often a coordinate scaffold).
            named_values = [
                x for x in measure_names_bindings(visual)
                if is_measure(*x) and projection(x[0], x[1], semantic) is not None
            ]
            if named_values:
                vals = named_values
            else:
                valid_context = [
                    x for x in fallback
                    if is_measure(*x)
                    and not is_axis_scaffold_calculation(x[0])
                    and projection(x[0], x[1], semantic) is not None
                ]
                # Ambiguous contextual calculations cannot determine what
                # the Tableau chart actually plotted. Avoid false fidelity.
                if len(valid_context) == 1:
                    vals = valid_context

    # Tableau's synthetic Measure Values axis does not resolve to a normal
    # field binding. The authored Measure Names member selection is the only
    # reliable ordered specification of which measures belong on that axis.
    # Do not infer additional measures from the worksheet dependency list.
    source_evidence = visual.get("source_visual_evidence") or {}
    axis_tokens = shelf_items(source_evidence.get("columns")) + shelf_items(source_evidence.get("rows"))
    has_measure_values_axis = any(
        "measure values" in token.casefold() or "multiple values" in token.casefold()
        for token in axis_tokens
    )
    selected_measures = measure_names_bindings(visual) if has_measure_values_axis else []
    selected_projections = None
    if selected_measures:
        selected_projections = complete_explicit_measure_projections(selected_measures, semantic)
        if selected_projections is None:
            return None
        vals = selected_measures

    cat_p = unique_projections(
        [p for b, a in cats if (p := projection(b, a, semantic))]
    )
    val_p = (selected_projections if selected_projections is not None else unique_projections(
        [p for b, a in vals if (p := projection(b, a, semantic))]
    ))

    state = (
        {
            "Category": {"projections": cat_p},
            "Y": {"projections": val_p},
        }
        if cat_p and val_p
        else None
    )
    if not state:
        return None

    # Tableau frequently uses Marks > Color as the legend/series split.
    # Preserve that semantic on Power BI chart types that support a Series
    # role, while avoiding a duplicate of the axis category.  This is
    # especially important for review-mode fallbacks from multi-pane pies.
    if pbir_type in {
        "clusteredBarChart",
        "clusteredColumnChart",
        "lineChart",
        "areaChart",
    }:
        category_refs = {
            str(item.get("queryRef") or "")
            for item in cat_p
            if isinstance(item, dict)
        }
        series_items = [
            x
            for x in mark_bindings(visual, ("COLOR",))
            if not is_measure(*x)
        ]
        series_p = unique_projections(
            [
                p
                for binding, aggregation in series_items
                if (p := projection(binding, aggregation, semantic))
                and str(p.get("queryRef") or "") not in category_refs
            ]
        )
        if series_p:
            state["Series"] = {"projections": series_p}

    # Tableau can place a different calculation on Marks > Text/Label than the
    # base measure plotted on the axis (for example Sales bars labelled with a
    # year-over-year table calculation). Power BI cannot always render a
    # separate measure as a native data label, so preserve that semantic as a
    # tooltip instead of replacing the chart's quantitative axis.
    existing_refs = {
        str(item.get("queryRef") or "")
        for role in state.values()
        if isinstance(role, dict)
        for item in role.get("projections", []) or []
        if isinstance(item, dict)
    }
    tooltip_p = unique_projections(
        [
            p
            for binding, aggregation in mark_bindings(visual, ("TEXT", "LABEL"))
            if is_measure(binding, aggregation)
            and (p := projection(binding, aggregation, semantic))
            and str(p.get("queryRef") or "") not in existing_refs
        ]
    )
    if tooltip_p:
        state["Tooltips"] = {"projections": tooltip_p}

    return state



def unresolved_compound_axis(visual: dict[str, Any]) -> bool:
    """Identify a compound Tableau axis that the source parser could not resolve.

    This uses authored axis metadata, not worksheet names or inferred business
    fields. Such an axis must not be replaced with an arbitrary chart series.
    """
    source = visual.get("source_visual_evidence") or {}
    if not isinstance(source, dict):
        return False
    for kind in ("row", "column"):
        axis = source.get(f"{kind}_axis") or {}
        if not isinstance(axis, dict):
            continue
        components = source.get(f"{kind}_axis_components") or []
        compound = bool(source.get(f"compound_{kind}_axis")) or len(components) > 1
        # The Tableau synthetic Multiple Values axis does not represent an
        # ordinary Power BI numeric series; do not apply this narrow gate to
        # compound category hierarchies (e.g. category / group), which are
        # already handled by their own materialization rules.
        raw = str(axis.get("raw_expression") or "").casefold()
        if (compound and str(axis.get("binding_status") or "").upper() == "UNRESOLVED"
                and "multiple values" in raw):
            return True
    return False


def visual_json(visual: dict[str, Any], pos: dict[str, Any], schema: str, semantic: dict[str, Any]) -> dict[str, Any] | None:

    requested_type = VISUAL_TYPES.get(

        str(visual.get("target_visual_type") or "")

    )
    # A single-layer native chart must never stand in for heterogeneous
    # source marks. That can look successful while silently losing a layer.
    if layered_marks_issue(visual, requested_type) and not (
        visual.get("developer_review_required")
        or visual.get("artifact_generation_status") == "GENERATED_WITH_REVIEW"
    ):
        return None

    effective_type = requested_type

    state = (

        query_state(visual, requested_type, semantic)

        if requested_type

        else None

    )

    # A validated compound-series preview is all-or-nothing. If even one
    # source-selected measure or the date axis stops resolving, do not fall
    # through to the general review table fallback: that would silently omit
    # selected series while still showing a plausible-looking output.
    if visual.get("_compound_series_review_preview") and not state:
        return None

    filters = visual_filter_config(visual, semantic)
    if visual.get("_unfiltered_diagnostic_preview"):
        filters = {}
    if visual.get("_calculation_diagnostic_preview"):
        filters = {}



    review_mode = bool(

        visual.get("developer_review_required")

        or visual.get("artifact_generation_status") == "GENERATED_WITH_REVIEW"

    )



    # An unresolved Tableau compound axis is not an ordinary numeric axis.
    # Never present a partial projection as a valid line, bar or scatter chart.
    # A source-authored diagnostic table is allowed only with review labeling
    # and valid filter handling; otherwise suppress the misleading visual.
    # A strictly proven, source-bound multi-series trend is already classified
    # as a review-only approximation. Do not replace it with a table/card just
    # because the original Tableau compound-axis expression was unresolved.
    # The preview uses the exact Measure Names aggregate projections, not the
    # unresolved compound expression or style/highlight calculations.
    if (unresolved_compound_axis(visual)
        and not (visual.get("_compound_series_review_preview") and state is not None)
        and effective_type in {
        "lineChart", "areaChart", "clusteredColumnChart", "clusteredBarChart",
        "scatterChart", "lineClusteredColumnComboChart", "lineStackedColumnComboChart",
    }):
        if not review_mode:
            return None
        kpi_state = review_explicit_layered_kpi_card(visual, semantic)
        if kpi_state is not None:
            # Preserve the authored selection as a review card, not as a
            # reconstructed trend or a fully migrated layered visual.
            effective_type = "multiRowCard"
            state = kpi_state
            visual = {**visual, "_kpi_review_preview": True}
        else:
            authored_state = explicit_review_table_state(visual, semantic)
            if not authored_state:
                return None
            effective_type = "tableEx"
            state = authored_state
            visual = {**visual, "_partial_review_preview": True}

    if filters is None:
        # A source filter that failed translation is not equivalent to an
        # unfiltered chart. Only deliberately labelled diagnostic previews may
        # display unfiltered source values; regular planned visuals must be
        # withheld instead of silently changing the result set.
        if not (visual.get("_unfiltered_diagnostic_preview") or
                visual.get("_calculation_diagnostic_preview")):
            return None
        filters = {}



    # AI planning often maps Tableau custom Shape/path worksheets to TABLE
    # because there is no direct native equivalent.  In review mode, prefer a
    # conservative categorical chart of the explicit Marks-card business
    # measure over a helper-heavy table whenever that fallback is available.
    mark_fallback = (
        review_mark_chart_fallback(visual, semantic)
        if review_mode
        else None
    )
    line_circle_preview = (
        review_line_circle_overlay_preview(visual, semantic)
        if review_mode and not visual.get("_partial_review_preview")
        and not visual.get("_calculation_diagnostic_preview")
        and not visual.get("_unfiltered_diagnostic_preview")
        else None
    )
    # Only show this diagnostic on the review path. The output is a labelled
    # single-line approximation, never a claimed migration of the Circle layer.
    if line_circle_preview and not mark_fallback:
        mark_fallback = line_circle_preview
        visual = {**visual, "_partial_review_preview": True}
        effective_type, state = line_circle_preview

    if visual.get("_calculation_diagnostic_preview") and effective_type == "tableEx":
        state = safe_calculation_diagnostic_state(visual, semantic)
    elif visual.get("_partial_review_preview") and effective_type == "tableEx":
        # Never fall back to ambient dependencies for a review preview.
        state = explicit_review_table_state(visual, semantic)
    elif (review_mode and effective_type == "tableEx" and mark_fallback
          and not visual.get("_partial_review_preview")):
        effective_type, state = mark_fallback

    # Tableau can use constant MIN/MAX axes solely to position a text/KPI mark.
    # Do not convert that scaffolding into an apparent categorical time-series.
    # A single explicit marks-card business measure can be shown as a card; the
    # original worksheet remains review-gated. Multiple candidate measures are
    # deliberately not guessed into a KPI.
    if review_mode and effective_type in {
        "lineChart", "areaChart", "clusteredColumnChart", "clusteredBarChart"
    }:
        shelf_items = shelf_bindings(visual, "rows") + shelf_bindings(visual, "columns")
        scaffold_items = [
            (b, a) for b, a in shelf_items if is_axis_scaffold_calculation(b)
        ]
        genuine_categories = [
            (b, a) for b, a in shelf_items
            if not is_measure(b, a) and not is_axis_scaffold_calculation(b)
            and projection(b, a, semantic) is not None
        ]
        mark_categories = [
            (b, a) for b, a in mark_bindings(visual, ("DETAIL", "COLOR"))
            if not is_measure(b, a) and projection(b, a, semantic) is not None
        ]
        if scaffold_items and not genuine_categories and not mark_categories:
            mark_values = [
                (b, a) for b, a in mark_bindings(visual, ("TEXT", "LABEL"))
                if is_measure(b, a) and not is_axis_scaffold_calculation(b)
                and projection(b, a, semantic) is not None
            ]
            card_values = unique_projections([
                p for b, a in mark_values if (p := projection(b, a, semantic))
            ])
            if len(card_values) == 1:
                effective_type = "multiRowCard"
                state = {"Values": {"projections": card_values}}
            else:
                # Do not advertise a fabricated numeric trend. Allow the
                # established explicit review-table fallback below instead.
                state = None

    # A Tableau KPI worksheet may encode its visible values through Measure
    # Names rather than a usable numeric Rows shelf.  Rendering it as a line
    # chart with no Y projection yields an empty visual.  Preserve the *exact*
    # Measure Names members as a readable Power BI card instead of selecting
    # an arbitrary measure from dependency context.  The original worksheet
    # remains marked for review; no missing measure is invented.
    if review_mode and effective_type in {
        "lineChart", "clusteredBarChart", "clusteredColumnChart", "areaChart"
    } and not (
        state and (state.get("Y") or {}).get("projections")
        and (state.get("Category") or {}).get("projections")
    ):
        members = measure_names_bindings(visual)
        if members:
            projections = complete_explicit_measure_projections(members, semantic)
            if projections:
                effective_type = "multiRowCard"
                state = {"Values": {"projections": projections}}
                visual = {**visual, "_kpi_review_preview": True}

    # Diagnostic previews must never fall through to general review fallbacks.
    # A missing/invalid source-only projection must suppress the diagnostic,
    # rather than silently replacing it with a different chart or measure.
    if (visual.get("_partial_review_preview") and effective_type == "tableEx") or visual.get("_calculation_diagnostic_preview") or visual.get("_unfiltered_diagnostic_preview"):
        if effective_type != "tableEx":
            return None
        if visual.get("_calculation_diagnostic_preview"):
            state = safe_calculation_diagnostic_state(visual, semantic)
        else:
            state = explicit_review_table_state(visual, semantic)
        if not state:
            return None
        mark_fallback = None

    if (not effective_type or not state) and review_mode:

        if mark_fallback:
            effective_type, state = mark_fallback
        else:
            fallback_state = review_table_fallback_state(
                visual,
                semantic,
            )

            if fallback_state:
                effective_type = "tableEx"
                state = fallback_state



    if not effective_type or not state or filters is None:

        return None

    # A PBIR visual file can be structurally valid yet show no data when the
    # requested visual has no projection for a required role. Withhold it
    # instead of reporting a falsely successful native chart.
    if visual_role_issues(effective_type, state):
        return None




    vid = hex_id()

    title = visual_title(visual)
    if visual.get("_calculation_diagnostic_preview"):
        title = "CALCULATIONS / RANKING OMITTED - NOT EQUIVALENT | " + title
    elif visual.get("_unfiltered_diagnostic_preview"):
        title = "UNFILTERED PREVIEW - NOT EQUIVALENT | " + title
    elif visual.get("_kpi_review_preview"):
        title = "KPI PREVIEW - REVIEW REQUIRED | " + title
    elif visual.get("_partial_review_preview"):
        title = "PREVIEW - REVIEW REQUIRED | " + title


    doc = {

        "$schema": schema,

        "name": vid,

        "position": {

            "x": float(pos["x"]),

            "y": float(pos["y"]),

            "z": int(pos["z"]),

            "height": float(pos["height"]),

            "width": float(pos["width"]),

            "tabOrder": int(pos["tabOrder"]),

        },

        "visual": {

            "visualType": effective_type,

            "query": {"queryState": state},

            "visualContainerObjects": {

                "title": [

                    {

                        "properties": {

                            "text": {

                                "expr": {

                                    "Literal": {

                                        "Value": literal(title)

                                    }

                                }

                            }

                        }

                    }

                ]

            },

            "drillFilterOtherVisuals": True,

        },

    }



    sort_definition = visual_sort_definition(visual, semantic)
    if sort_definition:
        doc.get("visual", {}).setdefault("query", {})["sortDefinition"] = sort_definition

    if visual.get("_dashboard_show_title") is False and not visual.get("_partial_review_preview"):

        doc.setdefault("visual", {}).setdefault("visualContainerObjects", {})["title"] = [
            {
                "properties": {
                    "show": {"expr": {"Literal": {"Value": "false"}}}
                }
            }
        ]

    if visual.get("_dashboard_has_background_image") is True:
        doc.setdefault("visual", {}).setdefault("visualContainerObjects", {})["background"] = [
            {
                "properties": {
                    "show": {"expr": {"Literal": {"Value": "false"}}}
                }
            }
        ]

    if filters:

        doc["filterConfig"] = filters



    return doc





def dedupe_placements(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return one production placement per Tableau worksheet.

    Tableau dashboard XML can expose the same zone more than once and can also
    associate legend/helper zones with the worksheet name.  A worksheet itself
    is represented once on a Tableau dashboard; the largest geometry carrying
    that worksheet name is the chart/table container, while the smaller zones
    are normally legends, titles, or helper controls.
    """
    by_id: list[dict[str, Any]] = []
    seen_ids: set[tuple[Any, ...]] = set()

    for placement in items:
        if not isinstance(placement, dict):
            continue
        key = (
            ("id", str(placement.get("source_placement_id")))
            if placement.get("source_placement_id") is not None
            else (
                norm(placement.get("source_worksheet_name")),
                placement.get("x"),
                placement.get("y"),
                placement.get("width"),
                placement.get("height"),
            )
        )
        if key in seen_ids:
            continue
        seen_ids.add(key)
        by_id.append(placement)

    chosen: dict[str, tuple[int, float, dict[str, Any]]] = {}
    unnamed: list[tuple[int, dict[str, Any]]] = []
    for index, placement in enumerate(by_id):
        worksheet_key = norm(placement.get("source_worksheet_name"))
        if not worksheet_key:
            unnamed.append((index, placement))
            continue
        try:
            area = float(placement.get("width") or 0) * float(
                placement.get("height") or 0
            )
        except (TypeError, ValueError):
            area = 0.0
        current = chosen.get(worksheet_key)
        if current is None or area > current[1]:
            chosen[worksheet_key] = (index, area, placement)

    ordered = [(index, placement) for index, _, placement in chosen.values()]
    ordered.extend(unnamed)
    ordered.sort(key=lambda item: item[0])
    return [placement for _, placement in ordered]





def source_page_size(dashboard: dict[str, Any]) -> tuple[int, int]:
    """Return the source Tableau dashboard dimensions when available."""

    size = (dashboard.get("source_layout") or {}).get("dashboard_size") or {}

    try:
        width = int(size.get("max_width") or size.get("min_width") or 1280)
        height = int(size.get("max_height") or size.get("min_height") or 720)
    except (TypeError, ValueError):
        return 1280, 720

    if width <= 0 or height <= 0:
        return 1280, 720

    return width, height



def page_size(
    dashboard: dict[str, Any],
    intrinsic_background_size: tuple[int, int] | None = None,
) -> tuple[int, int]:
    """Normalize a Tableau dashboard to a practical Power BI canvas.

    Fixed Tableau dashboard dimensions remain authoritative.  For an
    ``automatic`` dashboard, however, the nominal size metadata can be absent.
    When Tableau uses a full-page mapped image as its canvas, that image's
    intrinsic aspect ratio is stronger evidence than a generic 16:9 default.
    Preserving it prevents Power BI's ``Fit`` image mode from letterboxing the
    background and misaligning every overlaid worksheet/static zone.
    """

    size = (dashboard.get("source_layout") or {}).get("dashboard_size") or {}
    has_explicit_size = any(
        size.get(key) not in (None, "", 0, "0")
        for key in ("max_width", "min_width", "max_height", "min_height")
    )

    if not has_explicit_size and intrinsic_background_size:
        try:
            source_width = int(intrinsic_background_size[0])
            source_height = int(intrinsic_background_size[1])
        except (TypeError, ValueError, IndexError):
            source_width, source_height = source_page_size(dashboard)
        if source_width <= 0 or source_height <= 0:
            source_width, source_height = source_page_size(dashboard)
    else:
        source_width, source_height = source_page_size(dashboard)

    long_edge = 1280

    if source_width >= source_height:
        width = long_edge
        height = max(480, int(round(long_edge * source_height / source_width)))
    else:
        height = long_edge
        width = max(480, int(round(long_edge * source_width / source_height)))

    return width, height



def _placement_numbers(
    placement: dict[str, Any],
    source_width: int,
    source_height: int,
) -> tuple[float, float, float, float]:
    def number(key: str, default: float) -> float:
        try:
            return float(placement.get(key, default))
        except (TypeError, ValueError):
            return default

    return (
        number("x", 0),
        number("y", 0),
        number("width", source_width / 2),
        number("height", source_height / 2),
    )



def placement_position(
    placement: dict[str, Any],
    width: int,
    height: int,
    z: int,
    source_width: int | None = None,
    source_height: int | None = None,
    *,
    min_width: float = 80.0,
    min_height: float = 44.0,
) -> dict[str, Any]:
    """Transform Tableau placement coordinates into the Power BI page.

    Tableau workbooks use both pixel-like coordinates and a normalized
    0..100000 dashboard coordinate space.  Detect the latter from the source
    geometry and scale both forms into the normalized Power BI canvas.
    """

    source_width = int(source_width or width)
    source_height = int(source_height or height)
    x, y, visual_width, visual_height = _placement_numbers(
        placement,
        source_width,
        source_height,
    )

    max_value = max(abs(x), abs(y), abs(visual_width), abs(visual_height))
    source_max = max(source_width, source_height, 1)

    if max_value > source_max * 4:
        # Tableau normalized layout coordinates.
        x = x / 100000.0 * width
        y = y / 100000.0 * height
        visual_width = visual_width / 100000.0 * width
        visual_height = visual_height / 100000.0 * height
    else:
        # Pixel-like source coordinates.
        scale_x = width / max(source_width, 1)
        scale_y = height / max(source_height, 1)
        x *= scale_x
        y *= scale_y
        visual_width *= scale_x
        visual_height *= scale_y

    # Reserve enough space for the minimum viable visual *before* clamping
    # the origin. Otherwise a Tableau object near the right/bottom edge can
    # extend outside the PBIR canvas after minimum sizing is applied.
    minimum_width = min(float(min_width), float(width))
    minimum_height = min(float(min_height), float(height))
    x = max(0.0, min(x, max(0.0, width - minimum_width)))
    y = max(0.0, min(y, max(0.0, height - minimum_height)))
    visual_width = max(minimum_width, min(visual_width, width - x))
    visual_height = max(minimum_height, min(visual_height, height - y))

    return {
        "x": x,
        "y": y,
        "z": z,
        "width": visual_width,
        "height": visual_height,
        "tabOrder": z,
    }



def parameter_control_position(
    control: dict[str, Any],
    width: int,
    height: int,
    z: int,
    source_width: int,
    source_height: int,
) -> dict[str, Any]:
    pos = placement_position(
        control,
        width,
        height,
        z,
        source_width,
        source_height,
    )
    # Parameter controls are intentionally compact in Tableau.  Do not inflate
    # them to the normal chart minimum height.
    raw = _placement_numbers(control, source_width, source_height)
    normalized = max(abs(value) for value in raw) > max(source_width, source_height, 1) * 4
    if normalized:
        desired_height = raw[3] / 100000.0 * height
    else:
        desired_height = raw[3] * height / max(source_height, 1)
    pos["height"] = max(36.0, min(max(desired_height, 36.0), 120.0))
    pos["width"] = max(160.0, pos["width"])
    return pos



def grid_position(i: int, w: int) -> dict[str, Any]:

    gap, margin, height = 24, 24, 300

    width = (w - margin * 2 - gap) / 2

    return {"x": margin + (i % 2) * (width + gap), "y": margin + (i // 2) * (height + gap), "z": i, "width": width, "height": height, "tabOrder": i}


def _rect_area(pos: dict[str, Any]) -> float:
    return max(0.0, float(pos.get("width", 0))) * max(0.0, float(pos.get("height", 0)))


def _intersection_area(a: dict[str, Any], b: dict[str, Any]) -> float:
    left = max(float(a.get("x", 0)), float(b.get("x", 0)))
    top = max(float(a.get("y", 0)), float(b.get("y", 0)))
    right = min(
        float(a.get("x", 0)) + float(a.get("width", 0)),
        float(b.get("x", 0)) + float(b.get("width", 0)),
    )
    bottom = min(
        float(a.get("y", 0)) + float(a.get("height", 0)),
        float(b.get("y", 0)) + float(b.get("height", 0)),
    )
    if right <= left or bottom <= top:
        return 0.0
    return (right - left) * (bottom - top)


def _pair_overlap_ratio(a: dict[str, Any], b: dict[str, Any]) -> float:
    smaller = min(_rect_area(a), _rect_area(b))
    if smaller <= 0:
        return 0.0
    return min(1.0, _intersection_area(a, b) / smaller)


def _coverage_by_positions(
    pos: dict[str, Any],
    other_positions: list[dict[str, Any]],
) -> float:
    """Approximate how much of *pos* is covered by other rectangles."""
    area = _rect_area(pos)
    if area <= 0:
        return 0.0
    # Dashboard visuals that tile next to one another do not overlap, so
    # summing intersections is a stable conservative approximation here.
    covered = sum(_intersection_area(pos, other) for other in other_positions)
    return min(1.0, covered / area)


def _visual_review_mode(visual: dict[str, Any]) -> bool:
    return bool(
        visual.get("developer_review_required")
        or visual.get("artifact_generation_status") == "GENERATED_WITH_REVIEW"
        or visual.get("status") != "PLANNED"
    )


def _visual_layout_priority(visual: dict[str, Any]) -> int:
    """Rank visuals for collision resolution without using workbook names."""
    requested = VISUAL_TYPES.get(str(visual.get("target_visual_type") or ""))

    if _visual_review_mode(visual):
        return 10
    if requested in CHART_TYPES:
        return 40
    if requested in {"pivotTable", "tableEx"}:
        return 30
    return 20


def is_auxiliary_overlay_entry(
    visual: dict[str, Any],
    pos: dict[str, Any],
    all_entries: list[tuple[dict[str, Any], dict[str, Any]]],
    page_width: int,
    page_height: int,
) -> bool:
    """Identify Tableau helper sheets that should not obscure dashboard charts.

    Tableau dashboards sometimes use transparent, title-hidden text-table
    worksheets as overlay annotations.  Emitting those as ordinary Power BI
    tables can cover the charts underneath and create a misleading report.
    The rule is deliberately geometry/evidence based: a title-hidden, very
    wide and shallow table must overlap at least two non-table visuals before
    it is review-gated away from the production dashboard.
    """

    if visual.get("_dashboard_show_title") is not False:
        return False

    requested = VISUAL_TYPES.get(
        str(visual.get("target_visual_type") or "")
    )
    if requested not in {"tableEx", "pivotTable"}:
        return False

    width_share = float(pos.get("width", 0)) / max(float(page_width), 1.0)
    height_share = float(pos.get("height", 0)) / max(float(page_height), 1.0)
    aspect = float(pos.get("width", 0)) / max(float(pos.get("height", 0)), 1.0)

    if width_share < 0.70 or height_share > 0.22 or aspect < 4.0:
        return False

    overlap_count = 0
    for other_visual, other_pos in all_entries:
        if other_visual is visual:
            continue
        other_type = VISUAL_TYPES.get(
            str(other_visual.get("target_visual_type") or "")
        )
        if other_type in {"tableEx", "pivotTable"}:
            continue
        if _intersection_area(pos, other_pos) <= 0:
            continue
        smaller = min(_rect_area(pos), _rect_area(other_pos))
        if smaller <= 0:
            continue
        if _intersection_area(pos, other_pos) / smaller >= 0.15:
            overlap_count += 1

    return overlap_count >= 2


def suppress_auxiliary_overlays(
    entries: list[tuple[dict[str, Any], dict[str, Any]]],
    dashboard_name: str,
    page_width: int,
    page_height: int,
    review: list[dict[str, Any]],
) -> tuple[
    list[tuple[dict[str, Any], dict[str, Any]]],
    set[str],
    list[tuple[dict[str, Any], dict[str, Any]]],
]:
    """Split overlay helper sheets out of the dashboard.

    Returns ``(kept, handled_keys, overlays)``.  ``overlays`` are NOT dropped: the
    caller relocates them to the review layout page so their content (for example a
    KPI summary strip) stays visible instead of being lost.
    """

    kept: list[tuple[dict[str, Any], dict[str, Any]]] = []
    handled: set[str] = set()
    overlays: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for visual, pos in entries:
        if is_auxiliary_overlay_entry(
            visual,
            pos,
            entries,
            page_width,
            page_height,
        ):
            key = visual.get("visual_key")
            if key:
                handled.add(str(key))
            review.append(
                {
                    "code": "AUXILIARY_OVERLAY_REVIEW_GATE",
                    "source": visual.get("source_worksheet_name"),
                    "message": (
                        "A title-hidden Tableau text-table overlay substantially "
                        f"covered multiple dashboard visuals on {dashboard_name!r}. "
                        "It was moved to the 'Migration Review - Layout' page rather "
                        "than materialized as an opaque Power BI table over the charts. "
                        "Place it deliberately (for example as a card above each chart)."
                    ),
                }
            )
            overlays.append((visual, pos))
            continue
        kept.append((visual, pos))

    return kept, handled, overlays


def resolve_dashboard_collisions(
    entries: list[tuple[dict[str, Any], dict[str, Any]]],
    dashboard_name: str,
    review: list[dict[str, Any]],
) -> tuple[
    list[tuple[dict[str, Any], dict[str, Any]]],
    list[tuple[dict[str, Any], dict[str, Any]]],
]:
    """
    Keep high-confidence visuals on the dashboard and relocate lower-priority
    visuals when they are substantially covered by higher-priority visuals.

    This is deliberately generic: decisions use migration status, visual type,
    and geometry only. No workbook, dashboard, or worksheet names are special.
    """
    accepted: list[tuple[dict[str, Any], dict[str, Any], int, int]] = []
    relocated: list[tuple[dict[str, Any], dict[str, Any]]] = []

    ranked = sorted(
        enumerate(entries),
        key=lambda item: (
            -_visual_layout_priority(item[1][0]),
            item[0],
        ),
    )

    for original_index, (visual, pos) in ranked:
        priority = _visual_layout_priority(visual)
        higher = [
            (other_visual, other_pos, other_priority)
            for other_visual, other_pos, other_priority, _ in accepted
            if other_priority > priority and _intersection_area(pos, other_pos) > 0
        ]

        coverage = _coverage_by_positions(
            pos,
            [other_pos for _, other_pos, _ in higher],
        )

        if higher and coverage >= LAYOUT_RELOCATION_COVERAGE:
            relocated.append((visual, pos))
            review.append(
                {
                    "code": "LAYOUT_COLLISION_RELOCATED",
                    "source": visual.get("source_worksheet_name"),
                    "message": (
                        f"Visual occupied {coverage:.0%} overlapping area with "
                        f"higher-priority visuals on dashboard {dashboard_name!r}; "
                        "it was moved to the Migration Review - Layout page."
                    ),
                }
            )
            continue

        accepted.append((visual, pos, priority, original_index))

    kept = [
        (visual, pos)
        for visual, pos, _, _ in sorted(accepted, key=lambda item: item[3])
    ]
    return kept, relocated


def dashboard_has_significant_overlap(
    entries: list[tuple[dict[str, Any], dict[str, Any]]],
) -> bool:
    for i, (_, first) in enumerate(entries):
        for _, second in entries[i + 1 :]:
            if _pair_overlap_ratio(first, second) >= LAYOUT_REFLOW_PAIR_OVERLAP:
                return True
    return False


def reflow_dashboard_entries(
    entries: list[tuple[dict[str, Any], dict[str, Any]]],
    width: int,
    height: int,
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], int]:
    """Reflow colliding planned visuals into a non-overlapping grid."""
    count = len(entries)
    if count <= 1:
        return entries, height

    columns = 3 if width >= 1400 and count >= 6 else 2
    rows = math.ceil(count / columns)
    margin = 24.0
    gap = 24.0
    cell_height = 280.0
    cell_width = (width - margin * 2 - gap * (columns - 1)) / columns
    required_height = int(
        math.ceil(margin * 2 + rows * cell_height + max(0, rows - 1) * gap)
    )
    page_height = max(height, required_height)

    result: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for i, (visual, _) in enumerate(entries):
        row = i // columns
        col = i % columns
        pos = {
            "x": margin + col * (cell_width + gap),
            "y": margin + row * (cell_height + gap),
            "z": i,
            "width": cell_width,
            "height": cell_height,
            "tabOrder": i,
        }
        result.append((visual, pos))

    return result, page_height


def dedupe_visual_entries(
    entries: list[tuple[dict[str, Any], dict[str, Any]]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    seen: set[str] = set()
    result: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for visual, pos in entries:
        key = str(
            visual.get("visual_key")
            or visual.get("source_worksheet_name")
            or id(visual)
        )
        if key in seen:
            continue
        seen.add(key)
        result.append((visual, pos))
    return result





def parameter_default_selection(
    parameter: dict[str, Any],
) -> dict[str, Any] | None:
    default_value = parameter.get("default_value")
    table = parameter.get("target_table")
    column = parameter.get("target_column")

    if default_value is None or not table or not column:
        return None

    encoded = filter_member_literal(
        default_value,
        parameter.get("datatype"),
    )
    if encoded is None:
        return None

    return {
        "filter": {
            "Version": 2,
            "From": [
                {
                    "Name": "p",
                    "Entity": str(table),
                    "Type": 0,
                }
            ],
            "Where": [
                {
                    "Condition": {
                        "In": {
                            "Expressions": [
                                {
                                    "Column": {
                                        "Expression": {
                                            "SourceRef": {"Source": "p"}
                                        },
                                        "Property": str(column),
                                    }
                                }
                            ],
                            "Values": [[encoded]],
                        }
                    }
                }
            ],
        }
    }



def parameter_slicer_json(
    control: dict[str, Any],
    pos: dict[str, Any],
    schema: str,
    semantic: dict[str, Any],
) -> dict[str, Any] | None:
    source_parameter_id = control.get("source_parameter_id")
    parameter = (semantic.get("parameters") or {}).get(
        str(source_parameter_id)
    )
    if not parameter:
        return None

    table = parameter.get("target_table")
    column = parameter.get("target_column")
    if not table or not column:
        return None

    field = column_projection(str(table), str(column), False)
    visual_objects: dict[str, Any] = {
        "data": [
            {
                "properties": {
                    "mode": {
                        "expr": {
                            "Literal": {
                                # A Tableau slider parameter is single-valued.
                                # A Power BI Between slicer is multi-valued, so
                                # Dropdown preserves parameter semantics better.
                                "Value": "'Dropdown'"
                            }
                        }
                    }
                }
            }
        ]
    }

    default_selection = parameter_default_selection(parameter)
    if default_selection is not None:
        visual_objects["general"] = [
            {
                "properties": {
                    "filter": default_selection
                }
            }
        ]

    title = (
        control.get("title_text")
        if control.get("custom_title") and control.get("title_text")
        else parameter.get("source_parameter_name")
        or str(source_parameter_id or "Parameter")
    )

    visual_id = hex_id()
    return {
        "$schema": schema,
        "name": visual_id,
        "position": {
            "x": float(pos["x"]),
            "y": float(pos["y"]),
            "z": int(pos["z"]),
            "height": float(pos["height"]),
            "width": float(pos["width"]),
            "tabOrder": int(pos["tabOrder"]),
        },
        "visual": {
            "visualType": "slicer",
            "query": {
                "queryState": {
                    "Values": {
                        "projections": [field]
                    }
                }
            },
            "objects": visual_objects,
            "visualContainerObjects": {
                "title": [
                    {
                        "properties": {
                            "text": {
                                "expr": {
                                    "Literal": {
                                        "Value": literal(title)
                                    }
                                }
                            }
                        }
                    }
                ]
            },
            "drillFilterOtherVisuals": True,
        },
    }


def ensure_field_parameter_controls(report: Path, schemas: dict[str, str],
                                    semantic: dict[str, Any]) -> int:
    """Attach a real slicer to the page hosting each dynamic category axis.

    Without the field-parameter slicer, Power BI may render all expanded
    categories at once, unlike the source Tableau single-choice parameter.
    Reuse an existing on-page slicer if its source binding already matches.
    """
    specs = semantic.get("field_parameter_specs") or {}
    if not specs:
        return 0
    pages_dir = report / "definition" / "pages"
    created = 0
    for page in pages_dir.iterdir():
        if not page.is_dir():
            continue
        files = list((page / "visuals").glob("*/visual.json"))
        docs = []
        for file in files:
            try:
                docs.append((file,load_json(file)))
            except Exception:
                continue
        keys = {
            str(ann.get("value"))
            for _,doc in docs for ann in doc.get("annotations") or []
            if ann.get("name") == "TableauSourceVisualKey"
        }
        for key,spec in specs.items():
            if key not in keys:
                continue
            entity=str(spec["parameter_table"])
            selected=[(f,d) for f,d in docs
                if d.get("visual",{}).get("visualType") == "slicer"
                and entity in json.dumps(d.get("visual",{}).get("query") or {})]
            if selected:
                continue
            # A worksheet is a native conversion only if its parameter also
            # remains switchable from the Power BI report page.
            control={"source_parameter_id": spec["source_parameter_id"],
                     "source_parameter_name": spec["parameter_table"]}
            pos={"x": 940.0,"y": 24.0,"z": len(files)+20,
                 "width": 300.0,"height": 72.0,"tabOrder": len(files)+20}
            payload = parameter_slicer_json(control,pos,schemas["visual"],semantic)
            if payload is None:
                raise ArtifactGenerationError("Field parameter has no valid selector control")
            payload["annotations"]=[
                {"name":"TableauFieldParameterVisualKey","value":key},
                {"name":"TableauSourceParameterId","value":spec["source_parameter_id"]}
            ]
            folder = page / "visuals" / payload["name"]
            folder.mkdir(parents=True,exist_ok=False)
            save_json(folder / "visual.json",payload)
            created += 1
    return created


def annotate_migrated_visual(payload: dict[str, Any], visual: dict[str, Any]) -> dict[str, Any]:
    """Attach supported PBIR provenance annotations to a worksheet visual.

    The source identity lets downstream audits verify physically written files
    rather than trusting planned/returned counters. It does not change query
    semantics, and no annotation is added to decorations or static zones.
    """
    key = str(visual.get("visual_key") or "").strip()
    worksheet = str(visual.get("source_worksheet_name") or "").strip()
    if not key or not worksheet:
        return payload
    annotations = payload.setdefault("annotations", [])
    if not isinstance(annotations, list):
        raise ArtifactGenerationError("PBIR annotations must be a list")
    names = {x.get("name") for x in annotations if isinstance(x, dict)}
    values = {
        "TableauSourceVisualKey": key,
        "TableauSourceWorksheet": worksheet,
        "TableauReviewPreview": "true" if visual.get("_partial_review_preview") else "false",
    }
    for name, value in values.items():
        if name not in names:
            annotations.append({"name": name, "value": value})
    return payload


def physical_worksheet_visual_inventory(report: Path) -> dict[str, Any]:
    """Read real on-disk PBIR annotation identities and flag contradictions."""
    written: dict[str, set[str]] = {}
    problems: list[str] = []
    for path in report.glob("definition/pages/*/visuals/*/visual.json"):
        payload = load_json(path)
        entries = payload.get("annotations") or []
        if not isinstance(entries, list):
            problems.append(f"Malformed PBIR annotations: {path}")
            continue
        annotations = {
            str(x.get("name")): str(x.get("value"))
            for x in entries if isinstance(x, dict) and x.get("name")
        }
        key = annotations.get("TableauSourceVisualKey")
        if key is None:
            continue  # static report component
        label = annotations.get("TableauSourceWorksheet")
        preview = annotations.get("TableauReviewPreview")
        if not label or preview not in {"true", "false"}:
            problems.append(f"Incomplete worksheet provenance: {path}")
            continue
        written.setdefault(key, set()).add(preview)
    for key, states in written.items():
        if len(states) != 1:
            problems.append(f"Conflicting preview/native provenance for {key}")
    return {
        "native_keys": sorted(key for key, states in written.items() if states == {"false"}),
        "preview_keys": sorted(key for key, states in written.items() if states == {"true"}),
        "issues": problems,
    }


def write_page(

    pages_dir: Path,

    schemas: dict[str, str],

    name: str,

    width: int,

    height: int,

    entries: list[tuple[dict[str, Any], dict[str, Any]]],

    semantic: dict[str, Any],

    review: list[dict[str, Any]],

    parameter_controls: list[tuple[dict[str, Any], dict[str, Any]]] | None = None,
    static_zones: list[tuple[dict[str, Any], dict[str, Any]]] | None = None,
    asset_registry: dict[str, dict[str, str]] | None = None,
    aux_counts: dict[str, int] | None = None,

) -> tuple[str, int, set[str]]:

    pid = hex_id()

    page = pages_dir / pid

    visuals_dir = page / "visuals"

    visuals_dir.mkdir(parents=True, exist_ok=True)

    save_json(page / "page.json", {"$schema": schemas["page"], "name": pid, "displayName": name, "displayOption": "FitToPage", "height": height, "width": width})

    count, used = 0, set()

    for visual, pos in entries:

        doc = visual_json(visual, pos, schemas["visual"], semantic)

        if doc:
            query = (doc.get("visual") or {}).get("query") or {}
            state = query.get("queryState") or {}
            if state and not _connected_visual_tables(state, semantic):
                involved = sorted(_query_projection_tables(state))
                review.append({
                    "code": "VISUAL_WITHHELD_RELATIONSHIP_PATH_MISSING",
                    "source": visual.get("source_worksheet_name"),
                    "visual_key": visual.get("visual_key"),
                    "tables": involved,
                    "message": (
                        "Visual withheld from PBIR because physical columns "
                        "come from disconnected tables in the emitted semantic "
                        "model. Restore a validated relationship or revise the "
                        "source-evidenced bindings before generating the chart."
                    ),
                })
                # Never publish a chart known to raise the Power BI Desktop
                # 'Can't determine relationships between fields' error. The
                # worksheet is still included in coverage review because it
                # is absent from the set of emitted visual keys.
                continue

        if not doc:

            review.append({"code": "VISUAL_BINDING_NOT_MATERIALIZED", "source": visual.get("source_worksheet_name"), "message": "Supported visual type or complete generated binding was unavailable."})

            continue

        expected_type = VISUAL_TYPES.get(

            str(visual.get("target_visual_type") or "")

        )

        actual_type = (

            doc.get("visual", {}).get("visualType")

        )



        if (

            expected_type

            and actual_type

            and expected_type != actual_type

        ):

            review.append(

                {

                    "code": "VISUAL_TYPE_REVIEW_FALLBACK",

                    "source": visual.get("source_worksheet_name"),

                    "message": (

                        f"Requested {expected_type}; emitted "

                        f"{actual_type} so the worksheet remains "

                        "visible for Power BI developer review."

                    ),

                }

            )



        folder = visuals_dir / doc["name"]

        folder.mkdir(parents=True)

        annotate_migrated_visual(doc, visual)
        save_json(folder / "visual.json", doc)

        count += 1

        if visual.get("visual_key"):

            used.add(str(visual["visual_key"]))

        source_filters = (visual.get("source_visual_evidence") or {}).get("filters") or []
        if any(is_unselected_dashboard_action_filter(f) for f in source_filters):
            review.append({"code": "TABLEAU_DASHBOARD_ACTION_NOT_RECREATED", "source": visual.get("source_worksheet_name"), "visual_key": visual.get("visual_key"), "message": "Initial unselected action filter has no fixed row restriction. Default chart view retained, but the interactive Tableau dashboard action is not recreated; requires developer review."})
        if source_filters and not doc.get("filterConfig") and not all(
            is_noop_tableau_filter(f) or is_unselected_dashboard_action_filter(f)
            for f in source_filters
        ):
            review.append({"code": "VISUAL_FILTER_MATERIALIZATION_REVIEW", "source": visual.get("source_worksheet_name"), "message": "Source filters were present but could not be safely materialized in PBIR."})

    for zone, pos in static_zones or []:
        zone_type = str(zone.get("zone_type") or "").strip().casefold()
        if zone_type in {"bitmap", "dashboard-object"} and zone.get("asset_path"):
            doc = registered_image_visual_json(
                zone, pos, schemas["visual"], asset_registry or {}
            )
        elif zone_type == "text":
            doc = static_text_visual_json(zone, pos, schemas["visual"])
        else:
            doc = None
        if not doc:
            review.append({
                "code": "DASHBOARD_STATIC_ZONE_NOT_MATERIALIZED",
                "source": zone.get("asset_path") or zone.get("source_zone_id"),
                "message": (
                    f"Tableau dashboard static zone type {zone_type or 'unknown'} "
                    "could not be materialized; navigation behavior remains review-required."
                ),
            })
            continue
        folder = visuals_dir / doc["name"]
        folder.mkdir(parents=True)
        save_json(folder / "visual.json", doc)
        count += 1
        if aux_counts is not None:
            aux_counts["static_zones_generated"] = aux_counts.get("static_zones_generated", 0) + 1

    for control, pos in parameter_controls or []:
        doc = parameter_slicer_json(
            control,
            pos,
            schemas["visual"],
            semantic,
        )
        if not doc:
            review.append(
                {
                    "code": "PARAMETER_CONTROL_NOT_MATERIALIZED",
                    "source": control.get("source_parameter_id"),
                    "message": (
                        "Tableau parameter control placement was found but "
                        "the corresponding Power BI parameter table was unavailable."
                    ),
                }
            )
            continue

        folder = visuals_dir / doc["name"]
        folder.mkdir(parents=True)
        save_json(folder / "visual.json", doc)
        count += 1
        if aux_counts is not None:
            aux_counts["parameter_controls_generated"] = aux_counts.get("parameter_controls_generated", 0) + 1

    return pid, count, used





def lacks_renderable_tableau_marks(visual: dict[str, Any]) -> bool:
    """Return True for source worksheets with no visual encoding evidence.

    Tableau workbooks can contain helper/placeholder worksheets that are not
    placed on a dashboard and expose only datasource dependency metadata.
    Guessing a Power BI table from those dependencies creates a misleading
    visual (for example, a helper sheet with only an Education dependency).
    Such sheets are review-gated instead of inventing a chart/table binding.
    """

    evidence = visual.get("source_visual_evidence") or {}

    for axis_name in ("row_axis", "column_axis"):
        axis = evidence.get(axis_name) or {}
        if not isinstance(axis, dict):
            continue
        binding_kind = str(axis.get("binding_kind") or "").upper()
        binding_status = str(axis.get("binding_status") or "").upper()
        if (
            binding_kind not in {"", "EMPTY"}
            and binding_status not in {"", "NOT_APPLICABLE"}
            and (
                axis.get("raw_expression")
                or axis.get("source_field_id")
                or axis.get("source_calculation_id")
                or axis.get("special_field")
            )
        ):
            return False

    if evidence.get("mark_encodings"):
        return False
    if evidence.get("measure_names_member_bindings"):
        return False

    rows = str(evidence.get("rows") or "").strip()
    columns = str(evidence.get("columns") or "").strip()
    if rows or columns:
        return False

    # Parameter controls are generated from dashboard layout separately and
    # are not represented by worksheet visuals here.
    return True


def is_full_page_coordinate_scaffold(
    visual: dict[str, Any],
    pos: dict[str, Any],
    page_width: int,
    page_height: int,
    semantic: dict[str, Any],
) -> bool:
    """Detect invisible Tableau coordinate-canvas worksheets generically.

    A common dashboard technique is a full-size scatter sheet with two constant
    numeric calculations, hidden axes and no Marks-card encodings. It exists
    only to provide a floating coordinate canvas. Rendering it as a native
    Power BI scatter chart exposes meaningless X/Y axes and gridlines.
    """
    # Do not require the AI/visual planner to have classified the sheet as a
    # scatter chart. Tableau background-canvas sheets are often intentionally
    # review-gated because they have only two constant axes and no visible
    # marks, so target_visual_type may legitimately be None. The source shelf
    # evidence below is the authoritative signal.
    target_type = str(visual.get("target_visual_type") or "").upper()
    if target_type and target_type != "SCATTER_CHART":
        return False

    evidence = visual.get("source_visual_evidence") or {}
    if evidence.get("mark_encodings") or evidence.get("filters"):
        return False

    # Only suppress when the sheet effectively covers the dashboard.
    if page_width <= 0 or page_height <= 0:
        return False
    if float(pos.get("width") or 0) < page_width * 0.9:
        return False
    if float(pos.get("height") or 0) < page_height * 0.9:
        return False

    calc_map = semantic.get("calc_map") or {}
    axes = []
    for key in ("row_axis", "column_axis"):
        axis = evidence.get(key) or {}
        if str(axis.get("binding_kind") or "").upper() != "CALCULATION":
            return False
        calc_id = axis.get("source_calculation_id") or axis.get("source_field_id")
        record = calc_map.get(str(calc_id)) if calc_id else None
        if not record:
            return False
        expression = " ".join(str(record.get("dax_expression") or "").split())
        if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", expression):
            return False
        axes.append(expression)

    return len(axes) == 2


def automatic_dashboard_background_size_hint(
    dashboard: dict[str, Any],
    visual_lookup: dict[str, dict[str, Any]],
    semantic: dict[str, Any],
    metadata_doc: dict[str, Any] | None,
) -> tuple[int, int] | None:
    """Infer automatic dashboard aspect ratio from a full-page mapped image.

    Tableau ``sizing-mode=automatic`` does not provide a stable pixel canvas.
    If a full-page constant-coordinate worksheet is mapped to a packaged image,
    that image is the strongest available canvas-size evidence.
    """
    source_layout = dashboard.get("source_layout") or {}
    size = source_layout.get("dashboard_size") or {}
    if str(size.get("sizing_mode") or "").casefold() != "automatic":
        return None
    if any(
        size.get(key) not in (None, "", 0, "0")
        for key in ("max_width", "min_width", "max_height", "min_height")
    ):
        return None

    provisional_w, provisional_h = 1280, 720
    source_w, source_h = source_page_size(dashboard)
    for index, placement in enumerate(
        dedupe_placements(source_layout.get("worksheet_placements") or [])
    ):
        if not isinstance(placement, dict):
            continue
        visual = visual_lookup.get(norm(placement.get("source_worksheet_name")))
        if not visual:
            continue
        pos = placement_position(
            placement,
            provisional_w,
            provisional_h,
            index,
            source_w,
            source_h,
        )
        if not is_full_page_coordinate_scaffold(
            visual, pos, provisional_w, provisional_h, semantic
        ):
            continue
        mapped = mapped_image_for_coordinate_scaffold(visual, metadata_doc)
        dims = packaged_asset_dimensions(
            metadata_doc, str((mapped or {}).get("asset_path") or "")
        )
        if dims:
            return dims
    return None


def explicit_review_table_state(visual: dict[str, Any], semantic: dict[str, Any]) -> dict[str, Any] | None:
    """Source-only table preview; never mine dependency-context fields.

    This is deliberately stricter than table_query_state: review previews must
    not invent rows from the worksheet's complete calculation dependency graph.
    """
    evidence = visual.get("source_visual_evidence") or {}
    if not isinstance(evidence, dict):
        return None
    ordered = [
        item
        for shelf in ("rows", "columns")
        for item in shelf_bindings(visual, shelf)
        if not is_axis_scaffold_calculation(item[0])
    ]
    # Marks encodings are first-class Tableau worksheet evidence. Pie, shape,
    # map and scatter views can have no usable Rows/Columns at all: their
    # physical category/value may be on Color, Size, Angle or Tooltip.
    # Project only resolvable authored bindings; never mine dependency context.
    ordered.extend(mark_bindings(visual, (
        "TEXT", "LABEL", "DETAIL", "COLOR", "ANGLE", "SIZE", "TOOLTIP"
    )))
    selected_measures = measure_names_bindings(visual)
    if selected_measures:
        selected_projections = complete_explicit_measure_projections(selected_measures, semantic)
        if selected_projections is None:
            return None
        ordered = [item for item in ordered if not is_measure(*item)] + selected_measures
    projections = unique_projections([
        p for b, a in ordered if (p := projection(b, a, semantic)) is not None
    ])
    # A single source column with no value could produce a misleading blank
    # display. Require a real source role plus a valid model projection.
    if not projections:
        return None
    return {"Values": {"projections": projections}}


def has_unproven_table_calculation(visual: dict[str, Any]) -> bool:
    """Avoid projecting incomplete Tableau table-calculation ranking as parity."""
    content = " ".join(str(x) for x in (visual.get("review_reasons") or []))
    content += " " + " ".join(str(x) for x in (visual.get("review_notes") or []))
    content += " " + str(visual.get("review_resolution") or "")
    return bool(re.search(r"\bINDEX\s*\(|TABLEAU_INDEX|PARTITION_ADDRESS_SORT_NOT_PROVEN", content, re.I))


def safe_axis_review_table_preview(visual: dict[str, Any], semantic: dict[str, Any]) -> bool:
    """Recover a source-authored table preview when only chart-axis placement is uncertain.

    Never reinterpret unresolved calculations, ranking or filters as a valid
    native chart.  This is a labelled review preview, not visual migration.
    """
    reason_parts = []
    for field in ("review_reasons", "review_notes"):
        entries = visual.get(field) or []
        if isinstance(entries, str):
            entries = [entries]
        if isinstance(entries, (list, tuple, set)):
            reason_parts.extend(str(item) for item in entries)
    reasons = " ".join(reason_parts)
    reasons += " " + str(visual.get("artifact_suppression_reason") or "")
    if not re.search(r"AXIS_BINDING_UNRESOLVED|CHART_AXIS_UNRESOLVED", reasons, re.I):
        return False
    if re.search(
        r"CALCULATION_NOT_MATERIALIZABLE|CALCULATION_SEMANTIC_REVIEW_REQUIRED|"
        r"FILTER_MEMBERS_MISSING|FILTER_NOT_PLANNED|TABLEAU_INDEX|"
        r"PARTITION_ADDRESS_SORT_NOT_PROVEN|FIELD_BINDING_NOT_PLANNED",
        reasons, re.I,
    ) or has_unproven_table_calculation(visual):
        return False
    return bool(explicit_review_table_state(visual, semantic))


def safe_unfiltered_diagnostic_preview(visual: dict[str, Any], semantic: dict[str, Any]) -> bool:
    """Show exact source-field evidence when Tableau filters cannot be rebuilt.

    This is *not* a Tableau-equivalent visual: it will have no trustworthy
    Tableau filter semantics. Never substitute an unknown calculation or rank.
    The generated visual is marked as an UNFILTERED diagnostic and its
    original review/suppression decision remains unchanged.
    """
    reasons = " ".join(str(v) for key in ("review_reasons", "review_notes")
                       for v in (visual.get(key) if isinstance(visual.get(key), list)
                                 else [visual.get(key) or ""]))
    reasons += " " + str(visual.get("artifact_suppression_reason") or "")
    if not re.search(r"FILTER_MEMBERS_MISSING|FILTER_NOT_PLANNED:|TABLEAU_SPECIAL_FILTER_MEMBER_(?:REVIEW_REQUIRED|UNRESOLVED)", reasons, re.I):
        return False
    if re.search(r"CALCULATION_NOT_MATERIALIZABLE|CALCULATION_SEMANTIC_REVIEW_REQUIRED|"
                 r"TABLEAU_INDEX|PARTITION_ADDRESS_SORT_NOT_PROVEN|"
                 r"MISSING_WORKBOOK_DAX_PLAN|FIELD_BINDING_NOT_PLANNED", reasons, re.I):
        return False
    if has_unproven_table_calculation(visual) or lacks_renderable_tableau_marks(visual):
        return False
    return bool(explicit_review_table_state(visual, semantic))


def safe_calculation_diagnostic_state(visual: dict[str, Any], semantic: dict[str, Any]) -> dict[str, Any] | None:
    """Expose only physical source fields from a worksheet with unresolved DAX.

    This is intentionally NOT an equivalent visual: calculated measures,
    INDEX/rank ordering, and filter semantics are omitted. In particular, no invented aggregation,
    ranking, or dependency-only fields may appear in this diagnostic table.
    """
    if visual.get("status") not in {"REVIEW_REQUIRED", "UNSUPPORTED"}:
        return None
    reasons = " ".join(str(v) for key in ("review_reasons", "review_notes")
                       for v in (visual.get(key) if isinstance(visual.get(key), list)
                                 else [visual.get(key) or ""]))
    reasons += " " + str(visual.get("artifact_suppression_reason") or "")
    if not re.search(r"CALCULATION_NOT_MATERIALIZABLE|CALCULATION_SEMANTIC_REVIEW_REQUIRED|TABLEAU_INDEX|PARTITION_ADDRESS_SORT_NOT_PROVEN", reasons, re.I):
        return None
    if re.search(r"MISSING_WORKBOOK_DAX_PLAN|FIELD_BINDING_NOT_PLANNED", reasons, re.I):
        return None
    if lacks_renderable_tableau_marks(visual):
        return None
    if has_unproven_table_calculation(visual):
        # INDEX/rank can be omitted from a source-only diagnostic only when
        # the authored view itself contains no unresolved calculated pill.
        # A missing shelf reference is not proof that it can be dropped.
        source = visual.get("source_visual_evidence") or {}
        index = binding_index(visual)
        for shelf in ("rows", "columns"):
            for token in shelf_items(source.get(shelf)):
                parsed = shelf_ref(token)
                resolved = source_shelf_binding(index, token)
                if parsed and (not resolved or
                               (resolved[0].get("_kind") != "field" or resolved[0].get("source_calculation_id"))):
                    return None
        for encoding in source.get("mark_encodings", []) or []:
            if not isinstance(encoding, dict):
                return None
            token = encoding.get("source_column")
            parsed = shelf_ref(token)
            resolved = source_shelf_binding(index, token)
            if parsed and (not resolved or
                           (resolved[0].get("_kind") != "field" or resolved[0].get("source_calculation_id"))):
                return None
    authored = [item for shelf in ("rows", "columns") for item in shelf_bindings(visual, shelf)]
    authored.extend(mark_bindings(visual, (
        "TEXT", "LABEL", "DETAIL", "COLOR", "ANGLE", "SIZE", "TOOLTIP"
    )))
    # Missing calculations never flow into a preview as a substituted measure.
    projections = unique_projections([
        projected for binding, aggregate in authored
        if isinstance(binding, dict) and binding.get("_kind") == "field"
        and not is_axis_scaffold_calculation(binding)
        and (projected := projection(binding, aggregate, semantic)) is not None
    ])
    return {"Values": {"projections": projections}} if projections else None


def unresolved_preview_dependencies(visual: dict[str, Any]) -> bool:
    """Do not present incomplete calculations or filters as a native chart.

    This gate checks the resolver's explicit blocker codes, not source workbook
    names or inferred field names. Missing filter members may be shown only as
    the separately labelled, unfiltered diagnostic *table* preview.
    """
    raw = []
    for field in ("review_reasons", "review_notes"):
        entry = visual.get(field) or []
        if isinstance(entry, str):
            raw.append(entry)
        elif isinstance(entry, (list, tuple, set)):
            raw.extend(str(item) for item in entry)
    raw.append(str(visual.get("artifact_suppression_reason") or ""))
    evidence = " ".join(raw)
    return bool(re.search(
        r"CALCULATION_NOT_MATERIALIZABLE|CALCULATION_SEMANTIC_REVIEW_REQUIRED|"
        r"MISSING_WORKBOOK_DAX_PLAN|FIELD_BINDING_NOT_PLANNED|"
        r"FILTER_NOT_PLANNED|FILTER_MEMBERS_MISSING|"
        r"TABLEAU_SPECIAL_FILTER_MEMBER_(?:REVIEW_REQUIRED|UNRESOLVED)|"
        r"TABLEAU_INDEX|PARTITION_ADDRESS_SORT_NOT_PROVEN",
        evidence, re.I,
    ))


def safe_review_preview(visual: dict[str, Any], semantic: dict[str, Any]) -> bool:
    """Allow an explicitly labelled *partial preview*, never a migration promotion.

    Only use authored Tableau shelf or Measure Names evidence and physical,
    materializable PBIR projections. In particular, do not invent a table from
    contextual fields or replace a missing complex calculation with a different
    measure. The visual stays REVIEW_REQUIRED and the validator still blocks
    production readiness.
    """
    intentionally_suppressed = str(visual.get("artifact_generation_status") or "").upper() == "SUPPRESSED_WITH_DEVELOPER_REVIEW"
    # Stage 15 may force a review item to PLANNED for best-effort output,
    # while simultaneously marking the original worksheet suppressed. Only
    # an explicit validated source-bound preview may pass this narrow gate.
    if intentionally_suppressed and (
        exact_compound_aggregate_trend_state(visual, semantic)
        or explicit_layered_trend_preview_state(visual, semantic)
    ):
        return True
    if visual.get("status") == "PLANNED":
        return False
    if visual.get("status") not in {"REVIEW_REQUIRED", "UNSUPPORTED"}:
        return False
    # A complete source-authored trend is safe as a labelled REVIEW PREVIEW
    # even when *secondary* Tableau styling calculations have not been
    # materialized. The exact verifier requires every selected axis/measure
    # and rejects active filters; the original visual stays review-gated.
    # Evaluate this before the broad dependency-text guard, which describes
    # both visual encodings and non-essential tooltip/highlight calculations.
    if explicit_layered_trend_preview_state(visual, semantic):
        return True
    if intentionally_suppressed and safe_unfiltered_diagnostic_preview(visual, semantic):
        return True
    if intentionally_suppressed and safe_calculation_diagnostic_state(visual, semantic):
        return True
    if intentionally_suppressed:
        # A non-native Tableau visual can still have an exact, source-authored
        # table projection. Permit a clearly labelled *review preview* in that
        # narrow case, without claiming the source chart was migrated.
        # Suppressions caused by absent DAX evidence or invalid source data
        # must never be circumvented by this fallback.
        if str(visual.get("artifact_suppression_reason") or "") != "TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE":
            return False
        if has_unproven_table_calculation(visual):
            return False
        return bool(explicit_review_table_state(visual, semantic))
    if lacks_renderable_tableau_marks(visual):
        return False
    if safe_unfiltered_diagnostic_preview(visual, semantic):
        return True
    if safe_axis_review_table_preview(visual, semantic):
        return True
    # Any other native preview must preserve its calculation/filter semantics.
    # If they are unproven, displaying a chart would imply false equivalence.
    if unresolved_preview_dependencies(visual):
        return False
    visual_type = VISUAL_TYPES.get(str(visual.get("target_visual_type") or ""))
    if visual_type in {"lineChart", "clusteredBarChart", "clusteredColumnChart", "areaChart"}:
        state = query_state(visual, visual_type, semantic) or {}
        # Evidence-based chart: require both a real categorical axis and a
        # real numeric axis. Do not use review_table_fallback_state here.
        if ((state.get("Category") or {}).get("projections")
                and (state.get("Y") or {}).get("projections")):
            return True
        # The artifact generator supports a source-evidenced Measure Names
        # card when the Tableau line/chart scaffolding cannot be reproduced.
        # Permit the same safe preview here, or it is discarded before the
        # artifact generator gets the chance to apply that fallback.
        members = measure_names_bindings(visual)
        return complete_explicit_measure_projections(members, semantic) is not None
    if visual_type in {"pieChart", "donutChart"}:
        # Tableau pie charts commonly encode category on Marks > Color and
        # magnitude on Marks > Angle/Size, without any worksheet axes.
        # Require both roles to be sourced explicitly from the authored view;
        # query_state alone may use contextual dependency fields.
        explicit_categories = [
            item for item in (
                shelf_bindings(visual, "rows")
                + shelf_bindings(visual, "columns")
                + mark_bindings(visual, ("COLOR", "DETAIL"))
            ) if not is_measure(*item)
            and projection(item[0], item[1], semantic) is not None
        ]
        explicit_values = [
            item for item in (
                shelf_bindings(visual, "rows")
                + shelf_bindings(visual, "columns")
                + mark_bindings(visual, ("ANGLE", "SIZE", "TEXT", "LABEL"))
                + measure_names_bindings(visual)
            ) if is_measure(*item)
            and not is_axis_scaffold_calculation(item[0])
            and projection(item[0], item[1], semantic) is not None
        ]
        if not explicit_categories or not explicit_values:
            return False
        state = query_state(visual, visual_type, semantic) or {}
        return bool((state.get("Category") or {}).get("projections")
                    and (state.get("Y") or {}).get("projections"))
    if visual_type == "multiRowCard":
        # A contextual dependency is not proof of the measure actually shown
        # in a Tableau KPI. Only Marks > Text/Label or explicit Measure Names.
        members = measure_names_bindings(visual)
        if members:
            return complete_explicit_measure_projections(members, semantic) is not None
        authored = [
            item for item in mark_bindings(visual, ("TEXT", "LABEL"))
            if is_measure(*item)
        ]
        return bool(authored and any(
            projection(b, a, semantic) is not None
            and not is_axis_scaffold_calculation(b)
            for b, a in authored
        ))
    if visual_type == "scatterChart":
        # Recover only an evidence-complete *review preview*: Tableau's
        # Columns and Rows must each author an independently resolvable
        # quantitative pill. query_state() can fall back to context measures,
        # which must never be mistaken for proof of scatter-axis parity.
        x_axis = [
            (binding, agg) for binding, agg in shelf_bindings(visual, "columns")
            if is_measure(binding, agg)
            and not is_axis_scaffold_calculation(binding)
            and projection(binding, agg, semantic) is not None
        ]
        y_axis = [
            (binding, agg) for binding, agg in shelf_bindings(visual, "rows")
            if is_measure(binding, agg)
            and not is_axis_scaffold_calculation(binding)
            and projection(binding, agg, semantic) is not None
        ]
        # Two axes on the same source measure are not sufficient to prove a
        # genuine 2-D scatter; ambiguous multi-measure axes also need review.
        if len(x_axis) != 1 or len(y_axis) != 1:
            return False
        x_projection = projection(*x_axis[0], semantic)
        y_projection = projection(*y_axis[0], semantic)
        if (not x_projection or not y_projection
                or x_projection.get("queryRef") == y_projection.get("queryRef")):
            return False
        state = query_state(visual, visual_type, semantic) or {}
        return bool((state.get("X") or {}).get("projections")
                    and (state.get("Y") or {}).get("projections"))
    if visual_type == "tableEx":
        # A review-only table may be constructed from exact Tableau shelf /
        # text-mark fields. Never replace unresolved INDEX ordering with an
        # unranked table masquerading as the original Top Customers result.
        return not has_unproven_table_calculation(visual) and bool(
            explicit_review_table_state(visual, semantic)
        )
    return False


def review_suggestions_from_dax(dax: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Review-only DAX suggestions from the DAX plan. They are never promoted into the model."""
    out: list[dict[str, Any]] = []
    for workbook in (dax or {}).get("workbooks", []) or []:
        for calc in workbook.get("calculations", []) or []:
            expression = calc.get("review_suggestion_dax_expression")
            if not expression:
                continue
            context = calc.get("review_suggestion_context") or {}
            out.append({
                "calculation": str(calc.get("source_calculation_name") or ""),
                "method": str(context.get("method") or ""),
                "axis": str(context.get("axis_reference") or ""),
                "dax": str(expression),
                "review_notes": str(context.get("review_notes") or ""),
            })
    return out


def review_text_visual_json(lines: list[str], pos: dict[str, Any], schema: str) -> dict[str, Any]:
    """A PBIR text box with one paragraph per line (used for the review suggestions page)."""
    paragraphs = [
        {"textRuns": [{"value": line if line else " "}], "horizontalTextAlignment": "left"}
        for line in lines
    ]
    return {
        "$schema": schema,
        "name": hex_id(),
        "position": {
            "x": float(pos["x"]),
            "y": float(pos["y"]),
            "z": int(pos["z"]),
            "height": float(pos["height"]),
            "width": float(pos["width"]),
            "tabOrder": int(pos["tabOrder"]),
        },
        "visual": {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "drillFilterOtherVisuals": True,
        },
    }


REVIEW_PAGE_NAME = "Review required"
REVIEW_LINE_HEIGHT = 20.0


def review_item_blocks(review: list[dict[str, Any]] | None) -> list[tuple[list[str], float]]:
    """One text block per plain-language reason: how many items, the codes, the objects, and where the detail is."""
    from review_reasons import explain

    grouped: dict[str, dict[str, Any]] = {}
    for item in review or []:
        if not isinstance(item, dict):
            continue
        code = str(item.get("code") or "UNCLASSIFIED")
        info = explain(code)
        entry = grouped.setdefault(info["title"], {"items": 0, "codes": [], "objects": set()})
        entry["items"] += 1
        if code not in entry["codes"]:
            entry["codes"].append(code)
        obj = str(item.get("source") or item.get("visual_key") or "")
        if obj:
            entry["objects"].add(obj)
    blocks: list[tuple[list[str], float]] = []
    for title, entry in grouped.items():
        objects = sorted(entry["objects"])
        codes = entry["codes"]
        lines = [
            f"{title}  ({entry['items']} item{'s' if entry['items'] != 1 else ''})",
            "Codes: " + ", ".join(codes[:6]) + (" ..." if len(codes) > 6 else ""),
            ("Objects: " + ", ".join(objects[:8]) + (" ..." if len(objects) > 8 else "")) if objects else "Objects: workbook-level",
            "Reason and check: see documentation/summary.md in the workbook folder.",
            "",
        ]
        blocks.append((lines, REVIEW_LINE_HEIGHT * len(lines) + 16))
    return blocks


def write_review_suggestions_page(
    pages_dir: Path,
    schemas: dict[str, str],
    suggestions: list[dict[str, Any]],
    review: list[dict[str, Any]] | None = None,
) -> str | None:
    """Add a 'Review required' page: open review items first, then review-only DAX suggestions."""
    blocks: list[tuple[list[str], float]] = review_item_blocks(review)
    if not suggestions and not blocks:
        return None
    width = 1280
    for item in suggestions:
        header = [
            f"{item['calculation']}  -  {item['method']}",
            f"Axis: {item['axis'] or 'unknown'}",
            "NOT converted into the model. Check values against Tableau before adopting this DAX.",
        ]
        if item["review_notes"]:
            header.append(f"Check: {item['review_notes']}")
        header.append("")
        lines = header + item["dax"].splitlines() + [""]
        blocks.append((lines, REVIEW_LINE_HEIGHT * len(lines) + 16))
    height = int(sum(h for _, h in blocks) + 48)
    pid = hex_id()
    page = pages_dir / pid
    (page / "visuals").mkdir(parents=True, exist_ok=True)
    save_json(page / "page.json", {
        "$schema": schemas["page"], "name": pid, "displayName": REVIEW_PAGE_NAME,
        "displayOption": "FitToPage", "height": max(height, 720), "width": width,
    })
    y = 24.0
    for index, (lines, block_height) in enumerate(blocks):
        pos = {"x": 24, "y": y, "z": index, "height": block_height, "width": width - 48, "tabOrder": index}
        doc = review_text_visual_json(lines, pos, schemas["visual"])
        folder = page / "visuals" / doc["name"]
        folder.mkdir(parents=True, exist_ok=True)
        save_json(folder / "visual.json", doc)
        y += block_height
    return pid


def build_report(
    report: Path,
    visual_plan: dict[str, Any],
    schemas: dict[str, str],
    semantic: dict[str, Any],
    review: list[dict[str, Any]],
    asset_registry: dict[str, dict[str, str]] | None = None,
    metadata_doc: dict[str, Any] | None = None,
    review_suggestions: list[dict[str, Any]] | None = None,
) -> dict[str, int]:

    pages_dir = report / "definition" / "pages"

    shutil.rmtree(pages_dir, ignore_errors=True)

    pages_dir.mkdir(parents=True)

    aux_counts = {"parameter_controls_generated": 0, "static_zones_generated": 0}

    all_visuals = [
        v for v in visual_plan.get("visuals", [])
        if isinstance(v, dict)
    ]

    planned_all = [
        v for v in all_visuals
        if v.get("status") == "PLANNED"
    ]

    # Best-effort generation may deliberately suppress a worksheet when the
    # source plan is review-gated and there is no safe Power BI visual type to
    # materialize.  Preserve that decision as explicit coverage accounting so
    # Stage 17 does not confuse an intentional review-gated omission with an
    # accidental missing worksheet.
    explicitly_suppressed_visual_keys: set[str] = set()
    for visual in all_visuals:
        if str(visual.get("artifact_generation_status") or "").upper() != (
            "SUPPRESSED_WITH_DEVELOPER_REVIEW"
        ):
            continue
        key = visual.get("visual_key")
        if key:
            explicitly_suppressed_visual_keys.add(str(key))

    evidence_suppressed_visual_keys: set[str] = set(
        explicitly_suppressed_visual_keys
    )
    # Render evidence-complete, review-gated charts as labelled previews so
    # dashboards remain inspectable, without counting them as migrated.
    # The toggle is reversible for strict deployment-validation workflows.
    preview_enabled = os.environ.get("TABLEAU_REVIEW_VISUAL_PREVIEWS", "1").strip().casefold() not in {"0", "false", "off", "no"}
    preview_keys: set[str] = set()
    planned: list[dict[str, Any]] = []
    for visual in planned_all:
        if str(visual.get("visual_key")) in explicitly_suppressed_visual_keys:
            continue  # intentionally withheld (for example depends on an unsafe measure)
        if lacks_renderable_tableau_marks(visual):
            key = visual.get("visual_key")
            if key:
                evidence_suppressed_visual_keys.add(str(key))
            review.append(
                {
                    "code": "SOURCE_WORKSHEET_NO_RENDERABLE_MARKS",
                    "source": visual.get("source_worksheet_name"),
                    "message": (
                        "The Tableau worksheet has no Rows/Columns/Marks-card "
                        "encoding evidence. It was review-gated instead of "
                        "inventing a Power BI visual from datasource dependency "
                        "fields alone."
                    ),
                }
            )
            continue
        planned.append(visual)

    # Classify review fallbacks BEFORE page placement.  Historically,
    # visual_json() discovered unresolved compound axes while rendering a
    # dashboard and set _partial_review_preview only on a local copy. That
    # left a PREVIEW-labelled visual on its source dashboard and counted it as
    # successfully generated. Source and output identity must agree.
    classified_planned = []
    for original in planned:
        v = original
        review_mode = bool(
            v.get("developer_review_required")
            or v.get("artifact_generation_status") == "GENERATED_WITH_REVIEW"
        )
        if review_mode and unresolved_compound_axis(v):
            # A source-authored date axis and *all* selected aggregate series
            # can preserve more of a Tableau layered trend than a KPI card.
            # Only promote this to a visibly review-gated line preview when
            # the strict layered-trend verifier approves axes, measures and
            # filter defaults. Never claim parity for marker/highlight layers.
            trend_state = explicit_layered_trend_preview_state(v, semantic)
            kpi_state = review_explicit_layered_kpi_card(v, semantic) if trend_state is None else None
            if trend_state is not None:
                v = deepcopy(v)
                v["target_visual_type"] = "LINE_CHART"
                v["_compound_series_review_preview"] = True
                v["_partial_review_preview"] = True
                v["developer_review_required"] = True
                preview_keys.add(str(v.get("visual_key")))
                review.append({
                    "code": "LAYERED_TREND_REVIEW_PREVIEW",
                    "source": v.get("source_worksheet_name"),
                    "message": "Date axis and selected aggregate series are preserved; original Tableau secondary mark layers and interactions still require review.",
                })
            elif kpi_state is not None:
                v = deepcopy(v)
                v["target_visual_type"] = "MULTI_ROW_CARD"
                v["_kpi_review_preview"] = True
                v["_partial_review_preview"] = True
                v["developer_review_required"] = True
                preview_keys.add(str(v.get("visual_key")))
                review.append({
                    "code": "COMPOUND_AXIS_KPI_REVIEW_PREVIEW",
                    "source": v.get("source_worksheet_name"),
                    "message": "All selected Measure Names resolved to a review-only KPI card; original Tableau mark layers remain unverified.",
                })
            elif explicit_review_table_state(v, semantic):
                v = deepcopy(v)
                v["target_visual_type"] = "TABLE"
                v["_partial_review_preview"] = True
                v["developer_review_required"] = True
                preview_keys.add(str(v.get("visual_key")))
                review.append({
                    "code": "COMPOUND_AXIS_REVIEW_PREVIEW",
                    "source": v.get("source_worksheet_name"),
                    "message": "Compound Tableau axis remains unresolved; source-field table preview is not equivalent.",
                })
            else:
                key = str(v.get("visual_key") or "")
                if key:
                    evidence_suppressed_visual_keys.add(key)
                review.append({
                    "code": "COMPOUND_AXIS_NOT_MATERIALIZABLE",
                    "source": v.get("source_worksheet_name"),
                    "message": "No safe authored-field preview exists for the unresolved compound axis.",
                })
                continue
        classified_planned.append(v)
    planned = classified_planned

    if preview_enabled:
        # Do not append a review preview for a worksheet already materialized
        # as PLANNED; duplicate identities can overwrite page placement and
        # inflate visual coverage. Only one preview per source key is allowed.
        planned_keys = {
            str(v.get("visual_key")) for v in planned if v.get("visual_key")
        }
        for original in all_visuals:
            key = str(original.get("visual_key") or "")
            if not key or key in planned_keys or key in preview_keys:
                continue
            if not safe_review_preview(original, semantic):
                continue
            suppressed_fallback = key in explicitly_suppressed_visual_keys
            compound_trend = (exact_compound_aggregate_trend_state(original, semantic)
                              or explicit_layered_trend_preview_state(original, semantic))
            if suppressed_fallback and not (
                compound_trend
                or str(original.get("artifact_suppression_reason") or "") == "TARGET_VISUAL_TYPE_NOT_MATERIALIZABLE"
                or safe_unfiltered_diagnostic_preview(original, semantic)
                or safe_calculation_diagnostic_state(original, semantic)
            ):
                continue
            preview = deepcopy(original)
            if compound_trend:
                preview["target_visual_type"] = "LINE_CHART"
                preview["_compound_series_review_preview"] = True
                preview["_suppressed_source_visual_preview"] = True
            if not compound_trend and safe_calculation_diagnostic_state(original, semantic):
                preview["target_visual_type"] = "TABLE"
                preview["_calculation_diagnostic_preview"] = True
                preview["_suppressed_source_visual_preview"] = True
            if not compound_trend and safe_unfiltered_diagnostic_preview(original, semantic):
                preview["target_visual_type"] = "TABLE"
                preview["_unfiltered_diagnostic_preview"] = True
                preview["_suppressed_source_visual_preview"] = True
            if not compound_trend and safe_axis_review_table_preview(original, semantic):
                # The original chart axis is unresolved: show only the exact
                # source-authored table projections, visibly review-gated.
                preview["target_visual_type"] = "TABLE"
                preview["_suppressed_source_visual_preview"] = True
            if suppressed_fallback and not compound_trend:
                # A table is a *source-field preview*, not a fabricated native
                # equivalent of an unsupported mark. Original suppression
                # evidence remains unchanged for coverage/deployment review.
                preview["target_visual_type"] = "TABLE"
                preview["_suppressed_source_visual_preview"] = True
            preview["_partial_review_preview"] = True
            preview["developer_review_required"] = True
            planned.append(preview)
            preview_keys.add(key)
            if preview.get("_calculation_diagnostic_preview"):
                review.append({
                    "code": "CALCULATION_OMITTED_DIAGNOSTIC_PREVIEW",
                    "source": original.get("source_worksheet_name"),
                    "message": "Only explicit physical source fields are displayed. Unresolved Tableau calculations, INDEX/ranking, and filters are omitted; this is not a migrated or equivalent worksheet.",
                })
            if preview.get("_unfiltered_diagnostic_preview"):
                review.append({
                    "code": "UNFILTERED_DIAGNOSTIC_PREVIEW",
                    "source": original.get("source_worksheet_name"),
                    "message": "Tableau filter-member rules were not reconstructed. This deliberately unfiltered source-field preview is diagnostic ONLY; it must not be used for migration parity or deployment.",
                })
            review.append({
                "code": "PARTIAL_REVIEW_PREVIEW_NOT_EQUIVALENT",
                "source": original.get("source_worksheet_name"),
                "message": "Native PBIR preview uses available Tableau-encoded fields only; missing calculations, filters, and interactions still require developer review. Not a migrated worksheet.",
            })

    for v in visual_plan.get("visuals", []):

        if isinstance(v, dict) and v.get("status") != "PLANNED":

            review.append({"code": "VISUAL_REVIEW_GATE", "source": v.get("source_worksheet_name"), "message": f"Status {v.get('status')}; not materialized."})

    # Keep diagnostic/review previews off source dashboards. Original Tableau
    # pages must not imply that an unfiltered or incomplete visual is equivalent.
    by_name = {
        norm(v.get("source_worksheet_name")): v
        for v in planned if not v.get("_partial_review_preview")
    }
    # Keep a lookup of review-gated worksheets as well. A Tableau dashboard
    # background can be a non-analytic constant-coordinate scaffold that the
    # visual planner correctly refuses to classify as a normal chart. We still
    # need its source evidence to recover a mapped background image.
    all_by_name = {
        norm(v.get("source_worksheet_name")): v
        for v in all_visuals
        if isinstance(v, dict)
    }

    # A suppressed worksheet with an explicit review preview must still be
    # eligible for placement (including the standalone review page).
    order, used, total = [], set(evidence_suppressed_visual_keys) - preview_keys, 0
    materialized_visual_keys: set[str] = set()
    suppressed_visual_keys: set[str] = set(evidence_suppressed_visual_keys)

    relocated_layout: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for dash in visual_plan.get("dashboards", []):

        if not isinstance(dash, dict):

            continue

        dashboard_name = str(dash.get("source_dashboard_name") or "Migrated Dashboard")

        background_size_hint = automatic_dashboard_background_size_hint(
            dash, all_by_name, semantic, metadata_doc
        )
        w, h = page_size(dash, background_size_hint)
        source_w, source_h = source_page_size(dash)

        entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
        source_layout = dash.get("source_layout") or {}
        placements = dedupe_placements(
            source_layout.get("worksheet_placements") or []
        )

        for i, p in enumerate(placements):

            source_name_key = norm(p.get("source_worksheet_name"))
            v = by_name.get(source_name_key)
            layout_pos = placement_position(
                p,
                w,
                h,
                i,
                source_w,
                source_h,
            )

            if not v:
                # A review-gated sheet may still be a deterministic Tableau
                # mapped-image coordinate scaffold. Include only that narrow
                # source-evidence case; all other review-gated visuals remain
                # omitted from materialization.
                candidate = all_by_name.get(source_name_key)
                if candidate and is_full_page_coordinate_scaffold(
                    candidate, layout_pos, w, h, semantic
                ):
                    v = candidate

            if v:

                layout_visual = deepcopy(v)
                layout_visual["_dashboard_show_title"] = p.get("show_title")
                layout_visual["_dashboard_placement_id"] = p.get(
                    "source_placement_id"
                )
                entries.append((layout_visual, layout_pos))

        parameter_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
        seen_parameter_controls: set[tuple[Any, ...]] = set()
        for control_index, control in enumerate(
            source_layout.get("parameter_controls") or []
        ):
            if not isinstance(control, dict):
                continue
            key = (
                control.get("source_control_id"),
                control.get("source_parameter_id"),
                control.get("x"),
                control.get("y"),
                control.get("width"),
                control.get("height"),
            )
            if key in seen_parameter_controls:
                continue
            seen_parameter_controls.add(key)
            parameter_entries.append(
                (
                    control,
                    parameter_control_position(
                        control,
                        w,
                        h,
                        1000 + control_index,
                        source_w,
                        source_h,
                    ),
                )
            )

        static_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
        # Tableau commonly repeats the same dashboard zones in desktop/device
        # layout branches. Deduplicate only exact source-zone/geometry/content
        # equivalents so distinct objects remain distinct while device-layout
        # copies do not render twice in Power BI.
        seen_static_zones: set[tuple[Any, ...]] = set()
        for static_index, zone in enumerate(source_layout.get("static_zones") or []):
            if not isinstance(zone, dict):
                continue
            static_key = (
                zone.get("source_zone_id"),
                zone.get("zone_type"),
                zone.get("asset_path"),
                json.dumps(zone.get("text_runs") or [], sort_keys=True, ensure_ascii=False),
                zone.get("x"),
                zone.get("y"),
                zone.get("width"),
                zone.get("height"),
            )
            if static_key in seen_static_zones:
                continue
            seen_static_zones.add(static_key)
            static_entries.append((
                zone,
                placement_position(
                    zone,
                    w,
                    h,
                    2000 + len(static_entries),
                    source_w,
                    source_h,
                    min_width=1.0,
                    min_height=1.0,
                ),
            ))

        if not entries and not parameter_entries and not static_entries:
            review.append(
                {
                    "code": "SOURCE_DASHBOARD_EMPTY_CONTENT_REVIEW",
                    "source": dashboard_name,
                    "message": (
                        "The source Tableau dashboard contains no materializable "
                        "worksheet/parameter visuals. The Power BI page was still "
                        "preserved with the exact source dashboard name; static "
                        "images/navigation objects remain developer-review items."
                    ),
                }
            )

        source_geometry_available = bool(
            placements
            and source_layout.get("coordinate_space")
            == "TABLEAU_LAYOUT_COORDINATE_SPACE"
        )

        entries, overlay_handled, overlay_entries = suppress_auxiliary_overlays(
            entries,
            dashboard_name,
            w,
            h,
            review,
        )
        # Relocate (do not drop) overlay helper sheets such as KPI strips.
        relocated_layout.extend(overlay_entries)
        used |= overlay_handled

        scaffold_handled: set[str] = set()
        visible_entries: list[tuple[dict[str, Any], dict[str, Any]]] = []
        mapped_background_assets: set[str] = set()
        for layout_visual, layout_pos in entries:
            if is_full_page_coordinate_scaffold(
                layout_visual, layout_pos, w, h, semantic
            ):
                key = layout_visual.get("visual_key")
                if key:
                    scaffold_handled.add(str(key))

                mapped_background = mapped_image_for_coordinate_scaffold(
                    layout_visual, metadata_doc
                )
                asset_path = str((mapped_background or {}).get("asset_path") or "").strip()
                if (
                    asset_path
                    and asset_path in (asset_registry or {})
                    and asset_path not in mapped_background_assets
                ):
                    mapped_background_assets.add(asset_path)
                    static_entries.insert(
                        0,
                        (
                            {
                                "source_zone_id": "mapped-image-background",
                                "zone_type": "bitmap",
                                "asset_path": asset_path,
                                "title_text": (mapped_background or {}).get("caption"),
                            },
                            {
                                "x": 0.0,
                                "y": 0.0,
                                "z": 0,
                                "height": float(h),
                                "width": float(w),
                                "tabOrder": 0,
                            },
                        ),
                    )
                    review.append({
                        "code": "TABLEAU_MAPPED_BACKGROUND_IMAGE_MATERIALIZED",
                        "source": layout_visual.get("source_worksheet_name"),
                        "message": (
                            "The full-page Tableau coordinate scaffold anchors a "
                            "mapped image. The packaged image was materialized as "
                            "the Power BI dashboard background while the invisible "
                            "coordinate worksheet itself was suppressed."
                        ),
                    })
                else:
                    review.append({
                        "code": "TABLEAU_COORDINATE_SCAFFOLD_SUPPRESSED",
                        "source": layout_visual.get("source_worksheet_name"),
                        "message": (
                            "A full-dashboard constant-coordinate Tableau scatter "
                            "worksheet was identified as layout scaffolding and was "
                            "not rendered as a visible Power BI chart."
                        ),
                    })
                continue
            visible_entries.append((layout_visual, layout_pos))

        if mapped_background_assets:
            # Keep data visuals above the background image and make their
            # containers transparent so Tableau's authored card/panel artwork
            # remains visible underneath. Static dashboard icons/text retain
            # their high z-order and continue to overlay it.
            for layout_visual, layout_pos in visible_entries:
                layout_visual["_dashboard_has_background_image"] = True
                layout_pos["z"] = int(layout_pos.get("z", 0)) + 10

        entries = visible_entries
        suppressed_visual_keys |= scaffold_handled
        used |= scaffold_handled

        if not source_geometry_available:
            entries, relocated = resolve_dashboard_collisions(

                entries,

                dashboard_name,

                review,

            )

            relocated_layout.extend(relocated)

            if entries and dashboard_has_significant_overlap(entries):

                entries, h = reflow_dashboard_entries(entries, w, h)

                review.append(

                    {

                        "code": "LAYOUT_COLLISION_REFLOWED",

                        "source": dashboard_name,

                        "message": (

                            "Significant overlap remained between planned dashboard "

                            "visuals after review/fallback relocation; the remaining "

                            "visuals were reflowed into a non-overlapping grid."

                        ),

                    }

                )
        elif dashboard_has_significant_overlap(entries):
            review.append(
                {
                    "code": "SOURCE_LAYOUT_OVERLAP_PRESERVED",
                    "source": dashboard_name,
                    "message": (
                        "Tableau supplied explicit normalized dashboard coordinates. "
                        "Overlapping/floating worksheet geometry was preserved rather "
                        "than reflowed into a generic grid."
                    ),
                }
            )

        # Preserve one Power BI page for every source Tableau dashboard, even
        # when it contains only static image/navigation zones. This keeps page
        # names/order faithful and prevents an unrelated blank standalone page
        # from masking a missing source dashboard.
        pid, count, page_used = write_page(

            pages_dir,

            schemas,

            dashboard_name,

            w,

            h,

            entries,

            semantic,

            review,

            parameter_controls=parameter_entries,
            static_zones=static_entries,
            asset_registry=asset_registry or {},
            aux_counts=aux_counts,

        )

        order.append(pid)

        total += count

        used |= page_used
        materialized_visual_keys |= page_used

        if dash.get("status") != "PLANNED":

            review.append({"code": "DASHBOARD_REVIEW_GATE", "source": dash.get("source_dashboard_name"), "message": "Only safely planned visuals were emitted."})

    relocated_layout = dedupe_visual_entries(relocated_layout)

    if relocated_layout:

        review_width = 1280

        review_height = max(720, 48 + math.ceil(len(relocated_layout) / 2) * 324)

        review_entries = [

            (visual, grid_position(i, review_width))

            for i, (visual, _) in enumerate(relocated_layout)

        ]

        pid, count, page_used = write_page(

            pages_dir,

            schemas,

            "Migration Review - Layout",

            review_width,

            review_height,

            review_entries,

            semantic,

            review,

        )

        order.append(pid)

        total += count

        used |= page_used
        materialized_visual_keys |= page_used

    # Put diagnostic-only visuals on dedicated review pages, never on source
    # dashboards or the normal Standalone Planned Visuals page. Use the same
    # visual_json/write_page path so no alternate, unvalidated PBIR format is
    # introduced. A failed preview stays suppressed by the final identity gate.
    review_only = [
        v for v in planned if v.get("_partial_review_preview")
    ]
    review_only = list({str(v.get("visual_key")): v for v in review_only}.values())
    review_page_size = 6
    for start in range(0, len(review_only), review_page_size):
        batch = review_only[start:start + review_page_size]
        review_width = 1280
        review_height = max(720, 48 + math.ceil(len(batch) / 2) * 324)
        suffix = f" ({start // review_page_size + 1})" if len(review_only) > review_page_size else ""
        pid, count, page_used = write_page(
            pages_dir, schemas, "Review Required - Visual Previews" + suffix,
            review_width, review_height,
            [(v, grid_position(i, review_width)) for i, v in enumerate(batch)],
            semantic, review,
        )
        order.append(pid)
        total += count
        used |= page_used
        materialized_visual_keys |= page_used

    unplaced = [
        v for v in planned
        if not v.get("_partial_review_preview")
        and str(v.get("visual_key")) not in used
    ]

    # Tableau viz-in-tooltip sheets are helper worksheets, not ordinary report
    # tabs.  When such a target is not explicitly placed on a dashboard, do not
    # expose it on the generic standalone-visuals page.  Power BI tooltip-page
    # recreation remains a documented interaction review item until the source
    # tooltip contract can be mapped completely.
    tooltip_targets = {
        str(target).strip()
        for visual in planned_all
        for target in (
            (visual.get("source_visual_evidence") or {}).get(
                "tooltip_sheet_references", []
            )
            or []
        )
        if str(target).strip()
    }
    tooltip_helpers = [
        visual
        for visual in unplaced
        if str(visual.get("source_worksheet_name") or "").strip() in tooltip_targets
    ]
    if tooltip_helpers:
        helper_keys = {str(visual.get("visual_key")) for visual in tooltip_helpers}
        suppressed_visual_keys |= {key for key in helper_keys if key}
        used |= {key for key in helper_keys if key}
        unplaced = [
            visual for visual in unplaced
            if str(visual.get("visual_key")) not in helper_keys
        ]
        for visual in tooltip_helpers:
            review.append({
                "code": "TABLEAU_VIZ_IN_TOOLTIP_REVIEW_REQUIRED",
                "source": visual.get("source_worksheet_name"),
                "message": (
                    "Tableau uses this unplaced worksheet as a viz-in-tooltip target; "
                    "it was intentionally not exposed as a normal Power BI report page. "
                    "Recreate the tooltip interaction as a Power BI report-page tooltip "
                    "during developer review."
                ),
            })

    if unplaced:

        w = 1280

        h = max(720, 48 + math.ceil(len(unplaced) / 2) * 324)

        pid, count, page_used = write_page(pages_dir, schemas, "Standalone Planned Visuals", w, h, [(v, grid_position(i, w)) for i, v in enumerate(unplaced)], semantic, review)

        order.append(pid)

        total += count

        used |= page_used
        materialized_visual_keys |= page_used

    review_pid = write_review_suggestions_page(pages_dir, schemas, review_suggestions or [], review)
    if review_pid:
        order.append(review_pid)

    if not order:

        pid, _, _ = write_page(pages_dir, schemas, "Migration Review", 1280, 720, [], semantic, review)

        order.append(pid)

    save_json(pages_dir / "pages.json", {"$schema": schemas["pages"], "pageOrder": order, "activePageName": order[0]})

    # Final worksheet-identity conservation gate.  Every source worksheet must
    # be represented once: materialized, review-only preview, or suppressed.
    # Do not confuse a review preview with a completed migration.
    source_keys = [str(v.get("visual_key") or "").strip() for v in all_visuals]
    source_keys = [key for key in source_keys if key]
    from collections import Counter
    duplicate_counts = Counter(source_keys)
    duplicates = sorted(key for key, count in duplicate_counts.items() if count > 1)
    if duplicates:
        raise ValueError(f"Duplicate source worksheet visual keys: {duplicates}")
    all_source_keys = set(source_keys)
    actual_previews = materialized_visual_keys & preview_keys
    actual_generated = materialized_visual_keys - actual_previews
    # A worksheet preview remains review-gated but is exclusively counted in
    # the preview category, while completely omitted keys are suppressed.
    missing_keys = all_source_keys - actual_generated - actual_previews
    suppressed_visual_keys = missing_keys
    for original in all_visuals:
        key = str(original.get("visual_key") or "").strip()
        if key in missing_keys:
            # A worksheet that passed visual review but did not survive PBIR
            # emission is a different failure from an upstream review gate.
            # Keep the distinction machine-readable rather than implying
            # that all suppressed worksheets failed DAX/visual planning.
            if str(original.get("status") or "").upper() == "PLANNED":
                review.append({
                    "code": "PLANNED_WORKSHEET_NOT_EMITTED",
                    "source": original.get("source_worksheet_name"),
                    "visual_key": key,
                    "message": (
                        "The worksheet was planned, but no corresponding PBIR "
                        "visual was emitted. Check source encoding evidence, "
                        "filter translation, runtime sanitization, unsupported "
                        "visual roles, and physical-table relationship paths. "
                        "This is not proof of a calculation translation failure."
                    ),
                })
            review.append({
                "code": "SOURCE_WORKSHEET_NOT_MATERIALIZED",
                "source": original.get("source_worksheet_name"),
                "visual_key": key,
                "message": (
                    "This source worksheet was neither generated nor previewed; "
                    "it is explicitly suppressed for developer review. "
                    f"Input status={original.get('status')}; "
                    f"reason={original.get('artifact_suppression_reason') or original.get('review_reasons') or 'NO_RENDERABLE_VISUAL'}."
                ),
            })
    # Explicit exceptions, not assertions: Python -O must not disable this
    # source worksheet identity conservation gate.
    if (actual_generated | actual_previews | suppressed_visual_keys) != all_source_keys:
        raise ValueError("Source worksheet identity conservation failed")
    if (actual_generated & actual_previews or actual_generated & suppressed_visual_keys
            or actual_previews & suppressed_visual_keys):
        raise ValueError("Generated, preview, and suppressed worksheet identities overlap")

    return {
        "pages": len(order),
        "visuals": total,
        "planned_visuals": len(planned_all),
        "worksheet_visuals_generated": len(materialized_visual_keys - preview_keys),
        "worksheet_visual_previews_generated": len(materialized_visual_keys & preview_keys),
        "worksheet_visual_preview_keys": sorted(materialized_visual_keys & preview_keys),
        "calculation_diagnostic_previews_generated": len(materialized_visual_keys & {
            str(v.get("visual_key")) for v in planned
            if v.get("_calculation_diagnostic_preview")
        }),
        "unfiltered_diagnostic_previews_generated": len(materialized_visual_keys & {
            str(v.get("visual_key")) for v in planned
            if v.get("_unfiltered_diagnostic_preview")
        }),
        "worksheet_visual_keys_generated": sorted(materialized_visual_keys - preview_keys),
        "worksheet_visuals_suppressed": len(suppressed_visual_keys),
        "suppressed_worksheet_previews_generated": len((materialized_visual_keys & preview_keys) & explicitly_suppressed_visual_keys),
        "worksheet_visual_keys_suppressed": sorted(suppressed_visual_keys),
        "parameter_controls_generated": aux_counts.get("parameter_controls_generated", 0),
        "static_zones_generated": aux_counts.get("static_zones_generated", 0),
    }


# Native query roles are type-specific. PBIR accepts structurally valid JSON
# whose roles are ignored by the visual at runtime, resulting in blank charts.
# Keep this conservative: only enforce a minimum for visual families whose
# role contracts are documented and which this writer supports.
PBIR_REQUIRED_VISUAL_ROLES: dict[str, frozenset[str]] = {
    "tableEx": frozenset({"Values"}),
    "pivotTable": frozenset({"Values"}),
    "multiRowCard": frozenset({"Values"}),
    "slicer": frozenset({"Values"}),
    "clusteredBarChart": frozenset({"Category", "Y"}),
    "clusteredColumnChart": frozenset({"Category", "Y"}),
    "lineChart": frozenset({"Category", "Y"}),
    "areaChart": frozenset({"Category", "Y"}),
    "pieChart": frozenset({"Category", "Y"}),
    "donutChart": frozenset({"Category", "Y"}),
    "scatterChart": frozenset({"X", "Y"}),
    "filledMap": frozenset({"Category"}),
    "lineClusteredColumnComboChart": frozenset({"Category", "Y"}),
}


def visual_role_issues(visual_type: str, state: dict[str, Any]) -> list[str]:
    """Check the query-role contract without inferring missing source data."""
    required = PBIR_REQUIRED_VISUAL_ROLES.get(visual_type)
    if required is None:
        return []
    missing = sorted(
        role for role in required
        if not isinstance(state.get(role), dict)
        or not isinstance(state[role].get("projections"), list)
        or not state[role]["projections"]
    )
    problems = [f"{visual_type} missing required PBIR role: {role}" for role in missing]
    if visual_type == "lineClusteredColumnComboChart":
        second = (state.get("Y2") or {}).get("projections") or []
        first = (state.get("Y") or {}).get("projections") or []
        if not second:
            problems.append("combo chart missing required secondary value role: Y2")
        elif first and any(
            a.get("queryRef") == b.get("queryRef")
            for a in first for b in second
            if isinstance(a, dict) and isinstance(b, dict)
        ):
            problems.append("combo chart duplicates a value on primary and secondary axes")
    if visual_type == "scatterChart":
        x = (state.get("X") or {}).get("projections") or []
        y = (state.get("Y") or {}).get("projections") or []
        if x and y and x[0].get("queryRef") == y[0].get("queryRef"):
            problems.append("scatterChart uses the same field for both axes")
    return problems


def validate_visual_payload(payload: dict[str, Any], visual_file: Path) -> list[str]:
    """Verify minimum PBIR structural invariants without asserting Tableau parity."""
    problems: list[str] = []
    label = str(visual_file)
    if not isinstance(payload, dict):
        return [f"PBIR visual must be an object: {label}"]
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip():
        problems.append(f"PBIR visual has no identity: {label}")
    position = payload.get("position")
    if not isinstance(position, dict):
        problems.append(f"PBIR visual has no position: {label}")
    else:
        for key in ("x", "y", "width", "height"):
            value = position.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                problems.append(f"PBIR visual has invalid {key}: {label}")
            elif key in ("width", "height") and value <= 0:
                problems.append(f"PBIR visual has nonpositive {key}: {label}")
    spec = payload.get("visual")
    if not isinstance(spec, dict):
        return problems + [f"PBIR visual specification is not an object: {label}"]
    visual_type = spec.get("visualType")
    if not isinstance(visual_type, str) or not visual_type.strip():
        problems.append(f"Missing PBIR visualType: {label}")
    query = spec.get("query")
    if query is not None:
        if not isinstance(query, dict):
            problems.append(f"PBIR query is not an object: {label}")
        else:
            state = query.get("queryState")
            if state is not None:
                if not isinstance(state, dict):
                    problems.append(f"PBIR queryState is not an object: {label}")
                else:
                    for role, record in state.items():
                        if not isinstance(record, dict) or not isinstance(record.get("projections"), list):
                            problems.append(f"Invalid PBIR projections for {role}: {label}")
                            continue
                        for idx, item in enumerate(record["projections"]):
                            if not isinstance(item, dict) or not isinstance(item.get("field"), dict) or not isinstance(item.get("queryRef"), str) or not item["queryRef"].strip():
                                problems.append(f"Invalid PBIR projection {role}[{idx}]: {label}")
    if isinstance(visual_type, str) and isinstance(query, dict):
        state = query.get("queryState")
        if isinstance(state, dict):
            problems.extend(f"{issue}: {label}" for issue in visual_role_issues(visual_type, state))
            # A projection's identity must be a sibling of its expression.
            # Non-empty native references prevent blank aggregated columns.
            for record in state.values():
                if not isinstance(record, dict):
                    continue
                for item in record.get("projections") or []:
                    if not isinstance(item, dict):
                        continue
                    if isinstance(item.get("field"), dict) and "Aggregation" in item["field"]:
                        if not isinstance(item.get("nativeQueryRef"), str) or not item["nativeQueryRef"].strip():
                            problems.append(f"Missing PBIR nativeQueryRef for aggregation: {label}")
    return problems


def semantic_model_symbol_index(semantic: Path) -> dict[str, dict[str, set[str]]]:
    """Index actual TMDL columns/measures for emitted PBIR reference checks.

    Source names and workbook identities are never embedded in the validator.
    Quoted TMDL identifiers are parsed without confusing escaped quotes with
    object delimiters. This is an additional static check, not Desktop parity.
    """
    result: dict[str, dict[str, set[str]]] = {}
    for path in (semantic / "definition" / "tables").glob("*.tmdl"):
        content = path.read_text(encoding="utf-8-sig")
        header = re.search(r"(?m)^table\s+('(?:[^']|'')+'|[^\r\n]+)\s*$", content)
        if not header:
            continue
        table = header.group(1).strip()
        if table.startswith("'") and table.endswith("'"):
            table = table[1:-1].replace("''", "'")
        entries: dict[str, set[str]] = {"Column": set(), "Measure": set()}
        for kind, identifier in re.findall(
            r"(?m)^\s+(column|measure)\s+('(?:[^']|'')+'|[^\r\n=]+)", content
        ):
            name = identifier.strip()
            if name.startswith("'") and name.endswith("'"):
                name = name[1:-1].replace("''", "'")
            entries[kind.capitalize()].add(name)
        result[table] = entries
    return result


def validate_visual_model_references(
    payload: dict[str, Any], symbols: dict[str, dict[str, set[str]]], visual_file: Path
) -> list[str]:
    """Reject dangling native PBIR column/measure bindings.

    Only explicit Column/Measure nodes are checked. Aggregation nodes and
    non-data visuals are inspected recursively, not guessed from queryRef
    display text. Unknown expression nodes remain subject to Desktop review.
    """
    issues: list[str] = []
    state = (((payload.get("visual") or {}).get("query") or {}).get("queryState") or {})
    if not isinstance(state, dict):
        return issues

    def inspect(node: Any, role: str) -> None:
        if isinstance(node, list):
            for child in node:
                inspect(child, role)
        elif isinstance(node, dict):
            for kind in ("Column", "Measure"):
                if kind in node:
                    record = node[kind]
                    if isinstance(record, dict):
                        source = record.get("Expression") or {}
                        entity = ((source.get("SourceRef") or {}).get("Entity")
                                  if isinstance(source, dict) else None)
                        member = record.get("Property")
                        if isinstance(entity, str) and isinstance(member, str):
                            if entity not in symbols or member not in symbols[entity][kind]:
                                issues.append(f"PBIR {role} references missing {kind.lower()} {entity}.{member}: {visual_file}")
            for child in node.values():
                inspect(child, role)

    for role, record in state.items():
        if isinstance(record, dict):
            inspect(record.get("projections") or [], str(role))
    return issues


def validate_project(pbip: Path, report: Path, semantic: Path) -> dict[str, Any]:

    issues: list[str] = []

    required = [

        pbip,

        report / "definition.pbir",

        report / "definition" / "report.json",

        report / "definition" / "pages" / "pages.json",

        semantic / "definition.pbism",

        semantic / "definition" / "database.tmdl",

        semantic / "definition" / "model.tmdl",

    ]

    for path in required:

        if not path.exists():

            issues.append(f"Missing required artifact: {path}")

    for path in [pbip, *report.glob("**/*.json"), *semantic.glob("**/*.json")]:

        try:

            json.loads(path.read_text(encoding="utf-8"))

        except Exception as exc:

            issues.append(f"Invalid JSON {path}: {exc}")

    try:

        if load_json(pbip)["artifacts"][0]["report"]["path"] != report.name:

            issues.append("PBIP report path mismatch")

    except Exception as exc:

        issues.append(f"PBIP reference validation failed: {exc}")

    try:

        if load_json(report / "definition.pbir")["datasetReference"]["byPath"]["path"] != f"../{semantic.name}":

            issues.append("PBIR semantic-model path mismatch")

    except Exception as exc:

        issues.append(f"PBIR reference validation failed: {exc}")

    try:

        pages = load_json(report / "definition" / "pages" / "pages.json").get("pageOrder") or []

        if not pages:

            issues.append("No report pages")

        for pid in pages:

            if not (report / "definition" / "pages" / str(pid) / "page.json").exists():

                issues.append(f"Missing page.json for {pid}")

    except Exception as exc:

        issues.append(f"Page validation failed: {exc}")

    if not list((semantic / "definition" / "tables").glob("*.tmdl")):
        issues.append("No semantic-model table definitions")

    symbols = semantic_model_symbol_index(semantic)

    # Inspect the generated PBIR payloads, not just page placeholders.
    visual_count = 0
    seen_visual_names: set[str] = set()
    pages_root = report / "definition" / "pages"
    for page_dir in (pages_root.iterdir() if pages_root.is_dir() else []):
        if not page_dir.is_dir():
            continue
        visuals_root = page_dir / "visuals"
        for visual_dir in (visuals_root.iterdir() if visuals_root.is_dir() else []):
            if not visual_dir.is_dir():
                continue
            visual_file = visual_dir / "visual.json"
            if not visual_file.is_file():
                issues.append(f"Missing PBIR visual.json: {visual_dir}")
                continue
            try:
                payload = load_json(visual_file)
            except (OSError, ArtifactGenerationError) as exc:
                issues.append(f"Invalid PBIR visual: {visual_file}: {exc}")
                continue
            if payload.get("name") != visual_dir.name:
                issues.append(f"PBIR visual name/folder mismatch: {visual_file}")
            if visual_dir.name in seen_visual_names:
                issues.append(f"Duplicate PBIR visual identity across pages: {visual_dir.name}")
            seen_visual_names.add(visual_dir.name)
            issues.extend(validate_visual_payload(payload, visual_file))
            issues.extend(validate_visual_model_references(payload, symbols, visual_file))
            visual_count += 1
    return {"status": "PASS" if not issues else "FAIL", "issue_count": len(issues), "issues": issues, "visuals_inspected": visual_count}




_FORMULA_AGGREGATE_LABELS = {
    "SUM": "Sum of",
    "AVG": "Average of",
    "MIN": "Minimum of",
    "MAX": "Maximum of",
    "COUNT": "Count of",
    "COUNTD": "Distinct count of",
    "MEDIAN": "Median of",
}
_FORMULA_NAME_PATTERN = re.compile(
    r"^\{\s*(?:(?P<aggregate>[A-Z]+)\s*\(\s*\[(?P<field>[^\[\]]+)\]\s*\)|\[(?P<bare>[^\[\]]+)\])\s*\}$"
)


def readable_calculation_label(name: Any) -> str | None:
    """Readable label for a Tableau default name that is really formula text.

    Tableau names unnamed calculations after their formula, for example
    ``{SUM([CY Sales])}``. Only unambiguous single-aggregate shapes are
    relabelled; anything else returns None and keeps its original name.
    """
    match = _FORMULA_NAME_PATTERN.match(str(name or "").strip())
    if not match:
        return None
    if match.group("bare"):
        return match.group("bare").strip()
    aggregate = match.group("aggregate")
    if aggregate not in _FORMULA_AGGREGATE_LABELS:
        return None
    return f"{_FORMULA_AGGREGATE_LABELS[aggregate]} {match.group('field').strip()}"


def readable_calculation_label_map(calculations: list[Any]) -> dict[str, str]:
    """Map formula-named calculations to readable, collision-free names."""
    names = {
        str(c.get("target_name") or "").strip()
        for c in calculations
        if isinstance(c, dict) and str(c.get("target_name") or "").strip()
    }
    taken = set(names)
    mapping: dict[str, str] = {}
    for name in sorted(names):
        label = readable_calculation_label(name)
        if not label or label == name or label in taken:
            continue
        mapping[name] = label
        taken.add(label)
    return mapping


def rename_calculation_for_model(calculation: Any, label_map: dict[str, str]) -> Any:
    """Apply the readable name to a calculation and to exact [old] DAX references."""
    if not isinstance(calculation, dict) or not label_map:
        return calculation
    old = str(calculation.get("target_name") or "").strip()
    renamed = dict(calculation)
    if old in label_map:
        renamed["target_name"] = label_map[old]
    expression = renamed.get("dax_expression")
    if isinstance(expression, str):
        for source, target in sorted(label_map.items(), key=lambda item: -len(item[0])):
            expression = expression.replace(f"[{source}]", f"[{target}]")
        renamed["dax_expression"] = expression
    return renamed


_MEASURE_REFERENCE_PATTERN = re.compile(r"(?<!')\[([^\[\]]+)\]")


def review_only_suggestion_measures(calculations: list[Any]) -> list[dict[str, Any]]:
    """REVIEW - measures for review-only DAX suggestions. Not used by any visual until a person adopts them."""
    out: list[dict[str, Any]] = []
    for calc in calculations or []:
        if not isinstance(calc, dict):
            continue
        expression = calc.get("review_suggestion_dax_expression")
        if not expression:
            continue
        source = str(calc.get("source_calculation_name") or calc.get("target_name") or "").strip()
        if not source:
            continue
        out.append({
            "target_name": f"REVIEW - {source}",
            "dax_expression": str(expression),
            "target_table": None,
            "review_only": True,
            "description": (
                f"Review only. Suggested translation of the Tableau calculation '{source}'. "
                "Not validated against Tableau; check values before using it."
            ),
        })
    return out


def prune_measures_with_unmaterialized_references(
    measures: list[dict[str, Any]],
    plan_calculation_names: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Drop measures whose DAX refers to a plan calculation that was not written.

    A bare [Name] reference (not 'Table'[Column]) to a Tableau calculation that
    exists in the plan but is not materialized would fail in Power BI. Such a
    measure is withheld and recorded for review. Repeats until stable, because
    removing one measure can strand another.
    """
    kept = list(measures)
    review: list[dict[str, Any]] = []
    while True:
        materialized = {str(m.get("target_name") or "").strip() for m in kept}
        stranded_now: list[tuple[dict[str, Any], list[str]]] = []
        for measure in kept:
            expression = str(measure.get("dax_expression") or "")
            references = {ref.strip() for ref in _MEASURE_REFERENCE_PATTERN.findall(expression)}
            stranded = sorted(
                ref for ref in references
                if ref in plan_calculation_names and ref not in materialized
            )
            if stranded:
                stranded_now.append((measure, stranded))
        if not stranded_now:
            return kept, review
        for measure, stranded in stranded_now:
            kept = [m for m in kept if m is not measure]
            review.append({
                "code": "DAX_REFERENCES_UNMATERIALIZED_MEASURE",
                "source": measure.get("source_calculation_name") or measure.get("target_name"),
                "message": "Withheld: DAX refers to calculation(s) not materialized: " + ", ".join(stranded),
            })


def validated_review_measure_candidate(calculation: dict[str, Any]) -> dict[str, Any] | None:
    """Materialize a specifically approved aggregate measure despite an old model-object gate.

    A DAX resolver may promote a source aggregate after the model planner has
    already designated its object type REVIEW_REQUIRED.  Never treat general
    review status as approval: require the exact final artifact candidate,
    validation passes, a scalar measure role, and no semantic review gate.

    Tableau COUNTD excludes blanks; DAX DISTINCTCOUNT includes them.  For an
    exact two-COUNTD ratio we can safely repair an otherwise structurally
    validated candidate by using DISTINCTCOUNTNOBLANK on those same columns.
    More complex formulas remain unmaterialized.
    """
    if not isinstance(calculation, dict):
        return None
    if str(calculation.get("planned_target_object_type") or "").upper() != "REVIEW_REQUIRED":
        return None
    if str(calculation.get("role") or "").casefold() != "measure":
        return None
    if calculation.get("target_table") or calculation.get("artifact_dax_available") is not True:
        return None
    if calculation.get("artifact_semantic_review_required") is not False:
        return None
    if str(calculation.get("translation_status") or "").upper() != "GENERATED":
        return None
    if any(str(calculation.get(key) or "").upper() != "PASS"
           for key in ("validation_status", "structural_validation_status", "semantic_validation_status")):
        return None
    if str((calculation.get("review_resolution") or {}).get("status") or "").upper() != "PROMOTED_TO_GENERATED":
        return None
    original = str(calculation.get("source_formula") or "").strip()
    dax = str(calculation.get("artifact_dax_expression") or "").strip()
    if not dax or not original:
        return None
    import re
    # Only the exact quotient of two Tableau COUNTD references is supported.
    source = re.fullmatch(
        r"COUNTD\(\s*(\[[^\]\r\n]+\])\s*\)\s*/\s*COUNTD\(\s*(\[[^\]\r\n]+\])\s*\)",
        original, re.IGNORECASE,
    )
    if not source:
        return None
    dax_pattern = (
        r"DIVIDE\(\s*(DISTINCTCOUNT(?:NOBLANK)?)\(\s*"
        r"('(?:[^']|'')+'\[[^\]\r\n]+\])\s*\)\s*,\s*"
        r"(DISTINCTCOUNT(?:NOBLANK)?)\(\s*"
        r"('(?:[^']|'')+'\[[^\]\r\n]+\])\s*\)\s*\)"
    )
    matched = re.fullmatch(dax_pattern, dax, re.IGNORECASE)
    if not matched:
        return None
    referenced = calculation.get("referenced_fields") or []
    if not isinstance(referenced, list):
        return None
    lookup = {}
    for item in referenced:
        if not isinstance(item, dict) or item.get("mapping_status") != "PLANNED":
            return None
        source_id = str(item.get("source_field_id") or "")
        target = str(item.get("target_reference") or "")
        if not source_id or not target or source_id in lookup:
            return None
        lookup[source_id.casefold()] = target
    expected = [lookup.get(source.group(i).casefold()) for i in (1, 2)]
    if not all(expected) or any(str(a).casefold() != str(b).casefold()
                                for a, b in zip(expected, (matched.group(2), matched.group(4)))):
        return None
    corrected = f"DIVIDE(DISTINCTCOUNTNOBLANK({expected[0]}), DISTINCTCOUNTNOBLANK({expected[1]}))"
    return {**calculation, "planned_target_object_type": "MEASURE",
            "dax_expression": corrected, "artifact_dax_expression": corrected,
            "_exact_countd_semantics_recovered": True}


def parameter_dependent_measure_is_validated(calculation: dict[str, Any]) -> bool:
    """True when a PARAMETER_DEPENDENT calculation may be written as a measure.

    Requires the DAX resolver's own promotion flag, no fixed table placement
    (measures live in the measure table), and a concrete DAX body. Anything
    else keeps the calculation review-gated.
    """
    if str(calculation.get("planned_target_object_type") or "").upper() != "PARAMETER_DEPENDENT":
        return False
    if calculation.get("target_table"):
        return False
    if calculation.get("artifact_dax_available") is not True:
        return False
    expression = calculation.get("dax_expression")
    return isinstance(expression, str) and bool(expression.strip())


def worksheet_emission_audit(
    visual_plan: dict[str, Any],
    report_result: dict[str, Any],
    review_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Join source worksheets to actual PBIR outcomes without guesswork.

    Report counters are sourced from write_page()'s successfully written
    visual identities, not AI-planned charts, page decorations, or card titles.
    """
    generated = set(map(str, report_result.get("worksheet_visual_keys_generated") or []))
    previews = set(map(str, report_result.get("worksheet_visual_preview_keys") or []))
    suppressed = set(map(str, report_result.get("worksheet_visual_keys_suppressed") or []))
    records = []
    source_keys = set()
    for item in visual_plan.get("visuals") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("visual_key") or "").strip()
        if not key:
            continue
        if key in source_keys:
            raise ValueError(f"Duplicate worksheet key in artifact audit: {key}")
        source_keys.add(key)
        status = (
            "NATIVE" if key in generated else
            "REVIEW_PREVIEW" if key in previews else "SUPPRESSED"
        )
        reasons = []
        for reason in item.get("review_reasons") or []:
            reasons.append(str(reason.get("code") or reason.get("message") or "") if isinstance(reason, dict) else str(reason))
        resolution = item.get("review_resolution") or {}
        reasons.extend(str(r) for r in (resolution.get("blockers") or []))
        matching_items = [r for r in review_items if isinstance(r, dict) and (
            str(r.get("visual_key") or "") == key
            or (not r.get("visual_key") and str(r.get("source") or "") == str(item.get("source_worksheet_name") or ""))
        )]
        reasons.extend(str(r.get("code")) for r in matching_items if r.get("code"))
        records.append({
            "visual_key": key,
            "source_worksheet_name": item.get("source_worksheet_name"),
            "planned_status": item.get("status"),
            "actual_status": status,
            "target_visual_type": item.get("target_visual_type"),
            "reasons": list(dict.fromkeys(r for r in reasons if r)),
        })
    if (generated | previews | suppressed) != source_keys or generated & previews or generated & suppressed or previews & suppressed:
        raise ValueError("Artifact worksheet outcome inventory does not match visual plan")
    return {
        "source_worksheets": len(records),
        "native_worksheet_visuals": len(generated),
        "review_previews": len(previews),
        "suppressed_worksheets": len(suppressed),
        "other_report_visuals": max(0, int(report_result.get("visuals") or 0) - len(generated) - len(previews)),
        "worksheets": records,
    }


def generate_powerbi_artifacts(

    workbook_output_dir: str | Path,

    templates_dir: str | Path = Path(__file__).resolve().parent.parent / "Templates",

    artifact_output_dir: str | Path | None = None,

) -> dict[str, Any]:

    workbook_dir = Path(workbook_output_dir).resolve()

    templates = Path(templates_dir).resolve()

    model_doc = load_json(workbook_dir / "planning" / "model_plan.json")

    dax_doc = load_json(workbook_dir / "generation" / "dax_plan.json")

    visual_doc = load_json(workbook_dir / "planning" / "visual_plan.json")
    metadata_doc = load_json(workbook_dir / "metadata" / "metadata.json")

    model = first_workbook(model_doc, "model_plan.json")

    dax = first_workbook(dax_doc, "dax_plan.json")

    visuals = first_workbook(visual_doc, "visual_plan.json")

    # Recover source-authored Top-N attributes when an older visual plan
    # dropped them. Canonical XML remains the authority for Tableau filters.
    canonical_path = workbook_dir / "canonical" / "canonical.json"
    if canonical_path.exists():
        visuals = enrich_topn_evidence(visuals, load_json(canonical_path))

    workbook_name = str(model.get("workbook_name") or visuals.get("workbook_name") or workbook_dir.name)

    manifest_path, source_manifest = find_source_manifest(workbook_dir)

    template_report, template_semantic, schemas = discover_template(templates)

    out = Path(artifact_output_dir).resolve() if artifact_output_dir else workbook_dir / ARTIFACT_DIR

    review: list[dict[str, Any]] = []

    pbip, report, semantic = prepare_project(workbook_name, out, template_report, template_semantic)

    asset_registry = register_dashboard_assets(report, metadata_doc, review)

    UNBOUND_SOURCE_COLUMNS.clear()
    semantic_result = build_semantic_model(
        semantic,
        model,
        dax,
        manifest_path,
        source_manifest,
        review,
        visual_plan=visuals,
        metadata_doc=metadata_doc,
    )
    # Refresh the in-memory visual plan after deterministic group columns are
    # actually emitted. The saved AI planning evidence remains unchanged.
    visuals = bind_recovered_groups(visuals, semantic_result.get("recovered_groups") or [])
    visuals = bind_recovered_fixed_lod(visuals, semantic_result.get("recovered_fixed_lod") or [])
    visuals = bind_recovered_topn_sets(visuals, semantic_result.get("recovered_topn_sets") or [])
    visuals = bind_recovered_kpi_text(visuals, set(semantic_result.get("recovered_kpi_visual_keys") or []), semantic_result["calc_map"])
    visuals = bind_field_parameter_visuals(visuals, semantic_result.get("field_parameter_specs") or {})
    visuals = recover_verified_scalar_filter_visuals(visuals, semantic_result)
    visuals = recover_verified_primary_axis_charts(visuals, semantic_result)
    for recovered_visual in visuals.get("visuals") or []:
        if isinstance(recovered_visual, dict) and recovered_visual.get("_source_label_review_required"):
            review.append({
                "code": "TABLEAU_TEXT_LABEL_NOT_TRANSLATED",
                "source": recovered_visual.get("source_worksheet_name"),
                "message": "The native chart uses source-verified category and measure axes; Tableau's text-label calculation is not translated and requires presentation review. Numerical/chart parity is not asserted.",
            })
    review.extend(UNBOUND_SOURCE_COLUMNS)

    # For dimension-only text tables with an exact shared source equality key,
    # compile a worksheet-scoped distinct row grain instead of inventing global
    # many-to-many cross-filter semantics. No measures or action filters qualify.
    from visual_grain_recovery import recover_visual_grain
    grain_tables = []
    grain_dir = semantic / "definition" / "tables"
    grain_data_dir = semantic / "Data"
    grain_data_dir.mkdir(parents=True, exist_ok=True)
    recovered_visuals = []
    for visual in visuals.get("visuals", []):
        result = recover_visual_grain(
            visual, model.get("relationships") or [],
            semantic_result.get("_source_paths") or {},
            semantic_result.get("_planned_fields") or [],
        )
        if result is None:
            recovered_visuals.append(visual)
            continue
        mapped, grain_fields, grain_rows = result
        grain_name = mapped["_visual_grain_table"]
        grain_csv = grain_data_dir / (safe_name(grain_name) + ".csv")
        with grain_csv.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow([field["source_physical_column"] for field in grain_fields])
            writer.writerows(grain_rows)
        (grain_dir / (safe_name(grain_name) + ".tmdl")).write_text(
            csv_table_tmdl(grain_name, grain_fields, grain_csv, [], review),
            encoding="utf-8",
        )
        grain_tables.append(grain_name)
        semantic_result["tables"].append(grain_name)
        semantic_result["columns"] += len(grain_fields)
        recovered_visuals.append(mapped)
    if grain_tables:
        write_model(semantic / "definition" / "model.tmdl", semantic_result["tables"])
        visuals = {**visuals, "visuals": recovered_visuals}

    semantic_result["geo_roles"] = geo_roles_from_metadata(metadata_doc)
    report_result = build_report(
        report,
        visuals,
        schemas,
        semantic_result,
        review,
        asset_registry=asset_registry,
        metadata_doc=metadata_doc,
        review_suggestions=review_suggestions_from_dax(dax_doc),
    )

    ensure_field_parameter_controls(report, schemas, semantic_result)

    # Reconcile emitted PBIR worksheet identities independently from AI plans.
    # Keep the evidence outside the report project so PBIR schemas stay intact.
    emission_audit = worksheet_emission_audit(visuals, report_result, review)
    # Cross-check counters against physically emitted PBIR visual files.
    # This catches silent write/placement failures and misclassified previews.
    physical_inventory = physical_worksheet_visual_inventory(report)
    expected_native = set(report_result.get("worksheet_visual_keys_generated") or [])
    expected_previews = set(report_result.get("worksheet_visual_preview_keys") or [])
    if (physical_inventory["issues"]
            or set(physical_inventory["native_keys"]) != expected_native
            or set(physical_inventory["preview_keys"]) != expected_previews):
        raise ArtifactGenerationError(
            "PBIR physical worksheet inventory differs from reported coverage: "
            + json.dumps({"inventory": physical_inventory,
                          "expected_native": sorted(expected_native),
                          "expected_previews": sorted(expected_previews)})
        )
    emission_audit["physically_verified"] = True
    save_json(out / "worksheet_emission_audit.json", emission_audit)

    validation = validate_project(pbip, report, semantic)

    status = "FAILED_VALIDATION" if validation["status"] == "FAIL" else ("GENERATED_WITH_REVIEW" if review else "GENERATED")

    portable_tables: list[str] = []
    local_path_tables: list[str] = []
    for table_file in sorted((semantic / "definition" / "tables").glob("*.tmdl")):
        content = table_file.read_text(encoding="utf-8")
        if "Binary.FromText(" in content and "Compression.GZip" in content:
            portable_tables.append(table_file.stem)
        elif "File.Contents(" in content:
            local_path_tables.append(table_file.stem)

    manifest = {

        "artifact_type": "POWER_BI_PROJECT",

        "generation_status": status,

        "workbook_name": workbook_name,

        "source_manifest": str(manifest_path),

        "pbip_file": str(pbip),

        "report_project": str(report),

        "semantic_model_project": str(semantic),

        "summary": {

            "semantic_tables_generated": len(semantic_result["tables"]),

            "physical_columns_generated": semantic_result["columns"],

            "calculated_columns_generated": semantic_result.get("calculated_columns", 0),

            "measures_generated": semantic_result["measures"],

            "parameters_generated": semantic_result["parameter_count"],

            "pages_generated": report_result["pages"],

            "visuals_generated": report_result["visuals"],

            "planned_visuals": report_result["planned_visuals"],

            "worksheet_visuals_generated": report_result.get(
                "worksheet_visuals_generated", 0
            ),

            "worksheet_visual_keys_generated": report_result.get(
                "worksheet_visual_keys_generated", []
            ),
            "worksheet_visual_previews_generated": report_result.get(
                "worksheet_visual_previews_generated", 0
            ),
            "worksheet_visual_preview_keys": report_result.get(
                "worksheet_visual_preview_keys", []
            ),
            "unfiltered_diagnostic_previews_generated": report_result.get(
                "unfiltered_diagnostic_previews_generated", 0
            ),

            "worksheet_visuals_suppressed": report_result.get(
                "worksheet_visuals_suppressed", 0
            ),

            "worksheet_visual_keys_suppressed": report_result.get(
                "worksheet_visual_keys_suppressed", []
            ),

            "parameter_controls_generated": report_result.get(
                "parameter_controls_generated", 0
            ),

            "static_zones_generated": report_result.get(
                "static_zones_generated", 0
            ),

            "review_item_count": len(review),

        },

        "review_items": review,

        "structural_validation": validation,
        "worksheet_emission_audit": {
            key: value for key, value in emission_audit.items() if key != "worksheets"
        },
        "worksheet_emission_audit_file": str(out / "worksheet_emission_audit.json"),

        "data_source_portability": {
            "embedded_extract_tables": portable_tables,
            "local_path_required_tables": local_path_tables,
            "inline_limit_bytes": INLINE_CSV_MAX_BYTES,
        },

        "power_bi_desktop_validation": "NOT_RUN",

        "pbix_generated": False,

    }

    save_json(out / "artifact_manifest.json", manifest)

    return manifest





def print_summary(manifest: dict[str, Any]) -> None:

    s = manifest["summary"]

    v = manifest["structural_validation"]

    print()

    print("POWER BI ARTIFACT GENERATION")

    print("Status       :", manifest["generation_status"])

    print("Tables       :", s["semantic_tables_generated"])

    print("Columns      :", s["physical_columns_generated"])

    print("Calculated cols:", s.get("calculated_columns_generated", 0))

    print("Measures     :", s["measures_generated"])

    print("Parameters   :", s["parameters_generated"])

    print("Pages        :", s["pages_generated"])

    print("Visuals      :", s["visuals_generated"])

    print("Review items :", s["review_item_count"])

    print("Validation   :", v["status"])

    print("PBIP         :", manifest["pbip_file"])

    for issue in v.get("issues", []):

        print(" -", issue)





def main() -> None:

    if len(sys.argv) not in {2, 3}:

        print("Usage: python src/powerbi_artifact_generator.py <workbook-output-directory> [templates-directory]")

        raise SystemExit(1)

    manifest = generate_powerbi_artifacts(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else Path(__file__).resolve().parent.parent / "Templates")

    print_summary(manifest)





if __name__ == "__main__":

    main()
