"""Stage 4 - canonical validator.

Re-derives facts from the extracted metadata and checks the canonical model for missing or
extra objects, mismatches and topology issues.
"""

def normalize_parameter_value(value, datatype):
    if value is None:
        return None

    if isinstance(value, (int, float, bool)):
        return value

    text = str(value).strip()

    if (
        len(text) >= 2
        and text[0] == text[-1]
        and text[0] in {'"', "'"}
    ):
        text = text[1:-1]

    datatype = str(datatype or "").strip().lower()

    if datatype in {"integer", "int"}:
        try:
            return int(text)
        except ValueError:
            return text

    if datatype in {
        "real",
        "float",
        "double",
        "number",
        "decimal",
    }:
        try:
            return float(text)
        except ValueError:
            return text

    if datatype in {"boolean", "bool"}:
        lowered = text.lower()

        if lowered == "true":
            return True

        if lowered == "false":
            return False

    return text


def extract_parameter_range(parameter, datatype):
    range_node = parameter.get("range")
    attributes = {}

    if isinstance(range_node, dict):
        attributes = (
            range_node.get(
                "attributes",
                {},
            )
            or {}
        )

    if not attributes:
        definition = parameter.get(
            "definition",
            {},
        )

        if isinstance(definition, dict):
            for child in definition.get(
                "children",
                [],
            ):
                if (
                    isinstance(child, dict)
                    and child.get("tag") == "range"
                ):
                    attributes = (
                        child.get(
                            "attributes",
                            {},
                        )
                        or {}
                    )
                    break

    if not attributes:
        return None

    return {
        "min": normalize_parameter_value(
            attributes.get("min"),
            datatype,
        ),
        "max": normalize_parameter_value(
            attributes.get("max"),
            datatype,
        ),
        "step": normalize_parameter_value(
            attributes.get("granularity"),
            datatype,
        ),
    }


def metadata_workbook_name(workbook):
    definition_file = workbook.get(
        "definition_file"
    )

    if not definition_file:
        return None

    # Tableau packaged metadata may contain either Windows or POSIX paths.
    filename = str(definition_file).replace("\\", "/").rsplit("/", 1)[-1]
    return filename.rsplit(".", 1)[0] if "." in filename else filename


def get_field_datatype(field):
    datatype = field.get("datatype")

    if datatype is not None:
        return datatype

    return field.get(
        "attributes",
        {},
    ).get(
        "datatype"
    )


def get_field_role(field):
    return (
        field.get("role")
        or field.get(
            "attributes",
            {},
        ).get(
            "role"
        )
    )


def get_formula(field):
    calculation = field.get(
        "calculation"
    )

    if not calculation:
        return None

    return calculation.get(
        "attributes",
        {},
    ).get(
        "formula"
    )


def strip_outer_brackets(value):
    if value is None:
        return None

    value = str(value).strip()

    if (
        value.startswith("[")
        and value.endswith("]")
    ):
        return value[1:-1]

    return value


def make_field_key(
    datasource_id,
    field_id,
):
    return (
        datasource_id,
        field_id,
    )


def make_object_key(
    datasource_id,
    object_id,
):
    return (
        datasource_id,
        object_id,
    )


def make_relationship_key(
    datasource_id,
    relationship_id,
):
    return (
        datasource_id,
        relationship_id,
    )


def sorted_keys(values):
    result = []

    for value in values:
        if isinstance(value, tuple):
            result.append(
                "::".join(
                    str(part)
                    for part in value
                )
            )
        else:
            result.append(
                str(value)
            )

    return sorted(result)


def metadata_record_values(record):
    values = {}

    for child in record.get(
        "children",
        [],
    ):
        tag = child.get("tag")
        text = child.get("text")

        if (
            tag
            and text is not None
            and tag not in values
        ):
            values[tag] = text

    return values


def build_physical_object_lookup(
    datasource,
):
    return {
        physical_object.get(
            "object_id"
        ): physical_object
        for physical_object
        in datasource.get(
            "physical_objects",
            [],
        )
        if physical_object.get(
            "object_id"
        )
    }


def derive_metadata_field_binding(
    field,
    physical_object_lookup,
):
    candidates = []

    for record in field.get(
        "metadata_records",
        [],
    ):
        values = metadata_record_values(
            record
        )

        raw_object_id = values.get(
            "object-id"
        )

        if not raw_object_id:
            continue

        object_id = strip_outer_brackets(
            raw_object_id
        )

        candidate = {
            "object_id": object_id,
            "remote_name": values.get(
                "remote-name"
            ),
            "parent_name": values.get(
                "parent-name"
            ),
            "family": values.get(
                "family"
            ),
        }

        duplicate = any(
            existing.get("object_id")
            == candidate.get("object_id")
            and existing.get("remote_name")
            == candidate.get("remote_name")
            for existing in candidates
        )

        if not duplicate:
            candidates.append(
                candidate
            )

    if not candidates:
        return {
            "physical_binding_status": (
                "UNBOUND"
            ),
            "source_object_id": None,
            "source_object_name": None,
            "remote_name": None,
            "parent_name": None,
            "family": None,
        }

    object_ids = {
        candidate.get("object_id")
        for candidate in candidates
        if candidate.get("object_id")
    }

    if len(object_ids) != 1:
        return {
            "physical_binding_status": (
                "AMBIGUOUS"
            ),
            "source_object_id": None,
            "source_object_name": None,
            "remote_name": None,
            "parent_name": None,
            "family": None,
            "physical_binding_candidates": (
                candidates
            ),
        }

    object_id = next(
        iter(object_ids)
    )

    physical_object = (
        physical_object_lookup.get(
            object_id
        )
    )

    first_candidate = candidates[0]

    if physical_object is None:
        return {
            "physical_binding_status": (
                "OBJECT_NOT_FOUND"
            ),
            "source_object_id": (
                object_id
            ),
            "source_object_name": None,
            "remote_name": (
                first_candidate.get(
                    "remote_name"
                )
            ),
            "parent_name": (
                first_candidate.get(
                    "parent_name"
                )
            ),
            "family": (
                first_candidate.get(
                    "family"
                )
            ),
        }

    return {
        "physical_binding_status": (
            "BOUND"
        ),
        "source_object_id": (
            object_id
        ),
        "source_object_name": (
            physical_object.get(
                "name"
            )
        ),
        "remote_name": (
            first_candidate.get(
                "remote_name"
            )
        ),
        "parent_name": (
            first_candidate.get(
                "parent_name"
            )
        ),
        "family": (
            first_candidate.get(
                "family"
            )
        ),
    }


def normalize_column_list(columns):
    return [
        {
            "name": column.get(
                "name"
            ),
            "datatype": column.get(
                "datatype"
            ),
            "ordinal": column.get(
                "ordinal"
            ),
        }
        for column in columns
    ]


def normalize_field_pairs(field_pairs):
    return [
        {
            "left_expression": (
                pair.get(
                    "left_expression"
                )
            ),
            "right_expression": (
                pair.get(
                    "right_expression"
                )
            ),
            "operator": pair.get(
                "operator"
            ),
        }
        for pair in field_pairs
    ]


def resolve_metadata_relationship_field(
    expression,
    field_lookup,
):
    if not expression:
        return {
            "resolution_status": (
                "MISSING_EXPRESSION"
            ),
            "expression": expression,
        }

    field = field_lookup.get(
        expression
    )

    if field is None:
        return {
            "resolution_status": (
                "FIELD_NOT_FOUND"
            ),
            "expression": expression,
        }

    binding_status = field.get(
        "physical_binding_status"
    )

    return {
        "resolution_status": (
            "RESOLVED"
            if binding_status == "BOUND"
            else binding_status
        ),
        "expression": expression,
        "field_id": field.get(
            "id"
        ),
        "field_name": field.get(
            "name"
        ),
        "datatype": field.get(
            "datatype"
        ),
        "source_object_id": field.get(
            "source_object_id"
        ),
        "source_object_name": field.get(
            "source_object_name"
        ),
        "physical_column": field.get(
            "remote_name"
        ),
    }


def relationship_endpoint_field(
    object_id,
    object_name,
    field,
):
    return {
        "object_id": object_id,
        "object_name": object_name,
        "field_id": field.get(
            "field_id"
        ),
        "field_name": field.get(
            "field_name"
        ),
        "physical_column": field.get(
            "physical_column"
        ),
        "datatype": field.get(
            "datatype"
        ),
    }


def resolve_metadata_relationship_pair(
    pair,
    first_object_id,
    first_object_name,
    second_object_id,
    second_object_name,
    field_lookup,
):
    left_expression = pair.get(
        "left_expression"
    )

    right_expression = pair.get(
        "right_expression"
    )

    operator = pair.get(
        "operator"
    )

    left = (
        resolve_metadata_relationship_field(
            left_expression,
            field_lookup,
        )
    )

    right = (
        resolve_metadata_relationship_field(
            right_expression,
            field_lookup,
        )
    )

    base = {
        "operator": operator,
        "left_expression": (
            left_expression
        ),
        "right_expression": (
            right_expression
        ),
        "left": left,
        "right": right,
    }

    if (
        left.get(
            "resolution_status"
        ) != "RESOLVED"
        or right.get(
            "resolution_status"
        ) != "RESOLVED"
    ):
        return {
            **base,
            "resolution_status": (
                "UNRESOLVED"
            ),
            "endpoint_alignment": None,
            "first_object_field": None,
            "second_object_field": None,
        }

    left_object_id = left.get(
        "source_object_id"
    )

    right_object_id = right.get(
        "source_object_id"
    )

    if (
        left_object_id
        == first_object_id
        and right_object_id
        == second_object_id
    ):
        return {
            **base,
            "resolution_status": (
                "RESOLVED"
            ),
            "endpoint_alignment": (
                "DIRECT"
            ),
            "first_object_field": (
                relationship_endpoint_field(
                    first_object_id,
                    first_object_name,
                    left,
                )
            ),
            "second_object_field": (
                relationship_endpoint_field(
                    second_object_id,
                    second_object_name,
                    right,
                )
            ),
        }

    if (
        right_object_id
        == first_object_id
        and left_object_id
        == second_object_id
    ):
        return {
            **base,
            "resolution_status": (
                "RESOLVED"
            ),
            "endpoint_alignment": (
                "REVERSED"
            ),
            "first_object_field": (
                relationship_endpoint_field(
                    first_object_id,
                    first_object_name,
                    right,
                )
            ),
            "second_object_field": (
                relationship_endpoint_field(
                    second_object_id,
                    second_object_name,
                    left,
                )
            ),
        }

    return {
        **base,
        "resolution_status": (
            "ENDPOINT_MISMATCH"
        ),
        "endpoint_alignment": None,
        "first_object_field": None,
        "second_object_field": None,
    }


def metadata_relationship_resolution_status(
    resolved_pairs,
    raw_pairs,
):
    if not raw_pairs:
        return (
            "COMPLEX_EXPRESSION_"
            "REVIEW_REQUIRED"
        )

    if not resolved_pairs:
        return "UNRESOLVED"

    resolved_count = sum(
        1
        for pair in resolved_pairs
        if pair.get(
            "resolution_status"
        ) == "RESOLVED"
    )

    if resolved_count == len(
        raw_pairs
    ):
        return "RESOLVED"

    if resolved_count > 0:
        return (
            "PARTIALLY_RESOLVED"
        )

    return "UNRESOLVED"


def build_metadata_snapshot(workbook):
    snapshot = {
        "data_sources": {},
        "physical_objects": {},
        "relationships": {},
        "fields": {},
        "calculations": {},
        "parameters": {},
        "worksheets": {},
        "dashboards": {},
    }

    for datasource in workbook.get(
        "data_sources",
        [],
    ):
        datasource_id = datasource.get(
            "id"
        )

        if not datasource_id:
            continue

        snapshot[
            "data_sources"
        ][
            datasource_id
        ] = {
            "name": datasource.get(
                "name"
            )
        }

        physical_object_lookup = (
            build_physical_object_lookup(
                datasource
            )
        )

        for physical_object in datasource.get(
            "physical_objects",
            [],
        ):
            object_id = physical_object.get(
                "object_id"
            )

            if not object_id:
                continue

            key = make_object_key(
                datasource_id,
                object_id,
            )

            snapshot[
                "physical_objects"
            ][
                key
            ] = {
                "name": (
                    physical_object.get(
                        "name"
                    )
                ),
                "relation_type": (
                    physical_object.get(
                        "relation_type"
                    )
                ),
                "relation_name": (
                    physical_object.get(
                        "relation_name"
                    )
                ),
                "physical_table": (
                    physical_object.get(
                        "physical_table"
                    )
                ),
                "connection_id": (
                    physical_object.get(
                        "connection_id"
                    )
                ),
                "columns": (
                    normalize_column_list(
                        physical_object.get(
                            "columns",
                            [],
                        )
                    )
                ),
            }

        datasource_field_lookup = {}

        for field in datasource.get(
            "fields",
            [],
        ):
            field_id = field.get(
                "id"
            )

            if not field_id:
                continue

            key = make_field_key(
                datasource_id,
                field_id,
            )

            binding = (
                derive_metadata_field_binding(
                    field,
                    physical_object_lookup,
                )
            )

            metadata_field = {
                "id": field_id,
                "name": field.get(
                    "name"
                ),
                "datatype": (
                    get_field_datatype(
                        field
                    )
                ),
                "role": (
                    get_field_role(
                        field
                    )
                ),
                "physical_binding_status": (
                    binding.get(
                        "physical_binding_status"
                    )
                ),
                "source_object_id": (
                    binding.get(
                        "source_object_id"
                    )
                ),
                "source_object_name": (
                    binding.get(
                        "source_object_name"
                    )
                ),
                "remote_name": (
                    binding.get(
                        "remote_name"
                    )
                ),
                "parent_name": (
                    binding.get(
                        "parent_name"
                    )
                ),
                "family": (
                    binding.get(
                        "family"
                    )
                ),
            }

            snapshot[
                "fields"
            ][
                key
            ] = metadata_field

            datasource_field_lookup[
                field_id
            ] = metadata_field

            formula = get_formula(
                field
            )

            if formula is not None:
                snapshot[
                    "calculations"
                ][
                    key
                ] = {
                    "name": field.get(
                        "name"
                    ),
                    "formula": formula,
                    "datatype": (
                        get_field_datatype(
                            field
                        )
                    ),
                    "role": (
                        get_field_role(
                            field
                        )
                    ),
                    "physical_binding_status": (
                        binding.get(
                            "physical_binding_status"
                        )
                    ),
                }

        for relationship in datasource.get(
            "relationships",
            [],
        ):
            relationship_id = (
                relationship.get(
                    "relationship_id"
                )
            )

            if not relationship_id:
                continue

            first_object_id = (
                relationship.get(
                    "first_object_id"
                )
            )

            first_object_name = (
                relationship.get(
                    "first_object_name"
                )
            )

            second_object_id = (
                relationship.get(
                    "second_object_id"
                )
            )

            second_object_name = (
                relationship.get(
                    "second_object_name"
                )
            )

            raw_pairs = (
                normalize_field_pairs(
                    relationship.get(
                        "field_pairs",
                        [],
                    )
                )
            )

            resolved_pairs = [
                resolve_metadata_relationship_pair(
                    pair,
                    first_object_id,
                    first_object_name,
                    second_object_id,
                    second_object_name,
                    datasource_field_lookup,
                )
                for pair in raw_pairs
            ]

            key = make_relationship_key(
                datasource_id,
                relationship_id,
            )

            snapshot[
                "relationships"
            ][
                key
            ] = {
                "first_object_id": (
                    first_object_id
                ),
                "first_object_name": (
                    first_object_name
                ),
                "second_object_id": (
                    second_object_id
                ),
                "second_object_name": (
                    second_object_name
                ),
                "field_pairs": (
                    raw_pairs
                ),
                "resolved_field_pairs": (
                    resolved_pairs
                ),
                "physical_resolution_status": (
                    metadata_relationship_resolution_status(
                        resolved_pairs,
                        raw_pairs,
                    )
                ),
                "expression": (
                    relationship.get(
                        "expression"
                    )
                ),
                "relationship_status": (
                    "SOURCE_DEFINED"
                ),
            }

    for parameter in workbook.get(
        "parameters",
        [],
    ):
        parameter_id = (
            parameter.get("id")
            or parameter.get("name")
        )

        if not parameter_id:
            continue

        attributes = parameter.get(
            "attributes",
            {},
        )

        datatype = attributes.get(
            "datatype"
        )

        snapshot[
            "parameters"
        ][
            parameter_id
        ] = {
            "name": parameter.get(
                "name"
            ),
            "datatype": datatype,
            "domain_type": (
                attributes.get(
                    "param-domain-type"
                )
            ),
            "default_value": (
                normalize_parameter_value(
                    attributes.get(
                        "value"
                    ),
                    datatype,
                )
            ),
            "allowed_values": [
                normalize_parameter_value(
                    value,
                    datatype,
                )
                for value
                in parameter.get(
                    "allowed_values",
                    [],
                )
            ],
            "range": (
                extract_parameter_range(
                    parameter,
                    datatype,
                )
            ),
        }

    for worksheet in workbook.get(
        "worksheets",
        [],
    ):
        worksheet_name = worksheet.get(
            "name"
        )

        if not worksheet_name:
            continue

        dependencies = set()

        for dependency in worksheet.get(
            "dependencies",
            [],
        ):
            datasource_id = dependency.get(
                "source_id"
            )

            for column in dependency.get(
                "columns",
                [],
            ):
                field_id = column.get(
                    "id"
                )

                if field_id:
                    dependencies.add(
                        (
                            datasource_id,
                            field_id,
                        )
                    )

        snapshot[
            "worksheets"
        ][
            worksheet_name
        ] = {
            "rows": worksheet.get(
                "rows"
            ),
            "columns": worksheet.get(
                "columns"
            ),
            "mark_classes": sorted(
                worksheet.get(
                    "mark_classes",
                    [],
                )
            ),
            "filter_count": len(
                worksheet.get(
                    "filters",
                    [],
                )
            ),
            "dependencies": (
                dependencies
            ),
        }

    for dashboard in workbook.get(
        "dashboards",
        [],
    ):
        dashboard_name = dashboard.get(
            "name"
        )

        if not dashboard_name:
            continue

        snapshot[
            "dashboards"
        ][
            dashboard_name
        ] = {
            "worksheets": set(
                dashboard.get(
                    "worksheet_names",
                    [],
                )
            )
        }

    return snapshot


def build_canonical_snapshot(workbook):
    snapshot = {
        "data_sources": {},
        "physical_objects": {},
        "relationships": {},
        "fields": {},
        "calculations": {},
        "parameters": {},
        "worksheets": {},
        "dashboards": {},
    }

    for datasource in workbook.get(
        "data_sources",
        [],
    ):
        datasource_id = datasource.get(
            "id"
        )

        if not datasource_id:
            continue

        snapshot[
            "data_sources"
        ][
            datasource_id
        ] = {
            "name": datasource.get(
                "name"
            )
        }

        for physical_object in datasource.get(
            "physical_objects",
            [],
        ):
            object_id = physical_object.get(
                "id"
            )

            if not object_id:
                continue

            key = make_object_key(
                datasource_id,
                object_id,
            )

            snapshot[
                "physical_objects"
            ][
                key
            ] = {
                "name": (
                    physical_object.get(
                        "name"
                    )
                ),
                "relation_type": (
                    physical_object.get(
                        "relation_type"
                    )
                ),
                "relation_name": (
                    physical_object.get(
                        "relation_name"
                    )
                ),
                "physical_table": (
                    physical_object.get(
                        "physical_table"
                    )
                ),
                "connection_id": (
                    physical_object.get(
                        "connection_id"
                    )
                ),
                "columns": (
                    normalize_column_list(
                        physical_object.get(
                            "columns",
                            [],
                        )
                    )
                ),
            }

        for relationship in datasource.get(
            "relationships",
            [],
        ):
            relationship_id = (
                relationship.get(
                    "id"
                )
            )

            if not relationship_id:
                continue

            key = make_relationship_key(
                datasource_id,
                relationship_id,
            )

            snapshot[
                "relationships"
            ][
                key
            ] = {
                "first_object_id": (
                    relationship.get(
                        "first_object_id"
                    )
                ),
                "first_object_name": (
                    relationship.get(
                        "first_object_name"
                    )
                ),
                "second_object_id": (
                    relationship.get(
                        "second_object_id"
                    )
                ),
                "second_object_name": (
                    relationship.get(
                        "second_object_name"
                    )
                ),
                "field_pairs": (
                    normalize_field_pairs(
                        relationship.get(
                            "field_pairs",
                            [],
                        )
                    )
                ),
                "resolved_field_pairs": (
                    relationship.get(
                        "resolved_field_pairs",
                        [],
                    )
                ),
                "physical_resolution_status": (
                    relationship.get(
                        "physical_resolution_status"
                    )
                ),
                "expression": (
                    relationship.get(
                        "expression"
                    )
                ),
                "relationship_status": (
                    relationship.get(
                        "relationship_status"
                    )
                ),
            }

    for field in workbook.get(
        "fields",
        [],
    ):
        datasource_id = field.get(
            "source_id"
        )

        field_id = field.get(
            "id"
        )

        if not field_id:
            continue

        key = make_field_key(
            datasource_id,
            field_id,
        )

        snapshot[
            "fields"
        ][
            key
        ] = {
            "name": field.get(
                "name"
            ),
            "datatype": field.get(
                "datatype"
            ),
            "role": field.get(
                "role"
            ),
            "physical_binding_status": (
                field.get(
                    "physical_binding_status"
                )
            ),
            "source_object_id": (
                field.get(
                    "source_object_id"
                )
            ),
            "source_object_name": (
                field.get(
                    "source_object_name"
                )
            ),
            "remote_name": field.get(
                "remote_name"
            ),
            "parent_name": field.get(
                "parent_name"
            ),
            "family": field.get(
                "family"
            ),
        }

    for calculation in workbook.get(
        "calculations",
        [],
    ):
        datasource_id = (
            calculation.get(
                "source_id"
            )
        )

        calculation_id = (
            calculation.get(
                "id"
            )
        )

        if not calculation_id:
            continue

        key = make_field_key(
            datasource_id,
            calculation_id,
        )

        snapshot[
            "calculations"
        ][
            key
        ] = {
            "name": calculation.get(
                "name"
            ),
            "formula": calculation.get(
                "formula"
            ),
            "datatype": calculation.get(
                "datatype"
            ),
            "role": calculation.get(
                "role"
            ),
            "physical_binding_status": (
                calculation.get(
                    "physical_binding_status"
                )
            ),
        }

    for parameter in workbook.get(
        "parameters",
        [],
    ):
        parameter_id = (
            parameter.get("id")
            or parameter.get("name")
        )

        if not parameter_id:
            continue

        snapshot[
            "parameters"
        ][
            parameter_id
        ] = {
            "name": parameter.get(
                "name"
            ),
            "datatype": parameter.get(
                "datatype"
            ),
            "domain_type": parameter.get(
                "domain_type"
            ),
            "default_value": (
                parameter.get(
                    "default_value"
                )
            ),
            "allowed_values": (
                parameter.get(
                    "allowed_values",
                    [],
                )
            ),
            "range": parameter.get(
                "range"
            ),
        }

    for worksheet in workbook.get(
        "worksheets",
        [],
    ):
        worksheet_name = worksheet.get(
            "name"
        )

        if not worksheet_name:
            continue

        dependencies = set()

        for dependency in worksheet.get(
            "data_source_dependencies",
            [],
        ):
            datasource_id = dependency.get(
                "source_id"
            )

            for field_id in dependency.get(
                "fields",
                [],
            ):
                if field_id:
                    dependencies.add(
                        (
                            datasource_id,
                            field_id,
                        )
                    )

        snapshot[
            "worksheets"
        ][
            worksheet_name
        ] = {
            "rows": worksheet.get(
                "rows"
            ),
            "columns": worksheet.get(
                "columns"
            ),
            "mark_classes": sorted(
                worksheet.get(
                    "mark_classes",
                    [],
                )
            ),
            "filter_count": worksheet.get(
                "filter_count",
                0,
            ),
            "dependencies": (
                dependencies
            ),
        }

    for dashboard in workbook.get(
        "dashboards",
        [],
    ):
        dashboard_name = dashboard.get(
            "name"
        )

        if not dashboard_name:
            continue

        snapshot[
            "dashboards"
        ][
            dashboard_name
        ] = {
            "worksheets": set(
                dashboard.get(
                    "worksheets",
                    [],
                )
            )
        }

    return snapshot


def compare_keys(
    metadata_objects,
    canonical_objects,
):
    metadata_keys = set(
        metadata_objects
    )

    canonical_keys = set(
        canonical_objects
    )

    return {
        "metadata_count": len(
            metadata_keys
        ),
        "canonical_count": len(
            canonical_keys
        ),
        "missing_in_canonical": (
            sorted_keys(
                metadata_keys
                - canonical_keys
            )
        ),
        "extra_in_canonical": (
            sorted_keys(
                canonical_keys
                - metadata_keys
            )
        ),
    }


def compare_common_objects(
    category,
    metadata_objects,
    canonical_objects,
    attributes,
):
    mismatches = []

    common_keys = (
        set(metadata_objects)
        & set(canonical_objects)
    )

    for key in common_keys:
        metadata_object = (
            metadata_objects[key]
        )

        canonical_object = (
            canonical_objects[key]
        )

        for attribute in attributes:
            metadata_value = (
                metadata_object.get(
                    attribute
                )
            )

            canonical_value = (
                canonical_object.get(
                    attribute
                )
            )

            if (
                metadata_value
                != canonical_value
            ):
                mismatches.append(
                    {
                        "category": category,
                        "object": (
                            sorted_keys(
                                [key]
                            )[0]
                        ),
                        "attribute": (
                            attribute
                        ),
                        "metadata_value": (
                            metadata_value
                        ),
                        "canonical_value": (
                            canonical_value
                        ),
                    }
                )

    return mismatches


def compare_set_attribute(
    category,
    metadata_objects,
    canonical_objects,
    attribute,
):
    mismatches = []

    common_keys = (
        set(metadata_objects)
        & set(canonical_objects)
    )

    for key in common_keys:
        metadata_values = set(
            metadata_objects[
                key
            ].get(
                attribute,
                set(),
            )
        )

        canonical_values = set(
            canonical_objects[
                key
            ].get(
                attribute,
                set(),
            )
        )

        if (
            metadata_values
            != canonical_values
        ):
            mismatches.append(
                {
                    "category": category,
                    "object": (
                        sorted_keys(
                            [key]
                        )[0]
                    ),
                    "attribute": (
                        attribute
                    ),
                    "missing_in_canonical": (
                        sorted_keys(
                            metadata_values
                            - canonical_values
                        )
                    ),
                    "extra_in_canonical": (
                        sorted_keys(
                            canonical_values
                            - metadata_values
                        )
                    ),
                }
            )

    return mismatches


def validate_field_binding_integrity(
    canonical_workbook,
):
    issues = []

    for datasource in canonical_workbook.get(
        "data_sources",
        [],
    ):
        datasource_id = datasource.get(
            "id"
        )

        physical_objects = {
            physical_object.get(
                "id"
            ): physical_object
            for physical_object
            in datasource.get(
                "physical_objects",
                [],
            )
            if physical_object.get(
                "id"
            )
        }

        fields = [
            field
            for field
            in canonical_workbook.get(
                "fields",
                [],
            )
            if field.get(
                "source_id"
            ) == datasource_id
        ]

        for field in fields:
            binding_status = field.get(
                "physical_binding_status"
            )

            if binding_status == "UNBOUND":
                continue

            if binding_status != "BOUND":
                issues.append(
                    {
                        "category": (
                            "field_binding_integrity"
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "field_id": (
                            field.get("id")
                        ),
                        "issue": (
                            "field_binding_not_resolved"
                        ),
                        "binding_status": (
                            binding_status
                        ),
                    }
                )
                continue

            object_id = field.get(
                "source_object_id"
            )

            physical_object = (
                physical_objects.get(
                    object_id
                )
            )

            if physical_object is None:
                issues.append(
                    {
                        "category": (
                            "field_binding_integrity"
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "field_id": (
                            field.get("id")
                        ),
                        "issue": (
                            "bound_object_not_found"
                        ),
                        "object_id": (
                            object_id
                        ),
                    }
                )
                continue

            remote_name = field.get(
                "remote_name"
            )

            physical_column_names = {
                column.get("name")
                for column
                in physical_object.get(
                    "columns",
                    [],
                )
                if column.get("name")
            }

            if (
                remote_name
                and remote_name
                not in physical_column_names
            ):
                issues.append(
                    {
                        "category": (
                            "field_binding_integrity"
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "field_id": (
                            field.get("id")
                        ),
                        "issue": (
                            "physical_column_not_found"
                        ),
                        "object_id": (
                            object_id
                        ),
                        "physical_column": (
                            remote_name
                        ),
                    }
                )

    return issues


def validate_relationship_integrity(
    canonical_workbook,
):
    issues = []

    for datasource in canonical_workbook.get(
        "data_sources",
        [],
    ):
        datasource_id = datasource.get(
            "id"
        )

        object_ids = {
            physical_object.get(
                "id"
            )
            for physical_object
            in datasource.get(
                "physical_objects",
                [],
            )
            if physical_object.get(
                "id"
            )
        }

        for relationship in datasource.get(
            "relationships",
            [],
        ):
            relationship_id = (
                relationship.get(
                    "id"
                )
            )

            first_object_id = (
                relationship.get(
                    "first_object_id"
                )
            )

            second_object_id = (
                relationship.get(
                    "second_object_id"
                )
            )

            if (
                not first_object_id
                or first_object_id
                not in object_ids
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "first_endpoint_missing"
                        ),
                        "object_id": (
                            first_object_id
                        ),
                    }
                )

            if (
                not second_object_id
                or second_object_id
                not in object_ids
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "second_endpoint_missing"
                        ),
                        "object_id": (
                            second_object_id
                        ),
                    }
                )

            if (
                first_object_id
                and second_object_id
                and first_object_id
                == second_object_id
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "self_relationship"
                        ),
                    }
                )

            field_pairs = (
                relationship.get(
                    "field_pairs",
                    [],
                )
            )

            expression = (
                relationship.get(
                    "expression"
                )
            )

            if (
                not field_pairs
                and not expression
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "missing_relationship_expression"
                        ),
                    }
                )

            resolution_status = (
                relationship.get(
                    "physical_resolution_status"
                )
            )

            if (
                field_pairs
                and resolution_status
                != "RESOLVED"
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "relationship_fields_not_fully_resolved"
                        ),
                        "resolution_status": (
                            resolution_status
                        ),
                    }
                )

            resolved_pairs = (
                relationship.get(
                    "resolved_field_pairs",
                    [],
                )
            )

            if (
                field_pairs
                and len(
                    resolved_pairs
                )
                != len(
                    field_pairs
                )
            ):
                issues.append(
                    {
                        "category": (
                            "relationship_integrity"
                        ),
                        "relationship": (
                            relationship_id
                        ),
                        "source_id": (
                            datasource_id
                        ),
                        "issue": (
                            "resolved_pair_count_mismatch"
                        ),
                        "source_pair_count": len(
                            field_pairs
                        ),
                        "resolved_pair_count": len(
                            resolved_pairs
                        ),
                    }
                )

            for resolved_pair in resolved_pairs:
                if (
                    resolved_pair.get(
                        "resolution_status"
                    )
                    != "RESOLVED"
                ):
                    issues.append(
                        {
                            "category": (
                                "relationship_integrity"
                            ),
                            "relationship": (
                                relationship_id
                            ),
                            "source_id": (
                                datasource_id
                            ),
                            "issue": (
                                "resolved_pair_not_resolved"
                            ),
                            "pair": (
                                resolved_pair
                            ),
                        }
                    )
                    continue

                first_field = (
                    resolved_pair.get(
                        "first_object_field"
                    )
                    or {}
                )

                second_field = (
                    resolved_pair.get(
                        "second_object_field"
                    )
                    or {}
                )

                if (
                    first_field.get(
                        "object_id"
                    )
                    != first_object_id
                ):
                    issues.append(
                        {
                            "category": (
                                "relationship_integrity"
                            ),
                            "relationship": (
                                relationship_id
                            ),
                            "source_id": (
                                datasource_id
                            ),
                            "issue": (
                                "first_resolved_field_endpoint_mismatch"
                            ),
                        }
                    )

                if (
                    second_field.get(
                        "object_id"
                    )
                    != second_object_id
                ):
                    issues.append(
                        {
                            "category": (
                                "relationship_integrity"
                            ),
                            "relationship": (
                                relationship_id
                            ),
                            "source_id": (
                                datasource_id
                            ),
                            "issue": (
                                "second_resolved_field_endpoint_mismatch"
                            ),
                        }
                    )

                if not first_field.get(
                    "physical_column"
                ):
                    issues.append(
                        {
                            "category": (
                                "relationship_integrity"
                            ),
                            "relationship": (
                                relationship_id
                            ),
                            "source_id": (
                                datasource_id
                            ),
                            "issue": (
                                "first_physical_column_missing"
                            ),
                        }
                    )

                if not second_field.get(
                    "physical_column"
                ):
                    issues.append(
                        {
                            "category": (
                                "relationship_integrity"
                            ),
                            "relationship": (
                                relationship_id
                            ),
                            "source_id": (
                                datasource_id
                            ),
                            "issue": (
                                "second_physical_column_missing"
                            ),
                        }
                    )

    return issues


def validate_topology_integrity(
    canonical_workbook,
):
    return (
        validate_field_binding_integrity(
            canonical_workbook
        )
        + validate_relationship_integrity(
            canonical_workbook
        )
    )


def validate_workbook(
    metadata_workbook,
    canonical_workbook,
):
    metadata_snapshot = (
        build_metadata_snapshot(
            metadata_workbook
        )
    )

    canonical_snapshot = (
        build_canonical_snapshot(
            canonical_workbook
        )
    )

    categories = {
        category: compare_keys(
            metadata_snapshot[
                category
            ],
            canonical_snapshot[
                category
            ],
        )
        for category in [
            "data_sources",
            "physical_objects",
            "relationships",
            "fields",
            "calculations",
            "parameters",
            "worksheets",
            "dashboards",
        ]
    }

    comparisons = {
        "data_sources": [
            "name",
        ],
        "physical_objects": [
            "name",
            "relation_type",
            "relation_name",
            "physical_table",
            "connection_id",
            "columns",
        ],
        "relationships": [
            "first_object_id",
            "first_object_name",
            "second_object_id",
            "second_object_name",
            "field_pairs",
            "resolved_field_pairs",
            "physical_resolution_status",
            "expression",
            "relationship_status",
        ],
        "fields": [
            "name",
            "datatype",
            "role",
            "physical_binding_status",
            "source_object_id",
            "source_object_name",
            "remote_name",
            "parent_name",
            "family",
        ],
        "calculations": [
            "name",
            "formula",
            "datatype",
            "role",
            "physical_binding_status",
        ],
        "parameters": [
            "name",
            "datatype",
            "domain_type",
            "default_value",
            "allowed_values",
            "range",
        ],
        "worksheets": [
            "rows",
            "columns",
            "mark_classes",
            "filter_count",
        ],
    }

    mismatches = []

    for (
        category,
        attributes,
    ) in comparisons.items():
        mismatches.extend(
            compare_common_objects(
                category,
                metadata_snapshot[
                    category
                ],
                canonical_snapshot[
                    category
                ],
                attributes,
            )
        )

    mismatches.extend(
        compare_set_attribute(
            "worksheets",
            metadata_snapshot[
                "worksheets"
            ],
            canonical_snapshot[
                "worksheets"
            ],
            "dependencies",
        )
    )

    mismatches.extend(
        compare_set_attribute(
            "dashboards",
            metadata_snapshot[
                "dashboards"
            ],
            canonical_snapshot[
                "dashboards"
            ],
            "worksheets",
        )
    )

    topology_issues = (
        validate_topology_integrity(
            canonical_workbook
        )
    )

    missing_count = sum(
        len(
            result[
                "missing_in_canonical"
            ]
        )
        for result
        in categories.values()
    )

    extra_count = sum(
        len(
            result[
                "extra_in_canonical"
            ]
        )
        for result
        in categories.values()
    )

    mismatch_count = len(
        mismatches
    )

    topology_issue_count = len(
        topology_issues
    )

    status = (
        "PASS"
        if (
            missing_count == 0
            and extra_count == 0
            and mismatch_count == 0
            and topology_issue_count == 0
        )
        else "FAIL"
    )

    return {
        "workbook_name": (
            canonical_workbook.get(
                "name"
            )
        ),
        "status": status,
        "categories": categories,
        "attribute_mismatch_count": (
            mismatch_count
        ),
        "missing_object_count": (
            missing_count
        ),
        "extra_object_count": (
            extra_count
        ),
        "topology_issue_count": (
            topology_issue_count
        ),
        "mismatches": mismatches,
        "topology_issues": (
            topology_issues
        ),
    }


def validate_canonical_model(
    metadata,
    canonical,
):
    results = []

    canonical_workbooks = {
        workbook.get(
            "name"
        ): workbook
        for workbook
        in canonical.get(
            "workbooks",
            [],
        )
        if workbook.get(
            "name"
        )
    }

    missing_workbooks = []

    for metadata_workbook in metadata.get(
        "workbooks",
        [],
    ):
        workbook_name = (
            metadata_workbook_name(
                metadata_workbook
            )
        )

        canonical_workbook = (
            canonical_workbooks.get(
                workbook_name
            )
        )

        if not canonical_workbook:
            missing_workbooks.append(
                workbook_name
            )
            continue

        results.append(
            validate_workbook(
                metadata_workbook,
                canonical_workbook,
            )
        )

    metadata_workbook_names = {
        metadata_workbook_name(
            workbook
        )
        for workbook
        in metadata.get(
            "workbooks",
            [],
        )
    }

    canonical_workbook_names = {
        workbook.get(
            "name"
        )
        for workbook
        in canonical.get(
            "workbooks",
            [],
        )
    }

    extra_workbooks = sorted(
        name
        for name
        in (
            canonical_workbook_names
            - metadata_workbook_names
        )
        if name
    )

    workbook_failures = [
        result
        for result in results
        if result.get(
            "status"
        ) != "PASS"
    ]

    overall_status = (
        "FAIL"
        if (
            missing_workbooks
            or extra_workbooks
            or workbook_failures
        )
        else "PASS"
    )

    return {
        "schema_version": "1.3",
        "validation_type": (
            "metadata_to_canonical_reconciliation"
        ),
        "canonical_schema_version": (
            canonical.get(
                "schema_version"
            )
        ),
        "overall_status": (
            overall_status
        ),
        "summary": {
            "metadata_workbook_count": len(
                metadata.get(
                    "workbooks",
                    [],
                )
            ),
            "canonical_workbook_count": len(
                canonical.get(
                    "workbooks",
                    [],
                )
            ),
            "validated_workbook_count": len(
                results
            ),
            "passed_workbook_count": sum(
                1
                for result in results
                if result.get(
                    "status"
                ) == "PASS"
            ),
            "failed_workbook_count": len(
                workbook_failures
            ),
            "missing_workbooks": (
                missing_workbooks
            ),
            "extra_workbooks": (
                extra_workbooks
            ),
            "topology_issue_count": sum(
                result.get(
                    "topology_issue_count",
                    0,
                )
                for result
                in results
            ),
        },
        "workbooks": results,
    }