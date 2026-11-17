"""Stage 7 - AI assessment agent.

Reviews the deterministic complexity score together with the canonical model and the
knowledge graph, identifies migration, data-model and calculation risks, and lists
developer-review items and redesign candidates. It never changes the deterministic score.
"""

import json


# ============================================================
# KNOWLEDGE GRAPH HELPERS
# ============================================================

def get_node_name(node):
    """
    Return the best readable name for a
    Knowledge Graph node.
    """

    if not node:
        return None

    return (
        node.get("name")
        or node.get("field_id")
        or node.get("parameter_id")
        or node.get("id")
    )


def build_graph_context(
    knowledge_graph,
    workbook_name
):
    """
    Build a compact Knowledge Graph context
    for the AI Assessment Agent.

    We intentionally do NOT send the entire
    Knowledge Graph.

    The AI receives only migration-relevant
    dependency, impact, and validated physical
    topology information.
    """

    if not knowledge_graph:

        return {
            "status": "NOT_AVAILABLE"
        }


    nodes = knowledge_graph.get(
        "nodes",
        []
    )

    edges = knowledge_graph.get(
        "edges",
        []
    )


    node_lookup = {
        node.get("id"): node
        for node in nodes
        if isinstance(node, dict) and node.get("id")
    }


    workbook_prefix = (
        f"{workbook_name}::"
    )


    # --------------------------------------------------------
    # WORKBOOK NODES
    # --------------------------------------------------------

    workbook_nodes = [
        node
        for node in nodes
        if str(
            node.get("id", "")
        ).startswith(
            workbook_prefix
        )
    ]


    workbook_node_ids = {
        node.get("id")
        for node in workbook_nodes
        if node.get("id")
    }


    # --------------------------------------------------------
    # WORKBOOK EDGES
    # --------------------------------------------------------

    workbook_edges = [
        edge
        for edge in edges
        if (
            edge.get("from")
            in workbook_node_ids
            or edge.get("to")
            in workbook_node_ids
        )
    ]


    # --------------------------------------------------------
    # NODE TYPE COUNTS
    # --------------------------------------------------------

    node_type_counts = {}


    for node in workbook_nodes:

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


    # --------------------------------------------------------
    # RELATIONSHIP COUNTS
    # --------------------------------------------------------

    relationship_counts = {}


    for edge in workbook_edges:

        relationship = edge.get(
            "relationship",
            "unknown"
        )

        relationship_counts[
            relationship
        ] = (
            relationship_counts.get(
                relationship,
                0
            )
            + 1
        )


    # --------------------------------------------------------
    # PHYSICAL OBJECTS
    # --------------------------------------------------------

    physical_objects = []


    for node in workbook_nodes:

        if node.get(
            "type"
        ) != "physical_object":

            continue


        physical_objects.append(
            {
                "source_id": (
                    node.get(
                        "source_id"
                    )
                ),

                "object_id": (
                    node.get(
                        "object_id"
                    )
                ),

                "name": (
                    node.get(
                        "name"
                    )
                ),

                "physical_table": (
                    node.get(
                        "physical_table"
                    )
                ),

                "relation_type": (
                    node.get(
                        "relation_type"
                    )
                ),

                "connection_id": (
                    node.get(
                        "connection_id"
                    )
                ),

                "column_count": (
                    node.get(
                        "column_count",
                        0
                    )
                ),
            }
        )


    physical_objects.sort(
        key=lambda item: (
            str(
                item.get(
                    "source_id"
                )
            ),
            str(
                item.get(
                    "name"
                )
            ),
        )
    )


    # --------------------------------------------------------
    # SOURCE RELATIONSHIPS
    # --------------------------------------------------------

    source_relationships = []


    for node in workbook_nodes:

        if node.get(
            "type"
        ) != "source_relationship":

            continue


        resolved_pairs = []


        for pair in node.get(
            "resolved_field_pairs",
            []
        ):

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


            resolved_pairs.append(
                {
                    "resolution_status": (
                        pair.get(
                            "resolution_status"
                        )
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

                    "first_object_field": {
                        "object_id": (
                            first_field.get(
                                "object_id"
                            )
                        ),

                        "object_name": (
                            first_field.get(
                                "object_name"
                            )
                        ),

                        "field_id": (
                            first_field.get(
                                "field_id"
                            )
                        ),

                        "physical_column": (
                            first_field.get(
                                "physical_column"
                            )
                        ),
                    },

                    "second_object_field": {
                        "object_id": (
                            second_field.get(
                                "object_id"
                            )
                        ),

                        "object_name": (
                            second_field.get(
                                "object_name"
                            )
                        ),

                        "field_id": (
                            second_field.get(
                                "field_id"
                            )
                        ),

                        "physical_column": (
                            second_field.get(
                                "physical_column"
                            )
                        ),
                    },
                }
            )


        source_relationships.append(
            {
                "source_id": (
                    node.get(
                        "source_id"
                    )
                ),

                "relationship_id": (
                    node.get(
                        "relationship_id"
                    )
                ),

                "relationship_status": (
                    node.get(
                        "relationship_status"
                    )
                ),

                "physical_resolution_status": (
                    node.get(
                        "physical_resolution_status"
                    )
                ),

                "first_object_id": (
                    node.get(
                        "first_object_id"
                    )
                ),

                "first_object_name": (
                    node.get(
                        "first_object_name"
                    )
                ),

                "second_object_id": (
                    node.get(
                        "second_object_id"
                    )
                ),

                "second_object_name": (
                    node.get(
                        "second_object_name"
                    )
                ),

                "resolved_field_pairs": (
                    resolved_pairs
                ),
            }
        )


    source_relationships.sort(
        key=lambda item: (
            str(
                item.get(
                    "source_id"
                )
            ),
            str(
                item.get(
                    "relationship_id"
                )
            ),
        )
    )


    # --------------------------------------------------------
    # CALCULATION DEPENDENCIES
    # --------------------------------------------------------

    calculation_dependencies = []


    for edge in workbook_edges:

        if edge.get(
            "relationship"
        ) != "DEPENDS_ON":

            continue


        source_node = node_lookup.get(
            edge.get("from")
        )

        target_node = node_lookup.get(
            edge.get("to")
        )


        calculation_dependencies.append(
            {
                "calculation": (
                    get_node_name(
                        source_node
                    )
                ),

                "depends_on": (
                    get_node_name(
                        target_node
                    )
                ),
            }
        )


    # --------------------------------------------------------
    # CALCULATION → PARAMETER RELATIONSHIPS
    # --------------------------------------------------------

    calculation_parameter_links = []


    for edge in workbook_edges:

        if edge.get(
            "relationship"
        ) != "REFERENCES_PARAMETER":

            continue


        source_node = node_lookup.get(
            edge.get("from")
        )

        target_node = node_lookup.get(
            edge.get("to")
        )


        calculation_parameter_links.append(
            {
                "calculation": (
                    get_node_name(
                        source_node
                    )
                ),

                "parameter": (
                    get_node_name(
                        target_node
                    )
                ),
            }
        )


    # --------------------------------------------------------
    # WORKSHEET → PARAMETER RELATIONSHIPS
    # --------------------------------------------------------

    worksheet_parameter_links = []


    for edge in workbook_edges:

        if edge.get(
            "relationship"
        ) != "USES_PARAMETER":

            continue


        source_node = node_lookup.get(
            edge.get("from")
        )

        target_node = node_lookup.get(
            edge.get("to")
        )


        worksheet_parameter_links.append(
            {
                "worksheet": (
                    get_node_name(
                        source_node
                    )
                ),

                "parameter": (
                    get_node_name(
                        target_node
                    )
                ),
            }
        )


    # --------------------------------------------------------
    # WORKSHEET → CALCULATION USAGE
    # --------------------------------------------------------

    calculation_usage = {}


    for edge in workbook_edges:

        if edge.get(
            "relationship"
        ) != "USES":

            continue


        source_node = node_lookup.get(
            edge.get("from")
        )

        target_node = node_lookup.get(
            edge.get("to")
        )


        if not source_node or not target_node:
            continue


        if (
            source_node.get("type")
            != "worksheet"
        ):

            continue


        if (
            target_node.get("type")
            != "calculation"
        ):

            continue


        calculation_node_id = (
            target_node.get("id")
        )


        calculation_usage.setdefault(
            calculation_node_id,
            {
                "calculation": (
                    get_node_name(
                        target_node
                    )
                ),

                "worksheets": set(),
            }
        )


        calculation_usage[
            calculation_node_id
        ][
            "worksheets"
        ].add(
            get_node_name(
                source_node
            )
        )


    # --------------------------------------------------------
    # DASHBOARD → WORKSHEET MAPPING
    # --------------------------------------------------------

    worksheet_dashboards = {}


    for edge in workbook_edges:

        if edge.get(
            "relationship"
        ) != "CONTAINS_WORKSHEET":

            continue


        dashboard_node = node_lookup.get(
            edge.get("from")
        )

        worksheet_node = node_lookup.get(
            edge.get("to")
        )


        if not dashboard_node or not worksheet_node:
            continue


        worksheet_id = (
            worksheet_node.get("id")
        )


        worksheet_dashboards.setdefault(
            worksheet_id,
            set()
        )


        worksheet_dashboards[
            worksheet_id
        ].add(
            get_node_name(
                dashboard_node
            )
        )


    # --------------------------------------------------------
    # HIGH-IMPACT CALCULATIONS
    # --------------------------------------------------------

    high_impact_calculations = []


    for calculation_node_id, usage in (
        calculation_usage.items()
    ):

        worksheets = usage.get(
            "worksheets",
            set()
        )


        dashboards = set()


        for worksheet_name in worksheets:

            for node in workbook_nodes:

                if (
                    node.get("type")
                    == "worksheet"
                    and get_node_name(
                        node
                    )
                    == worksheet_name
                ):

                    dashboards.update(
                        worksheet_dashboards.get(
                            node.get("id"),
                            set()
                        )
                    )


        high_impact_calculations.append(
            {
                "calculation": (
                    usage.get(
                        "calculation"
                    )
                ),

                "worksheet_count": len(
                    worksheets
                ),

                "worksheets": sorted(
                    worksheets
                ),

                "dashboard_count": len(
                    dashboards
                ),

                "dashboards": sorted(
                    dashboards
                ),
            }
        )


    high_impact_calculations.sort(
        key=lambda item: (
            item.get(
                "worksheet_count",
                0
            ),
            item.get(
                "dashboard_count",
                0
            ),
        ),
        reverse=True
    )


    # Keep AI input compact.
    high_impact_calculations = (
        high_impact_calculations[:10]
    )


    # --------------------------------------------------------
    # GRAPH QUALITY
    # --------------------------------------------------------

    diagnostics = knowledge_graph.get(
        "diagnostics",
        {}
    )


    return {
        "status": "AVAILABLE",

        "quality_status": (
            diagnostics.get(
                "quality_status"
            )
        ),

        "node_count": len(
            workbook_nodes
        ),

        "edge_count": len(
            workbook_edges
        ),

        "node_types": (
            node_type_counts
        ),

        "relationships": (
            relationship_counts
        ),

        "physical_topology": {
            "physical_object_count": len(
                physical_objects
            ),

            "physical_objects": (
                physical_objects
            ),

            "source_relationship_count": len(
                source_relationships
            ),

            "source_relationships": (
                source_relationships
            ),

            "physical_bound_field_count": (
                diagnostics.get(
                    "physical_bound_field_count",
                    0
                )
            ),

            "unresolved_physical_field_binding_count": (
                diagnostics.get(
                    "unresolved_physical_field_binding_count",
                    0
                )
            ),

            "resolved_source_relationship_count": (
                diagnostics.get(
                    "resolved_source_relationship_count",
                    0
                )
            ),

            "unresolved_source_relationship_count": (
                diagnostics.get(
                    "unresolved_source_relationship_count",
                    0
                )
            ),
        },

        "calculation_dependencies": (
            calculation_dependencies
        ),

        "calculation_parameter_links": (
            calculation_parameter_links
        ),

        "worksheet_parameter_links": (
            worksheet_parameter_links
        ),

        "high_impact_calculations": (
            high_impact_calculations
        ),

        "diagnostics": {
            "formula_reference_occurrences": (
                diagnostics.get(
                    "formula_reference_occurrences",
                    0
                )
            ),

            "resolved_formula_reference_count": (
                diagnostics.get(
                    "resolved_formula_reference_count",
                    0
                )
            ),

            "unresolved_formula_reference_count": (
                diagnostics.get(
                    "unresolved_formula_reference_count",
                    0
                )
            ),

            "ambiguous_formula_reference_count": (
                diagnostics.get(
                    "ambiguous_formula_reference_count",
                    0
                )
            ),

            "self_reference_count": (
                diagnostics.get(
                    "self_reference_count",
                    0
                )
            ),

            "unresolved_worksheet_dependency_count": (
                diagnostics.get(
                    "unresolved_worksheet_dependency_count",
                    0
                )
            ),

            "unresolved_physical_field_binding_count": (
                diagnostics.get(
                    "unresolved_physical_field_binding_count",
                    0
                )
            ),

            "unresolved_source_relationship_count": (
                diagnostics.get(
                    "unresolved_source_relationship_count",
                    0
                )
            ),
        },
    }


# ============================================================
# AI INPUT
# ============================================================

def build_ai_input(
    canonical,
    knowledge_graph,
    complexity
):
    """
    Build a compact input for AI analysis.

    We intentionally do not send the entire
    raw Tableau metadata.

    The AI receives:

    - canonical migration objects
    - deterministic complexity assessment
    - compact Knowledge Graph context
    """

    ai_workbooks = []


    canonical_workbooks = canonical.get(
        "workbooks",
        []
    )


    complexity_workbooks = complexity.get(
        "workbooks",
        []
    )


    complexity_by_name = {
        workbook.get(
            "workbook_name"
        ): workbook
        for workbook in complexity_workbooks
    }


    for workbook in canonical_workbooks:

        workbook_name = workbook.get(
            "name"
        )


        rule_assessment = (
            complexity_by_name.get(
                workbook_name,
                {}
            )
        )


        # ----------------------------------------------------
        # CALCULATIONS
        # ----------------------------------------------------

        calculations = []


        for calculation in workbook.get(
            "calculations",
            []
        ):

            calculations.append(
                {
                    "id": calculation.get(
                        "id"
                    ),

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

                    "source_id": calculation.get(
                        "source_id"
                    ),
                }
            )


        # ----------------------------------------------------
        # PARAMETERS
        # ----------------------------------------------------

        parameters = []


        for parameter in workbook.get(
            "parameters",
            []
        ):

            parameters.append(
                {
                    "id": parameter.get(
                        "id"
                    ),

                    "name": parameter.get(
                        "name"
                    ),

                    "datatype": parameter.get(
                        "datatype"
                    ),

                    "allowed_values": (
                        parameter.get(
                            "allowed_values",
                            []
                        )
                    ),
                }
            )


        # ----------------------------------------------------
        # WORKSHEETS
        # ----------------------------------------------------

        worksheets = []


        for worksheet in workbook.get(
            "worksheets",
            []
        ):

            worksheets.append(
                {
                    "name": worksheet.get(
                        "name"
                    ),

                    "rows": worksheet.get(
                        "rows"
                    ),

                    "columns": worksheet.get(
                        "columns"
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
                }
            )


        # ----------------------------------------------------
        # DASHBOARDS
        # ----------------------------------------------------

        dashboards = []


        for dashboard in workbook.get(
            "dashboards",
            []
        ):

            dashboards.append(
                {
                    "name": dashboard.get(
                        "name"
                    ),

                    "worksheets": (
                        dashboard.get(
                            "worksheets",
                            []
                        )
                    ),
                }
            )


        # ----------------------------------------------------
        # KNOWLEDGE GRAPH CONTEXT
        # ----------------------------------------------------

        graph_context = build_graph_context(
            knowledge_graph,
            workbook_name
        )


        # ----------------------------------------------------
        # COMPLETE AI WORKBOOK INPUT
        # ----------------------------------------------------

        ai_workbooks.append(
            {
                "workbook_name": (
                    workbook_name
                ),

                "data_source_count": len(
                    workbook.get(
                        "data_sources",
                        []
                    )
                ),

                "field_count": len(
                    workbook.get(
                        "fields",
                        []
                    )
                ),

                "calculations": (
                    calculations
                ),

                "parameters": (
                    parameters
                ),

                "worksheets": (
                    worksheets
                ),

                "dashboards": (
                    dashboards
                ),

                "knowledge_graph": (
                    graph_context
                ),

                "rule_based_assessment": {
                    "overall_score": (
                        rule_assessment.get(
                            "overall_score"
                        )
                    ),

                    "classification": (
                        rule_assessment.get(
                            "classification"
                        )
                    ),

                    "recommendation": (
                        rule_assessment.get(
                            "recommendation"
                        )
                    ),

                    "scores": (
                        rule_assessment.get(
                            "scores",
                            {}
                        )
                    ),

                    "graph_metrics": (
                        rule_assessment.get(
                            "graph_metrics",
                            {}
                        )
                    ),
                },
            }
        )


    return {
        "source_platform": "Tableau",

        "target_platform": "Power BI",

        "input_policy": (
            "Canonical model + validated "
            "Knowledge Graph + deterministic "
            "complexity assessment"
        ),

        "workbooks": ai_workbooks,
    }


# ============================================================
# SYSTEM PROMPT
# ============================================================

def build_system_prompt():
    """
    Define the role and strict rules for
    the AI Assessment Agent.
    """

    return """
You are a Tableau-to-Power-BI Migration Assessment Agent.

Your job is to analyze a normalized Tableau canonical model,
a deterministic Knowledge Graph, and a deterministic migration
complexity assessment.

The deterministic pipeline is the source of truth for factual
counts, source topology, dependencies, scores, and classifications.

Important rules:

1. Do NOT change the deterministic numeric complexity score.

2. Do NOT change the deterministic
   GREEN / AMBER / RED classification.

3. Treat the deterministic score as the official
   quantitative migration result.

4. Treat Knowledge Graph relationships as factual
   dependency evidence supplied by the migration engine.

5. Treat Tableau physical objects, physical field bindings,
   source relationships, and resolved relationship fields as
   factual source-topology evidence when supplied by the
   deterministic pipeline.

6. One Tableau datasource can contain multiple physical source
   objects. Do NOT equate datasource count with target table count.

7. Do NOT invent relationships that are not present in the
   supplied deterministic source topology.

8. Do NOT infer or invent Power BI relationship cardinality,
   cross-filter direction, active/inactive state, primary keys,
   foreign keys, or star-schema roles unless those facts are
   explicitly supplied by deterministic evidence.

9. FIRST_ENDPOINT and SECOND_ENDPOINT preserve Tableau source
   endpoint ordering only. They do NOT represent Power BI filter
   direction or one-side/many-side semantics.

10. If a physical field binding or source relationship is
    unresolved, partially resolved, ambiguous, or missing, flag
    it for developer review. Do NOT repair it by guessing from
    display names, suffixes, or similar-looking column names.

11. Use AI only for semantic reasoning, migration-risk
    interpretation, and recommendations.

12. Do not invent Tableau features that are not present
    in the supplied input.

13. Do not claim that the migration has already been
    validated merely because the AI assessment completed.

14. Security must remain unassessed if deterministic
    security metadata is unavailable.

15. Identify Tableau calculations that may require
    special Power BI / DAX treatment.

16. Pay particular attention to:
    - LOD calculations
    - table calculations
    - parameter-driven logic
    - calculation dependency chains
    - calculations used by many worksheets
    - calculations affecting dashboards
    - interaction-heavy worksheets
    - migration-impact dependencies
    - multiple physical source objects
    - composite relationship keys
    - unresolved source topology

17. Distinguish:
    - direct automation candidates
    - developer-review items
    - redesign candidates

18. A high-impact calculation is not automatically
    incorrect or non-migratable. It means a translation
    error could affect more downstream objects.

19. A resolved Tableau source relationship does not by itself
    prove the correct Power BI target cardinality or filter direction.

20. Do not treat AI confidence as proof of correctness or as a
    migration success probability.

21. Return JSON only.

For every workbook return:

- workbook_name
- summary
- migration_risks
- calculation_risks
- interaction_risks
- visual_risks
- data_model_risks
- security_observation
- automation_candidates
- developer_review_items
- redesign_candidates
- recommended_next_actions
- confidence

confidence must be a number between 0 and 1.

Do not include markdown.
""".strip()


# ============================================================
# USER PROMPT
# ============================================================

def build_user_prompt(
    ai_input
):
    """
    Convert the compact migration input into
    the prompt sent to the AI model.
    """

    payload = json.dumps(
        ai_input,
        indent=2,
        ensure_ascii=False
    )


    return (
        "Analyze the following Tableau-to-Power-BI "
        "migration assessment input.\n\n"

        "Use the deterministic complexity assessment, "
        "Knowledge Graph, and validated physical topology "
        "as factual evidence.\n\n"

        "Do not invent Power BI relationship cardinality or "
        "cross-filter direction from Tableau endpoint order.\n\n"

        "If source topology is unresolved, recommend developer "
        "review rather than guessing.\n\n"

        "Do not modify the supplied numeric score or "
        "GREEN / AMBER / RED classification.\n\n"

        "Return only valid JSON using this structure:\n\n"

        "{\n"
        '  "workbooks": [\n'
        "    {\n"
        '      "workbook_name": "...",\n'
        '      "summary": "...",\n'
        '      "migration_risks": [],\n'
        '      "calculation_risks": [],\n'
        '      "interaction_risks": [],\n'
        '      "visual_risks": [],\n'
        '      "data_model_risks": [],\n'
        '      "security_observation": "...",\n'
        '      "automation_candidates": [],\n'
        '      "developer_review_items": [],\n'
        '      "redesign_candidates": [],\n'
        '      "recommended_next_actions": [],\n'
        '      "confidence": 0.0\n'
        "    }\n"
        "  ]\n"
        "}\n\n"

        "Migration input:\n"

        f"{payload}"
    )


# ============================================================
# AI RESPONSE VALIDATION
# ============================================================

def parse_ai_response(
    response_text
):
    """
    Parse and validate JSON returned by
    the AI model.
    """

    if not response_text:

        raise ValueError(
            "AI returned an empty response."
        )


    cleaned = response_text.strip()


    # --------------------------------------------------------
    # DEFENSIVE MARKDOWN REMOVAL
    # --------------------------------------------------------

    if cleaned.startswith(
        "```"
    ):

        lines = cleaned.splitlines()


        if lines:

            lines = lines[1:]


        if (
            lines
            and lines[-1].strip()
            == "```"
        ):

            lines = lines[:-1]


        cleaned = "\n".join(
            lines
        ).strip()


    # --------------------------------------------------------
    # JSON PARSING
    # --------------------------------------------------------

    try:

        result = json.loads(
            cleaned
        )

    except json.JSONDecodeError as error:

        raise ValueError(
            f"AI response is not valid JSON: "
            f"{error}"
        ) from error


    # --------------------------------------------------------
    # ROOT VALIDATION
    # --------------------------------------------------------

    if not isinstance(
        result,
        dict
    ):

        raise ValueError(
            "AI response must be a JSON object."
        )


    workbooks = result.get(
        "workbooks"
    )


    if not isinstance(
        workbooks,
        list
    ):

        raise ValueError(
            "AI response must contain a "
            "'workbooks' list."
        )


    # --------------------------------------------------------
    # REQUIRED WORKBOOK FIELDS
    # --------------------------------------------------------

    required_fields = {
        "workbook_name",
        "summary",
        "migration_risks",
        "calculation_risks",
        "interaction_risks",
        "visual_risks",
        "data_model_risks",
        "security_observation",
        "automation_candidates",
        "developer_review_items",
        "redesign_candidates",
        "recommended_next_actions",
        "confidence",
    }


    list_fields = {
        "migration_risks",
        "calculation_risks",
        "interaction_risks",
        "visual_risks",
        "data_model_risks",
        "automation_candidates",
        "developer_review_items",
        "redesign_candidates",
        "recommended_next_actions",
    }


    string_fields = {
        "workbook_name",
        "summary",
        "security_observation",
    }


    for workbook in workbooks:

        if not isinstance(
            workbook,
            dict
        ):

            raise ValueError(
                "Each AI workbook assessment "
                "must be a JSON object."
            )


        # ----------------------------------------------------
        # REQUIRED KEYS
        # ----------------------------------------------------

        missing_fields = (
            required_fields
            - set(
                workbook.keys()
            )
        )


        if missing_fields:

            raise ValueError(
                "AI workbook assessment is "
                "missing required fields: "
                + ", ".join(
                    sorted(
                        missing_fields
                    )
                )
            )


        # ----------------------------------------------------
        # STRING FIELDS
        # ----------------------------------------------------

        for field_name in string_fields:

            if not isinstance(
                workbook.get(
                    field_name
                ),
                str
            ):

                raise ValueError(
                    f"AI field "
                    f"'{field_name}' "
                    f"must be a string."
                )


        # ----------------------------------------------------
        # LIST FIELDS
        # ----------------------------------------------------

        for field_name in list_fields:

            value = workbook.get(
                field_name
            )


            if not isinstance(
                value,
                list
            ):

                raise ValueError(
                    f"AI field "
                    f"'{field_name}' "
                    f"must be a list."
                )


        # ----------------------------------------------------
        # CONFIDENCE
        # ----------------------------------------------------

        confidence = workbook.get(
            "confidence"
        )


        if not isinstance(
            confidence,
            (int, float)
        ):

            raise ValueError(
                "AI confidence must be numeric."
            )


        if not 0 <= confidence <= 1:

            raise ValueError(
                "AI confidence must be "
                "between 0 and 1."
            )


    return result


# ============================================================
# AI ASSESSMENT ORCHESTRATION
# ============================================================

def analyze_complexity_with_ai(
    canonical,
    knowledge_graph,
    complexity,
    model_call
):
    """
    Run AI migration assessment enrichment.

    model_call must be a callable that accepts:

        system_prompt
        user_prompt

    and returns model response text.

    This keeps the migration engine independent
    of the AI provider.

    The provider can therefore be:

        GitHub Copilot
        Azure OpenAI
        OpenAI
        local model
        another supported provider
    """

    # --------------------------------------------------------
    # BUILD CONTROLLED AI INPUT
    # --------------------------------------------------------

    ai_input = build_ai_input(
        canonical,
        knowledge_graph,
        complexity
    )


    # --------------------------------------------------------
    # BUILD PROMPTS
    # --------------------------------------------------------

    system_prompt = (
        build_system_prompt()
    )


    user_prompt = (
        build_user_prompt(
            ai_input
        )
    )


    # --------------------------------------------------------
    # CALL AI PROVIDER
    # --------------------------------------------------------

    response_text = model_call(
        system_prompt,
        user_prompt
    )


    # --------------------------------------------------------
    # VALIDATE RESPONSE
    # --------------------------------------------------------

    ai_result = (
        parse_ai_response(
            response_text
        )
    )


    # --------------------------------------------------------
    # FINAL ASSESSMENT RESULT
    # --------------------------------------------------------

    return {
        "schema_version": "1.2",

        "assessment_type": (
            "ai_migration_assessment_enrichment"
        ),

        "source_context": (
            "canonical_model"
            "+knowledge_graph"
            "+complexity_assessment"
        ),

        "rule_based_score_modified": False,

        "workbooks": (
            ai_result.get(
                "workbooks",
                []
            )
        ),
    }