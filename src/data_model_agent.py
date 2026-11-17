"""Stage 8 - data model agent.

Plans the Power BI semantic model: deterministic mapping of physical tables, fields and
relationships, plus batched AI reasoning for calculations and parameters. Planning only;
no project files are generated here.
"""

import json
import logging
import math
import time
from json_response import parse_json_response

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURATION
# ============================================================

CALCULATION_BATCH_SIZE = 10

VALID_STATUSES = {
    "PLANNED",
    "REVIEW_REQUIRED",
    "UNSUPPORTED",
    "NOT_APPLICABLE",
}

VALID_CALCULATION_TYPES = {
    "MEASURE",
    "CALCULATED_COLUMN",
    "PARAMETER_DEPENDENT",
    "REVIEW_REQUIRED",
}

VALID_PARAMETER_STRATEGIES = {
    "POWER_BI_TEXT_SELECTOR",
    "POWER_BI_NUMERIC_PARAMETER",
    "POWER_BI_DATE_SELECTOR",
    "POWER_BI_BOOLEAN_SELECTOR",
    "REVIEW_REQUIRED",
    "UNSUPPORTED",
}


# ============================================================
# GENERAL HELPERS
# ============================================================

def strip_outer_brackets(value):
    """
    Remove one complete outer Tableau bracket pair.

    Example:
        [Orders$] -> Orders$
    """

    if not isinstance(value, str):
        return value

    value = value.strip()

    if (
        len(value) >= 2
        and value.startswith("[")
        and value.endswith("]")
    ):
        return value[1:-1]

    return value


def get_node_name(node):
    """
    Return the best readable name for a graph node.
    """

    if not node:
        return None

    return (
        node.get("name")
        or node.get("field_id")
        or node.get("parameter_id")
        or node.get("object_id")
        or node.get("relationship_id")
        or node.get("id")
    )


def find_workbook_by_name(document, workbook_name):
    """
    Find a workbook in one of our pipeline documents.
    """

    for workbook in document.get("workbooks", []):
        candidate_name = (
            workbook.get("workbook_name")
            or workbook.get("name")
        )

        if candidate_name == workbook_name:
            return workbook

    return {}


def chunks(items, size):
    """
    Split a list into fixed-size batches.
    """

    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValueError("Calculation batch size must be a positive integer")
    for start in range(0, len(items), size):
        yield items[start:start + size]


def unique_preserve_order(values):
    """
    Deduplicate simple values while preserving order.
    """

    result = []
    seen = set()

    for value in values:
        if value is None:
            continue

        marker = str(value)

        if marker in seen:
            continue

        seen.add(marker)
        result.append(value)

    return result


def normalize_target_identifier(value, fallback):
    """
    Create a stable target-model identifier from source metadata.
    """

    text = strip_outer_brackets(
        value
    )

    if not isinstance(text, str):
        text = ""

    cleaned = []
    previous_was_separator = False

    for character in text.strip():
        if character.isalnum():
            cleaned.append(
                character
            )
            previous_was_separator = False
        else:
            if (
                cleaned
                and not previous_was_separator
            ):
                cleaned.append(
                    "_"
                )
                previous_was_separator = True

    normalized = "".join(
        cleaned
    ).strip("_")

    return normalized or fallback


def build_parameter_target_binding(
    parameter,
    target_strategy,
    used_target_tables
):
    """
    Create a deterministic Power BI parameter artifact binding.
    """

    supported_strategies = {
        "POWER_BI_TEXT_SELECTOR",
        "POWER_BI_NUMERIC_PARAMETER",
        "POWER_BI_DATE_SELECTOR",
        "POWER_BI_BOOLEAN_SELECTOR",
    }

    if target_strategy not in supported_strategies:
        return {
            "target_table": None,
            "target_column": None,
            "binding_status": "NOT_APPLICABLE",
        }

    agent_key = (
        parameter.get("agent_key")
        or "PARAMETER"
    )

    safe_name = normalize_target_identifier(
        parameter.get("name"),
        agent_key,
    )

    base_table = f"Parameter_{safe_name}"
    target_table = base_table
    collision_key = target_table.casefold()

    if collision_key in used_target_tables:
        safe_key = normalize_target_identifier(
            agent_key,
            "PARAMETER",
        )

        target_table = (
            f"{base_table}_{safe_key}"
        )

        collision_key = target_table.casefold()

        suffix = 2

        while collision_key in used_target_tables:
            target_table = (
                f"{base_table}_{safe_key}_{suffix}"
            )

            collision_key = target_table.casefold()
            suffix += 1

    used_target_tables.add(
        collision_key
    )

    return {
        "target_table": target_table,
        "target_column": "Value",
        "binding_status": "PLANNED",
    }


# ============================================================
# KNOWLEDGE GRAPH INDEX
# ============================================================

def build_graph_index(knowledge_graph, workbook_name):
    """
    Build deterministic lookup structures from the validated
    Knowledge Graph.

    Knowledge Graph contains:
    - datasource nodes
    - physical_object nodes
    - field/calculation nodes
    - source_relationship nodes
    - dependency edges
    """

    nodes = knowledge_graph.get("nodes", [])
    edges = knowledge_graph.get("edges", [])
    diagnostics = knowledge_graph.get("diagnostics", {})

    workbook_prefix = f"{workbook_name}::"

    workbook_nodes = [
        node
        for node in nodes
        if str(node.get("id", "")).startswith(workbook_prefix)
    ]

    workbook_node_ids = {
        node.get("id")
        for node in workbook_nodes
        if node.get("id")
    }

    workbook_edges = [
        edge
        for edge in edges
        if (
            edge.get("from") in workbook_node_ids
            or edge.get("to") in workbook_node_ids
        )
    ]

    node_lookup = {
        node.get("id"): node
        for node in workbook_nodes
        if node.get("id")
    }

    outgoing_edges = {}

    for edge in workbook_edges:
        source_id = edge.get("from")

        if not source_id:
            continue

        outgoing_edges.setdefault(
            source_id,
            []
        ).append(edge)

    datasource_lookup = {}
    physical_object_node_lookup = {}
    physical_object_name_lookup = {}
    calculation_node_lookup = {}
    field_node_lookup = {}
    source_relationship_node_lookup = {}

    for node in workbook_nodes:
        node_type = node.get("type")

        if node_type == "datasource":
            source_id = node.get("source_id")

            if source_id:
                datasource_lookup[source_id] = node.get("name")

        elif node_type == "physical_object":
            key = (
                node.get("source_id"),
                node.get("object_id"),
            )

            physical_object_node_lookup[key] = node
            physical_object_name_lookup[key] = node.get("name")

        elif node_type == "calculation":
            key = (
                node.get("source_id"),
                node.get("field_id"),
            )

            calculation_node_lookup[key] = node
            field_node_lookup[key] = node

        elif node_type == "field":
            key = (
                node.get("source_id"),
                node.get("field_id"),
            )

            field_node_lookup[key] = node

        elif node_type == "source_relationship":
            key = (
                node.get("source_id"),
                node.get("relationship_id"),
            )

            source_relationship_node_lookup[key] = node

    return {
        "node_lookup": node_lookup,
        "outgoing_edges": outgoing_edges,
        "datasource_lookup": datasource_lookup,
        "physical_object_node_lookup": (
            physical_object_node_lookup
        ),
        "physical_object_name_lookup": (
            physical_object_name_lookup
        ),
        "calculation_node_lookup": (
            calculation_node_lookup
        ),
        "field_node_lookup": field_node_lookup,
        "source_relationship_node_lookup": (
            source_relationship_node_lookup
        ),
        "diagnostics": diagnostics,
    }


# ============================================================
# CALCULATION DEPENDENCY CONTEXT
# ============================================================

def get_calculation_graph_context(
    graph_index,
    source_id,
    calculation_id
):
    """
    Get deterministic dependency information for one calculation.

    The returned referenced fields include their validated physical
    bindings so the Data Model Agent can reason about source-table
    impact without pretending that a Tableau datasource is one table.
    """

    calculation_node = (
        graph_index[
            "calculation_node_lookup"
        ].get(
            (
                source_id,
                calculation_id,
            )
        )
    )

    if not calculation_node:
        return {
            "graph_status": "NOT_FOUND",
            "dependencies": [],
            "referenced_fields": [],
            "referenced_parameters": [],
        }

    calculation_node_id = calculation_node.get("id")

    edges = graph_index[
        "outgoing_edges"
    ].get(
        calculation_node_id,
        []
    )

    node_lookup = graph_index["node_lookup"]

    dependencies = []
    referenced_fields = []
    referenced_parameters = []

    for edge in edges:
        relationship = edge.get("relationship")

        target = node_lookup.get(
            edge.get("to")
        )

        if not target:
            continue

        if relationship == "DEPENDS_ON":
            dependencies.append(
                {
                    "source_id": target.get(
                        "source_id"
                    ),
                    "id": target.get(
                        "field_id"
                    ),
                    "name": get_node_name(
                        target
                    ),
                }
            )

        elif relationship == "REFERENCES_FIELD":
            referenced_fields.append(
                {
                    "source_id": target.get(
                        "source_id"
                    ),
                    "id": target.get(
                        "field_id"
                    ),
                    "name": get_node_name(
                        target
                    ),
                    "physical_binding_status": (
                        target.get(
                            "physical_binding_status"
                        )
                    ),
                    "source_object_id": (
                        target.get(
                            "source_object_id"
                        )
                    ),
                    "source_object_name": (
                        target.get(
                            "source_object_name"
                        )
                    ),
                    "physical_column": (
                        target.get(
                            "remote_name"
                        )
                    ),
                }
            )

        elif relationship == "REFERENCES_PARAMETER":
            referenced_parameters.append(
                {
                    "id": (
                        target.get(
                            "parameter_id"
                        )
                        or target.get(
                            "field_id"
                        )
                        or target.get(
                            "id"
                        )
                    ),
                    "name": get_node_name(
                        target
                    ),
                }
            )

    return {
        "graph_status": "AVAILABLE",
        "dependencies": dependencies,
        "referenced_fields": referenced_fields,
        "referenced_parameters": referenced_parameters,
    }


def get_calculation_physical_tables(
    graph_index,
    source_id,
    calculation_id
):
    """
    Resolve all physical source tables contributing to a calculation.

    The traversal follows:
        calculation -> DEPENDS_ON -> calculation
        calculation -> REFERENCES_FIELD -> physical field

    This provides traceability only. It does not decide where a
    Power BI measure or calculated column must live.
    """

    start_node = (
        graph_index[
            "calculation_node_lookup"
        ].get(
            (
                source_id,
                calculation_id,
            )
        )
    )

    if not start_node:
        return {
            "status": "NOT_FOUND",
            "tables": [],
            "cycle_detected": False,
        }

    node_lookup = graph_index["node_lookup"]
    outgoing_edges = graph_index["outgoing_edges"]

    visited = set()
    visiting = set()
    tables = {}
    cycle_detected = False

    def walk(node_id):
        nonlocal cycle_detected

        if node_id in visiting:
            cycle_detected = True
            return

        if node_id in visited:
            return

        visiting.add(node_id)

        for edge in outgoing_edges.get(
            node_id,
            []
        ):
            relationship = edge.get(
                "relationship"
            )

            target = node_lookup.get(
                edge.get("to")
            )

            if not target:
                continue

            if relationship == "REFERENCES_FIELD":
                object_id = target.get(
                    "source_object_id"
                )

                object_name = target.get(
                    "source_object_name"
                )

                if object_id:
                    table_key = (
                        target.get(
                            "source_id"
                        ),
                        object_id,
                    )

                    tables[table_key] = {
                        "source_data_source_id": (
                            target.get(
                                "source_id"
                            )
                        ),
                        "source_object_id": object_id,
                        "source_object_name": (
                            object_name
                        ),
                    }

            elif relationship == "DEPENDS_ON":
                walk(
                    target.get("id")
                )

        visiting.remove(node_id)
        visited.add(node_id)

    walk(
        start_node.get("id")
    )

    return {
        "status": "AVAILABLE",
        "tables": list(
            tables.values()
        ),
        "cycle_detected": cycle_detected,
    }


# ============================================================
# DETERMINISTIC PHYSICAL TABLE MAPPINGS
# ============================================================

def build_table_mappings(workbook, graph_index):
    """
    Map Tableau PHYSICAL OBJECTS to Power BI target tables.

    This intentionally does NOT map one Tableau datasource to one
    Power BI table.

    Example:
        one datasource container
            -> Orders
            -> People
            -> Returns
    """

    mappings = []

    datasource_lookup = graph_index.get(
        "datasource_lookup",
        {}
    )

    candidates = []

    for datasource in workbook.get(
        "data_sources",
        []
    ):
        source_id = datasource.get("id")

        source_name = (
            datasource.get("name")
            or datasource_lookup.get(
                source_id
            )
        )

        for physical_object in datasource.get(
            "physical_objects",
            []
        ):
            object_id = physical_object.get(
                "id"
            )

            object_name = physical_object.get(
                "name"
            )

            physical_table = physical_object.get(
                "physical_table"
            )

            target_candidate = (
                object_name
                or strip_outer_brackets(
                    physical_table
                )
            )

            candidates.append(
                {
                    "source_data_source_id": (
                        source_id
                    ),
                    "source_data_source_name": (
                        source_name
                    ),
                    "source_object_id": (
                        object_id
                    ),
                    "source_object_name": (
                        object_name
                    ),
                    "physical_table": (
                        physical_table
                    ),
                    "relation_type": (
                        physical_object.get(
                            "relation_type"
                        )
                    ),
                    "connection_id": (
                        physical_object.get(
                            "connection_id"
                        )
                    ),
                    "target_candidate": (
                        target_candidate
                    ),
                }
            )

    name_counts = {}

    for candidate in candidates:
        name = candidate.get(
            "target_candidate"
        )

        if not name:
            continue

        normalized = str(
            name
        ).strip().lower()

        name_counts[
            normalized
        ] = (
            name_counts.get(
                normalized,
                0
            )
            + 1
        )

    for candidate in candidates:
        target_table = candidate.get(
            "target_candidate"
        )

        normalized = (
            str(
                target_table
            ).strip().lower()
            if target_table
            else None
        )

        if not target_table:
            status = "REVIEW_REQUIRED"

            rationale = (
                "The physical Tableau object has no readable "
                "name that can be mapped deterministically."
            )

        elif (
            normalized
            and name_counts.get(
                normalized,
                0
            ) > 1
        ):
            status = "REVIEW_REQUIRED"

            rationale = (
                "The physical object name is not unique across "
                "the workbook; target-table naming requires review."
            )

        else:
            status = "PLANNED"

            rationale = (
                "Direct deterministic mapping from the validated "
                "Tableau physical object."
            )

        mappings.append(
            {
                "source_data_source_id": (
                    candidate.get(
                        "source_data_source_id"
                    )
                ),
                "source_data_source_name": (
                    candidate.get(
                        "source_data_source_name"
                    )
                ),
                "source_object_id": (
                    candidate.get(
                        "source_object_id"
                    )
                ),
                "source_object_name": (
                    candidate.get(
                        "source_object_name"
                    )
                ),
                "source_physical_table": (
                    candidate.get(
                        "physical_table"
                    )
                ),
                "relation_type": (
                    candidate.get(
                        "relation_type"
                    )
                ),
                "connection_id": (
                    candidate.get(
                        "connection_id"
                    )
                ),
                "target_table": target_table,
                "status": status,
                "mapping_method": "DETERMINISTIC",
                "rationale": rationale,
            }
        )

    return mappings


def build_table_mapping_lookup(table_mappings):
    """
    Build:
        (datasource_id, physical_object_id) -> table mapping
    """

    return {
        (
            mapping.get(
                "source_data_source_id"
            ),
            mapping.get(
                "source_object_id"
            ),
        ): mapping

        for mapping in table_mappings

        if mapping.get(
            "source_object_id"
        )
    }


# ============================================================
# DETERMINISTIC FIELD MAPPINGS
# ============================================================

def build_field_mappings(
    workbook,
    table_mappings
):
    """
    Map physical Tableau fields to Power BI columns.

    Physical placement comes from canonical field binding:
        source_object_id
        source_object_name
        remote_name

    Calculated fields are excluded because they are modeled
    separately.
    """

    calculation_keys = {
        (
            calculation.get(
                "source_id"
            ),
            calculation.get(
                "id"
            ),
        )

        for calculation in workbook.get(
            "calculations",
            []
        )
    }

    table_lookup = (
        build_table_mapping_lookup(
            table_mappings
        )
    )

    mappings = []

    for field in workbook.get(
        "fields",
        []
    ):
        field_key = (
            field.get(
                "source_id"
            ),
            field.get(
                "id"
            ),
        )

        if field_key in calculation_keys:
            continue

        source_id = field.get(
            "source_id"
        )

        source_object_id = field.get(
            "source_object_id"
        )

        binding_status = field.get(
            "physical_binding_status"
        )

        table_mapping = table_lookup.get(
            (
                source_id,
                source_object_id,
            )
        )

        target_table = (
            table_mapping.get(
                "target_table"
            )
            if table_mapping
            else None
        )

        source_field_name = field.get(
            "name"
        )

        physical_column = field.get(
            "remote_name"
        )

        target_field_name = (
            physical_column
            if physical_column
            else strip_outer_brackets(
                source_field_name
            )
        )

        issues = []

        if binding_status != "BOUND":
            issues.append(
                "The field is not deterministically bound "
                "to a physical Tableau object."
            )

        if not table_mapping:
            issues.append(
                "The physical source object has no target-table "
                "mapping."
            )

        elif table_mapping.get(
            "status"
        ) != "PLANNED":
            issues.append(
                "The target-table mapping requires review."
            )

        if not physical_column:
            issues.append(
                "The source physical column name is unavailable."
            )

        if issues:
            status = "REVIEW_REQUIRED"
            rationale = " ".join(issues)

        else:
            status = "PLANNED"
            rationale = (
                "Physical Tableau field mapped deterministically "
                "using validated object-id and remote-name evidence."
            )

        mappings.append(
            {
                "source_field_id": field.get(
                    "id"
                ),
                "source_field_name": (
                    source_field_name
                ),
                "source_data_source_id": (
                    source_id
                ),
                "source_object_id": (
                    source_object_id
                ),
                "source_object_name": (
                    field.get(
                        "source_object_name"
                    )
                ),
                "source_physical_column": (
                    physical_column
                ),
                "physical_binding_status": (
                    binding_status
                ),
                "target_table": (
                    target_table
                ),
                "target_field_name": (
                    target_field_name
                ),
                "target_object_type": "COLUMN",
                "datatype": field.get(
                    "datatype"
                ),
                "role": field.get(
                    "role"
                ),
                "status": status,
                "mapping_method": "DETERMINISTIC",
                "rationale": rationale,
            }
        )

    return mappings


# ============================================================
# DETERMINISTIC RELATIONSHIP PLAN
# ============================================================

def build_relationship_mappings(
    workbook,
    table_mappings
):
    """
    Preserve validated Tableau source relationships as a target
    relationship PLAN.

    Deterministic Python fixes:
    - source relationship identity
    - physical endpoint tables
    - source relationship columns

    This function does NOT infer:
    - Power BI cardinality
    - cross-filter direction
    - active/inactive state
    - PK/FK roles

    Therefore even a fully resolved source relationship normally
    remains REVIEW_REQUIRED for target relationship semantics.
    """

    table_lookup = (
        build_table_mapping_lookup(
            table_mappings
        )
    )

    mappings = []

    for datasource in workbook.get(
        "data_sources",
        []
    ):
        source_id = datasource.get(
            "id"
        )

        for relationship in datasource.get(
            "relationships",
            []
        ):
            relationship_id = relationship.get(
                "id"
            )

            first_object_id = relationship.get(
                "first_object_id"
            )

            second_object_id = relationship.get(
                "second_object_id"
            )

            first_table_mapping = (
                table_lookup.get(
                    (
                        source_id,
                        first_object_id,
                    )
                )
            )

            second_table_mapping = (
                table_lookup.get(
                    (
                        source_id,
                        second_object_id,
                    )
                )
            )

            resolved_pairs = relationship.get(
                "resolved_field_pairs",
                []
            )

            column_pairs = []
            pair_issues = []

            for pair_index, pair in enumerate(
                resolved_pairs,
                start=1
            ):
                pair_status = pair.get(
                    "resolution_status"
                )

                operator = pair.get(
                    "operator"
                )

                first_field = (
                    pair.get(
                        "first_object_field"
                    )
                    or {}
                )

                second_field = (
                    pair.get(
                        "second_object_field"
                    )
                    or {}
                )

                column_pair = {
                    "pair_index": pair_index,
                    "operator": operator,
                    "source_left_expression": (
                        pair.get(
                            "left_expression"
                        )
                    ),
                    "source_right_expression": (
                        pair.get(
                            "right_expression"
                        )
                    ),
                    "endpoint_alignment": (
                        pair.get(
                            "endpoint_alignment"
                        )
                    ),
                    "resolution_status": (
                        pair_status
                    ),
                    "first_object_field_id": (
                        first_field.get(
                            "field_id"
                        )
                    ),
                    "first_object_column": (
                        first_field.get(
                            "physical_column"
                        )
                    ),
                    "second_object_field_id": (
                        second_field.get(
                            "field_id"
                        )
                    ),
                    "second_object_column": (
                        second_field.get(
                            "physical_column"
                        )
                    ),
                }

                column_pairs.append(
                    column_pair
                )

                if pair_status != "RESOLVED":
                    pair_issues.append(
                        f"Field pair {pair_index} is not resolved."
                    )

                if operator != "=":
                    pair_issues.append(
                        f"Field pair {pair_index} uses operator "
                        f"{operator!r}; a direct Power BI relationship "
                        "plan is not safe."
                    )

                if not first_field.get(
                    "physical_column"
                ):
                    pair_issues.append(
                        f"Field pair {pair_index} is missing the "
                        "first physical column."
                    )

                if not second_field.get(
                    "physical_column"
                ):
                    pair_issues.append(
                        f"Field pair {pair_index} is missing the "
                        "second physical column."
                    )

            topology_issues = []

            if (
                relationship.get(
                    "physical_resolution_status"
                )
                != "RESOLVED"
            ):
                topology_issues.append(
                    "The source relationship is not fully resolved."
                )

            if not first_table_mapping:
                topology_issues.append(
                    "The first physical endpoint has no target-table "
                    "mapping."
                )

            elif first_table_mapping.get(
                "status"
            ) != "PLANNED":
                topology_issues.append(
                    "The first target-table mapping requires review."
                )

            if not second_table_mapping:
                topology_issues.append(
                    "The second physical endpoint has no target-table "
                    "mapping."
                )

            elif second_table_mapping.get(
                "status"
            ) != "PLANNED":
                topology_issues.append(
                    "The second target-table mapping requires review."
                )

            if not resolved_pairs:
                topology_issues.append(
                    "No resolved relationship field pairs are available."
                )

            composite_relationship = (
                len(
                    resolved_pairs
                ) > 1
            )

            if composite_relationship:
                topology_issues.append(
                    "The Tableau relationship uses multiple field pairs. "
                    "Do not invent a composite Power BI key; review is "
                    "required."
                )

            topology_issues.extend(
                pair_issues
            )

            if topology_issues:
                topology_status = "REVIEW_REQUIRED"

                topology_rationale = " ".join(
                    topology_issues
                )

            else:
                topology_status = "PLANNED"

                topology_rationale = (
                    "Source relationship endpoints and equality columns "
                    "were resolved deterministically from Tableau metadata."
                )

            target_semantics_status = (
                "REVIEW_REQUIRED"
            )

            overall_status = (
                "REVIEW_REQUIRED"
                if topology_status
                in {
                    "PLANNED",
                    "REVIEW_REQUIRED",
                }
                else topology_status
            )

            mappings.append(
                {
                    "source_relationship_id": (
                        relationship_id
                    ),
                    "source_data_source_id": (
                        source_id
                    ),
                    "source_relationship_status": (
                        relationship.get(
                            "relationship_status"
                        )
                    ),
                    "physical_resolution_status": (
                        relationship.get(
                            "physical_resolution_status"
                        )
                    ),
                    "first_source_object_id": (
                        first_object_id
                    ),
                    "first_source_object_name": (
                        relationship.get(
                            "first_object_name"
                        )
                    ),
                    "second_source_object_id": (
                        second_object_id
                    ),
                    "second_source_object_name": (
                        relationship.get(
                            "second_object_name"
                        )
                    ),
                    "target_first_table": (
                        first_table_mapping.get(
                            "target_table"
                        )
                        if first_table_mapping
                        else None
                    ),
                    "target_second_table": (
                        second_table_mapping.get(
                            "target_table"
                        )
                        if second_table_mapping
                        else None
                    ),
                    "column_pairs": (
                        column_pairs
                    ),
                    "composite_relationship": (
                        composite_relationship
                    ),
                    "topology_mapping_status": (
                        topology_status
                    ),
                    "target_semantics_status": (
                        target_semantics_status
                    ),
                    "cardinality": None,
                    "cross_filter_direction": None,
                    "active_state": None,
                    "primary_key_role": None,
                    "foreign_key_role": None,
                    "status": overall_status,
                    "mapping_method": (
                        "DETERMINISTIC_SOURCE_TOPOLOGY"
                    ),
                    "rationale": (
                        topology_rationale
                        + " Target cardinality, cross-filter direction, "
                        "active state, and key roles remain unasserted."
                    ),
                }
            )

    return mappings


def validate_relationship_plan(
    workbook,
    relationship_mappings
):
    """
    Coverage gate for deterministic relationship planning.
    """

    expected = set()

    for datasource in workbook.get(
        "data_sources",
        []
    ):
        source_id = datasource.get(
            "id"
        )

        for relationship in datasource.get(
            "relationships",
            []
        ):
            relationship_id = relationship.get(
                "id"
            )

            if relationship_id:
                expected.add(
                    (
                        source_id,
                        relationship_id,
                    )
                )

    actual_list = [
        (
            relationship.get(
                "source_data_source_id"
            ),
            relationship.get(
                "source_relationship_id"
            ),
        )

        for relationship
        in relationship_mappings
    ]

    actual = set(
        actual_list
    )

    if (
        actual != expected
        or len(actual_list)
        != len(expected)
    ):
        missing = expected - actual
        extra = actual - expected

        raise ValueError(
            "Relationship plan coverage failed. "
            f"Missing={sorted(missing)}, "
            f"Extra={sorted(extra)}"
        )


# ============================================================
# INTERNAL DATA MODEL INPUT
# ============================================================

def build_data_model_input(
    canonical,
    knowledge_graph,
    complexity,
    ai_assessment
):
    """
    Prepare deterministic facts and compact AI objects.

    AI receives short keys such as:
        C001
        C002

    rather than being required to reproduce long Tableau IDs.
    """

    result_workbooks = []

    for workbook in canonical.get(
        "workbooks",
        []
    ):
        workbook_name = workbook.get(
            "name"
        )

        graph_index = build_graph_index(
            knowledge_graph,
            workbook_name
        )

        complexity_workbook = (
            find_workbook_by_name(
                complexity,
                workbook_name
            )
        )

        assessment_workbook = (
            find_workbook_by_name(
                ai_assessment,
                workbook_name
            )
        )

        tables = build_table_mappings(
            workbook,
            graph_index
        )

        field_mappings = (
            build_field_mappings(
                workbook,
                tables
            )
        )

        relationships = (
            build_relationship_mappings(
                workbook,
                tables
            )
        )

        validate_relationship_plan(
            workbook,
            relationships
        )

        table_lookup = (
            build_table_mapping_lookup(
                tables
            )
        )

        calculations = []

        for index, calculation in enumerate(
            workbook.get(
                "calculations",
                []
            ),
            start=1
        ):
            agent_key = (
                f"C{index:03d}"
            )

            source_id = calculation.get(
                "source_id"
            )

            calculation_id = calculation.get(
                "id"
            )

            graph_context = (
                get_calculation_graph_context(
                    graph_index,
                    source_id,
                    calculation_id
                )
            )

            physical_table_context = (
                get_calculation_physical_tables(
                    graph_index,
                    source_id,
                    calculation_id
                )
            )

            referenced_source_tables = []

            for source_table in (
                physical_table_context.get(
                    "tables",
                    []
                )
            ):
                table_mapping = table_lookup.get(
                    (
                        source_table.get(
                            "source_data_source_id"
                        ),
                        source_table.get(
                            "source_object_id"
                        ),
                    )
                )

                referenced_source_tables.append(
                    {
                        "source_data_source_id": (
                            source_table.get(
                                "source_data_source_id"
                            )
                        ),
                        "source_object_id": (
                            source_table.get(
                                "source_object_id"
                            )
                        ),
                        "source_object_name": (
                            source_table.get(
                                "source_object_name"
                            )
                        ),
                        "target_table": (
                            table_mapping.get(
                                "target_table"
                            )
                            if table_mapping
                            else None
                        ),
                        "table_mapping_status": (
                            table_mapping.get(
                                "status"
                            )
                            if table_mapping
                            else "REVIEW_REQUIRED"
                        ),
                    }
                )

            calculations.append(
                {
                    "agent_key": agent_key,
                    "source_data_source_id": (
                        source_id
                    ),
                    "id": calculation_id,
                    "name": calculation.get(
                        "name"
                    ),
                    "datatype": calculation.get(
                        "datatype"
                    ),
                    "role": calculation.get(
                        "role"
                    ),
                    "formula": calculation.get(
                        "formula"
                    ),
                    "calculation_class": calculation.get(
                        "calculation_class"
                    ),
                    "bin_size": calculation.get(
                        "bin_size"
                    ),
                    "bin_peg": calculation.get(
                        "bin_peg"
                    ),
                    "bin_decimals": calculation.get(
                        "bin_decimals"
                    ),
                    "dependencies": (
                        graph_context.get(
                            "dependencies",
                            []
                        )
                    ),
                    "referenced_fields": (
                        graph_context.get(
                            "referenced_fields",
                            []
                        )
                    ),
                    "referenced_parameters": (
                        graph_context.get(
                            "referenced_parameters",
                            []
                        )
                    ),
                    "referenced_source_tables": (
                        referenced_source_tables
                    ),
                    "source_table_trace_cycle_detected": (
                        physical_table_context.get(
                            "cycle_detected",
                            False
                        )
                    ),
                }
            )

        parameters = []

        for index, parameter in enumerate(
            workbook.get(
                "parameters",
                []
            ),
            start=1
        ):
            parameters.append(
                {
                    "agent_key": (
                        f"P{index:03d}"
                    ),
                    "id": parameter.get(
                        "id"
                    ),
                    "name": parameter.get(
                        "name"
                    ),
                    "datatype": parameter.get(
                        "datatype"
                    ),
                    "domain_type": parameter.get(
                        "domain_type"
                    ),
                    "default_value": parameter.get(
                        "default_value"
                    ),
                    "allowed_values": (
                        parameter.get(
                            "allowed_values",
                            []
                        )
                    ),
                    "range": parameter.get(
                        "range"
                    ),
                }
            )

        scores = complexity_workbook.get(
            "scores",
            {}
        )

        graph_metrics = (
            complexity_workbook.get(
                "graph_metrics",
                {}
            )
        )

        graph_diagnostics = graph_index.get(
            "diagnostics",
            {}
        )

        relationship_evidence = {
            "status": (
                "AVAILABLE"
                if relationships
                else "NOT_APPLICABLE"
            ),
            "source_relationship_count": len(
                relationships
            ),
            "resolved_source_relationship_count": (
                graph_diagnostics.get(
                    "resolved_source_relationship_count",
                    0
                )
            ),
            "unresolved_source_relationship_count": (
                graph_diagnostics.get(
                    "unresolved_source_relationship_count",
                    0
                )
            ),
            "relationships": relationships,
            "important_constraint": (
                "Source endpoints and columns are deterministic "
                "evidence. Power BI cardinality, cross-filter "
                "direction, active state, and PK/FK roles are "
                "not inferred at this stage."
            ),
        }

        result_workbooks.append(
            {
                "workbook_name": (
                    workbook_name
                ),
                "tables": tables,
                "field_mappings": (
                    field_mappings
                ),
                "relationships": (
                    relationships
                ),
                "calculations": (
                    calculations
                ),
                "parameters": (
                    parameters
                ),
                "deterministic_complexity": {
                    "overall_score": (
                        complexity_workbook.get(
                            "overall_score"
                        )
                    ),
                    "classification": (
                        complexity_workbook.get(
                            "classification"
                        )
                    ),
                    "recommendation": (
                        complexity_workbook.get(
                            "recommendation"
                        )
                    ),
                    "data_model": (
                        scores.get(
                            "data_model",
                            {}
                        )
                    ),
                    "calculations": (
                        scores.get(
                            "calculations",
                            {}
                        )
                    ),
                    "graph_metrics": {
                        "physical_object_count": (
                            graph_metrics.get(
                                "physical_object_count"
                            )
                        ),
                        "source_relationship_count": (
                            graph_metrics.get(
                                "source_relationship_count"
                            )
                        ),
                        "resolved_source_relationship_count": (
                            graph_metrics.get(
                                "resolved_source_relationship_count"
                            )
                        ),
                        "unresolved_source_relationship_count": (
                            graph_metrics.get(
                                "unresolved_source_relationship_count"
                            )
                        ),
                        "calculation_dependency_count": (
                            graph_metrics.get(
                                "calculation_dependency_count"
                            )
                        ),
                        "max_dependency_depth": (
                            graph_metrics.get(
                                "max_dependency_depth"
                            )
                        ),
                        "cycle_detected": (
                            graph_metrics.get(
                                "cycle_detected"
                            )
                        ),
                    },
                },
                "assessment_advisory": {
                    "summary": (
                        assessment_workbook.get(
                            "summary"
                        )
                    ),
                    "data_model_risks": (
                        assessment_workbook.get(
                            "data_model_risks",
                            []
                        )
                    ),
                    "calculation_risks": (
                        assessment_workbook.get(
                            "calculation_risks",
                            []
                        )
                    ),
                    "developer_review_items": (
                        assessment_workbook.get(
                            "developer_review_items",
                            []
                        )
                    ),
                    "redesign_candidates": (
                        assessment_workbook.get(
                            "redesign_candidates",
                            []
                        )
                    ),
                },
                "graph_quality": {
                    "status": (
                        graph_diagnostics.get(
                            "quality_status"
                        )
                    ),
                    "unresolved_formula_references": (
                        graph_diagnostics.get(
                            "unresolved_formula_reference_count",
                            0
                        )
                    ),
                    "ambiguous_formula_references": (
                        graph_diagnostics.get(
                            "ambiguous_formula_reference_count",
                            0
                        )
                    ),
                    "unresolved_physical_field_bindings": (
                        graph_diagnostics.get(
                            "unresolved_physical_field_binding_count",
                            0
                        )
                    ),
                    "unresolved_source_relationships": (
                        graph_diagnostics.get(
                            "unresolved_source_relationship_count",
                            0
                        )
                    ),
                },
                "relationship_evidence": (
                    relationship_evidence
                ),
            }
        )

    return {
        "source_platform": "Tableau",
        "target_platform": "Power BI",
        "planning_stage": "semantic_model_design",
        "workbooks": result_workbooks,
    }


# ============================================================
# STRATEGY AGENT SYSTEM PROMPT
# ============================================================

def build_strategy_system_prompt():
    """
    Prompt used for workbook-level model strategy
    and parameter planning.
    """

    return """
You are a Tableau-to-Power-BI Data Model Planning Agent.

You are designing a Power BI semantic-model PLAN.

You are NOT generating DAX.
You are NOT generating PBIP or PBIX files.

Deterministic Python already handles:

- Tableau physical-object to target-table mapping
- physical-field to Power BI column mapping
- validated source relationship endpoints and columns
- source identifiers
- calculation dependency extraction
- physical source-table traceability for calculations

Do not replace, rename, or invent those deterministic mappings.

Your responsibilities in this request are:

1. Recommend the overall semantic-model strategy.

2. Decide how each supplied Tableau parameter should
   be handled in Power BI.

3. Assess the target-model review required for the supplied
   source relationships.

4. Identify assumptions, review items, uncertain items,
   and recommended next actions.

Important rules:

- One Tableau datasource may contain multiple physical tables.
- Do not collapse physical objects into one table merely because
  they belong to one Tableau datasource.
- Do not invent tables.
- Do not invent fields.
- Do not invent keys.
- Do not invent relationships.
- Do not change deterministic relationship endpoints or columns.
- Do not invent Power BI cardinality.
- Do not invent cross-filter direction.
- Do not invent active/inactive relationship state.
- Do not infer primary-key or foreign-key roles unless explicit
  evidence is supplied.
- FIRST_ENDPOINT and SECOND_ENDPOINT preserve source ordering only;
  they do not represent Power BI filter direction.
- Do not invent a star schema merely because star schemas are
  normally good Power BI practice.
- Composite Tableau relationships require review; do not invent
  concatenated/composite target keys.
- Preserve the deterministic complexity score.
- Preserve the deterministic GREEN / AMBER / RED classification.
- Previous AI assessment is advisory only.
- If target relationship semantics are not explicitly supported
  by evidence, mark them for review rather than guessing.
- AI confidence is confidence in reasoning only.
- For parameter decisions, status describes behavioral and semantic
  readiness only. It does not determine deterministic target binding
  readiness. Python determines target binding readiness separately.
- Return JSON only.

Use only these statuses:

PLANNED
REVIEW_REQUIRED
UNSUPPORTED
NOT_APPLICABLE

For parameter target_strategy, use exactly one of:

POWER_BI_TEXT_SELECTOR
POWER_BI_NUMERIC_PARAMETER
POWER_BI_DATE_SELECTOR
POWER_BI_BOOLEAN_SELECTOR
REVIEW_REQUIRED
UNSUPPORTED

target_strategy must contain only the controlled machine value.
Put explanation and reasoning only in rationale.

Keep rationales concise.
Do not include markdown.
""".strip()


# ============================================================
# STRATEGY USER PROMPT
# ============================================================

def build_strategy_user_prompt(
    workbook_input,
    retry_message=None
):
    """
    Build the compact workbook-level planning prompt.
    """

    table_summary = [
        {
            "source_object_id": table.get(
                "source_object_id"
            ),
            "source_object_name": table.get(
                "source_object_name"
            ),
            "target_table": table.get(
                "target_table"
            ),
            "status": table.get(
                "status"
            ),
        }

        for table in workbook_input.get(
            "tables",
            []
        )
    ]

    relationship_summary = []

    for relationship in workbook_input.get(
        "relationships",
        []
    ):
        relationship_summary.append(
            {
                "relationship_id": (
                    relationship.get(
                        "source_relationship_id"
                    )
                ),
                "first_table": (
                    relationship.get(
                        "target_first_table"
                    )
                ),
                "second_table": (
                    relationship.get(
                        "target_second_table"
                    )
                ),
                "column_pairs": (
                    relationship.get(
                        "column_pairs",
                        []
                    )
                ),
                "topology_mapping_status": (
                    relationship.get(
                        "topology_mapping_status"
                    )
                ),
                "target_semantics_status": (
                    relationship.get(
                        "target_semantics_status"
                    )
                ),
                "cardinality": (
                    relationship.get(
                        "cardinality"
                    )
                ),
                "cross_filter_direction": (
                    relationship.get(
                        "cross_filter_direction"
                    )
                ),
                "active_state": (
                    relationship.get(
                        "active_state"
                    )
                ),
            }
        )

    parameter_summary = [
        {
            "parameter_key": parameter.get(
                "agent_key"
            ),
            "name": parameter.get(
                "name"
            ),
            "datatype": parameter.get(
                "datatype"
            ),
            "domain_type": parameter.get(
                "domain_type"
            ),
            "default_value": parameter.get(
                "default_value"
            ),
            "allowed_values": parameter.get(
                "allowed_values",
                []
            ),
            "range": parameter.get(
                "range"
            ),
        }

        for parameter in workbook_input.get(
            "parameters",
            []
        )
    ]

    payload = {
        "workbook_name": (
            workbook_input.get(
                "workbook_name"
            )
        ),
        "physical_tables": (
            table_summary
        ),
        "physical_field_count": len(
            workbook_input.get(
                "field_mappings",
                []
            )
        ),
        "source_relationships": (
            relationship_summary
        ),
        "calculation_count": len(
            workbook_input.get(
                "calculations",
                []
            )
        ),
        "parameters": (
            parameter_summary
        ),
        "deterministic_complexity": (
            workbook_input.get(
                "deterministic_complexity",
                {}
            )
        ),
        "assessment_advisory": (
            workbook_input.get(
                "assessment_advisory",
                {}
            )
        ),
        "graph_quality": (
            workbook_input.get(
                "graph_quality",
                {}
            )
        ),
        "relationship_evidence": {
            "status": (
                workbook_input.get(
                    "relationship_evidence",
                    {}
                ).get(
                    "status"
                )
            ),
            "source_relationship_count": (
                workbook_input.get(
                    "relationship_evidence",
                    {}
                ).get(
                    "source_relationship_count"
                )
            ),
            "resolved_source_relationship_count": (
                workbook_input.get(
                    "relationship_evidence",
                    {}
                ).get(
                    "resolved_source_relationship_count"
                )
            ),
            "unresolved_source_relationship_count": (
                workbook_input.get(
                    "relationship_evidence",
                    {}
                ).get(
                    "unresolved_source_relationship_count"
                )
            ),
            "important_constraint": (
                workbook_input.get(
                    "relationship_evidence",
                    {}
                ).get(
                    "important_constraint"
                )
            ),
        },
    }

    compact_payload = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":")
    )

    retry_text = ""

    if retry_message:
        retry_text = (
            "\nIMPORTANT: The previous response "
            "was rejected because:\n"
            f"{retry_message}\n"
            "Return a complete corrected response.\n"
        )

    return (
        "Create the workbook-level Power BI "
        "semantic-model strategy.\n\n"

        "Return exactly one decision for every "
        "parameter_key supplied.\n"

        "Do not generate calculation decisions yet.\n"
        "Do not generate DAX.\n"
        "Do not invent or change deterministic relationship "
        "endpoints or columns.\n"
        "Do not invent relationship cardinality or "
        "cross-filter direction.\n"

        f"{retry_text}\n"

        "Return only JSON using this structure:\n"

        "{"
        '"workbook_name":"...",'
        '"model_strategy":{'
        '"approach":"...",'
        '"summary":"...",'
        '"rationale":"..."'
        "},"
        '"parameter_decisions":['
        "{"
        '"parameter_key":"P001",'
        '"target_strategy":"POWER_BI_TEXT_SELECTOR",'
        '"status":"REVIEW_REQUIRED",'
        '"rationale":"..."'
        "}"
        "],"
        '"relationship_assessment":{'
        '"status":"REVIEW_REQUIRED",'
        '"rationale":"..."'
        "},"
        '"assumptions":[],'
        '"developer_review_items":[],'
        '"unsupported_or_uncertain_items":[],'
        '"recommended_next_actions":[],'
        '"confidence":0.0'
        "}\n\n"

        "Input:\n"
        f"{compact_payload}"
    )


# ============================================================
# CALCULATION AGENT SYSTEM PROMPT
# ============================================================

def build_calculation_system_prompt():
    """
    Prompt used for calculation classification batches.
    """

    return """
You are the calculation-modeling part of a
Tableau-to-Power-BI Data Model Planning Agent.

For every supplied Tableau calculation, decide what type of
Power BI semantic-model object it should become.

Allowed target types:

MEASURE
CALCULATED_COLUMN
PARAMETER_DEPENDENT
REVIEW_REQUIRED

You are NOT translating formulas into DAX.

Important rules:

1. Return one decision for EVERY calculation_key supplied.

2. Return each calculation_key exactly as provided.

3. Do not omit calculations.

4. Do not invent calculations.

5. Use formula semantics, Tableau role, dependencies,
   referenced fields, referenced source tables, and referenced
   parameters as evidence.

6. A Tableau measure is not automatically a Power BI measure.
   Consider formula semantics.

7. Parameter-driven logic may require
   PARAMETER_DEPENDENT or REVIEW_REQUIRED.

8. Tableau LOD expressions and table calculations may require
   REVIEW_REQUIRED when target behavior cannot be safely inferred
   at this stage.

9. A calculation referencing multiple physical source tables is
   not automatically a calculated column. Use REVIEW_REQUIRED
   where placement or semantics are unclear.

10. Do not generate DAX.

11. Do not choose or invent a target table. Deterministic Python
    handles physical placement where it is safely resolvable.

12. Keep each rationale concise, preferably one sentence.

13. Return JSON only.

Use only these statuses:

PLANNED
REVIEW_REQUIRED
UNSUPPORTED
NOT_APPLICABLE

Do not include markdown.
""".strip()


# ============================================================
# CALCULATION BATCH PROMPT
# ============================================================

def build_calculation_batch_prompt(
    workbook_input,
    model_strategy,
    calculation_batch,
    retry_message=None
):
    """
    Build one small calculation reasoning request.
    """

    compact_calculations = []

    for calculation in calculation_batch:
        compact_calculations.append(
            {
                "calculation_key": (
                    calculation.get(
                        "agent_key"
                    )
                ),
                "name": calculation.get(
                    "name"
                ),
                "datatype": calculation.get(
                    "datatype"
                ),
                "role": calculation.get(
                    "role"
                ),
                "formula": calculation.get(
                    "formula"
                ),
                "calculation_class": calculation.get(
                    "calculation_class"
                ),
                "bin_size": calculation.get(
                    "bin_size"
                ),
                "bin_peg": calculation.get(
                    "bin_peg"
                ),
                "dependencies": [
                    dependency.get(
                        "name"
                    )

                    for dependency
                    in calculation.get(
                        "dependencies",
                        []
                    )
                ],
                "referenced_fields": [
                    {
                        "name": field.get(
                            "name"
                        ),
                        "source_object_name": (
                            field.get(
                                "source_object_name"
                            )
                        ),
                        "physical_column": (
                            field.get(
                                "physical_column"
                            )
                        ),
                    }

                    for field
                    in calculation.get(
                        "referenced_fields",
                        []
                    )
                ],
                "referenced_source_tables": [
                    table.get(
                        "source_object_name"
                    )

                    for table
                    in calculation.get(
                        "referenced_source_tables",
                        []
                    )
                ],
                "referenced_parameters": [
                    parameter.get(
                        "name"
                    )

                    for parameter
                    in calculation.get(
                        "referenced_parameters",
                        []
                    )
                ],
            }
        )

    payload = {
        "workbook_name": (
            workbook_input.get(
                "workbook_name"
            )
        ),
        "model_strategy": (
            model_strategy
        ),
        "calculation_risks": (
            workbook_input
            .get(
                "assessment_advisory",
                {}
            )
            .get(
                "calculation_risks",
                []
            )
        ),
        "calculations": (
            compact_calculations
        ),
    }

    compact_payload = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":")
    )

    retry_text = ""

    if retry_message:
        retry_text = (
            "\nIMPORTANT: The previous response "
            "was rejected because:\n"
            f"{retry_message}\n"
            "Return all required calculation decisions.\n"
        )

    return (
        "Classify every Tableau calculation supplied "
        "in this batch.\n\n"

        "Do not generate DAX.\n"
        "Do not omit any calculation_key.\n"
        "Do not add calculation keys that were not supplied.\n"
        "Do not invent a target table.\n"

        f"{retry_text}\n"

        "Return only JSON using this structure:\n"

        "{"
        '"calculation_decisions":['
        "{"
        '"calculation_key":"C001",'
        '"target_object_type":"MEASURE",'
        '"status":"PLANNED",'
        '"rationale":"..."'
        "}"
        "]"
        "}\n\n"

        "Input:\n"
        f"{compact_payload}"
    )


# ============================================================
# MARKDOWN-FENCE CLEANUP
# ============================================================

def clean_json_response(
    response_text,
    agent_name
):
    """
    Normalize an AI JSON response.
    """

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


# ============================================================
# STRATEGY RESPONSE VALIDATION
# ============================================================

def parse_strategy_response(
    response_text,
    workbook_input
):
    """
    Validate workbook strategy and parameter coverage.
    """

    result = clean_json_response(
        response_text,
        "Data Model Strategy Agent"
    )

    if not isinstance(
        result,
        dict
    ):
        raise ValueError(
            "Strategy response must be a JSON object."
        )

    required_fields = {
        "workbook_name",
        "model_strategy",
        "parameter_decisions",
        "relationship_assessment",
        "assumptions",
        "developer_review_items",
        "unsupported_or_uncertain_items",
        "recommended_next_actions",
        "confidence",
    }

    missing = (
        required_fields
        - set(
            result.keys()
        )
    )

    if missing:
        raise ValueError(
            "Strategy response is missing: "
            + ", ".join(
                sorted(
                    missing
                )
            )
        )

    expected_workbook = (
        workbook_input.get(
            "workbook_name"
        )
    )

    if (
        result.get(
            "workbook_name"
        )
        != expected_workbook
    ):
        raise ValueError(
            "Strategy response returned the "
            "wrong workbook name."
        )

    model_strategy = result.get(
        "model_strategy"
    )

    if not isinstance(
        model_strategy,
        dict
    ):
        raise ValueError(
            "model_strategy must be an object."
        )

    for field in (
        "approach",
        "summary",
        "rationale"
    ):
        if not isinstance(
            model_strategy.get(
                field
            ),
            str
        ):
            raise ValueError(
                f"model_strategy.{field} "
                "must be a string."
            )

    parameter_decisions = result.get(
        "parameter_decisions"
    )

    if not isinstance(
        parameter_decisions,
        list
    ):
        raise ValueError(
            "parameter_decisions must be a list."
        )

    expected_parameter_keys = {
        parameter.get(
            "agent_key"
        )

        for parameter in workbook_input.get(
            "parameters",
            []
        )
    }

    returned_parameter_keys = []

    for decision in parameter_decisions:
        if not isinstance(
            decision,
            dict
        ):
            raise ValueError(
                "Each parameter decision "
                "must be an object."
            )

        required = {
            "parameter_key",
            "target_strategy",
            "status",
            "rationale",
        }

        missing = (
            required
            - set(
                decision.keys()
            )
        )

        if missing:
            raise ValueError(
                "Parameter decision is missing: "
                + ", ".join(
                    sorted(
                        missing
                    )
                )
            )

        target_strategy = decision.get(
            "target_strategy"
        )

        if (
            target_strategy
            not in VALID_PARAMETER_STRATEGIES
        ):
            raise ValueError(
                "Invalid parameter target strategy: "
                f"{target_strategy}"
            )

        if (
            decision.get(
                "status"
            )
            not in VALID_STATUSES
        ):
            raise ValueError(
                "Invalid parameter status: "
                f"{decision.get('status')}"
            )

        if not isinstance(
            decision.get(
                "rationale"
            ),
            str
        ):
            raise ValueError(
                "Parameter rationale must be a string."
            )

        returned_parameter_keys.append(
            decision.get(
                "parameter_key"
            )
        )

    returned_parameter_key_set = set(
        returned_parameter_keys
    )

    if (
        returned_parameter_key_set
        != expected_parameter_keys
        or len(
            returned_parameter_keys
        )
        != len(
            expected_parameter_keys
        )
    ):
        missing_keys = (
            expected_parameter_keys
            - returned_parameter_key_set
        )

        extra_keys = (
            returned_parameter_key_set
            - expected_parameter_keys
        )

        raise ValueError(
            "Parameter coverage mismatch. "
            f"Missing={sorted(missing_keys)}, "
            f"Extra={sorted(extra_keys)}"
        )

    relationship_assessment = result.get(
        "relationship_assessment"
    )

    if not isinstance(
        relationship_assessment,
        dict
    ):
        raise ValueError(
            "relationship_assessment "
            "must be an object."
        )

    if (
        relationship_assessment.get(
            "status"
        )
        not in VALID_STATUSES
    ):
        raise ValueError(
            "Invalid relationship assessment status."
        )

    if not isinstance(
        relationship_assessment.get(
            "rationale"
        ),
        str
    ):
        raise ValueError(
            "relationship_assessment.rationale "
            "must be a string."
        )

    for list_field in (
        "assumptions",
        "developer_review_items",
        "unsupported_or_uncertain_items",
        "recommended_next_actions",
    ):
        if not isinstance(
            result.get(
                list_field
            ),
            list
        ):
            raise ValueError(
                f"{list_field} must be a list."
            )

    confidence = result.get(
        "confidence"
    )

    if not isinstance(
        confidence,
        (int, float)
    ):
        raise ValueError(
            "Strategy confidence must be numeric."
        )

    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError(
            "Strategy confidence must be "
            "between 0 and 1."
        )

    return result


# ============================================================
# CALCULATION BATCH RESPONSE VALIDATION
# ============================================================

def parse_calculation_batch_response(
    response_text,
    calculation_batch
):
    """
    Validate one calculation batch.

    The returned keys must match the supplied
    batch exactly.
    """

    result = clean_json_response(
        response_text,
        "Calculation Modeling Agent"
    )

    if not isinstance(
        result,
        dict
    ):
        raise ValueError(
            "Calculation response must "
            "be a JSON object."
        )

    decisions = result.get(
        "calculation_decisions"
    )

    if not isinstance(
        decisions,
        list
    ):
        raise ValueError(
            "Calculation response must contain "
            "a calculation_decisions list."
        )

    source_keys = [calculation.get("agent_key") for calculation in calculation_batch]
    if any(not isinstance(key, str) or not key.strip() for key in source_keys):
        raise ValueError("Every calculation must have a nonempty agent_key")
    if len(source_keys) != len(set(source_keys)):
        raise ValueError("Duplicate calculation agent_key in request batch")
    expected_keys = set(source_keys)

    returned_keys = []

    for decision in decisions:
        if not isinstance(
            decision,
            dict
        ):
            raise ValueError(
                "Each calculation decision "
                "must be an object."
            )

        required = {
            "calculation_key",
            "target_object_type",
            "status",
            "rationale",
        }

        missing = (
            required
            - set(
                decision.keys()
            )
        )

        if missing:
            raise ValueError(
                "Calculation decision is missing: "
                + ", ".join(
                    sorted(
                        missing
                    )
                )
            )

        target_type = decision.get(
            "target_object_type"
        )

        if (
            target_type
            not in VALID_CALCULATION_TYPES
        ):
            raise ValueError(
                "Invalid calculation target type: "
                f"{target_type}"
            )

        status = decision.get(
            "status"
        )

        if status not in VALID_STATUSES:
            raise ValueError(
                "Invalid calculation status: "
                f"{status}"
            )

        key = decision.get("calculation_key")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("calculation_key must be a nonempty string")
        returned_keys.append(key)

    returned_key_set = set(
        returned_keys
    )

    if (
        returned_key_set != expected_keys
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
            "Calculation batch coverage mismatch. "
            f"Missing={sorted(missing_keys)}, "
            f"Extra={sorted(extra_keys)}"
        )

    return decisions


# ============================================================
# STRATEGY CALL WITH ONE RETRY
# ============================================================

def _call_validated_ai(model_call, system_prompt, make_prompt, parse, label):
    """Retry a failed/invalid AI response once; retain original exception context."""
    last_error = None
    for attempt in range(1, 3):
        prompt = make_prompt(str(last_error) if last_error else None)
        began = time.monotonic()
        logger.info("%s AI attempt %d/2 starting", label, attempt)
        try:
            response = model_call(system_prompt, prompt)
            parsed = parse(response)
            logger.info("%s AI attempt %d/2 succeeded in %.2fs", label,
                        attempt, time.monotonic() - began)
            return parsed
        except Exception as error:
            last_error = error
            logger.warning("%s AI attempt %d/2 failed after %.2fs: %s: %s",
                           label, attempt, time.monotonic() - began,
                           type(error).__name__, error)
    raise ValueError(f"{label} failed after 2 attempts: {last_error}") from last_error


def run_strategy_agent(workbook_input, model_call):
    """Generate and validate workbook strategy with one retry."""
    return _call_validated_ai(
        model_call,
        build_strategy_system_prompt(),
        lambda retry: build_strategy_user_prompt(workbook_input, retry_message=retry),
        lambda response: parse_strategy_response(response, workbook_input),
        f"Data Model Strategy [{workbook_input.get('workbook_name', 'unknown')}]",
    )


def run_calculation_batch(workbook_input, model_strategy, calculation_batch, model_call):
    """Generate and validate a calculation batch with one retry."""
    return _call_validated_ai(
        model_call,
        build_calculation_system_prompt(),
        lambda retry: build_calculation_batch_prompt(
            workbook_input, model_strategy, calculation_batch, retry_message=retry),
        lambda response: parse_calculation_batch_response(response, calculation_batch),
        f"Calculation batch [{workbook_input.get('workbook_name', 'unknown')}] "
        f"({len(calculation_batch)} calculations)",
    )


# ============================================================
# CALCULATION TARGET PLACEMENT
# ============================================================

def determine_calculation_target_placement(
    calculation,
    decision
):
    """
    Determine whether a target table can be assigned safely.

    The AI decides calculation object type, but deterministic
    Python controls placement safety.

    - MEASURE: table placement is deliberately deferred.
    - CALCULATED_COLUMN: exactly one resolved source table is
      required for automatic placement.
    - PARAMETER_DEPENDENT / REVIEW_REQUIRED: placement requires
      later review.
    """

    target_type = decision.get(
        "target_object_type"
    )

    source_tables = (
        calculation.get(
            "referenced_source_tables",
            []
        )
    )

    planned_target_tables = unique_preserve_order(
        [
            table.get(
                "target_table"
            )

            for table in source_tables

            if (
                table.get(
                    "target_table"
                )
                and table.get(
                    "table_mapping_status"
                )
                == "PLANNED"
            )
        ]
    )

    if target_type == "MEASURE":
        return {
            "target_table": None,
            "placement_status": "NOT_APPLICABLE",
            "rationale": (
                "Measure home-table placement is deferred; "
                "no synthetic measure table is invented."
            ),
        }

    if target_type == "CALCULATED_COLUMN":
        if len(
            planned_target_tables
        ) == 1:
            return {
                "target_table": (
                    planned_target_tables[0]
                ),
                "placement_status": "PLANNED",
                "rationale": (
                    "Calculated-column placement is supported by "
                    "a single resolved physical source table."
                ),
            }

        if len(
            planned_target_tables
        ) == 0:
            return {
                "target_table": None,
                "placement_status": "REVIEW_REQUIRED",
                "rationale": (
                    "Calculated-column placement cannot be resolved "
                    "because no single validated source table was found."
                ),
            }

        return {
            "target_table": None,
            "placement_status": "REVIEW_REQUIRED",
            "rationale": (
                "Calculated-column placement is ambiguous because "
                "the calculation traces to multiple physical tables."
            ),
        }

    return {
        "target_table": None,
        "placement_status": "REVIEW_REQUIRED",
        "rationale": (
            "Target-table placement is intentionally deferred for "
            "this calculation classification."
        ),
    }


# ============================================================
# FINAL PLAN ASSEMBLY
# ============================================================

def build_final_workbook_plan(
    workbook_input,
    strategy_result,
    calculation_decisions
):
    """
    Merge deterministic mappings with validated AI reasoning.
    """

    calculation_decision_lookup = {
        decision.get(
            "calculation_key"
        ): decision

        for decision
        in calculation_decisions
    }

    calculation_mappings = []

    for calculation in workbook_input.get(
        "calculations",
        []
    ):
        agent_key = calculation.get(
            "agent_key"
        )

        decision = (
            calculation_decision_lookup.get(
                agent_key,
                {}
            )
        )

        # Tableau bin fields carry semantics outside the formula text. A field
        # with calculation_class=bin is a row-level dimension and therefore
        # maps to a calculated column, even if an AI response is conservative
        # because the formula itself is only a direct field reference.
        if str(calculation.get("calculation_class") or "").casefold() == "bin":
            decision = dict(decision)
            decision["target_object_type"] = "CALCULATED_COLUMN"
            if decision.get("status") != "UNSUPPORTED":
                decision["status"] = "PLANNED"
            decision["rationale"] = (
                "Tableau calculation metadata identifies this field as a bin; "
                "it is materialized as a calculated column while preserving "
                "the source bin size/peg metadata."
            )

        placement = (
            determine_calculation_target_placement(
                calculation,
                decision
            )
        )

        ai_status = decision.get(
            "status"
        )

        placement_status = placement.get(
            "placement_status"
        )

        if (
            ai_status == "PLANNED"
            and placement_status
            == "REVIEW_REQUIRED"
        ):
            final_status = "REVIEW_REQUIRED"

        else:
            final_status = ai_status

        calculation_mappings.append(
            {
                "source_calculation_id": (
                    calculation.get(
                        "id"
                    )
                ),
                "source_calculation_name": (
                    calculation.get(
                        "name"
                    )
                ),
                "source_data_source_id": (
                    calculation.get(
                        "source_data_source_id"
                    )
                ),
                "referenced_source_tables": (
                    calculation.get(
                        "referenced_source_tables",
                        []
                    )
                ),
                "target_table": (
                    placement.get(
                        "target_table"
                    )
                ),
                "target_table_placement_status": (
                    placement_status
                ),
                "target_table_placement_rationale": (
                    placement.get(
                        "rationale"
                    )
                ),
                "target_name": calculation.get(
                    "name"
                ),
                "target_object_type": (
                    decision.get(
                        "target_object_type"
                    )
                ),
                "dependencies": (
                    calculation.get(
                        "dependencies",
                        []
                    )
                ),
                "referenced_fields": (
                    calculation.get(
                        "referenced_fields",
                        []
                    )
                ),
                "referenced_parameters": (
                    calculation.get(
                        "referenced_parameters",
                        []
                    )
                ),
                "calculation_class": calculation.get("calculation_class"),
                "bin_size": calculation.get("bin_size"),
                "bin_peg": calculation.get("bin_peg"),
                "bin_decimals": calculation.get("bin_decimals"),
                "status": final_status,
                "ai_status": ai_status,
                "mapping_method": (
                    "AI_REASONING_WITH_"
                    "DETERMINISTIC_TRACEABILITY"
                ),
                "rationale": (
                    decision.get(
                        "rationale"
                    )
                ),
            }
        )

    parameter_decision_lookup = {
        decision.get(
            "parameter_key"
        ): decision

        for decision
        in strategy_result.get(
            "parameter_decisions",
            []
        )
    }

    parameter_mappings = []
    used_target_parameter_tables = set()

    for parameter in workbook_input.get(
        "parameters",
        []
    ):
        agent_key = parameter.get(
            "agent_key"
        )

        decision = (
            parameter_decision_lookup.get(
                agent_key,
                {}
            )
        )

        target_strategy = decision.get(
            "target_strategy"
        )

        target_binding = (
            build_parameter_target_binding(
                parameter,
                target_strategy,
                used_target_parameter_tables
            )
        )

        target_binding_status = (
            target_binding.get(
                "binding_status"
            )
        )

        behavior_review_status = (
            decision.get(
                "status"
            )
        )

        if (
            target_binding_status
            == "PLANNED"
        ):
            parameter_status = "PLANNED"

        elif (
            target_strategy
            == "UNSUPPORTED"
            or behavior_review_status
            == "UNSUPPORTED"
        ):
            parameter_status = "UNSUPPORTED"

        else:
            parameter_status = (
                "REVIEW_REQUIRED"
            )

        parameter_mappings.append(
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
                "datatype": (
                    parameter.get(
                        "datatype"
                    )
                ),
                "domain_type": (
                    parameter.get(
                        "domain_type"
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
                        []
                    )
                ),
                "range": (
                    parameter.get(
                        "range"
                    )
                ),
                "target_strategy": (
                    target_strategy
                ),
                "target_table": (
                    target_binding.get(
                        "target_table"
                    )
                ),
                "target_column": (
                    target_binding.get(
                        "target_column"
                    )
                ),
                "target_binding_status": (
                    target_binding_status
                ),
                "behavior_review_status": (
                    behavior_review_status
                ),
                "behavior_review_required": (
                    behavior_review_status
                    == "REVIEW_REQUIRED"
                ),
                "status": (
                    parameter_status
                ),
                "mapping_method": (
                    "AI_STRATEGY_WITH_"
                    "DETERMINISTIC_BINDING"
                ),
                "rationale": (
                    decision.get(
                        "rationale"
                    )
                ),
            }
        )

    return {
        "workbook_name": (
            workbook_input.get(
                "workbook_name"
            )
        ),
        "model_strategy": (
            strategy_result.get(
                "model_strategy",
                {}
            )
        ),
        "tables": (
            workbook_input.get(
                "tables",
                []
            )
        ),
        "field_mappings": (
            workbook_input.get(
                "field_mappings",
                []
            )
        ),
        "relationships": (
            workbook_input.get(
                "relationships",
                []
            )
        ),
        "relationship_assessment": (
            strategy_result.get(
                "relationship_assessment",
                {}
            )
        ),
        "calculation_mappings": (
            calculation_mappings
        ),
        "parameter_mappings": (
            parameter_mappings
        ),
        "assumptions": (
            strategy_result.get(
                "assumptions",
                []
            )
        ),
        "developer_review_items": (
            strategy_result.get(
                "developer_review_items",
                []
            )
        ),
        "unsupported_or_uncertain_items": (
            strategy_result.get(
                "unsupported_or_uncertain_items",
                []
            )
        ),
        "recommended_next_actions": (
            strategy_result.get(
                "recommended_next_actions",
                []
            )
        ),
        "confidence": (
            strategy_result.get(
                "confidence"
            )
        ),
    }


# ============================================================
# FINAL COVERAGE VALIDATION
# ============================================================

def validate_final_calculation_coverage(
    workbook_input,
    calculation_decisions
):
    """
    Final safety check after all batches have been combined.
    """

    expected_keys = {
        calculation.get(
            "agent_key"
        )

        for calculation
        in workbook_input.get(
            "calculations",
            []
        )
    }

    returned_keys = [
        decision.get(
            "calculation_key"
        )

        for decision
        in calculation_decisions
    ]

    returned_key_set = set(
        returned_keys
    )

    if (
        returned_key_set != expected_keys
        or len(
            returned_keys
        )
        != len(
            expected_keys
        )
    ):
        missing = (
            expected_keys
            - returned_key_set
        )

        extra = (
            returned_key_set
            - expected_keys
        )

        raise ValueError(
            "Final calculation coverage failed. "
            f"Missing={sorted(missing)}, "
            f"Extra={sorted(extra)}"
        )


# ============================================================
# DATA MODEL AGENT
# ============================================================

def plan_data_model_with_ai(
    canonical,
    knowledge_graph,
    complexity,
    ai_assessment,
    model_call
):
    """
    Run the hybrid batched Data Model Agent.

    Deterministic Python handles:

        physical source tables
        physical field mappings
        source relationship endpoints and columns
        identifiers
        traceability
        dependencies
        calculation source-table tracing

    AI handles:

        semantic-model strategy
        calculation object type
        parameter strategy
        review decisions

    Calculations are processed in small batches to reduce latency
    and prevent silent omissions.
    """

    agent_input = (
        build_data_model_input(
            canonical,
            knowledge_graph,
            complexity,
            ai_assessment
        )
    )

    final_workbooks = []

    for workbook_input in agent_input.get(
        "workbooks",
        []
    ):
        strategy_result = (
            run_strategy_agent(
                workbook_input,
                model_call
            )
        )

        model_strategy = (
            strategy_result.get(
                "model_strategy",
                {}
            )
        )

        calculations = (
            workbook_input.get(
                "calculations",
                []
            )
        )

        all_calculation_decisions = []

        total_batches = (len(calculations) + CALCULATION_BATCH_SIZE - 1) // CALCULATION_BATCH_SIZE
        for batch_number, calculation_batch in enumerate(
            chunks(calculations, CALCULATION_BATCH_SIZE), start=1
        ):
            logger.info("Data model workbook=%s calculation batch=%d/%d count=%d",
                        workbook_input.get("workbook_name"), batch_number,
                        total_batches, len(calculation_batch))
            batch_decisions = (
                run_calculation_batch(
                    workbook_input,
                    model_strategy,
                    calculation_batch,
                    model_call
                )
            )

            all_calculation_decisions.extend(
                batch_decisions
            )

        validate_final_calculation_coverage(
            workbook_input,
            all_calculation_decisions
        )

        final_workbook = (
            build_final_workbook_plan(
                workbook_input,
                strategy_result,
                all_calculation_decisions
            )
        )

        final_workbooks.append(
            final_workbook
        )

    return {
        "schema_version": "1.4",
        "plan_type": (
            "power_bi_semantic_model_plan"
        ),
        "architecture": (
            "hybrid_deterministic_"
            "physical_topology_plus_batched_ai"
        ),
        "source_context": (
            "canonical_model"
            "+knowledge_graph"
            "+complexity_assessment"
            "+ai_assessment"
        ),
        "generation_status": "PLANNING_ONLY",
        "table_mapping_method": (
            "DETERMINISTIC_PHYSICAL_OBJECT_MAPPING"
        ),
        "field_mapping_method": (
            "DETERMINISTIC_PHYSICAL_BINDING"
        ),
        "relationship_mapping_method": (
            "DETERMINISTIC_SOURCE_TOPOLOGY"
        ),
        "calculation_modeling_method": (
            "BATCHED_AI_REASONING_WITH_"
            "DETERMINISTIC_DEPENDENCIES"
        ),
        "calculation_batch_size": (
            CALCULATION_BATCH_SIZE
        ),
        "strict_calculation_coverage": True,
        "strict_relationship_coverage": True,
        "relationships_planned": True,
        "relationships_generated": False,
        "relationship_target_semantics_inferred": False,
        "dax_generated": False,
        "pbip_generated": False,
        "workbooks": (
            final_workbooks
        ),
    }