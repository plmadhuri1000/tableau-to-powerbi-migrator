"""Stage 5 - knowledge graph.

Builds a graph of the canonical model (objects, relationships, calculation dependencies,
worksheet and dashboard usage) and applies a quality gate: PASS, WARN or FAIL.
"""

import re


REFERENCE_PATTERN = re.compile(
    r"\[Parameters\]\.\[[^\]]+\]|\[[^\]]+\]",
    re.IGNORECASE,
)


# ============================================================
# BASIC HELPERS
# ============================================================

def normalize(value):
    """
    Normalize text for case-insensitive matching.
    """

    if value is None:
        return None

    return str(value).strip().lower()


def remove_outer_brackets(value):
    """
    Convert:

        [Sales]

    into:

        Sales
    """

    if not value:
        return value

    value = str(value).strip()

    if (
        value.startswith("[")
        and value.endswith("]")
        and "].[" not in value
    ):
        return value[1:-1]

    return value


def make_node_id(
    workbook_name,
    node_type,
    source_identifier,
):
    """
    Create a unique graph node ID.
    """

    return (
        f"{workbook_name}"
        f"::{node_type}"
        f"::{source_identifier}"
    )


def make_scoped_source_identifier(
    datasource_id,
    identifier,
):
    """
    Build an identifier scoped to one datasource.
    """

    return (
        f"{datasource_id}"
        f"::{identifier}"
    )


def make_field_source_identifier(
    datasource_id,
    field_id,
):
    """
    Include datasource ID in field/calculation
    graph IDs to prevent collisions.
    """

    return make_scoped_source_identifier(
        datasource_id,
        field_id,
    )


# ============================================================
# NODE / EDGE HELPERS
# ============================================================

def add_node(
    nodes,
    node_ids,
    node,
):
    """
    Add a graph node only once.
    """

    if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"].strip():
        raise ValueError("Knowledge graph node must have a nonempty string id")
    node_id = node["id"]

    if node_id in node_ids:
        return

    nodes.append(node)
    node_ids.add(node_id)


def add_edge(
    edges,
    edge_ids,
    source,
    target,
    relationship,
    evidence=None,
):
    """
    Add a graph edge only once.
    """

    if not source or not target:
        return

    if source == target:
        return

    edge_key = (
        source,
        target,
        relationship,
    )

    if edge_key in edge_ids:
        return

    edge = {
        "from": source,
        "to": target,
        "relationship": relationship,
    }

    if evidence:
        edge["evidence"] = evidence

    edges.append(edge)
    edge_ids.add(edge_key)


# ============================================================
# ALIAS HELPERS
# ============================================================

def add_alias(
    alias_map,
    alias,
    node_id,
):
    """
    Add one lookup alias.
    """

    normalized_alias = normalize(
        alias
    )

    if not normalized_alias:
        return

    if normalized_alias not in alias_map:
        alias_map[
            normalized_alias
        ] = set()

    alias_map[
        normalized_alias
    ].add(
        node_id
    )


def register_identifier_aliases(
    alias_map,
    identifier,
    node_id,
):
    """
    Register exact Tableau identifier aliases.

    Example:

        [Sales]
        Sales
    """

    if not identifier:
        return

    add_alias(
        alias_map,
        identifier,
        node_id,
    )

    add_alias(
        alias_map,
        remove_outer_brackets(
            identifier
        ),
        node_id,
    )


def register_name_aliases(
    alias_map,
    name,
    node_id,
):
    """
    Register human-readable display-name aliases.
    """

    if not name:
        return

    add_alias(
        alias_map,
        name,
        node_id,
    )

    unwrapped_name = (
        remove_outer_brackets(
            name
        )
    )

    add_alias(
        alias_map,
        unwrapped_name,
        node_id,
    )

    add_alias(
        alias_map,
        f"[{unwrapped_name}]",
        node_id,
    )


def register_parameter_aliases(
    exact_aliases,
    name_aliases,
    parameter_id,
    parameter_name,
    node_id,
):
    """
    Register parameter aliases.

    Tableau commonly references parameters as:

        [Parameters].[Parameter 1]
    """

    # --------------------------------------------------------
    # PARAMETER ID
    # --------------------------------------------------------

    if parameter_id:

        register_identifier_aliases(
            exact_aliases,
            parameter_id,
            node_id,
        )

        unwrapped_id = (
            remove_outer_brackets(
                parameter_id
            )
        )

        add_alias(
            exact_aliases,
            (
                f"[Parameters]."
                f"[{unwrapped_id}]"
            ),
            node_id,
        )


    # --------------------------------------------------------
    # PARAMETER DISPLAY NAME
    # --------------------------------------------------------

    if parameter_name:

        register_name_aliases(
            name_aliases,
            parameter_name,
            node_id,
        )

        unwrapped_name = (
            remove_outer_brackets(
                parameter_name
            )
        )

        add_alias(
            name_aliases,
            (
                f"[Parameters]."
                f"[{unwrapped_name}]"
            ),
            node_id,
        )


# ============================================================
# FORMULA REFERENCE HANDLING
# ============================================================

def extract_formula_references(
    formula,
):
    """
    Extract Tableau bracket references.

    Examples:

        [Sales]
        [Profit]
        [Parameters].[Parameter 1]
    """

    if not formula:
        return []

    return REFERENCE_PATTERN.findall(
        formula
    )


def resolve_from_alias_map(
    alias_map,
    reference,
    scope,
):
    """
    Resolve one reference from one lookup map.
    """

    normalized_reference = normalize(
        reference
    )

    matches = set(
        alias_map.get(
            normalized_reference,
            set()
        )
    )


    if len(matches) == 1:

        return {
            "status": "RESOLVED",

            "node_id": next(
                iter(
                    matches
                )
            ),

            "resolution_scope": scope,
        }


    if len(matches) > 1:

        return {
            "status": "AMBIGUOUS",

            "candidates": sorted(
                matches
            ),

            "resolution_scope": scope,
        }


    return None


def resolve_reference(
    reference,
    datasource_id,
    source_exact_aliases,
    source_name_aliases,
    global_exact_aliases,
    global_name_aliases,
):
    """
    Resolve a Tableau formula reference.

    Precedence:

    1. Exact Tableau ID in same datasource
    2. Exact Tableau ID globally
    3. Display name in same datasource
    4. Display name globally
    """

    if not normalize(
        reference
    ):

        return {
            "status": "UNRESOLVED",
            "candidates": [],
        }


    # --------------------------------------------------------
    # 1. SAME DATASOURCE - EXACT TABLEAU ID
    # --------------------------------------------------------

    result = resolve_from_alias_map(
        source_exact_aliases.get(
            datasource_id,
            {}
        ),
        reference,
        "SAME_DATASOURCE_ID",
    )

    if result:
        return result


    # --------------------------------------------------------
    # 2. GLOBAL - EXACT TABLEAU ID
    # --------------------------------------------------------

    result = resolve_from_alias_map(
        global_exact_aliases,
        reference,
        "GLOBAL_ID",
    )

    if result:
        return result


    # --------------------------------------------------------
    # 3. SAME DATASOURCE - DISPLAY NAME
    # --------------------------------------------------------

    result = resolve_from_alias_map(
        source_name_aliases.get(
            datasource_id,
            {}
        ),
        reference,
        "SAME_DATASOURCE_NAME",
    )

    if result:
        return result


    # --------------------------------------------------------
    # 4. GLOBAL - DISPLAY NAME
    # --------------------------------------------------------

    result = resolve_from_alias_map(
        global_name_aliases,
        reference,
        "GLOBAL_NAME",
    )

    if result:
        return result


    return {
        "status": "UNRESOLVED",
        "candidates": [],
    }


# ============================================================
# DIAGNOSTIC HELPERS
# ============================================================

def add_unique_diagnostic(
    collection,
    seen,
    key,
    item,
):
    """
    Add diagnostic details only once.
    """

    if key in seen:
        return

    seen.add(
        key
    )

    collection.append(
        item
    )


def build_quality_status(
    diagnostics,
):
    """
    Decide whether the graph is suitable
    for downstream use.
    """

    warnings = []


    if (
        diagnostics[
            "unresolved_formula_reference_count"
        ]
        > 0
    ):

        warnings.append(
            "Some calculation references "
            "could not be resolved."
        )


    if (
        diagnostics[
            "ambiguous_formula_reference_count"
        ]
        > 0
    ):

        warnings.append(
            "Some calculation references "
            "matched multiple graph nodes."
        )


    if (
        diagnostics[
            "unresolved_worksheet_dependency_count"
        ]
        > 0
    ):

        warnings.append(
            "Some worksheet dependencies "
            "could not be resolved."
        )


    if (
        diagnostics[
            "ambiguous_worksheet_dependency_count"
        ]
        > 0
    ):

        warnings.append(
            "Some worksheet dependencies "
            "matched multiple graph nodes."
        )


    if (
        diagnostics[
            "unresolved_physical_field_binding_count"
        ]
        > 0
    ):

        warnings.append(
            "Some physical Tableau fields could not "
            "be bound to source objects."
        )


    if (
        diagnostics[
            "unresolved_source_relationship_count"
        ]
        > 0
    ):

        warnings.append(
            "Some Tableau source relationships could "
            "not be fully represented in the graph."
        )


    if warnings:

        return {
            "status": "WARN",
            "warnings": warnings,
        }


    return {
        "status": "PASS",
        "warnings": [],
    }


def quality_allows_downstream(status):
    """Return True when graph quality is usable for downstream migration.

    PASS means the graph is clean. WARN means the graph contains reviewable
    ambiguity or incomplete evidence, but is still structurally usable. Only
    FAIL is a hard quality-gate stop. Unknown/missing statuses fail closed.
    """

    normalized = str(status or "").strip().upper()
    return normalized in {"PASS", "WARN"}


# ============================================================
# MAIN KNOWLEDGE GRAPH BUILDER
# ============================================================

def build_knowledge_graph(
    canonical,
):
    """
    Build a migration Knowledge Graph from
    the canonical Tableau model.

    Graph includes:

    - workbook
    - datasource
    - physical source object
    - physical field
    - calculation
    - parameter
    - Tableau source relationship
    - worksheet
    - dashboard

    Tableau source relationships are represented
    as relationship nodes so graph direction does
    not imply Power BI filter direction.
    """

    nodes = []
    edges = []

    node_ids = set()
    edge_ids = set()


    diagnostics = {
        # ----------------------------------------------------
        # FORMULAS
        # ----------------------------------------------------

        "formula_reference_occurrences": 0,

        "resolved_formula_reference_count": 0,

        "unresolved_formula_reference_count": 0,

        "ambiguous_formula_reference_count": 0,

        "self_reference_count": 0,


        # ----------------------------------------------------
        # WORKSHEETS
        # ----------------------------------------------------

        "unresolved_worksheet_dependency_count": 0,

        "ambiguous_worksheet_dependency_count": 0,


        # ----------------------------------------------------
        # PHYSICAL MODEL
        # ----------------------------------------------------

        "physical_bound_field_count": 0,

        "unresolved_physical_field_binding_count": 0,

        "source_relationship_count": 0,

        "resolved_source_relationship_count": 0,

        "unresolved_source_relationship_count": 0,


        # ----------------------------------------------------
        # DETAILS
        # ----------------------------------------------------

        "unresolved_formula_references": [],

        "ambiguous_formula_references": [],

        "self_references": [],

        "unresolved_worksheet_dependencies": [],

        "ambiguous_worksheet_dependencies": [],

        "unresolved_physical_field_bindings": [],

        "unresolved_source_relationships": [],
    }


    unresolved_formula_seen = set()
    ambiguous_formula_seen = set()
    self_reference_seen = set()

    unresolved_worksheet_seen = set()
    ambiguous_worksheet_seen = set()

    unresolved_physical_binding_seen = set()
    unresolved_source_relationship_seen = set()


    # ========================================================
    # WORKBOOK LOOP
    # ========================================================

    for workbook_index, workbook in enumerate(
        canonical.get(
            "workbooks",
            []
        )
    ):

        workbook_name = (
            workbook.get(
                "name"
            )
            or workbook.get(
                "definition_file"
            )
            or f"workbook_{workbook_index + 1}"
        )


        # ====================================================
        # LOOKUP STRUCTURES
        # ====================================================

        node_types = {}

        global_exact_aliases = {}
        global_name_aliases = {}

        source_exact_aliases = {}
        source_name_aliases = {}

        source_field_nodes = {}

        datasource_nodes = {}

        physical_object_nodes = {}

        worksheet_nodes = {}

        parameter_dependency_aliases = {}


        # ====================================================
        # WORKBOOK NODE
        # ====================================================

        workbook_node_id = make_node_id(
            workbook_name,
            "workbook",
            workbook_name,
        )


        add_node(
            nodes,
            node_ids,
            {
                "id": workbook_node_id,

                "type": "workbook",

                "name": workbook_name,
            },
        )


        node_types[
            workbook_node_id
        ] = "workbook"


        # ====================================================
        # CALCULATION LOOKUP
        # ====================================================

        calculations_by_key = {}


        for calculation in workbook.get(
            "calculations",
            []
        ):

            calculation_id = (
                calculation.get(
                    "id"
                )
            )

            datasource_id = (
                calculation.get(
                    "source_id"
                )
            )


            if not calculation_id:
                continue


            calculations_by_key[
                (
                    datasource_id,
                    calculation_id,
                )
            ] = calculation


        # ====================================================
        # DATA SOURCES + PHYSICAL OBJECTS
        # ====================================================

        for datasource in workbook.get(
            "data_sources",
            []
        ):

            datasource_id = (
                datasource.get(
                    "id"
                )
                or datasource.get(
                    "name"
                )
                or "unknown_datasource"
            )


            datasource_node_id = (
                make_node_id(
                    workbook_name,
                    "datasource",
                    datasource_id,
                )
            )


            datasource_nodes[
                datasource_id
            ] = datasource_node_id


            source_exact_aliases.setdefault(
                datasource_id,
                {}
            )

            source_name_aliases.setdefault(
                datasource_id,
                {}
            )


            add_node(
                nodes,
                node_ids,
                {
                    "id": (
                        datasource_node_id
                    ),

                    "type": (
                        "datasource"
                    ),

                    "source_id": (
                        datasource.get(
                            "id"
                        )
                    ),

                    "name": (
                        datasource.get(
                            "name"
                        )
                    ),
                },
            )


            node_types[
                datasource_node_id
            ] = "datasource"


            add_edge(
                edges,
                edge_ids,
                workbook_node_id,
                datasource_node_id,
                "CONTAINS",
            )


            # ------------------------------------------------
            # PHYSICAL SOURCE OBJECTS
            # ------------------------------------------------

            for physical_object in datasource.get(
                "physical_objects",
                []
            ):

                object_id = (
                    physical_object.get(
                        "id"
                    )
                )

                if not object_id:
                    continue


                object_identifier = (
                    make_scoped_source_identifier(
                        datasource_id,
                        object_id,
                    )
                )


                object_node_id = (
                    make_node_id(
                        workbook_name,
                        "physical_object",
                        object_identifier,
                    )
                )


                physical_object_nodes[
                    (
                        datasource_id,
                        object_id,
                    )
                ] = object_node_id


                add_node(
                    nodes,
                    node_ids,
                    {
                        "id": (
                            object_node_id
                        ),

                        "type": (
                            "physical_object"
                        ),

                        "source_id": (
                            datasource_id
                        ),

                        "object_id": (
                            object_id
                        ),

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

                        "column_count": len(
                            physical_object.get(
                                "columns",
                                []
                            )
                        ),

                        "columns": (
                            physical_object.get(
                                "columns",
                                []
                            )
                        ),
                    },
                )


                node_types[
                    object_node_id
                ] = "physical_object"


                add_edge(
                    edges,
                    edge_ids,
                    datasource_node_id,
                    object_node_id,
                    "HAS_PHYSICAL_OBJECT",
                )


        # ====================================================
        # FIELDS AND CALCULATIONS
        # ====================================================

        for field in workbook.get(
            "fields",
            []
        ):

            field_id = field.get(
                "id"
            )


            if not field_id:
                continue


            datasource_id = field.get(
                "source_id"
            )


            calculation_key = (
                datasource_id,
                field_id,
            )


            is_calculation = (
                calculation_key
                in calculations_by_key
            )


            node_type = (
                "calculation"
                if is_calculation
                else "field"
            )


            source_identifier = (
                make_field_source_identifier(
                    datasource_id,
                    field_id,
                )
            )


            field_node_id = (
                make_node_id(
                    workbook_name,
                    node_type,
                    source_identifier,
                )
            )


            node = {
                "id": (
                    field_node_id
                ),

                "type": (
                    node_type
                ),

                "source_id": (
                    datasource_id
                ),

                "field_id": (
                    field_id
                ),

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

                "remote_name": (
                    field.get(
                        "remote_name"
                    )
                ),

                "parent_name": (
                    field.get(
                        "parent_name"
                    )
                ),

                "family": (
                    field.get(
                        "family"
                    )
                ),
            }


            if is_calculation:

                calculation = (
                    calculations_by_key[
                        calculation_key
                    ]
                )

                node[
                    "formula"
                ] = calculation.get(
                    "formula"
                )


            add_node(
                nodes,
                node_ids,
                node,
            )


            node_types[
                field_node_id
            ] = node_type


            source_field_nodes[
                (
                    datasource_id,
                    field_id,
                )
            ] = field_node_id


            # -----------------------------------------------
            # EXACT ID LOOKUPS
            # -----------------------------------------------

            register_identifier_aliases(
                global_exact_aliases,
                field_id,
                field_node_id,
            )


            source_exact_aliases.setdefault(
                datasource_id,
                {}
            )


            register_identifier_aliases(
                source_exact_aliases[
                    datasource_id
                ],
                field_id,
                field_node_id,
            )


            # -----------------------------------------------
            # DISPLAY NAME LOOKUPS
            # -----------------------------------------------

            register_name_aliases(
                global_name_aliases,
                field.get(
                    "name"
                ),
                field_node_id,
            )


            source_name_aliases.setdefault(
                datasource_id,
                {}
            )


            register_name_aliases(
                source_name_aliases[
                    datasource_id
                ],
                field.get(
                    "name"
                ),
                field_node_id,
            )


            # -----------------------------------------------
            # DATASOURCE → FIELD/CALCULATION
            # -----------------------------------------------

            datasource_node_id = (
                datasource_nodes.get(
                    datasource_id
                )
            )


            if datasource_node_id:

                relationship = (
                    "HAS_CALCULATION"
                    if is_calculation
                    else "HAS_FIELD"
                )


                add_edge(
                    edges,
                    edge_ids,
                    datasource_node_id,
                    field_node_id,
                    relationship,
                )


            # -----------------------------------------------
            # PHYSICAL OBJECT → BOUND FIELD
            # -----------------------------------------------

            binding_status = field.get(
                "physical_binding_status"
            )


            if (
                not is_calculation
                and binding_status == "BOUND"
            ):

                source_object_id = (
                    field.get(
                        "source_object_id"
                    )
                )


                physical_object_node_id = (
                    physical_object_nodes.get(
                        (
                            datasource_id,
                            source_object_id,
                        )
                    )
                )


                if physical_object_node_id:

                    diagnostics[
                        "physical_bound_field_count"
                    ] += 1


                    add_edge(
                        edges,
                        edge_ids,
                        physical_object_node_id,
                        field_node_id,
                        "HAS_BOUND_FIELD",
                        evidence={
                            "physical_column": (
                                field.get(
                                    "remote_name"
                                )
                            ),

                            "tableau_field_id": (
                                field_id
                            ),
                        },
                    )


                else:

                    diagnostics[
                        "unresolved_physical_field_binding_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        datasource_id,
                        field_id,
                        source_object_id,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "unresolved_physical_field_bindings"
                        ],
                        unresolved_physical_binding_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "source_id": (
                                datasource_id
                            ),

                            "field_id": (
                                field_id
                            ),

                            "field_name": (
                                field.get(
                                    "name"
                                )
                            ),

                            "binding_status": (
                                binding_status
                            ),

                            "source_object_id": (
                                source_object_id
                            ),

                            "reason": (
                                "Physical object node "
                                "was not found."
                            ),
                        },
                    )


            # -----------------------------------------------
            # NON-CALCULATED FIELD MUST BE PHYSICALLY BOUND
            # -----------------------------------------------

            elif (
                not is_calculation
                and binding_status != "BOUND"
            ):

                diagnostics[
                    "unresolved_physical_field_binding_count"
                ] += 1


                diagnostic_key = (
                    workbook_name,
                    datasource_id,
                    field_id,
                    binding_status,
                )


                add_unique_diagnostic(
                    diagnostics[
                        "unresolved_physical_field_bindings"
                    ],
                    unresolved_physical_binding_seen,
                    diagnostic_key,
                    {
                        "workbook": (
                            workbook_name
                        ),

                        "source_id": (
                            datasource_id
                        ),

                        "field_id": (
                            field_id
                        ),

                        "field_name": (
                            field.get(
                                "name"
                            )
                        ),

                        "binding_status": (
                            binding_status
                        ),

                        "source_object_id": (
                            field.get(
                                "source_object_id"
                            )
                        ),
                    },
                )


        # ====================================================
        # TABLEAU SOURCE RELATIONSHIPS
        # ====================================================

        for datasource in workbook.get(
            "data_sources",
            []
        ):

            datasource_id = (
                datasource.get(
                    "id"
                )
                or datasource.get(
                    "name"
                )
                or "unknown_datasource"
            )


            datasource_node_id = (
                datasource_nodes.get(
                    datasource_id
                )
            )


            for relationship in datasource.get(
                "relationships",
                []
            ):

                diagnostics[
                    "source_relationship_count"
                ] += 1


                relationship_id = (
                    relationship.get(
                        "id"
                    )
                )


                if not relationship_id:

                    diagnostics[
                        "unresolved_source_relationship_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        datasource_id,
                        "missing_relationship_id",
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "unresolved_source_relationships"
                        ],
                        unresolved_source_relationship_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "source_id": (
                                datasource_id
                            ),

                            "reason": (
                                "Source relationship "
                                "has no relationship ID."
                            ),
                        },
                    )

                    continue


                relationship_identifier = (
                    make_scoped_source_identifier(
                        datasource_id,
                        relationship_id,
                    )
                )


                relationship_node_id = (
                    make_node_id(
                        workbook_name,
                        "source_relationship",
                        relationship_identifier,
                    )
                )


                add_node(
                    nodes,
                    node_ids,
                    {
                        "id": (
                            relationship_node_id
                        ),

                        "type": (
                            "source_relationship"
                        ),

                        "source_id": (
                            datasource_id
                        ),

                        "relationship_id": (
                            relationship_id
                        ),

                        "relationship_status": (
                            relationship.get(
                                "relationship_status"
                            )
                        ),

                        "physical_resolution_status": (
                            relationship.get(
                                "physical_resolution_status"
                            )
                        ),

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
                            relationship.get(
                                "field_pairs",
                                []
                            )
                        ),

                        "resolved_field_pairs": (
                            relationship.get(
                                "resolved_field_pairs",
                                []
                            )
                        ),

                        "expression": (
                            relationship.get(
                                "expression"
                            )
                        ),
                    },
                )


                node_types[
                    relationship_node_id
                ] = "source_relationship"


                if datasource_node_id:

                    add_edge(
                        edges,
                        edge_ids,
                        datasource_node_id,
                        relationship_node_id,
                        "HAS_SOURCE_RELATIONSHIP",
                    )


                relationship_issues = []


                # --------------------------------------------
                # PHYSICAL OBJECT ENDPOINTS
                # --------------------------------------------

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


                first_object_node_id = (
                    physical_object_nodes.get(
                        (
                            datasource_id,
                            first_object_id,
                        )
                    )
                )


                second_object_node_id = (
                    physical_object_nodes.get(
                        (
                            datasource_id,
                            second_object_id,
                        )
                    )
                )


                if first_object_node_id:

                    add_edge(
                        edges,
                        edge_ids,
                        relationship_node_id,
                        first_object_node_id,
                        "FIRST_ENDPOINT",
                    )

                else:

                    relationship_issues.append(
                        "First physical endpoint "
                        "could not be resolved."
                    )


                if second_object_node_id:

                    add_edge(
                        edges,
                        edge_ids,
                        relationship_node_id,
                        second_object_node_id,
                        "SECOND_ENDPOINT",
                    )

                else:

                    relationship_issues.append(
                        "Second physical endpoint "
                        "could not be resolved."
                    )


                # --------------------------------------------
                # RESOLVED RELATIONSHIP FIELDS
                # --------------------------------------------

                resolved_pairs = relationship.get(
                    "resolved_field_pairs",
                    []
                )


                for pair_index, pair in enumerate(
                    resolved_pairs,
                    start=1,
                ):

                    pair_status = pair.get(
                        "resolution_status"
                    )


                    if pair_status != "RESOLVED":

                        relationship_issues.append(
                            (
                                "Relationship field pair "
                                f"{pair_index} is "
                                f"{pair_status or 'UNRESOLVED'}."
                            )
                        )

                        continue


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


                    first_field_id = (
                        first_field.get(
                            "field_id"
                        )
                    )

                    second_field_id = (
                        second_field.get(
                            "field_id"
                        )
                    )


                    first_field_node_id = (
                        source_field_nodes.get(
                            (
                                datasource_id,
                                first_field_id,
                            )
                        )
                    )


                    second_field_node_id = (
                        source_field_nodes.get(
                            (
                                datasource_id,
                                second_field_id,
                            )
                        )
                    )


                    pair_evidence = {
                        "pair_index": (
                            pair_index
                        ),

                        "operator": (
                            pair.get(
                                "operator"
                            )
                        ),

                        "endpoint_alignment": (
                            pair.get(
                                "endpoint_alignment"
                            )
                        ),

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
                    }


                    if first_field_node_id:

                        add_edge(
                            edges,
                            edge_ids,
                            relationship_node_id,
                            first_field_node_id,
                            "FIRST_RELATIONSHIP_FIELD",
                            evidence=pair_evidence,
                        )

                    else:

                        relationship_issues.append(
                            (
                                "First relationship field "
                                f"{first_field_id} could "
                                "not be resolved to a graph node."
                            )
                        )


                    if second_field_node_id:

                        add_edge(
                            edges,
                            edge_ids,
                            relationship_node_id,
                            second_field_node_id,
                            "SECOND_RELATIONSHIP_FIELD",
                            evidence=pair_evidence,
                        )

                    else:

                        relationship_issues.append(
                            (
                                "Second relationship field "
                                f"{second_field_id} could "
                                "not be resolved to a graph node."
                            )
                        )


                # --------------------------------------------
                # RELATIONSHIP QUALITY
                # --------------------------------------------

                physical_resolution_status = (
                    relationship.get(
                        "physical_resolution_status"
                    )
                )


                if (
                    physical_resolution_status
                    != "RESOLVED"
                ):

                    relationship_issues.append(
                        (
                            "Physical resolution status is "
                            f"{physical_resolution_status}."
                        )
                    )


                if relationship_issues:

                    diagnostics[
                        "unresolved_source_relationship_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        datasource_id,
                        relationship_id,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "unresolved_source_relationships"
                        ],
                        unresolved_source_relationship_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "source_id": (
                                datasource_id
                            ),

                            "relationship_id": (
                                relationship_id
                            ),

                            "first_object_id": (
                                first_object_id
                            ),

                            "second_object_id": (
                                second_object_id
                            ),

                            "physical_resolution_status": (
                                physical_resolution_status
                            ),

                            "issues": (
                                relationship_issues
                            ),
                        },
                    )


                else:

                    diagnostics[
                        "resolved_source_relationship_count"
                    ] += 1


        # ====================================================
        # PARAMETERS
        # ====================================================

        for parameter in workbook.get(
            "parameters",
            []
        ):

            parameter_id = (
                parameter.get(
                    "id"
                )
                or parameter.get(
                    "name"
                )
            )


            if not parameter_id:
                continue


            parameter_node_id = (
                make_node_id(
                    workbook_name,
                    "parameter",
                    parameter_id,
                )
            )


            add_node(
                nodes,
                node_ids,
                {
                    "id": (
                        parameter_node_id
                    ),

                    "type": (
                        "parameter"
                    ),

                    "parameter_id": (
                        parameter.get(
                            "id"
                        )
                    ),

                    "name": (
                        parameter.get(
                            "name"
                        )
                    ),

                    "datatype": (
                        parameter.get(
                            "datatype"
                        )
                    ),

                    "allowed_values": (
                        parameter.get(
                            "allowed_values",
                            []
                        )
                    ),
                },
            )


            node_types[
                parameter_node_id
            ] = "parameter"


            add_edge(
                edges,
                edge_ids,
                workbook_node_id,
                parameter_node_id,
                "CONTAINS",
            )


            register_parameter_aliases(
                global_exact_aliases,
                global_name_aliases,
                parameter.get(
                    "id"
                ),
                parameter.get(
                    "name"
                ),
                parameter_node_id,
            )


            # Used by worksheet dependencies where:
            #
            # Source ID = Parameters
            # Field ID  = [Parameter 1]

            register_identifier_aliases(
                parameter_dependency_aliases,
                parameter.get(
                    "id"
                ),
                parameter_node_id,
            )

            register_name_aliases(
                parameter_dependency_aliases,
                parameter.get(
                    "name"
                ),
                parameter_node_id,
            )


        # ====================================================
        # CALCULATION DEPENDENCIES
        # ====================================================

        for calculation in workbook.get(
            "calculations",
            []
        ):

            calculation_id = (
                calculation.get(
                    "id"
                )
            )

            datasource_id = (
                calculation.get(
                    "source_id"
                )
            )


            if not calculation_id:
                continue


            calculation_node_id = (
                source_field_nodes.get(
                    (
                        datasource_id,
                        calculation_id,
                    )
                )
            )


            if not calculation_node_id:
                continue


            formula = calculation.get(
                "formula",
                ""
            )


            references = (
                extract_formula_references(
                    formula
                )
            )


            for reference in references:

                diagnostics[
                    "formula_reference_occurrences"
                ] += 1


                resolution = resolve_reference(
                    reference,
                    datasource_id,
                    source_exact_aliases,
                    source_name_aliases,
                    global_exact_aliases,
                    global_name_aliases,
                )


                status = resolution.get(
                    "status"
                )


                # --------------------------------------------
                # UNRESOLVED
                # --------------------------------------------

                if status == "UNRESOLVED":

                    diagnostics[
                        "unresolved_formula_reference_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        calculation_id,
                        reference,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "unresolved_formula_references"
                        ],
                        unresolved_formula_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "calculation_id": (
                                calculation_id
                            ),

                            "calculation_name": (
                                calculation.get(
                                    "name"
                                )
                            ),

                            "reference": (
                                reference
                            ),

                            "formula": (
                                formula
                            ),
                        },
                    )

                    continue


                # --------------------------------------------
                # AMBIGUOUS
                # --------------------------------------------

                if status == "AMBIGUOUS":

                    diagnostics[
                        "ambiguous_formula_reference_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        calculation_id,
                        reference,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "ambiguous_formula_references"
                        ],
                        ambiguous_formula_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "calculation_id": (
                                calculation_id
                            ),

                            "calculation_name": (
                                calculation.get(
                                    "name"
                                )
                            ),

                            "reference": (
                                reference
                            ),

                            "candidates": (
                                resolution.get(
                                    "candidates",
                                    []
                                )
                            ),

                            "formula": (
                                formula
                            ),
                        },
                    )

                    continue


                # --------------------------------------------
                # RESOLVED
                # --------------------------------------------

                target_node_id = (
                    resolution.get(
                        "node_id"
                    )
                )


                if not target_node_id:
                    continue


                # --------------------------------------------
                # SELF REFERENCE
                # --------------------------------------------

                if (
                    target_node_id
                    == calculation_node_id
                ):

                    diagnostics[
                        "self_reference_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        calculation_id,
                        reference,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "self_references"
                        ],
                        self_reference_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "calculation_id": (
                                calculation_id
                            ),

                            "calculation_name": (
                                calculation.get(
                                    "name"
                                )
                            ),

                            "reference": (
                                reference
                            ),
                        },
                    )

                    continue


                diagnostics[
                    "resolved_formula_reference_count"
                ] += 1


                target_type = (
                    node_types.get(
                        target_node_id
                    )
                )


                if target_type == "parameter":

                    dependency_relationship = (
                        "REFERENCES_PARAMETER"
                    )


                elif target_type == "calculation":

                    dependency_relationship = (
                        "DEPENDS_ON"
                    )


                else:

                    dependency_relationship = (
                        "REFERENCES_FIELD"
                    )


                add_edge(
                    edges,
                    edge_ids,
                    calculation_node_id,
                    target_node_id,
                    dependency_relationship,
                    evidence=reference,
                )


        # ====================================================
        # WORKSHEETS
        # ====================================================

        for worksheet in workbook.get(
            "worksheets",
            []
        ):

            worksheet_name = (
                worksheet.get(
                    "name"
                )
            )


            if not worksheet_name:
                continue


            worksheet_node_id = (
                make_node_id(
                    workbook_name,
                    "worksheet",
                    worksheet_name,
                )
            )


            worksheet_nodes[
                worksheet_name
            ] = worksheet_node_id


            add_node(
                nodes,
                node_ids,
                {
                    "id": (
                        worksheet_node_id
                    ),

                    "type": (
                        "worksheet"
                    ),

                    "name": (
                        worksheet_name
                    ),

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

                    "mark_classes": (
                        worksheet.get(
                            "mark_classes",
                            []
                        )
                    ),

                    "filter_count": (
                        worksheet.get(
                            "filter_count",
                            0
                        )
                    ),
                },
            )


            node_types[
                worksheet_node_id
            ] = "worksheet"


            add_edge(
                edges,
                edge_ids,
                workbook_node_id,
                worksheet_node_id,
                "CONTAINS",
            )


            # ------------------------------------------------
            # WORKSHEET DEPENDENCIES
            # ------------------------------------------------

            for dependency in worksheet.get(
                "data_source_dependencies",
                []
            ):

                datasource_id = (
                    dependency.get(
                        "source_id"
                    )
                )


                for field_id in dependency.get(
                    "fields",
                    []
                ):

                    # ----------------------------------------
                    # NORMAL DATASOURCE FIELD
                    # ----------------------------------------

                    target_node_id = (
                        source_field_nodes.get(
                            (
                                datasource_id,
                                field_id,
                            )
                        )
                    )


                    if target_node_id:

                        add_edge(
                            edges,
                            edge_ids,
                            worksheet_node_id,
                            target_node_id,
                            "USES",
                        )

                        continue


                    # ----------------------------------------
                    # TABLEAU PARAMETERS PSEUDO DATASOURCE
                    # ----------------------------------------

                    if (
                        normalize(
                            datasource_id
                        )
                        == "parameters"
                    ):

                        normalized_field_id = (
                            normalize(
                                field_id
                            )
                        )


                        matches = set(
                            parameter_dependency_aliases.get(
                                normalized_field_id,
                                set()
                            )
                        )


                        if len(matches) == 1:

                            parameter_node_id = (
                                next(
                                    iter(
                                        matches
                                    )
                                )
                            )


                            add_edge(
                                edges,
                                edge_ids,
                                worksheet_node_id,
                                parameter_node_id,
                                "USES_PARAMETER",
                            )

                            continue


                        if len(matches) > 1:

                            diagnostics[
                                "ambiguous_worksheet_dependency_count"
                            ] += 1


                            diagnostic_key = (
                                workbook_name,
                                worksheet_name,
                                datasource_id,
                                field_id,
                            )


                            add_unique_diagnostic(
                                diagnostics[
                                    "ambiguous_worksheet_dependencies"
                                ],
                                ambiguous_worksheet_seen,
                                diagnostic_key,
                                {
                                    "workbook": (
                                        workbook_name
                                    ),

                                    "worksheet": (
                                        worksheet_name
                                    ),

                                    "source_id": (
                                        datasource_id
                                    ),

                                    "field_id": (
                                        field_id
                                    ),

                                    "candidates": (
                                        sorted(
                                            matches
                                        )
                                    ),
                                },
                            )

                            continue


                    # ----------------------------------------
                    # UNRESOLVED WORKSHEET DEPENDENCY
                    # ----------------------------------------

                    diagnostics[
                        "unresolved_worksheet_dependency_count"
                    ] += 1


                    diagnostic_key = (
                        workbook_name,
                        worksheet_name,
                        datasource_id,
                        field_id,
                    )


                    add_unique_diagnostic(
                        diagnostics[
                            "unresolved_worksheet_dependencies"
                        ],
                        unresolved_worksheet_seen,
                        diagnostic_key,
                        {
                            "workbook": (
                                workbook_name
                            ),

                            "worksheet": (
                                worksheet_name
                            ),

                            "source_id": (
                                datasource_id
                            ),

                            "field_id": (
                                field_id
                            ),
                        },
                    )


        # ====================================================
        # DASHBOARDS
        # ====================================================

        for dashboard in workbook.get(
            "dashboards",
            []
        ):

            dashboard_name = (
                dashboard.get(
                    "name"
                )
            )


            if not dashboard_name:
                continue


            dashboard_node_id = (
                make_node_id(
                    workbook_name,
                    "dashboard",
                    dashboard_name,
                )
            )


            add_node(
                nodes,
                node_ids,
                {
                    "id": (
                        dashboard_node_id
                    ),

                    "type": (
                        "dashboard"
                    ),

                    "name": (
                        dashboard_name
                    ),
                },
            )


            node_types[
                dashboard_node_id
            ] = "dashboard"


            add_edge(
                edges,
                edge_ids,
                workbook_node_id,
                dashboard_node_id,
                "CONTAINS",
            )


            for worksheet_name in dashboard.get(
                "worksheets",
                []
            ):

                worksheet_node_id = (
                    worksheet_nodes.get(
                        worksheet_name
                    )
                )


                if worksheet_node_id:

                    add_edge(
                        edges,
                        edge_ids,
                        dashboard_node_id,
                        worksheet_node_id,
                        "CONTAINS_WORKSHEET",
                    )


    # ========================================================
    # STATISTICS
    # ========================================================

    node_type_counts = {}


    for node in nodes:

        node_type = node.get(
            "type",
            "unknown"
        )

        node_type_counts[
            node_type
        ] = (
            node_type_counts.get(
                node_type,
                0
            )
            + 1
        )


    relationship_counts = {}


    for edge in edges:

        edge_relationship = edge.get(
            "relationship",
            "unknown"
        )

        relationship_counts[
            edge_relationship
        ] = (
            relationship_counts.get(
                edge_relationship,
                0
            )
            + 1
        )


    # ========================================================
    # QUALITY STATUS
    # ========================================================

    quality = build_quality_status(
        diagnostics
    )


    diagnostics[
        "quality_status"
    ] = quality[
        "status"
    ]


    diagnostics[
        "warnings"
    ] = quality[
        "warnings"
    ]


    # ========================================================
    # RESULT
    # ========================================================

    return {
        "schema_version": "1.3",

        "graph_type": (
            "tableau_migration_knowledge_graph"
        ),

        "source": canonical.get(
            "source",
            {}
        ),

        "canonical_schema_version": (
            canonical.get(
                "schema_version"
            )
        ),

        "statistics": {
            "node_count": len(
                nodes
            ),

            "edge_count": len(
                edges
            ),

            "node_types": (
                node_type_counts
            ),

            "relationships": (
                relationship_counts
            ),
        },

        "diagnostics": (
            diagnostics
        ),

        "nodes": (
            nodes
        ),

        "edges": (
            edges
        ),
    }