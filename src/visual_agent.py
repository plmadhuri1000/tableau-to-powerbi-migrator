"""Stage 10 - visual agent.

Plans a Power BI visual for each Tableau worksheet, and a page for each dashboard, with AI
over the canonical shelf, mark and filter evidence.
"""

import json
import logging
import re
import time
from json_response import parse_json_response

LOGGER = logging.getLogger(__name__)


VISUAL_BATCH_SIZE = 6

VALID_VISUAL_STATUSES = {
    "PLANNED",
    "REVIEW_REQUIRED",
    "UNSUPPORTED",
}

VALID_TARGET_VISUAL_TYPES = {
    "CARD",
    "MULTI_ROW_CARD",
    "TABLE",
    "MATRIX",
    "CLUSTERED_BAR_CHART",
    "CLUSTERED_COLUMN_CHART",
    "STACKED_BAR_CHART",
    "STACKED_COLUMN_CHART",
    "LINE_CHART",
    "AREA_CHART",
    "SCATTER_CHART",
    "PIE_CHART",
    "DONUT_CHART",
    "MAP",
    "FILLED_MAP",
    "SLICER",
    "KPI",
    "GAUGE",
    "LINE_AND_CLUSTERED_COLUMN_CHART",
    "LINE_AND_STACKED_COLUMN_CHART",
}


def clean_json_response(
    response_text,
    agent_name,
):
    if not response_text:
        raise ValueError(
            f"{agent_name} returned an empty response."
        )

    cleaned = response_text.strip()

    if cleaned.startswith("```"):
        lines = cleaned.splitlines()

        if lines:
            lines = lines[1:]

        if (
            lines
            and lines[-1].strip() == "```"
        ):
            lines = lines[:-1]

        cleaned = "\n".join(
            lines
        ).strip()

    try:
        return parse_json_response(cleaned, agent_name)

    except json.JSONDecodeError as error:
        raise ValueError(
            f"{agent_name} returned invalid JSON: "
            f"{error}"
        ) from error


def chunks(
    items,
    size,
):
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("Visual batch size must be a positive integer.")
    for start in range(
        0,
        len(items),
        size,
    ):
        yield items[
            start:start + size
        ]


def normalize_name(
    value,
    fallback=None,
):
    if isinstance(
        value,
        str,
    ):
        normalized = " ".join(
            value.split()
        )

        if normalized:
            return normalized

    return fallback


def normalize_match_key(
    value,
):
    return normalize_name(
        value,
        "",
    ).casefold()


def find_workbook_by_name(
    document,
    workbook_name,
):
    wanted = normalize_match_key(
        workbook_name
    )

    for workbook in document.get(
        "workbooks",
        [],
    ):
        candidate = (
            workbook.get(
                "workbook_name"
            )
            or workbook.get(
                "name"
            )
        )

        if (
            normalize_match_key(
                candidate
            )
            == wanted
        ):
            return workbook

    return {}


def escape_dax_name(
    value,
):
    return str(
        value or ""
    ).replace(
        "]",
        "]]",
    )


def quote_dax_table(
    value,
):
    return (
        "'"
        + str(
            value or ""
        ).replace(
            "'",
            "''",
        )
        + "'"
    )


def build_column_reference(
    table_name,
    column_name,
):
    if (
        not table_name
        or not column_name
    ):
        return None

    return (
        f"{quote_dax_table(table_name)}"
        f"[{escape_dax_name(column_name)}]"
    )


def build_field_mapping_lookup(
    model_workbook,
):
    lookup = {}

    for mapping in model_workbook.get(
        "field_mappings",
        [],
    ):
        source_id = (
            mapping.get(
                "source_data_source_id"
            )
            or mapping.get(
                "source_id"
            )
        )

        field_id = (
            mapping.get(
                "source_field_id"
            )
            or mapping.get(
                "field_id"
            )
        )

        if (
            source_id
            and field_id
        ):
            lookup[
                (
                    source_id,
                    field_id,
                )
            ] = mapping

    return lookup


def build_calculation_lookup(
    dax_workbook,
):
    lookup = {}

    for calculation in dax_workbook.get(
        "calculations",
        [],
    ):
        source_id = (
            calculation.get(
                "source_data_source_id"
            )
            or calculation.get(
                "source_id"
            )
        )

        calculation_id = (
            calculation.get(
                "source_calculation_id"
            )
        )

        if (
            source_id
            and calculation_id
        ):
            lookup[
                (
                    source_id,
                    calculation_id,
                )
            ] = calculation

    return lookup


def build_parameter_lookup(
    model_workbook,
):
    lookup = {}

    for parameter in model_workbook.get(
        "parameter_mappings",
        [],
    ):
        parameter_id = (
            parameter.get(
                "source_parameter_id"
            )
        )

        if parameter_id:
            lookup[
                parameter_id
            ] = parameter

    return lookup


def build_canonical_field_lookup(
    canonical_workbook,
):
    lookup = {}

    for field in canonical_workbook.get(
        "fields",
        [],
    ):
        source_id = field.get(
            "source_id"
        )

        field_id = field.get(
            "id"
        )

        if (
            source_id
            and field_id
        ):
            lookup[
                (
                    source_id,
                    field_id,
                )
            ] = field

    return lookup


def build_canonical_calculation_lookup(
    canonical_workbook,
):
    lookup = {}

    for calculation in canonical_workbook.get(
        "calculations",
        [],
    ):
        source_id = calculation.get(
            "source_id"
        )

        calculation_id = calculation.get(
            "id"
        )

        if (
            source_id
            and calculation_id
        ):
            lookup[
                (
                    source_id,
                    calculation_id,
                )
            ] = calculation

    return lookup


def get_target_column_name(
    field_mapping,
):
    return (
        field_mapping.get(
            "target_field_name"
        )
        or field_mapping.get(
            "target_column"
        )
    )


def build_field_context(
    source_id,
    field_id,
    field_lookup,
    canonical_field_lookup,
):
    mapping = field_lookup.get(
        (
            source_id,
            field_id,
        ),
        {},
    )

    canonical_field = (
        canonical_field_lookup.get(
            (
                source_id,
                field_id,
            ),
            {},
        )
    )

    target_table = mapping.get(
        "target_table"
    )

    target_column = (
        get_target_column_name(
            mapping
        )
    )

    return {
        "kind": "FIELD",
        "source_id": source_id,
        "source_field_id": field_id,
        "source_field_name": (
            canonical_field.get(
                "name"
            )
            or mapping.get(
                "source_field_name"
            )
        ),
        "source_datatype": (
            canonical_field.get(
                "datatype"
            )
        ),
        "source_role": (
            canonical_field.get(
                "role"
            )
        ),
        "target_table": (
            target_table
        ),
        "target_column": (
            target_column
        ),
        "target_reference": (
            build_column_reference(
                target_table,
                target_column,
            )
        ),
        "mapping_status": (
            mapping.get(
                "status"
            )
        ),
    }


def build_calculation_context(
    source_id,
    calculation_id,
    calculation_lookup,
    canonical_calculation_lookup,
):
    dax_calculation = (
        calculation_lookup.get(
            (
                source_id,
                calculation_id,
            ),
            {},
        )
    )

    canonical_calculation = (
        canonical_calculation_lookup.get(
            (
                source_id,
                calculation_id,
            ),
            {},
        )
    )

    return {
        "kind": "CALCULATION",
        "source_id": source_id,
        "source_calculation_id": (
            calculation_id
        ),
        "source_calculation_name": (
            dax_calculation.get(
                "source_calculation_name"
            )
            or canonical_calculation.get(
                "name"
            )
        ),
        "source_datatype": (
            canonical_calculation.get(
                "datatype"
            )
        ),
        "source_role": (
            canonical_calculation.get(
                "role"
            )
        ),
        "source_formula": (
            dax_calculation.get("source_formula")
            or canonical_calculation.get("formula")
        ),
        "target_name": (
            dax_calculation.get(
                "target_name"
            )
        ),
        "target_reference": (
            dax_calculation.get(
                "target_reference"
            )
        ),
        "translation_status": (
            dax_calculation.get(
                "translation_status"
            )
        ),
        "dax_available": bool(
            dax_calculation.get(
                "dax_expression"
            )
        ),
        "candidate_dax_available": bool(
            dax_calculation.get(
                "candidate_dax_expression"
            )
        ),
    }


def build_parameter_context(
    parameter_id,
    parameter_lookup,
):
    parameter = parameter_lookup.get(
        parameter_id,
        {},
    )

    target_table = parameter.get(
        "target_table"
    )

    target_column = parameter.get(
        "target_column"
    )

    return {
        "kind": "PARAMETER",
        "source_parameter_id": (
            parameter_id
        ),
        "source_parameter_name": (
            parameter.get(
                "source_parameter_name"
            )
        ),
        "target_strategy": (
            parameter.get(
                "target_strategy"
            )
        ),
        "target_table": (
            target_table
        ),
        "target_column": (
            target_column
        ),
        "target_reference": (
            build_column_reference(
                target_table,
                target_column,
            )
        ),
        "target_binding_status": (
            parameter.get(
                "target_binding_status"
            )
            or parameter.get(
                "status"
            )
        ),
    }


def parse_tableau_reference(
    expression,
):
    result = {
        "raw_expression": (
            expression
        ),
        "source_id": None,
        "token": None,
        "field_name": None,
        "source_field_id": None,
        "aggregation_token": None,
        "type_token": None,
        "token_suffix": [],
        "special_field": None,
    }

    if not isinstance(
        expression,
        str,
    ):
        return result

    match = re.match(
        r"^\[([^\]]+)\]\.\[(.*)\]$",
        expression.strip(),
    )

    if not match:
        return result

    source_id = (
        match.group(1)
    )

    token = (
        match.group(2)
    )

    result[
        "source_id"
    ] = source_id

    result[
        "token"
    ] = token

    if token.startswith(":"):
        result[
            "special_field"
        ] = token[1:].strip()

        return result

    parts = token.split(":")

    # User calculations can be wrapped by an outer Tableau derivation token,
    # e.g. ``win:usr:Calculation_123:qk``.  The canonical calculation identity
    # is still ``[Calculation_123]``; treating ``usr:Calculation_123`` as a field
    # name loses the binding and pushes otherwise valid visuals into review.
    usr_index = next(
        (index for index, part in enumerate(parts) if part.lower() == "usr"),
        None,
    )

    if usr_index is not None and len(parts) > usr_index + 1:
        field_name = parts[usr_index + 1].strip()
        aggregation_token = parts[0] or None
        type_index = usr_index + 2
        type_token = parts[type_index] if len(parts) > type_index else None
        token_suffix = parts[type_index:] if len(parts) > type_index else []

    elif len(parts) >= 3:
        aggregation_token = (
            parts[0]
            or None
        )

        field_name = ":".join(
            parts[1:-1]
        ).strip()

        type_token = (
            parts[-1]
            or None
        )

        token_suffix = (
            parts[2:]
        )

    elif len(parts) == 2:
        aggregation_token = (
            parts[0]
            or None
        )

        field_name = (
            parts[1].strip()
        )

        type_token = None
        token_suffix = []

    else:
        aggregation_token = None

        field_name = (
            token.strip()
        )

        type_token = None
        token_suffix = []

    result.update(
        {
            "field_name": (
                field_name
                or None
            ),
            "source_field_id": (
                f"[{field_name}]"
                if field_name
                else None
            ),
            "aggregation_token": (
                aggregation_token
            ),
            "type_token": (
                type_token
            ),
            "token_suffix": (
                token_suffix
            ),
        }
    )

    return result


def extract_tableau_shelf_references(expression):
    """Return source-qualified pills in occurrence order without losing compound syntax.

    A Tableau shelf can contain a parenthesized expression with multiple pills.
    This is evidence extraction, not an attempt to interpret table calculations,
    nesting, division, or an axis-level expression as one independent measure.
    """
    if not isinstance(expression, str):
        return []
    return re.findall(r"\[[^\]]+\]\.\[[^\]]+\]", expression)


def resolve_source_reference(
    expression,
    field_lookup,
    calculation_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    parsed = (
        parse_tableau_reference(
            expression
        )
    )

    result = {
        **parsed,
        "binding_kind": None,
        "binding_status": None,
        "target_reference": None,
        "target_table": None,
        "target_column": None,
        "target_name": None,
        "source_datatype": None,
        "source_role": None,
        "translation_status": None,
    }

    if expression is None:
        result[
            "binding_kind"
        ] = "EMPTY"

        result[
            "binding_status"
        ] = "NOT_APPLICABLE"

        return result

    if parsed.get(
        "special_field"
    ):
        result[
            "binding_kind"
        ] = "TABLEAU_SPECIAL_FIELD"

        result[
            "binding_status"
        ] = "REVIEW_REQUIRED"

        return result

    source_id = parsed.get(
        "source_id"
    )

    source_field_id = parsed.get(
        "source_field_id"
    )

    if (
        not source_id
        or not source_field_id
    ):
        result[
            "binding_kind"
        ] = "UNRESOLVED"

        result[
            "binding_status"
        ] = "UNRESOLVED"

        return result

    calculation_key = (
        source_id,
        source_field_id,
    )

    if (
        calculation_key
        in calculation_lookup
        or calculation_key
        in canonical_calculation_lookup
    ):
        context = (
            build_calculation_context(
                source_id,
                source_field_id,
                calculation_lookup,
                canonical_calculation_lookup,
            )
        )

        result.update(
            {
                "binding_kind": (
                    "CALCULATION"
                ),
                "binding_status": (
                    context.get(
                        "translation_status"
                    )
                ),
                "target_reference": (
                    context.get(
                        "target_reference"
                    )
                ),
                "target_name": (
                    context.get(
                        "target_name"
                    )
                ),
                "source_datatype": (
                    context.get(
                        "source_datatype"
                    )
                ),
                "source_role": (
                    context.get(
                        "source_role"
                    )
                ),
                "translation_status": (
                    context.get(
                        "translation_status"
                    )
                ),
            }
        )

        return result

    field_key = (
        source_id,
        source_field_id,
    )

    if (
        field_key in field_lookup
        or field_key
        in canonical_field_lookup
    ):
        context = (
            build_field_context(
                source_id,
                source_field_id,
                field_lookup,
                canonical_field_lookup,
            )
        )

        result.update(
            {
                "binding_kind": (
                    "FIELD"
                ),
                "binding_status": (
                    context.get(
                        "mapping_status"
                    )
                ),
                "target_reference": (
                    context.get(
                        "target_reference"
                    )
                ),
                "target_table": (
                    context.get(
                        "target_table"
                    )
                ),
                "target_column": (
                    context.get(
                        "target_column"
                    )
                ),
                "source_datatype": (
                    context.get(
                        "source_datatype"
                    )
                ),
                "source_role": (
                    context.get(
                        "source_role"
                    )
                ),
            }
        )

        return result

    result[
        "binding_kind"
    ] = "UNRESOLVED"

    result[
        "binding_status"
    ] = "UNRESOLVED"

    return result


def normalize_filter_literal(
    value,
):
    if value is None:
        return None

    if not isinstance(
        value,
        str,
    ):
        return value

    text = value.strip()

    if (
        len(text) >= 2
        and text[0] == text[-1]
        and text[0] in {
            '"',
            "'",
        }
    ):
        text = text[1:-1]

    lowered = text.lower()

    if lowered == "true":
        return True

    if lowered == "false":
        return False

    if re.fullmatch(
        r"[-+]?\d+",
        text,
    ):
        try:
            return int(
                text
            )

        except ValueError:
            pass

    if re.fullmatch(
        (
            r"[-+]?"
            r"(?:\d+\.\d*|\d*\.\d+)"
            r"(?:[eE][-+]?\d+)?"
        ),
        text,
    ):
        try:
            return float(
                text
            )

        except ValueError:
            pass

    return text


def resolve_filter_members(
    members,
    field_lookup,
    calculation_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    bindings = []

    for member in members:
        if not isinstance(
            member,
            str,
        ):
            continue

        if not re.match(
            r"^\[[^\]]+\]\.\[.*\]$",
            member.strip(),
        ):
            continue

        bindings.append(
            resolve_source_reference(
                member,
                field_lookup,
                calculation_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            )
        )

    return bindings


def build_filter_evidence(
    filter_definition,
    index,
    field_lookup,
    calculation_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    column = filter_definition.get(
        "column"
    )

    binding = (
        resolve_source_reference(
            column,
            field_lookup,
            calculation_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
    )

    group_filters = []
    members = []
    functions = []
    action_filter = None

    for group_filter in filter_definition.get(
        "group_filters",
        [],
    ):
        function_name = (
            group_filter.get(
                "function"
            )
        )

        member = (
            normalize_filter_literal(
                group_filter.get(
                    "member"
                )
            )
        )

        group_filters.append(
            {
                "function": (
                    function_name
                ),
                "level": (
                    group_filter.get(
                        "level"
                    )
                ),
                "member": (
                    member
                ),
                "action_filter": group_filter.get("action_filter"),
                "count": group_filter.get("count"),
                "end": group_filter.get("end"),
                "units": group_filter.get("units"),
                "expression": group_filter.get("expression"),
                "direction": group_filter.get("direction"),
            }
        )

        if group_filter.get("action_filter") and action_filter is None:
            action_filter = group_filter.get("action_filter")

        if (
            function_name
            and function_name
            not in functions
        ):
            functions.append(
                function_name
            )

        if (
            member is not None
            and member
            not in members
        ):
            members.append(
                member
            )

    filter_class = (
        filter_definition.get(
            "filter_class"
        )
    )

    included_values = (
        filter_definition.get(
            "included_values"
        )
    )

    minimum = (
        normalize_filter_literal(
            filter_definition.get(
                "min"
            )
        )
    )

    maximum = (
        normalize_filter_literal(
            filter_definition.get(
                "max"
            )
        )
    )

    member_bindings = (
        resolve_filter_members(
            members,
            field_lookup,
            calculation_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
    )

    migration_status = "PLANNED"
    review_reason = None

    if filter_class == "categorical":
        target_strategy = (
            "POWER_BI_BASIC_FILTER"
        )

    elif filter_class == "quantitative":
        target_strategy = (
            "POWER_BI_ADVANCED_FILTER"
        )

    else:
        target_strategy = None

    binding_kind = (
        binding.get(
            "binding_kind"
        )
    )

    binding_status = (
        binding.get(
            "binding_status"
        )
    )

    if (
        binding_kind
        == "TABLEAU_SPECIAL_FIELD"
    ):
        target_strategy = (
            "POWER_BI_EXPLICIT_FIELD_SELECTION"
        )

        if not member_bindings:
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "TABLEAU_SPECIAL_FILTER_USAGE"
            )

        elif any(
            member_binding.get(
                "binding_kind"
            )
            == "UNRESOLVED"
            for member_binding
            in member_bindings
        ):
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "TABLEAU_SPECIAL_FILTER_MEMBER_UNRESOLVED"
            )

        elif any(
            (
                member_binding.get(
                    "binding_kind"
                )
                == "FIELD"
                and (
                    member_binding.get(
                        "binding_status"
                    )
                    != "PLANNED"
                    or not member_binding.get(
                        "target_reference"
                    )
                )
            )
            for member_binding
            in member_bindings
        ):
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "TABLEAU_SPECIAL_FILTER_MEMBER_"
                "BINDING_MISSING"
            )

        elif any(
            (
                member_binding.get(
                    "binding_kind"
                )
                == "CALCULATION"
                and (
                    member_binding.get(
                        "binding_status"
                    )
                    != "GENERATED"
                    or not member_binding.get(
                        "target_reference"
                    )
                )
            )
            for member_binding
            in member_bindings
        ):
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "TABLEAU_SPECIAL_FILTER_MEMBER_"
                "REVIEW_REQUIRED"
            )

    elif binding_kind == "UNRESOLVED":
        migration_status = (
            "REVIEW_REQUIRED"
        )

        review_reason = (
            "FILTER_BINDING_UNRESOLVED"
        )

    elif (
        binding_kind == "FIELD"
        and (
            binding_status != "PLANNED"
            or not binding.get(
                "target_reference"
            )
        )
    ):
        migration_status = (
            "REVIEW_REQUIRED"
        )

        review_reason = (
            "FILTER_TARGET_BINDING_MISSING"
        )

    elif (
        binding_kind
        == "CALCULATION"
        and binding_status
        == "UNSUPPORTED"
    ):
        migration_status = (
            "REVIEW_REQUIRED"
        )

        review_reason = (
            "FILTER_CALCULATION_UNSUPPORTED"
        )

    elif (
        binding_kind
        == "CALCULATION"
        and binding_status
        != "GENERATED"
    ):
        migration_status = (
            "REVIEW_REQUIRED"
        )

        review_reason = (
            "FILTER_CALCULATION_REVIEW_REQUIRED"
        )

    elif filter_class == "categorical":
        if not group_filters:
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "FILTER_DEFINITION_INCOMPLETE"
            )

    elif filter_class == "quantitative":
        if (
            minimum is None
            and maximum is None
            and included_values is None
        ):
            migration_status = (
                "REVIEW_REQUIRED"
            )

            review_reason = (
                "FILTER_DEFINITION_INCOMPLETE"
            )

    else:
        migration_status = (
            "REVIEW_REQUIRED"
        )

        review_reason = (
            "FILTER_CLASS_REVIEW_REQUIRED"
        )

    return {
        "filter_key": (
            f"F{index:03d}"
        ),
        "filter_class": (
            filter_class
        ),
        "source_column": (
            column
        ),
        "included_values": (
            included_values
        ),
        "minimum": (
            minimum
        ),
        "maximum": (
            maximum
        ),
        "group_functions": (
            functions
        ),
        "members": (
            members
        ),
        "group_filters": (
            group_filters
        ),
        "action_filter": action_filter,
        "binding": (
            binding
        ),
        "member_bindings": (
            member_bindings
        ),
        "target_strategy": (
            target_strategy
        ),
        "migration_status": (
            migration_status
        ),
        "review_reason": (
            review_reason
        ),
    }


def build_filter_evidence_list(
    worksheet,
    field_lookup,
    calculation_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    return [
        build_filter_evidence(
            filter_definition,
            index,
            field_lookup,
            calculation_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
        for index, filter_definition
        in enumerate(
            worksheet.get(
                "filters",
                [],
            ),
            start=1,
        )
    ]


def build_dependency_context(
    worksheet,
    field_lookup,
    calculation_lookup,
    parameter_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    fields = []
    calculations = []
    parameters = []
    unresolved = []

    seen_fields = set()
    seen_calculations = set()
    seen_parameters = set()
    seen_unresolved = set()

    for dependency_group in worksheet.get(
        "data_source_dependencies",
        [],
    ):
        source_id = (
            dependency_group.get(
                "source_id"
            )
        )

        for reference_id in dependency_group.get(
            "fields",
            [],
        ):
            if source_id == "Parameters":
                if (
                    reference_id
                    not in seen_parameters
                ):
                    parameters.append(
                        build_parameter_context(
                            reference_id,
                            parameter_lookup,
                        )
                    )

                    seen_parameters.add(
                        reference_id
                    )

                continue

            key = (
                source_id,
                reference_id,
            )

            if (
                key in calculation_lookup
                or key
                in canonical_calculation_lookup
            ):
                if (
                    key
                    not in seen_calculations
                ):
                    calculations.append(
                        build_calculation_context(
                            source_id,
                            reference_id,
                            calculation_lookup,
                            canonical_calculation_lookup,
                        )
                    )

                    seen_calculations.add(
                        key
                    )

                continue

            if (
                key in field_lookup
                or key
                in canonical_field_lookup
            ):
                if (
                    key
                    not in seen_fields
                ):
                    fields.append(
                        build_field_context(
                            source_id,
                            reference_id,
                            field_lookup,
                            canonical_field_lookup,
                        )
                    )

                    seen_fields.add(
                        key
                    )

                continue

            if (
                key
                not in seen_unresolved
            ):
                unresolved.append(
                    {
                        "source_id": (
                            source_id
                        ),
                        "source_reference_id": (
                            reference_id
                        ),
                    }
                )

                seen_unresolved.add(
                    key
                )

    return {
        "fields": (
            fields
        ),
        "calculations": (
            calculations
        ),
        "parameters": (
            parameters
        ),
        "unresolved_references": (
            unresolved
        ),
    }


def build_source_visual_evidence(
    worksheet,
    field_lookup,
    calculation_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    # Resolve each underlying pill while retaining the original full shelf.
    # A compound Tableau expression cannot safely be treated as one axis
    # binding: its table-calculation and ordering semantics require review.
    row_components = [
        resolve_source_reference(token, field_lookup, calculation_lookup,
                                 canonical_field_lookup, canonical_calculation_lookup)
        for token in extract_tableau_shelf_references(worksheet.get("rows"))
    ]
    column_components = [
        resolve_source_reference(token, field_lookup, calculation_lookup,
                                 canonical_field_lookup, canonical_calculation_lookup)
        for token in extract_tableau_shelf_references(worksheet.get("columns"))
    ]
    row_axis = (
        row_components[0] if len(row_components) == 1 else
        resolve_source_reference(worksheet.get("rows"), field_lookup,
                                 calculation_lookup, canonical_field_lookup,
                                 canonical_calculation_lookup)
    )
    column_axis = (
        column_components[0] if len(column_components) == 1 else
        resolve_source_reference(worksheet.get("columns"), field_lookup,
                                 calculation_lookup, canonical_field_lookup,
                                 canonical_calculation_lookup)
    )
    # Previous single-token axis resolution is replaced by the exact binding
    # above; no arithmetic/compound axis is silently simplified.
    filters = (
        build_filter_evidence_list(
            worksheet,
            field_lookup,
            calculation_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
    )

    computed_sorts = []
    for sort in worksheet.get("computed_sorts", []) or []:
        if not isinstance(sort, dict):
            continue
        computed_sorts.append({
            **sort,
            "column_binding": resolve_source_reference(
                sort.get("column"),
                field_lookup,
                calculation_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            ),
            "using_binding": resolve_source_reference(
                sort.get("using"),
                field_lookup,
                calculation_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            ),
        })

    reference_lines = []
    for line in worksheet.get("reference_lines", []) or []:
        if not isinstance(line, dict):
            continue
        reference_lines.append({
            **line,
            "axis_binding": resolve_source_reference(
                line.get("axis_column"),
                field_lookup,
                calculation_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            ),
            "value_binding": resolve_source_reference(
                line.get("value_column"),
                field_lookup,
                calculation_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            ),
        })

    return {
        "rows": (
            worksheet.get(
                "rows"
            )
        ),
        "columns": (
            worksheet.get(
                "columns"
            )
        ),
        "row_axis": (
            row_axis
        ),
        "row_axis_components": row_components,
        "column_axis_components": column_components,
        "compound_row_axis": len(row_components) > 1,
        "compound_column_axis": len(column_components) > 1,
        "column_axis": (
            column_axis
        ),
        "mark_classes": (
            worksheet.get(
                "mark_classes",
                [],
            )
        ),
        "mark_encodings": (
            worksheet.get(
                "mark_encodings",
                [],
            )
            or []
        ),
        "computed_sorts": computed_sorts,
        "reference_lines": reference_lines,
        "tooltip_sheet_references": list(
            worksheet.get("tooltip_sheet_references", []) or []
        ),
        "filter_count": (
            worksheet.get(
                "filter_count",
                0,
            )
            or 0
        ),
        "filters": (
            filters
        ),
    }


def build_visual_review_reasons(
    source_visual_evidence,
    dependency_context,
):
    reasons = []

    for axis in (
        source_visual_evidence.get(
            "row_axis"
        ),
        source_visual_evidence.get(
            "column_axis"
        ),
    ):
        binding_kind = (
            axis.get(
                "binding_kind"
            )
        )

        binding_status = (
            axis.get(
                "binding_status"
            )
        )

        if (
            binding_kind
            == "UNRESOLVED"
        ):
            reasons.append(
                "AXIS_BINDING_UNRESOLVED"
            )

        if (
            binding_kind
            == "TABLEAU_SPECIAL_FIELD"
        ):
            reasons.append(
                "TABLEAU_SPECIAL_FIELD_USAGE"
            )

        if (
            binding_kind
            == "FIELD"
            and (
                binding_status
                != "PLANNED"
                or not axis.get(
                    "target_reference"
                )
            )
        ):
            reasons.append(
                "AXIS_TARGET_BINDING_MISSING"
            )

        if (
            binding_kind
            == "CALCULATION"
            and binding_status
            == "REVIEW_REQUIRED"
        ):
            reasons.append(
                "AXIS_CALCULATION_REVIEW_REQUIRED"
            )

        if (
            binding_kind
            == "CALCULATION"
            and binding_status
            == "UNSUPPORTED"
        ):
            reasons.append(
                "AXIS_CALCULATION_UNSUPPORTED"
            )

        if (
            binding_kind
            == "CALCULATION"
            and binding_status
            not in {
                "GENERATED",
                "REVIEW_REQUIRED",
                "UNSUPPORTED",
            }
        ):
            reasons.append(
                "AXIS_CALCULATION_TRANSLATION_MISSING"
            )

    filters = (
        source_visual_evidence.get(
            "filters",
            [],
        )
    )

    filter_count = (
        source_visual_evidence.get(
            "filter_count",
            0,
        )
        or 0
    )

    if (
        filter_count
        > len(filters)
    ):
        reasons.append(
            "SOURCE_FILTER_DETAILS_INCOMPLETE"
        )

    for filter_evidence in filters:
        if (
            filter_evidence.get(
                "migration_status"
            )
            != "PLANNED"
        ):
            review_reason = (
                filter_evidence.get(
                    "review_reason"
                )
            )

            if review_reason:
                reasons.append(
                    review_reason
                )

    mark_classes = (
        source_visual_evidence.get(
            "mark_classes",
            [],
        )
    )

    if not mark_classes:
        reasons.append(
            "SOURCE_MARK_CLASS_MISSING"
        )

    if dependency_context.get(
        "unresolved_references"
    ):
        reasons.append(
            "SUPPORTING_REFERENCE_UNRESOLVED"
        )

    for parameter in dependency_context.get(
        "parameters",
        [],
    ):
        binding_status = (
            parameter.get(
                "target_binding_status"
            )
        )

        if (
            binding_status
            not in {
                "PLANNED",
                None,
            }
        ):
            reasons.append(
                "PARAMETER_BINDING_REVIEW_REQUIRED"
            )

    return list(
        dict.fromkeys(
            reasons
        )
    )


def build_visual_source_record(
    worksheet,
    index,
    field_lookup,
    calculation_lookup,
    parameter_lookup,
    canonical_field_lookup,
    canonical_calculation_lookup,
):
    worksheet_name = (
        normalize_name(
            worksheet.get(
                "name"
            ),
            f"Worksheet_{index:03d}",
        )
    )

    source_visual_evidence = (
        build_source_visual_evidence(
            worksheet,
            field_lookup,
            calculation_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
    )

    dependency_context = (
        build_dependency_context(
            worksheet,
            field_lookup,
            calculation_lookup,
            parameter_lookup,
            canonical_field_lookup,
            canonical_calculation_lookup,
        )
    )

    review_reasons = (
        build_visual_review_reasons(
            source_visual_evidence,
            dependency_context,
        )
    )

    return {
        "visual_key": (
            f"V{index:03d}"
        ),
        "source_worksheet_name": (
            worksheet_name
        ),
        "source_visual_evidence": (
            source_visual_evidence
        ),
        "target_context": (
            dependency_context
        ),
        "review_reasons": (
            review_reasons
        ),
    }


def get_dashboard_worksheet_names(
    dashboard,
):
    names = []

    for worksheet_name in dashboard.get(
        "worksheets",
        [],
    ):
        normalized = (
            normalize_name(
                worksheet_name
            )
        )

        if normalized:
            names.append(
                normalized
            )

    return list(
        dict.fromkeys(
            names
        )
    )


def compact_dashboard_size(
    dashboard,
):
    size = dashboard.get(
        "size"
    )

    if not isinstance(
        size,
        dict,
    ):
        return None

    return {
        "sizing_mode": (
            size.get(
                "sizing_mode"
            )
        ),
        "min_width": (
            size.get(
                "min_width"
            )
        ),
        "min_height": (
            size.get(
                "min_height"
            )
        ),
        "max_width": (
            size.get(
                "max_width"
            )
        ),
        "max_height": (
            size.get(
                "max_height"
            )
        ),
        "preset_index": (
            size.get(
                "preset_index"
            )
        ),
    }


def compact_dashboard_placements(
    dashboard,
):
    placements = []

    for placement in dashboard.get(
        "worksheet_placements",
        [],
    ):
        worksheet_name = (
            normalize_name(
                placement.get(
                    "worksheet_name"
                )
            )
        )

        placements.append(
            {
                "source_placement_id": (
                    placement.get(
                        "id"
                    )
                ),
                "source_worksheet_name": (
                    worksheet_name
                ),
                "normalized_worksheet_name": (
                    normalize_match_key(
                        worksheet_name
                    )
                ),
                "x": (
                    placement.get(
                        "x"
                    )
                ),
                "y": (
                    placement.get(
                        "y"
                    )
                ),
                "width": (
                    placement.get(
                        "width"
                    )
                ),
                "height": (
                    placement.get(
                        "height"
                    )
                ),
                "show_title": (
                    placement.get(
                        "show_title"
                    )
                ),
            }
        )

    return placements


def compact_dashboard_parameter_controls(
    dashboard,
):
    """Carry Tableau parameter-control placement into the visual plan."""

    controls = []
    seen = set()

    for control in dashboard.get(
        "parameter_controls",
        [],
    ):
        source_parameter_id = control.get(
            "source_parameter_id"
        )

        if not source_parameter_id:
            continue

        compact = {
            "source_control_id": control.get("id"),
            "source_parameter_id": source_parameter_id,
            "mode": control.get("mode"),
            "custom_title": control.get("custom_title"),
            "title_text": control.get("title_text"),
            "x": control.get("x"),
            "y": control.get("y"),
            "width": control.get("width"),
            "height": control.get("height"),
            "fixed_size": control.get("fixed_size"),
        }
        key = (
            compact["source_control_id"],
            compact["source_parameter_id"],
            compact["x"],
            compact["y"],
            compact["width"],
            compact["height"],
        )
        if key in seen:
            continue
        seen.add(key)
        controls.append(compact)

    return controls


def compact_dashboard_static_zones(dashboard):
    zones = []
    seen = set()
    for zone in dashboard.get("static_zones", []) or []:
        if not isinstance(zone, dict):
            continue
        compact = {
            "source_zone_id": zone.get("id"),
            "zone_type": zone.get("zone_type"),
            "asset_path": zone.get("asset_path"),
            "title_text": zone.get("title_text"),
            "text_runs": list(zone.get("text_runs") or []),
            "x": zone.get("x"),
            "y": zone.get("y"),
            "width": zone.get("width"),
            "height": zone.get("height"),
            "is_scaled": zone.get("is_scaled"),
        }
        key = (compact["source_zone_id"], compact["zone_type"], compact["asset_path"], compact["x"], compact["y"], compact["width"], compact["height"])
        if key in seen:
            continue
        seen.add(key)
        zones.append(compact)
    return zones


def build_dashboard_source_record(
    dashboard,
    index,
):
    return {
        "dashboard_key": (
            f"D{index:03d}"
        ),
        "source_dashboard_name": (
            normalize_name(
                dashboard.get(
                    "name"
                ),
                f"Dashboard_{index:03d}",
            )
        ),
        "source_worksheet_names": (
            get_dashboard_worksheet_names(
                dashboard
            )
        ),
        "source_dashboard_size": (
            compact_dashboard_size(
                dashboard
            )
        ),
        "source_worksheet_placements": (
            compact_dashboard_placements(
                dashboard
            )
        ),
        "source_parameter_controls": (
            compact_dashboard_parameter_controls(
                dashboard
            )
        ),
        "source_static_zones": (
            compact_dashboard_static_zones(
                dashboard
            )
        ),
        "source_coordinate_space": (
            "TABLEAU_LAYOUT_COORDINATE_SPACE"
        ),
    }


def build_visual_agent_input(
    canonical_workbook,
    model_workbook,
    dax_workbook,
):
    field_lookup = (
        build_field_mapping_lookup(
            model_workbook
        )
    )

    calculation_lookup = (
        build_calculation_lookup(
            dax_workbook
        )
    )

    parameter_lookup = (
        build_parameter_lookup(
            model_workbook
        )
    )

    canonical_field_lookup = (
        build_canonical_field_lookup(
            canonical_workbook
        )
    )

    canonical_calculation_lookup = (
        build_canonical_calculation_lookup(
            canonical_workbook
        )
    )

    worksheets = []

    for index, worksheet in enumerate(
        canonical_workbook.get(
            "worksheets",
            [],
        ),
        start=1,
    ):
        worksheets.append(
            build_visual_source_record(
                worksheet,
                index,
                field_lookup,
                calculation_lookup,
                parameter_lookup,
                canonical_field_lookup,
                canonical_calculation_lookup,
            )
        )

    dashboards = []

    for index, dashboard in enumerate(
        canonical_workbook.get(
            "dashboards",
            [],
        ),
        start=1,
    ):
        dashboards.append(
            build_dashboard_source_record(
                dashboard,
                index,
            )
        )

    return {
        "workbook_name": (
            model_workbook.get(
                "workbook_name"
            )
            or canonical_workbook.get(
                "name"
            )
        ),
        "worksheets": (
            worksheets
        ),
        "dashboards": (
            dashboards
        ),
    }


def build_visual_system_prompt():
    from agent_examples import few_shot_guidance
    from visual_type_contract import supported_visual_types_prompt
    return """
You are a Tableau-to-Power-BI Visual Migration Agent.

Create a Power BI visual migration plan from supplied Tableau
worksheet evidence and deterministic target bindings.

You are planning only.
Do not generate PBIR, PBIP, or PBIX files.

Rules:

1. Return exactly one visual decision for every visual_key.

2. Return visual_key exactly as supplied.

3. Use the supplied rows, columns, mark classes, filter evidence,
   axis bindings, fields, calculations, and parameter bindings.

4. Do not invent tables, columns, measures, parameters,
   calculations, filters, interactions, or layout.

4a. Preserve source_worksheet_name exactly. The title field must equal
    source_worksheet_name exactly; do not rewrite capitalization, spacing,
    punctuation, or generic source names such as "Sheet 12".

5. source_visual_evidence.row_axis and column_axis describe
   Tableau shelf usage.

6. aggregation_token is Tableau source evidence.
   Preserve its aggregation intent.

7. source_visual_evidence.filters contains normalized source filters.
   Use only the supplied filter members, ranges, bindings, and
   migration status. Do not infer missing filter values.

8. A date field on an axis plus a quantitative measure often
   represents a trend, but only choose a line chart when the
   supplied evidence supports that interpretation.

9. A categorical dimension plus quantitative measure can be
   represented by an appropriate bar or column chart when the
   supplied evidence supports it.

10. Tableau Measure Names is Tableau-specific. Do not pretend it
    maps directly to one Power BI field. A Measure Names shelf or
    filter requires review unless deterministic target evidence
    explicitly resolves it.

11. If source mark class is Bar, preserve bar/column comparison
    intent unless another supplied fact contradicts it.

12. Automatic mark class is not itself a Power BI visual type.
    Infer from rows, columns, field roles, datatype, and aggregation.

13. A source filter marked REVIEW_REQUIRED must not be described
    as fully migrated.

14. Supporting calculations marked REVIEW_REQUIRED must not be
    described as validated executable measures.

15. If a calculation used directly on an axis is UNSUPPORTED,
    return UNSUPPORTED unless the visual can be represented
    without that calculation.

16. Do not claim pixel-perfect equivalence.

16a. A parameter-driven dimension switch (a CASE on a parameter that
    returns different data fields, not different measures) cannot be
    represented as a visual field. If such a calculation is on the axis,
    legend or marks, return UNSUPPORTED for that visual.

17. Do not invent coordinates or layout.

18. Return target_visual_type using only these values when status is
    PLANNED or REVIEW_REQUIRED:

MULTI_ROW_CARD
TABLE
MATRIX
CLUSTERED_BAR_CHART
CLUSTERED_COLUMN_CHART
LINE_CHART
AREA_CHART
SCATTER_CHART
PIE_CHART
DONUT_CHART
FILLED_MAP
SLICER
KPI
LINE_AND_CLUSTERED_COLUMN_CHART

18a. When status is UNSUPPORTED, target_visual_type must be JSON null.
     Never return the string "UNSUPPORTED" as target_visual_type.

19. Allowed statuses:

PLANNED
REVIEW_REQUIRED
UNSUPPORTED

20. Use REVIEW_REQUIRED when a useful visual mapping can be proposed
    but some source semantics are not fully resolved.

21. Use UNSUPPORTED only when a meaningful Power BI visual cannot
    be planned from the supplied target model.

22. Keep rationale concise.

23. Return JSON only.
""".strip() + few_shot_guidance("visual")


def build_visual_batch_prompt(
    workbook_name,
    visual_batch,
    retry_message=None,
):
    payload = {
        "workbook_name": (
            workbook_name
        ),
        "worksheets": [],
    }

    for visual in visual_batch:
        payload[
            "worksheets"
        ].append(
            {
                "visual_key": (
                    visual.get(
                        "visual_key"
                    )
                ),
                "source_worksheet_name": (
                    visual.get(
                        "source_worksheet_name"
                    )
                ),
                "source_visual_evidence": (
                    visual.get(
                        "source_visual_evidence"
                    )
                ),
                "target_context": (
                    visual.get(
                        "target_context"
                    )
                ),
                "deterministic_review_reasons": (
                    visual.get(
                        "review_reasons",
                        [],
                    )
                ),
            }
        )

    retry_text = ""

    if retry_message:
        retry_text = (
            "\nThe previous response was rejected because:\n"
            f"{retry_message}\n"
            "Return the complete corrected batch.\n"
        )

    from agent_examples import select_batch_examples
    selected_examples = select_batch_examples("visual", visual_batch)

    return (
        "Plan one Power BI visual for every supplied Tableau worksheet.\n"
        "Use source shelf, filter, and deterministic target evidence.\n"
        "When an axis has multiple extracted components, preserve all original "
        "pill order, ranking and nested-expression semantics; do not treat "
        "one component as the entire axis or claim a planned chart unless "
        "the full expression is convertible.\n"
        "Do not infer objects or filter values that are not supplied.\n"
        f"{retry_text}\n"
        "Return JSON only using this structure:\n"
        "{"
        '"visual_decisions":['
        "{"
        '"visual_key":"V001",'
        '"status":"PLANNED",'
        '"target_visual_type":"CLUSTERED_BAR_CHART",'
        '"title":"Sales by Category",'
        '"rationale":"...",'
        '"review_notes":[]'
        "}"
        "]"
        "}\n\n"
        f"{selected_examples}\n"
        "Input:\n"
        + json.dumps(
            payload,
            ensure_ascii=False,
            separators=(
                ",",
                ":",
            ),
        )
    )


def parse_visual_batch_response(
    response_text,
    visual_batch,
):
    result = (
        clean_json_response(
            response_text,
            "Visual Agent",
        )
    )

    if not isinstance(
        result,
        dict,
    ):
        raise ValueError(
            "Visual Agent response must be a JSON object."
        )

    decisions = result.get(
        "visual_decisions"
    )

    if not isinstance(
        decisions,
        list,
    ):
        raise ValueError(
            "Visual Agent response must contain "
            "visual_decisions."
        )

    batch_keys = [visual.get("visual_key") for visual in visual_batch]
    if (any(not isinstance(key, str) or not key for key in batch_keys)
            or len(set(batch_keys)) != len(batch_keys)):
        raise ValueError("Visual batch has missing or duplicate source visual keys.")
    expected_keys = set(batch_keys)

    returned_keys = []

    for decision in decisions:
        if not isinstance(
            decision,
            dict,
        ):
            raise ValueError(
                "Each visual decision must be an object."
            )

        required = {
            "visual_key",
            "status",
            "target_visual_type",
            "title",
            "rationale",
            "review_notes",
        }

        missing = (
            required
            - set(
                decision.keys()
            )
        )

        if missing:
            raise ValueError(
                "Visual decision is missing: "
                + ", ".join(
                    sorted(
                        missing
                    )
                )
            )

        visual_key = (
            decision.get(
                "visual_key"
            )
        )

        if not isinstance(visual_key, str) or not visual_key:
            raise ValueError("Visual decision has an invalid visual_key.")
        returned_keys.append(
            visual_key
        )

        status = (
            decision.get(
                "status"
            )
        )

        if (
            status
            not in VALID_VISUAL_STATUSES
        ):
            raise ValueError(
                "Invalid visual status: "
                f"{status}"
            )

        target_visual_type = (
            decision.get(
                "target_visual_type"
            )
        )

        # Be tolerant of a common LLM schema slip: the model can
        # correctly decide that a worksheet is unsupported but put
        # the sentinel string "UNSUPPORTED" in target_visual_type
        # instead of using status=UNSUPPORTED with a JSON null target.
        # This is not a semantic guess; it is an unambiguous enum
        # normalization.  Downgrade the decision to UNSUPPORTED rather
        # than failing the entire visual batch.
        if isinstance(
            target_visual_type,
            str,
        ):
            normalized_target = (
                target_visual_type
                .strip()
                .upper()
            )

            if normalized_target == "UNSUPPORTED":
                status = "UNSUPPORTED"
                target_visual_type = None
                decision["status"] = status
                decision["target_visual_type"] = None
            elif (
                normalized_target
                in {
                    "NONE",
                    "NULL",
                    "N/A",
                    "NOT_APPLICABLE",
                }
                and status == "UNSUPPORTED"
            ):
                target_visual_type = None
                decision["target_visual_type"] = None

        # Accept both the declared enum and the exact native PBIR wire name.
        # No similarity matching: an unrecognized type cannot become a chart.
        if isinstance(target_visual_type, str):
            try:
                from .visual_type_contract import canonical_visual_type
            except ImportError:
                from visual_type_contract import canonical_visual_type
            canonical_type = canonical_visual_type(target_visual_type)
            if canonical_type is not None:
                target_visual_type = canonical_type
                decision["target_visual_type"] = canonical_type
            else:
                normalized_target = target_visual_type.strip().upper()
                if normalized_target in VALID_TARGET_VISUAL_TYPES:
                    target_visual_type = normalized_target
                    decision["target_visual_type"] = normalized_target

        if status == "UNSUPPORTED":
            if (
                target_visual_type
                is not None
                and target_visual_type
                not in VALID_TARGET_VISUAL_TYPES
            ):
                raise ValueError(
                    "Invalid target visual type: "
                    f"{target_visual_type}"
                )

        elif (
            target_visual_type
            not in VALID_TARGET_VISUAL_TYPES
        ):
            raise ValueError(
                "Invalid target visual type: "
                f"{target_visual_type}"
            )

        title = (
            decision.get(
                "title"
            )
        )

        if (
            title is not None
            and not isinstance(
                title,
                str,
            )
        ):
            raise ValueError(
                "Visual title must be a string or null."
            )

        if not isinstance(
            decision.get(
                "rationale"
            ),
            str,
        ):
            raise ValueError(
                "Visual rationale must be a string."
            )

        if not isinstance(
            decision.get(
                "review_notes"
            ),
            list,
        ):
            raise ValueError(
                "review_notes must be a list."
            )

        if not all(
            isinstance(
                note,
                str,
            )
            for note
            in decision.get(
                "review_notes",
                [],
            )
        ):
            raise ValueError(
                "Every review note must be a string."
            )

    returned_key_set = set(
        returned_keys
    )

    if (
        returned_key_set
        != expected_keys
        or len(
            returned_keys
        )
        != len(
            expected_keys
        )
    ):
        missing_keys = (
            expected_keys
            - returned_key_set
        )

        extra_keys = (
            returned_key_set
            - expected_keys
        )

        raise ValueError(
            "Visual batch coverage mismatch. "
            f"Missing={sorted(missing_keys)}, "
            f"Extra={sorted(extra_keys)}"
        )

    # Source worksheet identity is deterministic metadata, not an AI choice.
    # Prevent a valid-looking AI response from silently renaming report visuals.
    source_by_key = {item.get("visual_key"): item for item in visual_batch}
    for decision in decisions:
        source = source_by_key[decision["visual_key"]]
        name = source.get("source_worksheet_name") or source.get("title")
        if name:
            decision["title"] = name

    return decisions


def run_visual_batch(
    workbook_name,
    visual_batch,
    model_call,
):
    """Generate a strictly covered AI decision batch with observable retries.

    Logging never includes model prompts, private workbook fields, or API keys.
    Model provider errors remain distinguishable from malformed AI responses.
    """
    last_error = None
    last_provider_error = None
    for attempt in range(1, 3):
        prompt = build_visual_batch_prompt(
            workbook_name,
            visual_batch,
            retry_message=str(last_error) if last_error else None,
        )
        started = time.monotonic()
        LOGGER.info(
            "Visual AI request started workbook=%r visuals=%d attempt=%d/2",
            workbook_name, len(visual_batch), attempt,
        )
        try:
            response_text = model_call(build_visual_system_prompt(), prompt)
        except Exception as error:
            LOGGER.warning(
                "Visual AI provider request failed workbook=%r visuals=%d "
                "attempt=%d/2 elapsed_s=%.2f error_type=%s",
                workbook_name, len(visual_batch), attempt,
                time.monotonic() - started, type(error).__name__,
            )
            # A second provider call can be expensive and cannot repair an invalid
            # credential/quota; retry transient errors only.
            message = str(error).lower()
            if any(token in message for token in (
                "401", "403", "429", "quota", "permission", "unauthorized",
                "api key", "resource_exhausted", "invalid api",
            )):
                raise
            last_error = error
            last_provider_error = error
            continue
        last_provider_error = None
        try:
            decisions = parse_visual_batch_response(response_text, visual_batch)
        except ValueError as error:
            LOGGER.warning(
                "Visual AI response rejected workbook=%r visuals=%d "
                "attempt=%d/2 elapsed_s=%.2f reason=%s",
                workbook_name, len(visual_batch), attempt,
                time.monotonic() - started, type(error).__name__,
            )
            last_error = error
            continue
        LOGGER.info(
            "Visual AI request complete workbook=%r visuals=%d attempt=%d/2 elapsed_s=%.2f",
            workbook_name, len(visual_batch), attempt,
            time.monotonic() - started,
        )
        return decisions
    if last_provider_error is not None:
        raise last_provider_error
    raise ValueError("Visual Agent batch failed after retry: " + str(last_error))


def run_visual_batch_resilient(workbook_name, visual_batch, model_call):
    """Split structurally malformed AI batches without hiding provider outages."""
    try:
        return run_visual_batch(workbook_name, visual_batch, model_call)
    except ValueError as error:
        message = str(error).lower()
        # Split only structurally malformed model responses. An HTTP/provider
        # ValueError (or application error) must never fan out into more calls.
        contract_errors = (
            "invalid json", "empty response", "must be a json object",
            "must contain visual_decisions", "each visual decision",
            "visual decision is missing", "invalid visual status",
            "invalid target visual type", "visual title must",
            "visual rationale must", "review_notes must",
            "every review note", "visual batch coverage mismatch",
            "coverage mismatch", "response must",
        )
        if not any(marker in message for marker in contract_errors):
            raise
        if len(visual_batch) == 1:
            # One malformed AI result must not abort unrelated worksheets.
            # Preserve the missing decision as review-only; never fabricate a
            # target type or silently count it as a migrated visual.
            LOGGER.warning(
                "Visual AI response invalid for one worksheet workbook=%r; "
                "preserving source visual as REVIEW_REQUIRED", workbook_name,
            )
            source = visual_batch[0]
            return [{
                "visual_key": source["visual_key"],
                "title": source.get("source_worksheet_name", ""),
                "status": "REVIEW_REQUIRED",
                "target_visual_type": None,
                "review_notes": ["AI output did not meet the visual response contract"],
                "rationale": "AI_INVALID_RESPONSE_NO_VISUAL_INFERENCE",
            }]
        midpoint = len(visual_batch) // 2
        LOGGER.warning("Visual AI batch split workbook=%r size=%d into=%d+%d",
                       workbook_name, len(visual_batch), midpoint,
                       len(visual_batch) - midpoint)
        return (
            run_visual_batch_resilient(workbook_name, visual_batch[:midpoint], model_call)
            + run_visual_batch_resilient(workbook_name, visual_batch[midpoint:], model_call)
        )


def determine_final_visual_status(
    source_visual,
    ai_decision,
):
    review_reasons = (
        source_visual.get(
            "review_reasons",
            [],
        )
    )

    ai_status = (
        ai_decision.get(
            "status"
        )
    )

    if (
        "AXIS_CALCULATION_UNSUPPORTED"
        in review_reasons
    ):
        return "UNSUPPORTED"

    if ai_status == "UNSUPPORTED":
        return "REVIEW_REQUIRED"

    if review_reasons:
        return "REVIEW_REQUIRED"

    if (
        ai_status
        == "REVIEW_REQUIRED"
    ):
        return "REVIEW_REQUIRED"

    return "PLANNED"


def assemble_visual_plan(
    source_visual,
    ai_decision,
):
    final_status = (
        determine_final_visual_status(
            source_visual,
            ai_decision,
        )
    )

    # Source-facing names are immutable migration evidence.  AI may reason
    # about a visual but must never rename a Tableau worksheet.
    title = source_visual.get("source_worksheet_name")
    ai_suggested_title = normalize_name(ai_decision.get("title"))

    review_reasons = list(
        source_visual.get(
            "review_reasons",
            [],
        )
    )

    if (
        ai_decision.get(
            "status"
        )
        == "UNSUPPORTED"
        and final_status
        == "REVIEW_REQUIRED"
    ):
        review_reasons.append(
            "AI_UNSUPPORTED_REQUIRES_"
            "DETERMINISTIC_CONFIRMATION"
        )

    # The AI parser intentionally accepts legacy Tableau visual families so a
    # malformed/old response does not abort an entire batch.  However the PBIR
    # writer cannot emit all of them.  Carry an explicit review reason through
    # the pipeline, rather than marking an unwritable plan as PLANNED.
    try:
        from .visual_type_contract import unsupported_visual_type_reason
    except ImportError:
        from visual_type_contract import unsupported_visual_type_reason
    target_type = ai_decision.get("target_visual_type")
    if target_type is not None:
        writer_blocker = unsupported_visual_type_reason(target_type)
        if writer_blocker:
            review_reasons.append(writer_blocker)
            final_status = "REVIEW_REQUIRED"

    if ai_decision.get("rationale") == "AI_UNAVAILABLE_NO_VISUAL_INFERENCE":
        review_reasons.append("AI_PROVIDER_TEMPORARILY_UNAVAILABLE")
        final_status = "REVIEW_REQUIRED"
    if ai_decision.get("rationale") == "AI_INVALID_RESPONSE_NO_VISUAL_INFERENCE":
        review_reasons.append("AI_VISUAL_RESPONSE_INVALID")
        final_status = "REVIEW_REQUIRED"

    review_reasons = list(dict.fromkeys(review_reasons))

    return {
        "visual_key": (
            source_visual.get(
                "visual_key"
            )
        ),
        "source_worksheet_name": (
            source_visual.get(
                "source_worksheet_name"
            )
        ),
        "source_visual_evidence": (
            source_visual.get(
                "source_visual_evidence"
            )
        ),
        "target_visual_type": (
            ai_decision.get(
                "target_visual_type"
            )
        ),
        "target_title": (
            title
        ),
        "ai_suggested_title": (
            ai_suggested_title
        ),
        "status": (
            final_status
        ),
        "ai_status": (
            ai_decision.get(
                "status"
            )
        ),
        "target_context": (
            source_visual.get(
                "target_context"
            )
        ),
        "review_reasons": (
            review_reasons
        ),
        "review_notes": (
            ai_decision.get(
                "review_notes",
                [],
            )
        ),
        "rationale": (
            ai_decision.get(
                "rationale"
            )
        ),
    }
def validate_visual_coverage(
    source_visuals,
    visual_plans,
):
    expected = {
        visual.get(
            "visual_key"
        )
        for visual
        in source_visuals
    }

    actual_list = [
        visual.get(
            "visual_key"
        )
        for visual
        in visual_plans
    ]

    actual = set(
        actual_list
    )

    source_keys = [visual.get("visual_key") for visual in source_visuals]
    if (any(not isinstance(key, str) or not key for key in source_keys)
            or len(source_keys) != len(set(source_keys))):
        raise ValueError("Source visual coverage has missing or duplicate visual keys.")
    if (any(not isinstance(key, str) or not key for key in actual_list)
            or len(actual_list) != len(actual)):
        raise ValueError("Visual plan coverage has missing or duplicate visual keys.")

    if (
        actual != expected
        or len(
            actual_list
        )
        != len(
            expected
        )
    ):
        missing = (
            expected
            - actual
        )

        extra = (
            actual
            - expected
        )

        raise ValueError(
            "Visual plan coverage failed. "
            f"Missing={sorted(missing)}, "
            f"Extra={sorted(extra)}"
        )


def build_dashboard_plan(
    dashboard_record,
    visual_plans,
):
    visual_lookup = {
        normalize_match_key(
            visual.get(
                "source_worksheet_name"
            )
        ): visual
        for visual
        in visual_plans
    }

    placement_lookup = {}

    for placement in dashboard_record.get(
        "source_worksheet_placements",
        [],
    ):
        key = (
            normalize_match_key(
                placement.get(
                    "source_worksheet_name"
                )
            )
        )

        if key:
            placement_lookup[
                key
            ] = placement

    planned_visuals = []
    missing_worksheets = []
    missing_placements = []

    for worksheet_name in dashboard_record.get(
        "source_worksheet_names",
        [],
    ):
        lookup_key = (
            normalize_match_key(
                worksheet_name
            )
        )

        visual = (
            visual_lookup.get(
                lookup_key
            )
        )

        placement = (
            placement_lookup.get(
                lookup_key
            )
        )

        if visual:
            planned_visuals.append(
                {
                    "visual_key": (
                        visual.get(
                            "visual_key"
                        )
                    ),
                    "source_worksheet_name": (
                        visual.get(
                            "source_worksheet_name"
                        )
                    ),
                    "target_visual_type": (
                        visual.get(
                            "target_visual_type"
                        )
                    ),
                    "status": (
                        visual.get(
                            "status"
                        )
                    ),
                    "source_placement": (
                        placement
                    ),
                }
            )

        else:
            missing_worksheets.append(
                worksheet_name
            )

        if placement is None:
            missing_placements.append(
                worksheet_name
            )

    source_dashboard_size = (
        dashboard_record.get(
            "source_dashboard_size"
        )
    )

    review_reasons = []

    if missing_worksheets:
        review_reasons.append(
            "DASHBOARD_WORKSHEET_MAPPING_INCOMPLETE"
        )

    if any(
        visual.get(
            "status"
        )
        == "REVIEW_REQUIRED"
        for visual
        in planned_visuals
    ):
        review_reasons.append(
            "DASHBOARD_CONTAINS_REVIEW_REQUIRED_VISUALS"
        )

    if any(
        visual.get(
            "status"
        )
        == "UNSUPPORTED"
        for visual
        in planned_visuals
    ):
        review_reasons.append(
            "DASHBOARD_CONTAINS_UNSUPPORTED_VISUALS"
        )

    if source_dashboard_size is None:
        review_reasons.append(
            "DASHBOARD_SIZE_EVIDENCE_MISSING"
        )

    if missing_placements:
        review_reasons.append(
            "DASHBOARD_PLACEMENT_EVIDENCE_INCOMPLETE"
        )

    layout_evidence_status = (
        "WORKSHEET_PLACEMENTS_AVAILABLE"
        if (
            source_dashboard_size
            is not None
            and not missing_placements
        )
        else "INCOMPLETE"
    )

    status = (
        "REVIEW_REQUIRED"
        if review_reasons
        else "PLANNED"
    )

    return {
        "dashboard_key": (
            dashboard_record.get(
                "dashboard_key"
            )
        ),
        "source_dashboard_name": (
            dashboard_record.get(
                "source_dashboard_name"
            )
        ),
        "status": (
            status
        ),
        "visuals": (
            planned_visuals
        ),
        "missing_source_worksheets": (
            missing_worksheets
        ),
        "missing_source_placements": (
            missing_placements
        ),
        "review_reasons": (
            list(
                dict.fromkeys(
                    review_reasons
                )
            )
        ),
        "source_layout": {
            "coordinate_space": (
                dashboard_record.get(
                    "source_coordinate_space"
                )
            ),
            "dashboard_size": (
                source_dashboard_size
            ),
            "worksheet_placements": (
                dashboard_record.get(
                    "source_worksheet_placements",
                    [],
                )
            ),
            "parameter_controls": (
                dashboard_record.get(
                    "source_parameter_controls",
                    [],
                )
            ),
            "static_zones": (
                dashboard_record.get(
                    "source_static_zones",
                    [],
                )
            ),
        },
        "layout_evidence_status": (
            layout_evidence_status
        ),
        "layout_fidelity": (
            "WORKSHEET_AND_STATIC_ZONE_PLACEMENT"
            if dashboard_record.get("source_static_zones")
            else "WORKSHEET_PLACEMENT_ONLY"
        ),
        "layout_generation_status": (
            "SOURCE_PLACEMENTS_READY_FOR_TRANSFORMATION"
            if (
                layout_evidence_status
                == "WORKSHEET_PLACEMENTS_AVAILABLE"
            )
            else "NOT_READY"
        ),
        "target_layout_generated": False,
    }


def summarize_visual_plan(
    visual_plans,
    dashboard_plans,
):
    planned = sum(
        1
        for visual
        in visual_plans
        if (
            visual.get(
                "status"
            )
            == "PLANNED"
        )
    )

    review = sum(
        1
        for visual
        in visual_plans
        if (
            visual.get(
                "status"
            )
            == "REVIEW_REQUIRED"
        )
    )

    unsupported = sum(
        1
        for visual
        in visual_plans
        if (
            visual.get(
                "status"
            )
            == "UNSUPPORTED"
        )
    )

    dashboard_review = sum(
        1
        for dashboard
        in dashboard_plans
        if (
            dashboard.get(
                "status"
            )
            == "REVIEW_REQUIRED"
        )
    )

    layout_available = sum(
        1
        for dashboard
        in dashboard_plans
        if (
            dashboard.get(
                "layout_evidence_status"
            )
            == "WORKSHEET_PLACEMENTS_AVAILABLE"
        )
    )

    return {
        "worksheet_count": (
            len(
                visual_plans
            )
        ),
        "planned_visual_count": (
            planned
        ),
        "review_required_visual_count": (
            review
        ),
        "unsupported_visual_count": (
            unsupported
        ),
        "dashboard_count": (
            len(
                dashboard_plans
            )
        ),
        "review_required_dashboard_count": (
            dashboard_review
        ),
        "dashboard_layout_evidence_available_count": (
            layout_available
        ),
    }


def _transient_provider_outage(error):
    """Recognize temporary AI service outages, not quotas or invalid credentials."""
    message = str(error).lower()
    permanent = ("429", "quota", "resource_exhausted", "401", "403",
                 "unauthorized", "permission", "api key")
    if any(token in message for token in permanent):
        return False
    return any(token in message for token in (
        "503", "unavailable", "high demand", "temporarily overloaded",
        "service unavailable", "connection reset", "timed out", "timeout",
    ))


def _outage_visual_decisions(visual_batch):
    """Account for source worksheets without inventing an AI chart choice.

    No guessed visual type, calculation, or field is emitted.  Stage 13 can
    revisit these entries, but only with explicit source-side evidence.
    """
    return [{
        "visual_key": source["visual_key"],
        "title": source.get("source_worksheet_name", ""),
        "status": "REVIEW_REQUIRED",
        "target_visual_type": None,
        "review_notes": ["AI provider unavailable; visual type not verified"],
        "rationale": "AI_UNAVAILABLE_NO_VISUAL_INFERENCE",
    } for source in visual_batch]


def plan_workbook_visuals(
    canonical_workbook,
    model_workbook,
    dax_workbook,
    model_call,
):
    agent_input = (
        build_visual_agent_input(
            canonical_workbook,
            model_workbook,
            dax_workbook,
        )
    )

    source_visuals = (
        agent_input.get(
            "worksheets",
            [],
        )
    )

    if not source_visuals:
        raise ValueError(
            "Canonical workbook contains no worksheets "
            "for visual planning."
        )

    all_ai_decisions = []
    total_batches = (len(source_visuals) + VISUAL_BATCH_SIZE - 1) // VISUAL_BATCH_SIZE

    for batch_number, visual_batch in enumerate(chunks(
        source_visuals,
        VISUAL_BATCH_SIZE,
    ), 1):
        LOGGER.info(
            "Visual AI batch progress workbook=%r batch=%d/%d size=%d",
            agent_input.get("workbook_name"), batch_number,
            total_batches, len(visual_batch),
        )
        try:
            decisions = run_visual_batch_resilient(
                agent_input.get("workbook_name"), visual_batch, model_call,
            )
        except Exception as error:
            if not _transient_provider_outage(error):
                raise
            LOGGER.warning(
                "Visual AI temporary outage workbook=%r batch=%d/%d; "
                "retaining %d worksheets as REVIEW_REQUIRED (no guessed visuals)",
                agent_input.get("workbook_name"), batch_number,
                total_batches, len(visual_batch),
            )
            decisions = _outage_visual_decisions(visual_batch)

        all_ai_decisions.extend(decisions)

    decision_lookup = {
        decision.get(
            "visual_key"
        ): decision
        for decision
        in all_ai_decisions
    }

    visual_plans = []

    for source_visual in source_visuals:
        visual_key = (
            source_visual.get(
                "visual_key"
            )
        )

        decision = (
            decision_lookup.get(
                visual_key
            )
        )

        if not decision:
            raise ValueError(
                "Missing Visual Agent decision for "
                f"{visual_key}."
            )

        visual_plans.append(
            assemble_visual_plan(
                source_visual,
                decision,
            )
        )

    validate_visual_coverage(
        source_visuals,
        visual_plans,
    )
    status_counts = {
        status: sum(plan.get("status") == status for plan in visual_plans)
        for status in ("PLANNED", "REVIEW_REQUIRED", "UNSUPPORTED")
    }
    LOGGER.info(
        "Visual AI plan coverage workbook=%r source=%d planned=%d review=%d unsupported=%d",
        agent_input.get("workbook_name"), len(source_visuals),
        status_counts["PLANNED"], status_counts["REVIEW_REQUIRED"],
        status_counts["UNSUPPORTED"],
    )

    dashboard_plans = [
        build_dashboard_plan(
            dashboard,
            visual_plans,
        )
        for dashboard
        in agent_input.get(
            "dashboards",
            [],
        )
    ]

    return {
        "workbook_name": (
            agent_input.get(
                "workbook_name"
            )
        ),
        "summary": (
            summarize_visual_plan(
                visual_plans,
                dashboard_plans,
            )
        ),
        "visuals": (
            visual_plans
        ),
        "dashboards": (
            dashboard_plans
        ),
    }


def plan_visuals_with_ai(
    canonical,
    model_plan,
    dax_plan,
    model_call,
):
    final_workbooks = []

    for model_workbook in model_plan.get(
        "workbooks",
        [],
    ):
        workbook_name = (
            model_workbook.get(
                "workbook_name"
            )
        )

        canonical_workbook = (
            find_workbook_by_name(
                canonical,
                workbook_name,
            )
        )

        if not canonical_workbook:
            raise ValueError(
                "Canonical workbook not found for "
                f"{workbook_name!r}."
            )

        dax_workbook = (
            find_workbook_by_name(
                dax_plan,
                workbook_name,
            )
        )

        if not dax_workbook:
            raise ValueError(
                "DAX plan workbook not found for "
                f"{workbook_name!r}."
            )

        final_workbooks.append(
            plan_workbook_visuals(
                canonical_workbook,
                model_workbook,
                dax_workbook,
                model_call,
            )
        )

    worksheet_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "worksheet_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    planned_visual_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "planned_visual_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    review_required_visual_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "review_required_visual_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    unsupported_visual_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "unsupported_visual_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    dashboard_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "dashboard_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    review_required_dashboard_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "review_required_dashboard_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    dashboard_layout_evidence_available_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "dashboard_layout_evidence_available_count",
            0,
        )
        for workbook
        in final_workbooks
    )

    return {
        "plan_type": (
            "power_bi_visual_migration_plan"
        ),
        "generation_status": (
            "PLANNING_COMPLETE"
        ),
        "planning_method": (
            "AI_VISUAL_REASONING_WITH_"
            "DETERMINISTIC_CANONICAL_BINDINGS"
        ),
        "strict_worksheet_coverage": True,
        "report_generated": False,
        "pbir_generated": False,
        "pbip_generated": False,
        "pbix_generated": False,
        "summary": {
            "worksheet_count": (
                worksheet_count
            ),
            "planned_visual_count": (
                planned_visual_count
            ),
            "review_required_visual_count": (
                review_required_visual_count
            ),
            "unsupported_visual_count": (
                unsupported_visual_count
            ),
            "dashboard_count": (
                dashboard_count
            ),
            "review_required_dashboard_count": (
                review_required_dashboard_count
            ),
            "dashboard_layout_evidence_available_count": (
                dashboard_layout_evidence_available_count
            ),
        },
        "workbooks": (
            final_workbooks
        ),
    }