"""Stage 9 - DAX agent.

Translates Tableau calculations into DAX candidates with AI, in dependency order, and
validates them deterministically. Uncertain translations stay REVIEW_REQUIRED.
"""

import json
import os
import re
import logging
import time
from collections import defaultdict, deque
from json_response import parse_json_response


DAX_BATCH_SIZE = 6
_LOG = logging.getLogger(__name__)


VALID_TRANSLATION_STATUSES = {
    "GENERATED",
    "REVIEW_REQUIRED",
    "UNSUPPORTED",
}

TABLEAU_ONLY_PATTERNS = (
    r"\[Parameters\]\.",
    r"\{\s*FIXED\b",
    r"\{\s*INCLUDE\b",
    r"\{\s*EXCLUDE\b",
    r"\bDATETRUNC\s*\(",
    r"\bDATEADD\s*\(\s*['\"]",
    r"\bWINDOW_[A-Z_]*\s*\(",
    r"\bLOOKUP\s*\(",
    r"\bRUNNING_[A-Z_]*\s*\(",
    r"\bPREVIOUS_VALUE\s*\(",
    r"\bINDEX\s*\(",
    r"\bSIZE\s*\(",
    r"\bSTR\s*\(",
    r"\bAVG\s*\(",
    r"\bCOUNTD\s*\(",
    r"\bATTR\s*\(",
    r"\bZN\s*\(",
    r"\bIFNULL\s*\(",
    r"\bISNULL\s*\(",
    r"\bIIF\s*\(",
    r"\bCASE\b",
)

TABLEAU_TABLE_CALC_PATTERNS = (
    r"\bRANK\s*\(",
    r"\bWINDOW_[A-Z_]*\s*\(",
    r"\bLOOKUP\s*\(",
    r"\bRUNNING_[A-Z_]*\s*\(",
    r"\bPREVIOUS_VALUE\s*\(",
    r"\bINDEX\s*\(",
    r"\bSIZE\s*\(",
)

TABLEAU_LOD_PATTERNS = (
    r"\{\s*FIXED\b",
    r"\{\s*INCLUDE\b",
    r"\{\s*EXCLUDE\b",
)


def find_workbook_by_name(
    document,
    workbook_name,
):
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

        if candidate == workbook_name:
            return workbook

    return {}


def chunks(items, size):
    """Split a sequence without silently accepting an invalid batch size."""
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValueError("DAX batch size must be a positive integer")
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _mask_dax_string_literals(expression):
    """Mask DAX double-quoted strings while retaining offsets for diagnostics.

    DAX doubles embedded quote characters. Table identifiers in single quotes
    are deliberately preserved because their references must be validated.
    """
    if not isinstance(expression, str):
        return ""
    output = list(expression)
    index = 0
    while index < len(expression):
        if expression[index] != '"':
            index += 1
            continue
        start = index
        index += 1
        while index < len(expression):
            if expression[index] == '"':
                if index + 1 < len(expression) and expression[index + 1] == '"':
                    index += 2
                    continue
                index += 1
                break
            index += 1
        for offset in range(start, index):
            output[offset] = ' '
    return ''.join(output)


def _collapse_nonliteral_whitespace(expression):
    """Normalize whitespace for comparison without rewriting string values."""
    if not isinstance(expression, str):
        return ""
    parts = []
    index = 0
    while index < len(expression):
        if expression[index] == '"':
            start = index
            index += 1
            while index < len(expression):
                if expression[index] == '"':
                    if index + 1 < len(expression) and expression[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            parts.append((True, expression[start:index]))
        else:
            start = index
            while index < len(expression) and expression[index] != '"':
                index += 1
            parts.append((False, expression[start:index]))
    return ''.join(piece if quoted else re.sub(r"\s+", " ", piece)
                   for quoted, piece in parts).strip()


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


def normalize_display_name(
    value,
    fallback,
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


def normalize_expression_text(value):
    return _collapse_nonliteral_whitespace(value)


def escape_dax_name(
    value,
):
    text = (
        ""
        if value is None
        else str(value)
    )

    return text.replace(
        "]",
        "]]",
    )


def quote_dax_table(
    value,
):
    text = (
        ""
        if value is None
        else str(value)
    )

    return (
        "'"
        + text.replace(
            "'",
            "''",
        )
        + "'"
    )


def quote_dax_string(
    value,
):
    text = (
        ""
        if value is None
        else str(value)
    )

    return (
        '"'
        + text.replace(
            '"',
            '""',
        )
        + '"'
    )


def build_column_reference(
    table_name,
    column_name,
):
    if not table_name or not column_name:
        return None

    return (
        f"{quote_dax_table(table_name)}"
        f"[{escape_dax_name(column_name)}]"
    )


def build_measure_reference(
    measure_name,
):
    if not measure_name:
        return None

    return (
        f"[{escape_dax_name(measure_name)}]"
    )


def build_calculation_reference(
    calculation_mapping,
    target_name,
):
    if not target_name:
        return None

    if (
        calculation_mapping.get(
            "target_object_type"
        )
        == "CALCULATED_COLUMN"
    ):
        return build_column_reference(
            calculation_mapping.get(
                "target_table"
            ),
            target_name,
        )

    return build_measure_reference(
        target_name
    )


def formula_matches_any(
    formula,
    patterns,
):
    text = _mask_dax_string_literals(formula)

    return any(
        re.search(
            pattern,
            text,
            flags=re.IGNORECASE,
        )
        for pattern
        in patterns
    )


def build_unique_target_names(
    calculation_mappings,
):
    used_names = set()
    result = {}

    for index, calculation in enumerate(
        calculation_mappings,
        start=1,
    ):
        key = (
            calculation.get(
                "source_data_source_id"
            ),
            calculation.get(
                "source_calculation_id"
            ),
        )

        base_name = normalize_display_name(
            (
                calculation.get(
                    "target_name"
                )
                or calculation.get(
                    "source_calculation_name"
                )
            ),
            f"Calculation_{index:03d}",
        )

        target_name = base_name
        suffix = 2

        while (
            target_name.casefold()
            in used_names
        ):
            target_name = (
                f"{base_name} ({suffix})"
            )

            suffix += 1

        used_names.add(
            target_name.casefold()
        )

        result[
            key
        ] = target_name

    return result


def build_canonical_calculation_lookup(
    canonical_workbook,
):
    return {
        (
            calculation.get(
                "source_id"
            ),
            calculation.get(
                "id"
            ),
        ): calculation

        for calculation
        in canonical_workbook.get(
            "calculations",
            [],
        )

        if calculation.get(
            "id"
        )
    }


def build_field_mapping_lookup(
    model_workbook,
):
    return {
        (
            mapping.get(
                "source_data_source_id"
            ),
            mapping.get(
                "source_field_id"
            ),
        ): mapping

        for mapping
        in model_workbook.get(
            "field_mappings",
            [],
        )

        if mapping.get(
            "source_field_id"
        )
    }


def build_parameter_mapping_lookup(
    model_workbook,
):
    return {
        mapping.get(
            "source_parameter_id"
        ): mapping

        for mapping
        in model_workbook.get(
            "parameter_mappings",
            [],
        )

        if mapping.get(
            "source_parameter_id"
        )
    }


def build_calculation_mapping_lookup(
    model_workbook,
):
    return {
        (
            mapping.get(
                "source_data_source_id"
            ),
            mapping.get(
                "source_calculation_id"
            ),
        ): mapping

        for mapping
        in model_workbook.get(
            "calculation_mappings",
            [],
        )

        if mapping.get(
            "source_calculation_id"
        )
    }


def build_allowed_column_references(
    model_workbook,
):
    allowed = set()

    for mapping in model_workbook.get(
        "field_mappings",
        [],
    ):
        table_name = mapping.get(
            "target_table"
        )

        column_name = mapping.get(
            "target_field_name"
        )

        if table_name and column_name:
            allowed.add(
                (
                    str(table_name),
                    str(column_name),
                )
            )

    for mapping in model_workbook.get(
        "parameter_mappings",
        [],
    ):
        table_name = mapping.get(
            "target_table"
        )

        column_name = mapping.get(
            "target_column"
        )

        if table_name and column_name:
            allowed.add(
                (
                    str(table_name),
                    str(column_name),
                )
            )

    return allowed


def build_allowed_table_names(
    model_workbook,
):
    allowed = set()

    for mapping in model_workbook.get(
        "tables",
        [],
    ):
        target_table = mapping.get(
            "target_table"
        )

        if target_table:
            allowed.add(
                str(
                    target_table
                )
            )

    for mapping in model_workbook.get(
        "parameter_mappings",
        [],
    ):
        target_table = mapping.get(
            "target_table"
        )

        if target_table:
            allowed.add(
                str(
                    target_table
                )
            )

    return allowed


def build_dependency_order(
    calculation_mappings,
):
    original_keys = []
    original_position = {}

    for index, calculation in enumerate(
        calculation_mappings
    ):
        key = (
            calculation.get(
                "source_data_source_id"
            ),
            calculation.get(
                "source_calculation_id"
            ),
        )

        original_keys.append(
            key
        )

        original_position[
            key
        ] = index

    node_set = set(
        original_keys
    )

    indegree = {
        key: 0
        for key
        in original_keys
    }

    dependents = defaultdict(
        list
    )

    missing_dependencies = defaultdict(
        list
    )

    for calculation in calculation_mappings:
        current_key = (
            calculation.get(
                "source_data_source_id"
            ),
            calculation.get(
                "source_calculation_id"
            ),
        )

        seen = set()

        for dependency in calculation.get(
            "dependencies",
            [],
        ):
            dependency_key = (
                dependency.get(
                    "source_id"
                ),
                dependency.get(
                    "id"
                ),
            )

            if dependency_key in seen:
                continue

            seen.add(
                dependency_key
            )

            if dependency_key not in node_set:
                missing_dependencies[
                    current_key
                ].append(
                    dependency_key
                )

                continue

            indegree[
                current_key
            ] += 1

            dependents[
                dependency_key
            ].append(
                current_key
            )

    ready = deque(
        sorted(
            [
                key
                for key, degree
                in indegree.items()
                if degree == 0
            ],
            key=lambda key: (
                original_position[
                    key
                ]
            ),
        )
    )

    ordered = []

    while ready:
        key = ready.popleft()

        ordered.append(
            key
        )

        newly_ready = []

        for dependent_key in dependents.get(
            key,
            [],
        ):
            indegree[
                dependent_key
            ] -= 1

            if (
                indegree[
                    dependent_key
                ]
                == 0
            ):
                newly_ready.append(
                    dependent_key
                )

        for dependent_key in sorted(
            newly_ready,
            key=lambda item: (
                original_position[
                    item
                ]
            ),
        ):
            ready.append(
                dependent_key
            )

    cycle_keys = {
        key
        for key, degree
        in indegree.items()
        if degree > 0
    }

    if cycle_keys:
        ordered.extend(
            sorted(
                cycle_keys,
                key=lambda key: (
                    original_position[
                        key
                    ]
                ),
            )
        )

    return (
        ordered,
        cycle_keys,
        dict(
            missing_dependencies
        ),
    )


def build_parameter_context(
    parameter_mapping,
):
    target_table = parameter_mapping.get(
        "target_table"
    )

    target_column = parameter_mapping.get(
        "target_column"
    )

    binding_status = parameter_mapping.get(
        "target_binding_status"
    )

    target_reference = (
        build_column_reference(
            target_table,
            target_column,
        )
    )

    default_value = parameter_mapping.get(
        "default_value"
    )

    if isinstance(
        default_value,
        str,
    ):
        default_dax = (
            quote_dax_string(
                default_value
            )
        )

    elif default_value is None:
        default_dax = "BLANK()"

    elif isinstance(
        default_value,
        bool,
    ):
        default_dax = (
            "TRUE()"
            if default_value
            else "FALSE()"
        )

    else:
        default_dax = str(
            default_value
        )

    selected_value_expression = None

    if (
        target_reference
        and binding_status
        == "PLANNED"
    ):
        selected_value_expression = (
            "SELECTEDVALUE("
            f"{target_reference}, "
            f"{default_dax}"
            ")"
        )

    return {
        "source_parameter_id": (
            parameter_mapping.get(
                "source_parameter_id"
            )
        ),
        "source_parameter_name": (
            parameter_mapping.get(
                "source_parameter_name"
            )
        ),
        "target_strategy": (
            parameter_mapping.get(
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
            target_reference
        ),
        "target_binding_status": (
            binding_status
        ),
        "default_value": (
            default_value
        ),
        "allowed_values": (
            parameter_mapping.get(
                "allowed_values",
                [],
            )
        ),
        "range": (
            parameter_mapping.get(
                "range"
            )
        ),
        "selected_value_expression": (
            selected_value_expression
        ),
    }


def build_translation_input(
    canonical_workbook,
    model_workbook,
):
    canonical_lookup = (
        build_canonical_calculation_lookup(
            canonical_workbook
        )
    )

    field_lookup = (
        build_field_mapping_lookup(
            model_workbook
        )
    )

    parameter_lookup = (
        build_parameter_mapping_lookup(
            model_workbook
        )
    )

    calculation_mappings = (
        model_workbook.get(
            "calculation_mappings",
            [],
        )
    )

    calculation_lookup = (
        build_calculation_mapping_lookup(
            model_workbook
        )
    )

    target_names = (
        build_unique_target_names(
            calculation_mappings
        )
    )

    (
        dependency_order,
        cycle_keys,
        missing_dependencies,
    ) = build_dependency_order(
        calculation_mappings
    )

    calculation_keys = {
        key: f"D{index:03d}"

        for index, key
        in enumerate(
            dependency_order,
            start=1,
        )
    }

    calculations = []

    for order_index, key in enumerate(
        dependency_order,
        start=1,
    ):
        mapping = (
            calculation_lookup.get(
                key,
                {},
            )
        )

        canonical_calculation = (
            canonical_lookup.get(
                key,
                {},
            )
        )

        source_formula = (
            canonical_calculation.get(
                "formula"
            )
        )

        referenced_fields = []

        for field in mapping.get(
            "referenced_fields",
            [],
        ):
            field_key = (
                field.get(
                    "source_id"
                ),
                field.get(
                    "id"
                ),
            )

            target_mapping = (
                field_lookup.get(
                    field_key,
                    {},
                )
            )

            target_table = (
                target_mapping.get(
                    "target_table"
                )
            )

            target_column = (
                target_mapping.get(
                    "target_field_name"
                )
            )

            referenced_fields.append(
                {
                    "source_id": (
                        field.get(
                            "source_id"
                        )
                    ),
                    "source_field_id": (
                        field.get(
                            "id"
                        )
                    ),
                    "source_field_name": (
                        field.get(
                            "name"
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
                        target_mapping.get(
                            "status"
                        )
                    ),
                }
            )

        referenced_parameters = []

        for parameter in mapping.get(
            "referenced_parameters",
            [],
        ):
            parameter_mapping = (
                parameter_lookup.get(
                    parameter.get(
                        "id"
                    ),
                    {},
                )
            )

            if parameter_mapping:
                referenced_parameters.append(
                    build_parameter_context(
                        parameter_mapping
                    )
                )

            else:
                referenced_parameters.append(
                    {
                        "source_parameter_id": (
                            parameter.get(
                                "id"
                            )
                        ),
                        "source_parameter_name": (
                            parameter.get(
                                "name"
                            )
                        ),
                        "target_strategy": None,
                        "target_table": None,
                        "target_column": None,
                        "target_reference": None,
                        "target_binding_status": (
                            "NOT_FOUND"
                        ),
                        "default_value": None,
                        "allowed_values": [],
                        "range": None,
                        "selected_value_expression": None,
                    }
                )

        dependencies = []

        for dependency in mapping.get(
            "dependencies",
            [],
        ):
            dependency_key = (
                dependency.get(
                    "source_id"
                ),
                dependency.get(
                    "id"
                ),
            )

            dependency_mapping = (
                calculation_lookup.get(
                    dependency_key,
                    {},
                )
            )

            target_name = (
                target_names.get(
                    dependency_key
                )
            )

            dependencies.append(
                {
                    "source_id": (
                        dependency.get(
                            "source_id"
                        )
                    ),
                    "source_calculation_id": (
                        dependency.get(
                            "id"
                        )
                    ),
                    "source_calculation_name": (
                        dependency.get(
                            "name"
                        )
                    ),
                    "target_name": (
                        target_name
                    ),
                    "target_reference": (
                        build_calculation_reference(
                            dependency_mapping,
                            target_name,
                        )
                    ),
                    "upstream_target_object_type": (
                        dependency_mapping.get(
                            "target_object_type"
                        )
                    ),
                    "upstream_status": (
                        dependency_mapping.get(
                            "status"
                        )
                    ),
                }
            )

        semantic_review_reasons = []

        if not source_formula:
            semantic_review_reasons.append(
                "SOURCE_FORMULA_MISSING"
            )

        if key in cycle_keys:
            semantic_review_reasons.append(
                "CALCULATION_DEPENDENCY_CYCLE"
            )

        if missing_dependencies.get(
            key
        ):
            semantic_review_reasons.append(
                "DEPENDENCY_NOT_FOUND_IN_MODEL_PLAN"
            )

        if (
            mapping.get(
                "status"
            )
            == "REVIEW_REQUIRED"
        ):
            semantic_review_reasons.append(
                "UPSTREAM_MODEL_PLAN_REVIEW_REQUIRED"
            )

        if (
            mapping.get(
                "status"
            )
            == "UNSUPPORTED"
        ):
            semantic_review_reasons.append(
                "UPSTREAM_MODEL_PLAN_UNSUPPORTED"
            )

        if (
            mapping.get(
                "target_object_type"
            )
            == "REVIEW_REQUIRED"
        ):
            semantic_review_reasons.append(
                "TARGET_OBJECT_TYPE_REVIEW_REQUIRED"
            )

        if (
            mapping.get(
                "target_object_type"
            )
            == "PARAMETER_DEPENDENT"
        ):
            semantic_review_reasons.append(
                "PARAMETER_DEPENDENT_IMPLEMENTATION"
            )

        if any(
            dependency.get(
                "upstream_status"
            )
            != "PLANNED"

            for dependency
            in dependencies
        ):
            semantic_review_reasons.append(
                "UPSTREAM_DEPENDENCY_REVIEW_REQUIRED"
            )

        if formula_matches_any(
            source_formula,
            TABLEAU_LOD_PATTERNS,
        ):
            semantic_review_reasons.append(
                "TABLEAU_LOD_FILTER_CONTEXT"
            )

        if formula_matches_any(
            source_formula,
            TABLEAU_TABLE_CALC_PATTERNS,
        ):
            semantic_review_reasons.append(
                "TABLEAU_TABLE_CALCULATION_CONTEXT"
            )

        if any(
            parameter.get(
                "target_binding_status"
            )
            != "PLANNED"

            for parameter
            in referenced_parameters
        ):
            semantic_review_reasons.append(
                "PARAMETER_BINDING_NOT_PLANNED"
            )

        calculations.append(
            {
                "calculation_key": (
                    calculation_keys[
                        key
                    ]
                ),
                "translation_order": (
                    order_index
                ),
                "source_data_source_id": (
                    key[0]
                ),
                "source_calculation_id": (
                    key[1]
                ),
                "source_calculation_name": (
                    mapping.get(
                        "source_calculation_name"
                    )
                    or canonical_calculation.get(
                        "name"
                    )
                ),
                "source_formula": (
                    source_formula
                ),
                "datatype": (
                    canonical_calculation.get(
                        "datatype"
                    )
                ),
                "role": (
                    canonical_calculation.get(
                        "role"
                    )
                ),
                "planned_target_object_type": (
                    mapping.get(
                        "target_object_type"
                    )
                ),
                "planned_status": (
                    mapping.get(
                        "status"
                    )
                ),
                "target_name": (
                    target_names.get(
                        key
                    )
                ),
                "target_reference": (
                    build_calculation_reference(
                        mapping,
                        target_names.get(
                            key
                        ),
                    )
                ),
                "target_table": (
                    mapping.get(
                        "target_table"
                    )
                ),
                "dependencies": (
                    dependencies
                ),
                "referenced_fields": (
                    referenced_fields
                ),
                "referenced_parameters": (
                    referenced_parameters
                ),
                "referenced_source_tables": (
                    mapping.get(
                        "referenced_source_tables",
                        [],
                    )
                ),
                "semantic_review_reasons": (
                    list(
                        dict.fromkeys(
                            semantic_review_reasons
                        )
                    )
                ),
                "calculation_class": canonical_calculation.get("calculation_class"),
                "bin_size": canonical_calculation.get("bin_size"),
                "bin_peg": canonical_calculation.get("bin_peg"),
                "bin_decimals": canonical_calculation.get("bin_decimals"),
                "missing_dependencies": [
                    {
                        "source_id": (
                            item[0]
                        ),
                        "source_calculation_id": (
                            item[1]
                        ),
                    }

                    for item
                    in missing_dependencies.get(
                        key,
                        [],
                    )
                ],
            }
        )

    parameters = [
        build_parameter_context(
            parameter
        )

        for parameter
        in model_workbook.get(
            "parameter_mappings",
            [],
        )
    ]

    allowed_column_references = (
        build_allowed_column_references(
            model_workbook
        )
    )

    for key, target_name in target_names.items():
        mapping = calculation_lookup.get(
            key,
            {},
        )

        if (
            mapping.get(
                "target_object_type"
            )
            == "CALCULATED_COLUMN"
            and mapping.get(
                "target_table"
            )
            and target_name
        ):
            allowed_column_references.add(
                (
                    str(
                        mapping.get(
                            "target_table"
                        )
                    ),
                    str(
                        target_name
                    ),
                )
            )

    return {
        "workbook_name": (
            model_workbook.get(
                "workbook_name"
            )
        ),
        "calculations": (
            calculations
        ),
        "parameters": (
            parameters
        ),
        "allowed_column_references": (
            allowed_column_references
        ),
        "allowed_table_names": (
            build_allowed_table_names(
                model_workbook
            )
        ),
        "cycle_detected": (
            bool(
                cycle_keys
            )
        ),
        "cycle_keys": [
            {
                "source_data_source_id": (
                    key[0]
                ),
                "source_calculation_id": (
                    key[1]
                ),
            }

            for key in sorted(
                cycle_keys,
                key=lambda item: (
                    str(
                        item[0]
                    ),
                    str(
                        item[1]
                    ),
                ),
            )
        ],
    }


def build_dax_system_prompt():
    """The DAX system prompt.  Worked examples from the pattern library are appended only when
    TABLEAU_MIGRATION_PROMPT_EXAMPLES=1, so the default prompt is unchanged."""

    base = _build_dax_system_prompt_base()
    if os.environ.get("TABLEAU_MIGRATION_PROMPT_EXAMPLES", "").strip() == "1":
        from pattern_library import render_examples

        return base + "\n\nWorked examples (Tableau form, then DAX form):\n\n" + render_examples() + __import__("agent_examples").few_shot_guidance("dax")
    from agent_examples import few_shot_guidance
    return base + few_shot_guidance("dax")


def _build_dax_system_prompt_base():
    return """
You are a Tableau-to-Power-BI DAX Translation Agent.

Translate supplied Tableau calculations into Power BI DAX using
only the target objects and bindings supplied in the request.

Rules:

1. Return one result for every calculation_key.

2. Return each calculation_key exactly as supplied.

3. Do not invent tables, columns, parameters, calculations,
   relationships, or target names.

4. Use supplied target_reference values for physical fields.

5. Use supplied target_reference values for dependent calculations.

6. Use supplied selected_value_expression values for parameters.

7. Return a DAX expression only, not "Measure Name = expression".

8. Do not return markdown or code fences.

9. Do not leave Tableau syntax inside DAX.

10. Preserve arithmetic operand order exactly.

11. Preserve subtraction direction exactly.

12. Preserve numerator and denominator meaning exactly.

13. Preserve CASE / WHEN branch-to-result mapping exactly.

14. Never substitute one supplied dependency for another.

15. Use GENERATED only when translation is safe from supplied evidence.

16. Use REVIEW_REQUIRED when a useful candidate exists but exact Tableau
    semantics depend on context not proven by supplied evidence.

17. REVIEW_REQUIRED may use dax_expression null when no safe candidate exists.

18. Use UNSUPPORTED only when the calculation cannot be represented
    meaningfully with the available target model.

19. FIXED, INCLUDE, and EXCLUDE LOD expressions require careful
    filter-context reasoning.

20. Tableau table calculations such as RANK, WINDOW functions, LOOKUP,
    RUNNING functions, INDEX, and SIZE normally require review because
    partitioning and ordering depend on report context.

21. Parameter-dependent calculations may use disconnected parameter
    tables and SELECTEDVALUE only when the supplied binding is PLANNED.

22. Prefer DIVIDE when denominator safety matters.

23. Preserve source result type and business meaning where possible.

24. If Tableau formats a numeric result as text, preserve text-output
    behavior unless the supplied plan explicitly says otherwise.

25. If source_formula is null or empty, do not invent logic.
    Return REVIEW_REQUIRED with dax_expression null.

26. Never translate a row-level Tableau IF returning a dimension/ID
    into a DAX measure using SELECTEDVALUE of that ID: multi-row contexts
    will go blank. Keep the row-level expression for calculated-column review
    and translate its enclosing COUNTD/SUM only when source aggregation and
    physical-column bindings prove equivalence. Never invent a COUNTD for a
    row-level conditional without an aggregate consumer.

27. Return JSON only.

Allowed statuses:

GENERATED
REVIEW_REQUIRED
UNSUPPORTED

Keep rationale concise.
""".strip()


def build_dax_batch_prompt(
    workbook_input,
    calculation_batch,
    retry_message=None,
):
    compact_calculations = []

    for calculation in calculation_batch:
        compact_calculations.append(
            {
                "calculation_key": (
                    calculation.get(
                        "calculation_key"
                    )
                ),
                "source_name": (
                    calculation.get(
                        "source_calculation_name"
                    )
                ),
                "target_name": (
                    calculation.get(
                        "target_name"
                    )
                ),
                "source_formula": (
                    calculation.get(
                        "source_formula"
                    )
                ),
                "datatype": (
                    calculation.get(
                        "datatype"
                    )
                ),
                "role": (
                    calculation.get(
                        "role"
                    )
                ),
                "planned_target_object_type": (
                    calculation.get(
                        "planned_target_object_type"
                    )
                ),
                "planned_status": (
                    calculation.get(
                        "planned_status"
                    )
                ),
                "dependencies": [
                    {
                        "source_calculation_id": (
                            dependency.get(
                                "source_calculation_id"
                            )
                        ),
                        "source_name": (
                            dependency.get(
                                "source_calculation_name"
                            )
                        ),
                        "target_name": (
                            dependency.get(
                                "target_name"
                            )
                        ),
                        "target_reference": (
                            dependency.get(
                                "target_reference"
                            )
                        ),
                        "upstream_status": (
                            dependency.get(
                                "upstream_status"
                            )
                        ),
                    }

                    for dependency
                    in calculation.get(
                        "dependencies",
                        [],
                    )
                ],
                "fields": [
                    {
                        "source_field_id": (
                            field.get(
                                "source_field_id"
                            )
                        ),
                        "source_field_name": (
                            field.get(
                                "source_field_name"
                            )
                        ),
                        "target_reference": (
                            field.get(
                                "target_reference"
                            )
                        ),
                        "mapping_status": (
                            field.get(
                                "mapping_status"
                            )
                        ),
                    }

                    for field
                    in calculation.get(
                        "referenced_fields",
                        [],
                    )
                ],
                "parameters": [
                    {
                        "source_parameter_id": (
                            parameter.get(
                                "source_parameter_id"
                            )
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
                        "target_reference": (
                            parameter.get(
                                "target_reference"
                            )
                        ),
                        "selected_value_expression": (
                            parameter.get(
                                "selected_value_expression"
                            )
                        ),
                        "binding_status": (
                            parameter.get(
                                "target_binding_status"
                            )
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
                        "range": (
                            parameter.get(
                                "range"
                            )
                        ),
                    }

                    for parameter
                    in calculation.get(
                        "referenced_parameters",
                        [],
                    )
                ],
                "semantic_review_reasons": (
                    calculation.get(
                        "semantic_review_reasons",
                        [],
                    )
                ),
            }
        )

    payload = {
        "workbook_name": (
            workbook_input.get(
                "workbook_name"
            )
        ),
        "calculations": (
            compact_calculations
        ),
    }

    compact_payload = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    retry_text = ""

    if retry_message:
        retry_text = (
            "\nIMPORTANT: The previous candidate output failed "
            "deterministic validation.\n"
            f"{retry_message}\n"
            "Correct the semantic errors. Preserve source operand "
            "order, dependency identity, and CASE branch mapping. "
            "If a safe candidate cannot be produced, return "
            "REVIEW_REQUIRED with dax_expression null.\n"
        )

    from agent_examples import select_batch_examples
    selected_examples = select_batch_examples("dax", calculation_batch)

    return (
        "Translate every supplied Tableau calculation into DAX.\n\n"

        "Use only supplied target references.\n"
        "Do not invent model objects.\n"
        "Preserve arithmetic direction and CASE branch mappings.\n"
        "Return expression only, not a measure assignment.\n"
        "Do not omit any calculation_key.\n"
        "Do not add calculation keys that were not supplied.\n"

        f"{retry_text}\n"

        "Return only JSON using this structure:\n"

        "{"
        '"translations":['
        "{"
        '"calculation_key":"D001",'
        '"status":"GENERATED",'
        '"dax_expression":"SUM(\'Orders\'[Sales])",'
        '"rationale":"..."'
        "}"
        "]"
        "}\n\n"

        f"{selected_examples}\n"
        "Input:\n"
        f"{compact_payload}"
    )


def parse_dax_batch_response(
    response_text,
    calculation_batch,
):
    result = clean_json_response(
        response_text,
        "DAX Translation Agent",
    )

    if not isinstance(
        result,
        dict,
    ):
        raise ValueError(
            "DAX response must be a JSON object."
        )

    translations = result.get(
        "translations"
    )

    if not isinstance(
        translations,
        list,
    ):
        raise ValueError(
            "DAX response must contain "
            "a translations list."
        )

    expected_keys = {
        calculation.get(
            "calculation_key"
        )

        for calculation
        in calculation_batch
    }

    returned_keys = []

    for translation in translations:
        if not isinstance(
            translation,
            dict,
        ):
            raise ValueError(
                "Each DAX translation must be an object."
            )

        required = {
            "calculation_key",
            "status",
            "dax_expression",
            "rationale",
        }

        missing = (
            required
            - set(
                translation.keys()
            )
        )

        if missing:
            raise ValueError(
                "DAX translation is missing: "
                + ", ".join(
                    sorted(
                        missing
                    )
                )
            )

        calculation_key = (
            translation.get(
                "calculation_key"
            )
        )

        returned_keys.append(
            calculation_key
        )

        status = translation.get(
            "status"
        )

        if (
            status
            not in VALID_TRANSLATION_STATUSES
        ):
            raise ValueError(
                "Invalid DAX translation status: "
                f"{status}"
            )

        dax_expression = (
            translation.get(
                "dax_expression"
            )
        )

        if (
            dax_expression is not None
            and not isinstance(
                dax_expression,
                str,
            )
        ):
            raise ValueError(
                "dax_expression must be a string or null."
            )

        if (
            status == "GENERATED"
            and (
                not isinstance(
                    dax_expression,
                    str,
                )
                or not dax_expression.strip()
            )
        ):
            raise ValueError(
                "GENERATED DAX must contain "
                "a non-empty expression."
            )

        if not isinstance(
            translation.get(
                "rationale"
            ),
            str,
        ):
            raise ValueError(
                "DAX translation rationale "
                "must be a string."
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
            "DAX batch coverage mismatch. "
            f"Missing={sorted(missing_keys)}, "
            f"Extra={sorted(extra_keys)}"
        )

    return translations


def unescape_dax_table_name(
    value,
):
    return value.replace(
        "''",
        "'",
    )


def unescape_dax_bracket_name(
    value,
):
    return value.replace(
        "]]",
        "]",
    )


def extract_qualified_column_references(
    dax_expression,
):
    if not dax_expression:
        return []

    pattern = re.compile(
        r"'((?:''|[^'])+)'\["
        r"((?:\]\]|[^\]])+)"
        r"\]"
    )

    return [
        (
            unescape_dax_table_name(
                table_name
            ),
            unescape_dax_bracket_name(
                column_name
            ),
        )

        for table_name, column_name
        in pattern.findall(
            _mask_dax_string_literals(dax_expression)
        )
    ]


def extract_quoted_table_names(
    dax_expression,
):
    if not dax_expression:
        return []

    pattern = re.compile(
        r"'((?:''|[^'])+)'"
    )

    return [
        unescape_dax_table_name(
            table_name
        )

        for table_name
        in pattern.findall(
            _mask_dax_string_literals(dax_expression)
        )
    ]


def validate_dax_expression(
    dax_expression,
    calculation,
    workbook_input,
):
    issues = []

    if (
        not isinstance(
            dax_expression,
            str,
        )
        or not dax_expression.strip()
    ):
        return {
            "status": "NOT_APPLICABLE",
            "issues": [],
        }

    text = dax_expression.strip()

    if "```" in text:
        issues.append(
            "MARKDOWN_FENCE_PRESENT"
        )

    if formula_matches_any(
        text,
        TABLEAU_ONLY_PATTERNS,
    ):
        issues.append(
            "TABLEAU_SYNTAX_REMAINS"
        )

    source_calculation_id = (
        calculation.get(
            "source_calculation_id"
        )
    )

    if (
        source_calculation_id
        and source_calculation_id
        in text
    ):
        issues.append(
            "RAW_SOURCE_CALCULATION_ID_REMAINS"
        )

    for dependency in calculation.get(
        "dependencies",
        [],
    ):
        dependency_id = (
            dependency.get(
                "source_calculation_id"
            )
        )

        if (
            dependency_id
            and dependency_id
            in text
        ):
            issues.append(
                "RAW_DEPENDENCY_ID_REMAINS"
            )

            break

    for parameter in calculation.get(
        "referenced_parameters",
        [],
    ):
        parameter_id = (
            parameter.get(
                "source_parameter_id"
            )
        )

        if (
            parameter_id
            and parameter_id
            in text
        ):
            issues.append(
                "RAW_PARAMETER_ID_REMAINS"
            )

            break

    allowed_tables = (
        workbook_input.get(
            "allowed_table_names",
            set(),
        )
    )

    for table_name in (
        extract_quoted_table_names(
            text
        )
    ):
        if (
            table_name
            not in allowed_tables
        ):
            issues.append(
                "UNKNOWN_TARGET_TABLE_REFERENCE:"
                f"{table_name}"
            )

    allowed_columns = (
        workbook_input.get(
            "allowed_column_references",
            set(),
        )
    )

    for (
        table_name,
        column_name,
    ) in extract_qualified_column_references(
        text
    ):
        if (
            (
                table_name,
                column_name,
            )
            not in allowed_columns
        ):
            issues.append(
                "UNKNOWN_TARGET_COLUMN_REFERENCE:"
                f"{table_name}[{column_name}]"
            )

    return {
        "status": (
            "PASS"
            if not issues
            else "FAIL"
        ),
        "issues": (
            list(
                dict.fromkeys(
                    issues
                )
            )
        ),
    }


def replace_references_with_tokens(
    text,
    replacements,
):
    result = text or ""

    ordered_replacements = sorted(
        replacements,
        key=lambda item: (
            len(
                item[0] or ""
            )
        ),
        reverse=True,
    )

    for source_reference, token in ordered_replacements:
        if not source_reference:
            continue

        result = result.replace(
            source_reference,
            token,
        )

    return result


def build_dependency_tokens(
    calculation,
):
    result = []

    for index, dependency in enumerate(
        calculation.get(
            "dependencies",
            [],
        ),
        start=1,
    ):
        token = (
            f"__DEP_{index}__"
        )

        result.append(
            {
                "token": token,
                "source_reference": (
                    dependency.get(
                        "source_calculation_id"
                    )
                ),
                "target_reference": (
                    dependency.get(
                        "target_reference"
                    )
                ),
            }
        )

    return result


def extract_ratio_signature(
    expression,
):
    if not expression:
        return None

    normalized = normalize_expression_text(
        expression
    )

    normalized = re.sub(
        r"\b(?:SUM|AVG|MIN|MAX|COUNT)\s*\(\s*"
        r"(__DEP_\d+__)\s*\)",
        r"\1",
        normalized,
        flags=re.IGNORECASE,
    )

    divide_match = re.search(
        r"\bDIVIDE\s*\(\s*"
        r"(__DEP_\d+__)\s*-\s*(__DEP_\d+__)"
        r"\s*,\s*(__DEP_\d+__)\s*\)",
        normalized,
        flags=re.IGNORECASE,
    )

    if divide_match:
        return (
            divide_match.group(1),
            divide_match.group(2),
            divide_match.group(3),
        )

    slash_match = re.search(
        r"\(\s*"
        r"(__DEP_\d+__)\s*-\s*(__DEP_\d+__)"
        r"\s*\)\s*/\s*(__DEP_\d+__)",
        normalized,
        flags=re.IGNORECASE,
    )

    if slash_match:
        return (
            slash_match.group(1),
            slash_match.group(2),
            slash_match.group(3),
        )

    return None


def audit_dependency_arithmetic(
    calculation,
    dax_expression,
):
    issues = []

    dependency_tokens = (
        build_dependency_tokens(
            calculation
        )
    )

    if len(
        dependency_tokens
    ) < 2:
        return issues

    source_replacements = [
        (
            item.get(
                "source_reference"
            ),
            item.get(
                "token"
            ),
        )

        for item
        in dependency_tokens
    ]

    target_replacements = [
        (
            item.get(
                "target_reference"
            ),
            item.get(
                "token"
            ),
        )

        for item
        in dependency_tokens
    ]

    source_tokenized = (
        replace_references_with_tokens(
            calculation.get(
                "source_formula"
            ),
            source_replacements,
        )
    )

    target_tokenized = (
        replace_references_with_tokens(
            dax_expression,
            target_replacements,
        )
    )

    source_signature = (
        extract_ratio_signature(
            source_tokenized
        )
    )

    if source_signature is None:
        return issues

    target_signature = (
        extract_ratio_signature(
            target_tokenized
        )
    )

    if target_signature is None:
        issues.append(
            "SOURCE_DEPENDENCY_ARITHMETIC_NOT_PRESERVED"
        )

        return issues

    if (
        target_signature
        != source_signature
    ):
        issues.append(
            "SEMANTIC_OPERAND_ORDER_MISMATCH"
        )

    return issues


def strip_string_literal(
    value,
):
    text = (
        value or ""
    ).strip()

    if (
        len(text) >= 2
        and (
            (
                text.startswith(
                    "'"
                )
                and text.endswith(
                    "'"
                )
            )
            or (
                text.startswith(
                    '"'
                )
                and text.endswith(
                    '"'
                )
            )
        )
    ):
        return text[1:-1]

    return text


def parse_tableau_case_dependency_mapping(
    calculation,
):
    formula = calculation.get(
        "source_formula"
    )

    if not isinstance(
        formula,
        str,
    ):
        return {
            "branches": {},
            "else_target": None,
        }

    if not re.search(
        r"\bCASE\b",
        formula,
        flags=re.IGNORECASE,
    ):
        return {
            "branches": {},
            "else_target": None,
        }

    dependency_lookup = {
        dependency.get(
            "source_calculation_id"
        ): dependency.get(
            "target_reference"
        )

        for dependency
        in calculation.get(
            "dependencies",
            [],
        )

        if (
            dependency.get(
                "source_calculation_id"
            )
            and dependency.get(
                "target_reference"
            )
        )
    }

    branches = {}

    branch_pattern = re.compile(
        r"\bWHEN\s+"
        r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\")"
        r"\s+THEN\s+"
        r"(.*?)"
        r"(?=\bWHEN\b|\bELSE\b|\bEND\b)",
        flags=(
            re.IGNORECASE
            | re.DOTALL
        ),
    )

    for match in branch_pattern.finditer(
        formula
    ):
        label = strip_string_literal(
            match.group(1)
        )

        expression = (
            match.group(2).strip()
        )

        target_reference = (
            dependency_lookup.get(
                expression
            )
        )

        if target_reference:
            branches[
                label
            ] = target_reference

    else_target = None

    else_match = re.search(
        r"\bELSE\s+"
        r"(.*?)"
        r"(?=\bEND\b)",
        formula,
        flags=(
            re.IGNORECASE
            | re.DOTALL
        ),
    )

    if else_match:
        expression = (
            else_match.group(1).strip()
        )

        else_target = (
            dependency_lookup.get(
                expression
            )
        )

    return {
        "branches": branches,
        "else_target": else_target,
    }


def find_function_body(
    expression,
    function_name,
):
    if not isinstance(
        expression,
        str,
    ):
        return None

    match = re.search(
        rf"\b{re.escape(function_name)}\s*\(",
        expression,
        flags=re.IGNORECASE,
    )

    if not match:
        return None

    open_index = (
        expression.find(
            "(",
            match.start(),
        )
    )

    if open_index < 0:
        return None

    depth = 0
    in_string = False
    index = open_index

    while index < len(
        expression
    ):
        character = (
            expression[index]
        )

        if character == '"':
            if in_string:
                if (
                    index + 1
                    < len(expression)
                    and expression[
                        index + 1
                    ]
                    == '"'
                ):
                    index += 2
                    continue

                in_string = False

            else:
                in_string = True

        elif not in_string:
            if character == "(":
                depth += 1

            elif character == ")":
                depth -= 1

                if depth == 0:
                    return expression[
                        open_index + 1:index
                    ]

        index += 1

    return None


def split_top_level_arguments(
    expression,
):
    if not isinstance(
        expression,
        str,
    ):
        return []

    arguments = []
    current = []
    depth = 0
    in_string = False
    index = 0

    while index < len(
        expression
    ):
        character = (
            expression[index]
        )

        if character == '"':
            current.append(
                character
            )

            if in_string:
                if (
                    index + 1
                    < len(expression)
                    and expression[
                        index + 1
                    ]
                    == '"'
                ):
                    current.append(
                        expression[
                            index + 1
                        ]
                    )

                    index += 2
                    continue

                in_string = False

            else:
                in_string = True

        elif not in_string:
            if character == "(":
                depth += 1

                current.append(
                    character
                )

            elif character == ")":
                depth -= 1

                current.append(
                    character
                )

            elif (
                character == ","
                and depth == 0
            ):
                arguments.append(
                    "".join(
                        current
                    ).strip()
                )

                current = []

            else:
                current.append(
                    character
                )

        else:
            current.append(
                character
            )

        index += 1

    if current:
        arguments.append(
            "".join(
                current
            ).strip()
        )

    return arguments


def parse_dax_switch(
    dax_expression,
):
    body = find_function_body(
        dax_expression,
        "SWITCH",
    )

    if body is None:
        return None

    arguments = (
        split_top_level_arguments(
            body
        )
    )

    if len(
        arguments
    ) < 3:
        return None

    remaining = (
        arguments[1:]
    )

    branches = {}
    else_expression = None

    pair_limit = len(
        remaining
    )

    if (
        len(
            remaining
        )
        % 2
        == 1
    ):
        else_expression = (
            remaining[-1]
        )

        pair_limit -= 1

    for index in range(
        0,
        pair_limit,
        2,
    ):
        label = strip_string_literal(
            remaining[
                index
            ]
        )

        result = (
            remaining[
                index + 1
            ]
        )

        branches[
            label
        ] = result

    return {
        "selector": (
            arguments[0]
        ),
        "branches": (
            branches
        ),
        "else_expression": (
            else_expression
        ),
    }


def audit_case_switch_mapping(
    calculation,
    dax_expression,
):
    issues = []

    expected = (
        parse_tableau_case_dependency_mapping(
            calculation
        )
    )

    expected_branches = (
        expected.get(
            "branches",
            {},
        )
    )

    expected_else = (
        expected.get(
            "else_target"
        )
    )

    if (
        not expected_branches
        and not expected_else
    ):
        return issues

    actual = (
        parse_dax_switch(
            dax_expression
        )
    )

    if actual is None:
        issues.append(
            "TABLEAU_CASE_NOT_PRESERVED_AS_SWITCH"
        )

        return issues

    actual_branches = (
        actual.get(
            "branches",
            {},
        )
    )

    for (
        label,
        expected_reference,
    ) in expected_branches.items():
        actual_expression = (
            actual_branches.get(
                label
            )
        )

        if actual_expression is None:
            issues.append(
                "CASE_BRANCH_MISSING:"
                f"{label}"
            )

            continue

        if (
            expected_reference
            not in actual_expression
        ):
            issues.append(
                "CASE_BRANCH_MAPPING_MISMATCH:"
                f"{label}"
            )

    if expected_else:
        actual_else = (
            actual.get(
                "else_expression"
            )
        )

        if (
            not actual_else
            or expected_else
            not in actual_else
        ):
            issues.append(
                "CASE_ELSE_MAPPING_MISMATCH"
            )

    return issues


def audit_required_reference_coverage(
    calculation,
    dax_expression,
):
    issues = []

    source_formula = (
        calculation.get(
            "source_formula"
        )
        or ""
    )

    for dependency in calculation.get(
        "dependencies",
        [],
    ):
        source_reference = (
            dependency.get(
                "source_calculation_id"
            )
        )

        target_reference = (
            dependency.get(
                "target_reference"
            )
        )

        if (
            source_reference
            and source_reference
            in source_formula
            and target_reference
            and target_reference
            not in dax_expression
        ):
            issues.append(
                "MISSING_DEPENDENCY_REFERENCE:"
                f"{target_reference}"
            )

    for field in calculation.get(
        "referenced_fields",
        [],
    ):
        source_reference = (
            field.get(
                "source_field_id"
            )
        )

        target_reference = (
            field.get(
                "target_reference"
            )
        )

        if (
            source_reference
            and source_reference
            in source_formula
            and target_reference
            and target_reference
            not in dax_expression
        ):
            issues.append(
                "MISSING_FIELD_REFERENCE:"
                f"{target_reference}"
            )

    for parameter in calculation.get(
        "referenced_parameters",
        [],
    ):
        source_reference = (
            parameter.get(
                "source_parameter_id"
            )
        )

        target_reference = (
            parameter.get(
                "target_reference"
            )
        )

        if (
            source_reference
            and source_reference
            in source_formula
            and target_reference
            and target_reference
            not in dax_expression
        ):
            issues.append(
                "MISSING_PARAMETER_REFERENCE:"
                f"{target_reference}"
            )

    return issues


def audit_semantic_translation(
    calculation,
    dax_expression,
):
    if (
        not isinstance(
            dax_expression,
            str,
        )
        or not dax_expression.strip()
    ):
        return {
            "status": "NOT_APPLICABLE",
            "issues": [],
        }

    issues = []

    issues.extend(
        audit_required_reference_coverage(
            calculation,
            dax_expression,
        )
    )

    issues.extend(
        audit_dependency_arithmetic(
            calculation,
            dax_expression,
        )
    )

    issues.extend(
        audit_case_switch_mapping(
            calculation,
            dax_expression,
        )
    )

    issues = list(
        dict.fromkeys(
            issues
        )
    )

    return {
        "status": (
            "PASS"
            if not issues
            else "FAIL"
        ),
        "issues": (
            issues
        ),
    }


def audit_translation_candidate(
    calculation,
    ai_translation,
    workbook_input,
):
    dax_expression = (
        ai_translation.get(
            "dax_expression"
        )
    )

    if isinstance(
        dax_expression,
        str,
    ):
        dax_expression = (
            dax_expression.strip()
        )

    structural = (
        validate_dax_expression(
            dax_expression,
            calculation,
            workbook_input,
        )
    )

    semantic = (
        audit_semantic_translation(
            calculation,
            dax_expression,
        )
    )

    issues = list(
        dict.fromkeys(
            structural.get(
                "issues",
                [],
            )
            + semantic.get(
                "issues",
                [],
            )
        )
    )

    if not dax_expression:
        status = "NOT_APPLICABLE"

    elif issues:
        status = "FAIL"

    else:
        status = "PASS"

    return {
        "status": status,
        "structural_status": (
            structural.get(
                "status"
            )
        ),
        "semantic_status": (
            semantic.get(
                "status"
            )
        ),
        "issues": (
            issues
        ),
    }


def build_batch_audit_message(
    calculation_batch,
    translations,
    workbook_input,
):
    calculation_lookup = {
        calculation.get(
            "calculation_key"
        ): calculation

        for calculation
        in calculation_batch
    }

    failures = []

    for translation in translations:
        calculation_key = (
            translation.get(
                "calculation_key"
            )
        )

        calculation = (
            calculation_lookup.get(
                calculation_key
            )
        )

        if not calculation:
            continue

        audit = (
            audit_translation_candidate(
                calculation,
                translation,
                workbook_input,
            )
        )

        if (
            audit.get(
                "status"
            )
            == "FAIL"
        ):
            failures.append(
                (
                    calculation_key,
                    audit.get(
                        "issues",
                        [],
                    ),
                )
            )

    if not failures:
        return None

    parts = []

    for (
        calculation_key,
        issues,
    ) in failures:
        parts.append(
            f"{calculation_key}: "
            + ", ".join(
                issues
            )
        )

    return (
        "Deterministic candidate validation failed. "
        + " | ".join(
            parts
        )
    )


def run_dax_batch(workbook_input, calculation_batch, model_call):
    """Translate and audit a batch, with transparent timing and bounded retries.

    Valid JSON with a failing semantic audit is retained as a *candidate* after
    retry. assemble_translation_result independently prevents its execution.
    """
    last_error = None
    latest_translations = None
    total_attempts = 2
    for attempt in range(1, total_attempts + 1):
        retry_message = str(last_error) if last_error else None
        prompt = build_dax_batch_prompt(
            workbook_input, calculation_batch, retry_message=retry_message,
        )
        start = time.monotonic()
        _LOG.info("DAX AI request: calculations=%d attempt=%d/%d",
                  len(calculation_batch), attempt, total_attempts)
        try:
            response_text = model_call(build_dax_system_prompt(), prompt)
            translations = parse_dax_batch_response(response_text, calculation_batch)
            latest_translations = translations
            audit_message = build_batch_audit_message(
                calculation_batch, translations, workbook_input,
            )
            if audit_message:
                last_error = ValueError(audit_message)
                _LOG.warning("DAX AI audit requires review: attempt=%d/%d elapsed=%.2fs issue=%s",
                             attempt, total_attempts, time.monotonic()-start,
                             audit_message[:500])
                if attempt < total_attempts:
                    continue
                return translations
            _LOG.info("DAX AI request succeeded: attempt=%d/%d elapsed=%.2fs",
                      attempt, total_attempts, time.monotonic()-start)
            return translations
        except Exception as error:
            last_error = error
            _LOG.warning("DAX AI request failed: attempt=%d/%d elapsed=%.2fs type=%s error=%s",
                         attempt, total_attempts, time.monotonic()-start,
                         type(error).__name__, str(error)[:400])
            # Provider/auth/quota/transport failures are not model-content
            # errors. Preserve the original exception for the caller and avoid
            # extra billable retries where a new prompt cannot fix the cause.
            if not isinstance(error, (ValueError, json.JSONDecodeError)) or any(
                marker in str(error).lower() for marker in (
                    "401", "403", "429", "quota", "resource_exhausted",
                    "unauthorized", "permission", "api key", "rate limit",
                    "connection", "timeout", "timed out", "503",
                    "service unavailable", "high demand",
                )
            ):
                raise
    if latest_translations is not None:
        return latest_translations
    raise ValueError(f"DAX translation batch failed after retry: {last_error}")


def run_dax_batch_resilient(workbook_input, calculation_batch, model_call):
    """Retry malformed AI batch outputs at smaller granularity.

    Only response-contract failures are split. Provider/auth/quota errors are
    propagated instead of multiplying billable calls.
    """
    try:
        return run_dax_batch(workbook_input, calculation_batch, model_call)
    except ValueError as error:
        message = str(error).lower()
        contract_markers = (
            "invalid json", "translations list", "coverage mismatch",
            "each dax translation", "dax translation is missing",
            "invalid dax translation status", "dax_expression must",
            "generated dax must", "rationale must", "json object",
            "empty response",
        )
        if len(calculation_batch) <= 1 or not any(
            marker in message for marker in contract_markers
        ):
            raise
        midpoint = len(calculation_batch) // 2
        return (
            run_dax_batch_resilient(workbook_input, calculation_batch[:midpoint], model_call)
            + run_dax_batch_resilient(workbook_input, calculation_batch[midpoint:], model_call)
        )


def determine_final_translation_status(
    calculation,
    ai_translation,
    candidate_audit,
):
    planned_status = (
        calculation.get(
            "planned_status"
        )
    )

    review_reasons = (
        calculation.get(
            "semantic_review_reasons",
            [],
        )
    )

    ai_status = (
        ai_translation.get(
            "status"
        )
    )

    if (
        planned_status == "UNSUPPORTED"
        or ai_status == "UNSUPPORTED"
    ):
        return "UNSUPPORTED"

    if (
        candidate_audit.get(
            "status"
        )
        == "FAIL"
    ):
        return "REVIEW_REQUIRED"

    # Never accept an AI PLANNED/GENERATED label without executable content.
    # Parsing may accept a syntactically valid JSON object with an empty DAX body.
    candidate_text = (
        ai_translation.get("dax_expression")
        or ai_translation.get("candidate_dax_expression")
        or ""
    )
    if not isinstance(candidate_text, str) or not candidate_text.strip():
        return "REVIEW_REQUIRED"

    if review_reasons:
        return "REVIEW_REQUIRED"

    if (
        ai_status
        == "REVIEW_REQUIRED"
    ):
        return "REVIEW_REQUIRED"

    return "GENERATED"


def deterministic_special_candidate(calculation):
    """Return deterministic DAX for Tableau semantics stored outside formula text.

    The AI remains the translation agent, but a Tableau bin is not fully
    represented by its formula (often just ``[Age]``).  ``class=bin`` plus
    size/peg is canonical source evidence, so the guardrail can produce the
    exact row-level bin expression and validate it like any other candidate.
    """

    if str(calculation.get("calculation_class") or "").casefold() != "bin":
        return None

    fields = [
        item for item in calculation.get("referenced_fields", [])
        if item.get("target_reference")
    ]
    if len(fields) != 1:
        return None

    try:
        size = float(calculation.get("bin_size"))
        peg = float(calculation.get("bin_peg") or 0)
    except (TypeError, ValueError):
        return None

    if size <= 0:
        return None

    def number(value):
        return str(int(value)) if float(value).is_integer() else repr(float(value))

    field_ref = fields[0]["target_reference"]
    size_text = number(size)
    peg_text = number(peg)
    return (
        f"INT(DIVIDE({field_ref} - {peg_text}, {size_text})) "
        f"* {size_text} + {peg_text}"
    )


def assemble_translation_result(
    calculation,
    ai_translation,
    workbook_input,
):
    deterministic_candidate = deterministic_special_candidate(calculation)
    effective_translation = dict(ai_translation)
    if deterministic_candidate:
        effective_translation["dax_expression"] = deterministic_candidate
        if effective_translation.get("status") != "UNSUPPORTED":
            effective_translation["status"] = "GENERATED"

    raw_candidate_dax = (
        effective_translation.get(
            "dax_expression"
        )
    )

    if isinstance(
        raw_candidate_dax,
        str,
    ):
        raw_candidate_dax = (
            raw_candidate_dax.strip()
        )

        if not raw_candidate_dax:
            raw_candidate_dax = None

    candidate_audit = (
        audit_translation_candidate(
            calculation,
            effective_translation,
            workbook_input,
        )
    )

    final_status = (
        determine_final_translation_status(
            calculation,
            effective_translation,
            candidate_audit,
        )
    )

    candidate_is_valid = (
        raw_candidate_dax is not None
        and candidate_audit.get(
            "status"
        )
        == "PASS"
    )

    accepted_candidate = (
        raw_candidate_dax
        if candidate_is_valid
        else None
    )

    rejected_candidate = (
        raw_candidate_dax
        if (
            raw_candidate_dax
            and not candidate_is_valid
        )
        else None
    )

    executable_dax = (
        accepted_candidate
        if final_status == "GENERATED"
        else None
    )

    return {
        "translation_order": (
            calculation.get(
                "translation_order"
            )
        ),
        "source_data_source_id": (
            calculation.get(
                "source_data_source_id"
            )
        ),
        "source_calculation_id": (
            calculation.get(
                "source_calculation_id"
            )
        ),
        "source_calculation_name": (
            calculation.get(
                "source_calculation_name"
            )
        ),
        "source_formula": (
            calculation.get(
                "source_formula"
            )
        ),
        "datatype": calculation.get("datatype"),
        "role": calculation.get("role"),
        "target_name": (
            calculation.get(
                "target_name"
            )
        ),
        "target_reference": (
            calculation.get(
                "target_reference"
            )
        ),
        "planned_target_object_type": (
            calculation.get(
                "planned_target_object_type"
            )
        ),
        "planned_status": (
            calculation.get(
                "planned_status"
            )
        ),
        "target_table": (
            calculation.get(
                "target_table"
            )
        ),
        "dependencies": (
            calculation.get(
                "dependencies",
                [],
            )
        ),
        "referenced_fields": (
            calculation.get(
                "referenced_fields",
                [],
            )
        ),
        "referenced_parameters": (
            calculation.get(
                "referenced_parameters",
                [],
            )
        ),
        "semantic_review_reasons": (
            calculation.get(
                "semantic_review_reasons",
                [],
            )
        ),
        "calculation_class": calculation.get("calculation_class"),
        "bin_size": calculation.get("bin_size"),
        "bin_peg": calculation.get("bin_peg"),
        "bin_decimals": calculation.get("bin_decimals"),
        "candidate_dax_expression": (
            accepted_candidate
        ),
        "rejected_candidate_dax_expression": (
            rejected_candidate
        ),
        "dax_expression": (
            executable_dax
        ),
        "translation_status": (
            final_status
        ),
        "ai_status": (
            ai_translation.get(
                "status"
            )
        ),
        "validation_status": (
            candidate_audit.get(
                "status"
            )
        ),
        "validation_issues": (
            candidate_audit.get(
                "issues",
                [],
            )
        ),
        "structural_validation_status": (
            candidate_audit.get(
                "structural_status"
            )
        ),
        "semantic_validation_status": (
            candidate_audit.get(
                "semantic_status"
            )
        ),
        "mapping_method": (
            "TABLEAU_SPECIAL_SEMANTIC_GUARDRAIL"
            if deterministic_candidate
            else "AI_DAX_TRANSLATION_WITH_DETERMINISTIC_SEMANTIC_VALIDATION"
        ),
        "rationale": (
            ai_translation.get(
                "rationale"
            )
        ),
    }


def validate_final_translation_coverage(
    workbook_input,
    translations,
):
    expected = {
        (
            calculation.get(
                "source_data_source_id"
            ),
            calculation.get(
                "source_calculation_id"
            ),
        )

        for calculation
        in workbook_input.get(
            "calculations",
            [],
        )
    }

    actual_list = [
        (
            translation.get(
                "source_data_source_id"
            ),
            translation.get(
                "source_calculation_id"
            ),
        )

        for translation
        in translations
    ]

    actual = set(
        actual_list
    )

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
            "DAX translation coverage failed. "
            f"Missing={sorted(missing)}, "
            f"Extra={sorted(extra)}"
        )


def summarize_translation_statuses(
    translations,
):
    counts = {
        "GENERATED": 0,
        "REVIEW_REQUIRED": 0,
        "UNSUPPORTED": 0,
    }

    candidate_count = 0
    rejected_candidate_count = 0
    validation_failure_count = 0

    for translation in translations:
        status = (
            translation.get(
                "translation_status"
            )
        )

        if status in counts:
            counts[
                status
            ] += 1

        if translation.get(
            "candidate_dax_expression"
        ):
            candidate_count += 1

        if translation.get(
            "rejected_candidate_dax_expression"
        ):
            rejected_candidate_count += 1

        if (
            translation.get(
                "validation_status"
            )
            == "FAIL"
        ):
            validation_failure_count += 1

    return {
        "calculation_count": (
            len(
                translations
            )
        ),
        "generated_count": (
            counts[
                "GENERATED"
            ]
        ),
        "review_required_count": (
            counts[
                "REVIEW_REQUIRED"
            ]
        ),
        "unsupported_count": (
            counts[
                "UNSUPPORTED"
            ]
        ),
        "candidate_expression_count": (
            candidate_count
        ),
        "rejected_candidate_count": (
            rejected_candidate_count
        ),
        "validation_failure_count": (
            validation_failure_count
        ),
    }


def translate_workbook_dax(
    canonical_workbook,
    model_workbook,
    model_call,
):
    workbook_input = (
        build_translation_input(
            canonical_workbook,
            model_workbook,
        )
    )

    calculations = (
        workbook_input.get(
            "calculations",
            [],
        )
    )

    all_ai_translations = []

    total_batches = (len(calculations) + DAX_BATCH_SIZE - 1) // DAX_BATCH_SIZE
    for batch_index, calculation_batch in enumerate(chunks(
        calculations, DAX_BATCH_SIZE,
    ), start=1):
        _LOG.info("DAX batch %d/%d started: calculations=%d workbook=%s",
                  batch_index, total_batches, len(calculation_batch),
                  model_workbook.get("workbook_name", ""))
        batch_translations = (
            run_dax_batch_resilient(
                workbook_input,
                calculation_batch,
                model_call,
            )
        )

        all_ai_translations.extend(
            batch_translations
        )
        _LOG.info("DAX batch %d/%d completed: returned=%d",
                  batch_index, total_batches, len(batch_translations))

    ai_lookup = {
        translation.get(
            "calculation_key"
        ): translation

        for translation
        in all_ai_translations
    }

    final_translations = []

    for calculation in calculations:
        calculation_key = (
            calculation.get(
                "calculation_key"
            )
        )

        ai_translation = (
            ai_lookup.get(
                calculation_key
            )
        )

        if not ai_translation:
            raise ValueError(
                "Missing DAX translation for "
                f"{calculation_key}."
            )

        final_translations.append(
            assemble_translation_result(
                calculation,
                ai_translation,
                workbook_input,
            )
        )

    validate_final_translation_coverage(
        workbook_input,
        final_translations,
    )

    return {
        "workbook_name": (
            model_workbook.get(
                "workbook_name"
            )
        ),
        "dependency_ordering": (
            "DETERMINISTIC_TOPOLOGICAL_ORDER"
        ),
        "dependency_cycle_detected": (
            workbook_input.get(
                "cycle_detected",
                False,
            )
        ),
        "dependency_cycles": (
            workbook_input.get(
                "cycle_keys",
                [],
            )
        ),
        "parameter_bindings": (
            workbook_input.get(
                "parameters",
                [],
            )
        ),
        "summary": (
            summarize_translation_statuses(
                final_translations
            )
        ),
        "calculations": (
            final_translations
        ),
    }


def generate_dax_with_ai(
    canonical,
    model_plan,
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

        final_workbooks.append(
            translate_workbook_dax(
                canonical_workbook,
                model_workbook,
                model_call,
            )
        )

    total_calculations = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "calculation_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    generated_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "generated_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    review_required_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "review_required_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    unsupported_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "unsupported_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    validation_failure_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "validation_failure_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    rejected_candidate_count = sum(
        workbook.get(
            "summary",
            {},
        ).get(
            "rejected_candidate_count",
            0,
        )

        for workbook
        in final_workbooks
    )

    return {
        "schema_version": "1.0",
        "plan_type": (
            "power_bi_dax_translation_plan"
        ),
        "generation_status": (
            "TRANSLATION_COMPLETE"
        ),
        "source_context": (
            "canonical_model"
            "+semantic_model_plan"
        ),
        "translation_method": (
            "BATCHED_AI_DAX_TRANSLATION_WITH_"
            "DETERMINISTIC_DEPENDENCY_ORDER_"
            "AND_SEMANTIC_VALIDATION"
        ),
        "strict_calculation_coverage": True,
        "dax_batch_size": (
            DAX_BATCH_SIZE
        ),
        "dax_generation_attempted": True,
        "pbip_generated": False,
        "pbix_generated": False,
        "summary": {
            "calculation_count": (
                total_calculations
            ),
            "generated_count": (
                generated_count
            ),
            "review_required_count": (
                review_required_count
            ),
            "unsupported_count": (
                unsupported_count
            ),
            "rejected_candidate_count": (
                rejected_candidate_count
            ),
            "validation_failure_count": (
                validation_failure_count
            ),
            "ready_for_automatic_materialization": (
                total_calculations > 0
                and review_required_count == 0
                and unsupported_count == 0
                and validation_failure_count == 0
            ),
        },
        "workbooks": (
            final_workbooks
        ),
    }