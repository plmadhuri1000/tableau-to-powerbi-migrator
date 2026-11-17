"""Stage 1 - discovery.

Opens a .twb / .twbx (after archive safety checks), inventories packaged files and Hyper
extracts, and counts workbooks, worksheets, dashboards, data sources and calculated fields.
"""

from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET

from archive_safety import validate_archive


MAX_XML_SIZE = 30 * 1024 * 1024


def local_name(tag):
    """
    Remove XML namespace from a tag if present.
    """

    if "}" in tag:
        return tag.split("}", 1)[1]

    return tag


def children_by_name(element, name):
    """
    Return direct children whose local tag name matches.
    """

    return [
        child
        for child in element
        if local_name(child.tag) == name
    ]


def child_by_name(element, name):
    """
    Return the first direct child matching the name.
    """

    for child in element:
        if local_name(child.tag) == name:
            return child

    return None


def parse_workbook(xml_content):
    """
    Parse Tableau workbook XML and return lightweight
    inventory information.
    """

    if len(xml_content) > MAX_XML_SIZE:
        raise ValueError(
            "Workbook XML exceeds the 30 MiB size limit."
        )

    # Reject DTD/entity definitions; workbook metadata never needs them.
    if __import__("re").search(rb"<!\s*(?:DOCTYPE|ENTITY)\b", xml_content, __import__("re").I):
        raise ValueError("Tableau workbook XML must not contain DTD/entity declarations")
    try:
        root = ET.fromstring(xml_content)

    except ET.ParseError as error:
        raise ValueError(
            f"Invalid Tableau workbook XML: {error}"
        ) from error

    if local_name(root.tag) != "workbook":
        raise ValueError(
            f"Unexpected Tableau XML root element: "
            f"{local_name(root.tag)}"
        )

    worksheets = []
    dashboards = []
    data_sources = []

    worksheets_container = child_by_name(
        root,
        "worksheets"
    )

    if worksheets_container is not None:

        for worksheet in children_by_name(
            worksheets_container,
            "worksheet"
        ):

            name = worksheet.get("name")

            if name:
                worksheets.append(name)

    dashboards_container = child_by_name(
        root,
        "dashboards"
    )

    if dashboards_container is not None:

        for dashboard in children_by_name(
            dashboards_container,
            "dashboard"
        ):

            name = dashboard.get("name")

            if name:
                dashboards.append(name)

    datasources_container = child_by_name(
        root,
        "datasources"
    )

    if datasources_container is not None:

        for source in children_by_name(
            datasources_container,
            "datasource"
        ):

            if source.get("name") == "Parameters":
                continue

            calculations = []

            columns = children_by_name(
                source,
                "column"
            )

            for column in columns:

                calculation = child_by_name(
                    column,
                    "calculation"
                )

                if calculation is None:
                    continue

                calculations.append(
                    {
                        "id": column.get("name"),
                        "name": (
                            column.get("caption")
                            or column.get("name")
                        ),
                        "formula": calculation.get("formula"),
                    }
                )

            data_sources.append(
                {
                    "id": source.get("name"),
                    "name": (
                        source.get("caption")
                        or source.get("name")
                    ),
                    "declared_column_count": len(columns),
                    "calculated_fields": calculations,
                }
            )

    # Tableau can define ad-hoc calculations only inside worksheet
    # datasource-dependencies. Include consistent worksheet-scoped
    # calculations in the lightweight discovery inventory so Stage 1 and
    # Stage 2 report the same semantic calculation surface.
    source_lookup = {
        source.get("id"): source
        for source in data_sources
        if source.get("id")
    }

    local_candidates = {}

    if worksheets_container is not None:
        for worksheet in children_by_name(worksheets_container, "worksheet"):
            worksheet_name = worksheet.get("name")

            for dependency in worksheet.iter():
                if local_name(dependency.tag) != "datasource-dependencies":
                    continue

                source_id = dependency.get("datasource")
                if not source_id or source_id == "Parameters":
                    continue

                source = source_lookup.get(source_id)
                if source is None:
                    continue

                existing_ids = {
                    calculation.get("id")
                    for calculation in source.get("calculated_fields", [])
                    if calculation.get("id")
                }

                for column in children_by_name(dependency, "column"):
                    calculation = child_by_name(column, "calculation")
                    field_id = column.get("name")

                    if calculation is None or not field_id or field_id in existing_ids:
                        continue

                    formula = calculation.get("formula")
                    key = (source_id, field_id)
                    candidate = local_candidates.setdefault(
                        key,
                        {
                            "id": field_id,
                            "name": column.get("caption") or field_id,
                            "formulas": set(),
                            "worksheets": [],
                        },
                    )
                    candidate["formulas"].add(formula)
                    if worksheet_name and worksheet_name not in candidate["worksheets"]:
                        candidate["worksheets"].append(worksheet_name)

    for (source_id, _field_id), candidate in local_candidates.items():
        # Discovery is informational; only report a promoted semantic
        # calculation when all worksheet occurrences agree on its formula.
        if len(candidate.get("formulas", set())) != 1:
            continue

        source = source_lookup.get(source_id)
        if source is None:
            continue

        source.setdefault("calculated_fields", []).append(
            {
                "id": candidate.get("id"),
                "name": candidate.get("name"),
                "formula": next(iter(candidate.get("formulas", {None}))),
                "scope": "worksheet",
                "worksheets": list(candidate.get("worksheets", [])),
            }
        )

    return {
        "worksheets": worksheets,
        "dashboards": dashboards,
        "data_sources": data_sources,
    }


def discover_file(path: Path):
    """
    Discover assets contained in a Tableau TWB or TWBX file.
    """

    result = {
        "input_file": path.name,
        "packaged_files": [],
        "hyper_files": [],
        "workbooks": [],
    }

    suffix = path.suffix.lower()

    if suffix == ".twbx":

        try:

            with zipfile.ZipFile(path) as package:

                result["archive_safety"] = validate_archive(package)

                files = [
                    name
                    for name in package.namelist()
                    if not name.endswith("/")
                ]

                result["packaged_files"] = files

                result["hyper_files"] = [
                    name
                    for name in files
                    if name.lower().endswith(".hyper")
                ]

                twb_files = [
                    name
                    for name in files
                    if name.lower().endswith(".twb")
                ]

                if not twb_files:
                    raise ValueError(
                        "No .twb workbook definition "
                        "found inside TWBX package."
                    )

                for name in twb_files:

                    info = package.getinfo(name)

                    if info.file_size > MAX_XML_SIZE:
                        raise ValueError(
                            f"Workbook XML exceeds size limit: "
                            f"{name}"
                        )

                    xml_content = package.read(name)

                    metadata = parse_workbook(
                        xml_content
                    )

                    metadata["definition_file"] = name

                    result["workbooks"].append(
                        metadata
                    )

        except zipfile.BadZipFile as error:
            raise ValueError(
                f"Invalid TWBX package: {path.name}"
            ) from error

    elif suffix == ".twb":

        if path.stat().st_size > MAX_XML_SIZE:
            raise ValueError(
                "Workbook XML exceeds the 30 MiB size limit."
            )

        metadata = parse_workbook(
            path.read_bytes()
        )

        metadata["definition_file"] = path.name

        result["workbooks"].append(
            metadata
        )

    else:
        raise ValueError(
            f"Unsupported Tableau file type: {suffix}"
        )

    return result