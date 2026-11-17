"""Stage 6 - deterministic complexity assessment.

Scores the data model, calculations, visuals and interactions (plus security status) and
classifies the workbook GREEN / AMBER / RED. The thresholds are a proof-of-concept heuristic
and should be calibrated against real effort before being quoted as estimates.
"""

def contains_any(text, keywords):
    """
    Case-insensitive keyword detection.
    """

    if not text:
        return False

    text_upper = str(text).upper()

    return any(
        keyword.upper() in text_upper
        for keyword in keywords
    )


# ============================================================
# KNOWLEDGE GRAPH METRICS
# ============================================================

def calculate_dependency_depth(
    calculation_nodes,
    dependency_edges,
):
    """
    Calculate the maximum calculation dependency depth.

    Example:

        Calculation C
            ↓ depends on
        Calculation B
            ↓ depends on
        Calculation A

    Maximum dependency depth = 2

    Also detects circular dependencies.
    """

    adjacency = {
        node_id: []
        for node_id in calculation_nodes
    }


    for edge in dependency_edges:

        source = edge.get("from")
        target = edge.get("to")

        if (
            source in calculation_nodes
            and target in calculation_nodes
        ):

            adjacency.setdefault(
                source,
                []
            ).append(
                target
            )


    memo = {}

    visiting = set()

    cycle_detected = False


    def depth(node_id):

        nonlocal cycle_detected


        if node_id in memo:
            return memo[node_id]


        if node_id in visiting:

            cycle_detected = True

            return 0


        visiting.add(
            node_id
        )


        dependencies = adjacency.get(
            node_id,
            []
        )


        if not dependencies:

            result = 0

        else:

            result = max(
                1 + depth(
                    dependency
                )
                for dependency in dependencies
            )


        visiting.remove(
            node_id
        )


        memo[node_id] = result

        return result


    maximum_depth = 0


    for node_id in calculation_nodes:

        maximum_depth = max(
            maximum_depth,
            depth(node_id)
        )


    return {
        "max_dependency_depth": maximum_depth,
        "cycle_detected": cycle_detected,
    }


def get_graph_metrics(
    knowledge_graph,
    workbook_name,
):
    """
    Extract migration complexity signals
    from the Knowledge Graph for one workbook.

    Includes both dependency metrics and
    physical source-topology metrics.
    """

    if not knowledge_graph:

        return {
            "status": "NOT_AVAILABLE",

            "graph_quality_status": (
                "NOT_AVAILABLE"
            ),

            "physical_object_count": 0,

            "physical_bound_field_count": 0,

            "source_relationship_count": 0,

            "resolved_source_relationship_count": 0,

            "unresolved_source_relationship_count": 0,

            "source_relationship_field_pair_count": 0,

            "composite_relationship_count": 0,

            "calculation_dependency_count": 0,

            "calculations_with_dependencies": 0,

            "field_reference_count": 0,

            "parameter_reference_count": 0,

            "worksheet_calculation_use_count": 0,

            "worksheet_parameter_use_count": 0,

            "dashboard_worksheet_count": 0,

            "max_dependency_depth": 0,

            "cycle_detected": False,
        }


    node_lookup = {
        node.get("id"): node
        for node in knowledge_graph.get(
            "nodes",
            []
        )
        if node.get("id")
    }


    workbook_prefix = (
        f"{workbook_name}::"
    )


    calculation_nodes = {
        node_id
        for node_id, node
        in node_lookup.items()
        if (
            node_id.startswith(
                workbook_prefix
            )
            and node.get("type")
            == "calculation"
        )
    }


    worksheet_nodes = {
        node_id
        for node_id, node
        in node_lookup.items()
        if (
            node_id.startswith(
                workbook_prefix
            )
            and node.get("type")
            == "worksheet"
        )
    }


    parameter_nodes = {
        node_id
        for node_id, node
        in node_lookup.items()
        if (
            node_id.startswith(
                workbook_prefix
            )
            and node.get("type")
            == "parameter"
        )
    }


    physical_object_nodes = {
        node_id
        for node_id, node
        in node_lookup.items()
        if (
            node_id.startswith(
                workbook_prefix
            )
            and node.get("type")
            == "physical_object"
        )
    }


    source_relationship_nodes = {
        node_id: node
        for node_id, node
        in node_lookup.items()
        if (
            node_id.startswith(
                workbook_prefix
            )
            and node.get("type")
            == "source_relationship"
        )
    }


    relevant_edges = [
        edge
        for edge in knowledge_graph.get(
            "edges",
            []
        )
        if (
            str(
                edge.get("from", "")
            ).startswith(
                workbook_prefix
            )
            or
            str(
                edge.get("to", "")
            ).startswith(
                workbook_prefix
            )
        )
    ]


    dependency_edges = [
        edge
        for edge in relevant_edges
        if edge.get(
            "relationship"
        ) == "DEPENDS_ON"
    ]


    calculations_with_dependencies = {
        edge.get("from")
        for edge in dependency_edges
        if edge.get("from")
    }


    field_reference_count = sum(
        1
        for edge in relevant_edges
        if edge.get(
            "relationship"
        ) == "REFERENCES_FIELD"
    )


    parameter_reference_count = sum(
        1
        for edge in relevant_edges
        if edge.get(
            "relationship"
        ) == "REFERENCES_PARAMETER"
    )


    worksheet_calculation_use_count = sum(
        1
        for edge in relevant_edges
        if (
            edge.get(
                "relationship"
            ) == "USES"
            and edge.get("from")
            in worksheet_nodes
            and edge.get("to")
            in calculation_nodes
        )
    )


    worksheet_parameter_use_count = sum(
        1
        for edge in relevant_edges
        if (
            edge.get(
                "relationship"
            ) == "USES_PARAMETER"
            and edge.get("from")
            in worksheet_nodes
            and edge.get("to")
            in parameter_nodes
        )
    )


    dashboard_worksheet_count = sum(
        1
        for edge in relevant_edges
        if edge.get(
            "relationship"
        ) == "CONTAINS_WORKSHEET"
    )


    physical_bound_field_count = sum(
        1
        for edge in relevant_edges
        if (
            edge.get(
                "relationship"
            ) == "HAS_BOUND_FIELD"
            and edge.get("from")
            in physical_object_nodes
        )
    )


    resolved_source_relationship_count = sum(
        1
        for node in source_relationship_nodes.values()
        if node.get(
            "physical_resolution_status"
        ) == "RESOLVED"
    )


    unresolved_source_relationship_count = (
        len(
            source_relationship_nodes
        )
        - resolved_source_relationship_count
    )


    source_relationship_field_pair_count = sum(
        len(
            node.get(
                "field_pairs",
                []
            )
        )
        for node in source_relationship_nodes.values()
    )


    composite_relationship_count = sum(
        1
        for node in source_relationship_nodes.values()
        if len(
            node.get(
                "field_pairs",
                []
            )
        ) > 1
    )


    dependency_analysis = (
        calculate_dependency_depth(
            calculation_nodes,
            dependency_edges,
        )
    )


    return {
        "status": "AVAILABLE",

        "graph_quality_status": (
            knowledge_graph.get(
                "diagnostics",
                {}
            ).get(
                "quality_status"
            )
        ),

        "physical_object_count": len(
            physical_object_nodes
        ),

        "physical_bound_field_count": (
            physical_bound_field_count
        ),

        "source_relationship_count": len(
            source_relationship_nodes
        ),

        "resolved_source_relationship_count": (
            resolved_source_relationship_count
        ),

        "unresolved_source_relationship_count": (
            unresolved_source_relationship_count
        ),

        "source_relationship_field_pair_count": (
            source_relationship_field_pair_count
        ),

        "composite_relationship_count": (
            composite_relationship_count
        ),

        "calculation_dependency_count": len(
            dependency_edges
        ),

        "calculations_with_dependencies": len(
            calculations_with_dependencies
        ),

        "field_reference_count": (
            field_reference_count
        ),

        "parameter_reference_count": (
            parameter_reference_count
        ),

        "worksheet_calculation_use_count": (
            worksheet_calculation_use_count
        ),

        "worksheet_parameter_use_count": (
            worksheet_parameter_use_count
        ),

        "dashboard_worksheet_count": (
            dashboard_worksheet_count
        ),

        "max_dependency_depth": (
            dependency_analysis[
                "max_dependency_depth"
            ]
        ),

        "cycle_detected": (
            dependency_analysis[
                "cycle_detected"
            ]
        ),
    }


# ============================================================
# DATA MODEL COMPLEXITY
# ============================================================

def score_data_model(
    workbook,
    graph_metrics,
):
    """
    Score data-model migration complexity.

    The score uses the strongest structural signal
    instead of adding points independently for every
    correlated metric. This avoids double-counting a
    normal multi-table model simply because tables and
    relationships naturally appear together.
    """

    data_sources = workbook.get(
        "data_sources",
        []
    )


    datasource_count = len(
        data_sources
    )


    field_count = len(
        workbook.get(
            "fields",
            []
        )
    )


    physical_object_count = sum(
        len(
            datasource.get(
                "physical_objects",
                []
            )
        )
        for datasource in data_sources
    )


    relationships = [
        relationship
        for datasource in data_sources
        for relationship in datasource.get(
            "relationships",
            []
        )
    ]


    source_relationship_count = len(
        relationships
    )


    resolved_source_relationship_count = sum(
        1
        for relationship in relationships
        if relationship.get(
            "physical_resolution_status"
        ) == "RESOLVED"
    )


    unresolved_source_relationship_count = (
        source_relationship_count
        - resolved_source_relationship_count
    )


    source_relationship_field_pair_count = sum(
        len(
            relationship.get(
                "field_pairs",
                []
            )
        )
        for relationship in relationships
    )


    composite_relationship_count = sum(
        1
        for relationship in relationships
        if len(
            relationship.get(
                "field_pairs",
                []
            )
        ) > 1
    )


    physical_bound_field_count = sum(
        1
        for field in workbook.get(
            "fields",
            []
        )
        if field.get(
            "physical_binding_status"
        ) == "BOUND"
    )


    # --------------------------------------------------------
    # STRUCTURAL BANDS
    #
    # These signals overlap. We therefore take the
    # strongest band instead of summing them.
    # --------------------------------------------------------

    if datasource_count >= 4:
        datasource_band = 2

    elif datasource_count >= 2:
        datasource_band = 1

    else:
        datasource_band = 0


    if (
        physical_object_count >= 10
        or source_relationship_count >= 10
    ):
        topology_band = 3

    elif (
        physical_object_count >= 5
        or source_relationship_count >= 4
    ):
        topology_band = 2

    elif (
        physical_object_count >= 2
        or source_relationship_count >= 1
    ):
        topology_band = 1

    else:
        topology_band = 0


    if field_count > 100:
        field_band = 2

    elif field_count > 50:
        field_band = 1

    else:
        field_band = 0


    structural_band = max(
        datasource_band,
        topology_band,
        field_band,
    )


    score = 1 + structural_band

    reasons = []


    # --------------------------------------------------------
    # EXPLAIN THE ACTUAL SOURCE MODEL
    # --------------------------------------------------------

    reasons.append(
        f"Tableau datasource containers: "
        f"{datasource_count}."
    )


    if physical_object_count > 0:

        reasons.append(
            f"Physical source objects detected: "
            f"{physical_object_count}."
        )

    else:

        reasons.append(
            "Physical source-object topology is not "
            "available in the canonical model."
        )


    if source_relationship_count > 0:

        reasons.append(
            f"Source relationships detected: "
            f"{source_relationship_count} "
            f"({resolved_source_relationship_count} "
            f"resolved, "
            f"{unresolved_source_relationship_count} "
            f"unresolved)."
        )


    if composite_relationship_count > 0:

        reasons.append(
            f"Composite relationship keys detected: "
            f"{composite_relationship_count}."
        )


    if field_count > 50:

        reasons.append(
            f"High field count detected: "
            f"{field_count}."
        )


    # --------------------------------------------------------
    # EXTRA MIGRATION RISK SIGNALS
    #
    # These are not ordinary structural-size signals, so
    # they may increase the score separately.
    # --------------------------------------------------------

    if composite_relationship_count > 0:
        score += 1


    if unresolved_source_relationship_count > 0:

        score += 1

        reasons.append(
            "One or more source relationships require "
            "review because their physical fields were "
            "not fully resolved."
        )


    # --------------------------------------------------------
    # KNOWLEDGE GRAPH CONSISTENCY
    # --------------------------------------------------------

    topology_consistency_status = (
        "NOT_AVAILABLE"
    )


    if graph_metrics.get(
        "status"
    ) == "AVAILABLE":

        graph_physical_object_count = (
            graph_metrics.get(
                "physical_object_count",
                0
            )
        )

        graph_relationship_count = (
            graph_metrics.get(
                "source_relationship_count",
                0
            )
        )

        graph_resolved_relationship_count = (
            graph_metrics.get(
                "resolved_source_relationship_count",
                0
            )
        )


        if (
            graph_physical_object_count
            == physical_object_count
            and graph_relationship_count
            == source_relationship_count
            and graph_resolved_relationship_count
            == resolved_source_relationship_count
        ):

            topology_consistency_status = (
                "PASS"
            )

        else:

            topology_consistency_status = (
                "MISMATCH"
            )

            score += 1

            reasons.append(
                "Canonical and Knowledge Graph topology "
                "counts do not match and require review."
            )


    score = min(
        score,
        5
    )


    return {
        "score": score,

        "data_source_count": (
            datasource_count
        ),

        "physical_object_count": (
            physical_object_count
        ),

        "source_relationship_count": (
            source_relationship_count
        ),

        "resolved_source_relationship_count": (
            resolved_source_relationship_count
        ),

        "unresolved_source_relationship_count": (
            unresolved_source_relationship_count
        ),

        "source_relationship_field_pair_count": (
            source_relationship_field_pair_count
        ),

        "composite_relationship_count": (
            composite_relationship_count
        ),

        "physical_bound_field_count": (
            physical_bound_field_count
        ),

        "field_count": (
            field_count
        ),

        "datasource_band": (
            datasource_band
        ),

        "topology_band": (
            topology_band
        ),

        "field_volume_band": (
            field_band
        ),

        "structural_band": (
            structural_band
        ),

        "topology_consistency_status": (
            topology_consistency_status
        ),

        "reasons": reasons,
    }


# ============================================================
# CALCULATION COMPLEXITY
# ============================================================

def score_calculations(
    workbook,
    graph_metrics,
):
    """
    Score calculation migration complexity.

    Uses both formula inspection and
    Knowledge Graph dependency information.
    """

    calculations = workbook.get(
        "calculations",
        []
    )


    calculation_count = len(
        calculations
    )

    lod_count = 0

    table_calculation_count = 0

    parameter_calculation_count = 0

    date_calculation_count = 0


    lod_keywords = [
        "{ FIXED",
        "{FIXED",
        "{ INCLUDE",
        "{INCLUDE",
        "{ EXCLUDE",
        "{EXCLUDE",
    ]


    table_calc_keywords = [
        "RANK(",
        "WINDOW_",
        "LOOKUP(",
        "RUNNING_",
        "INDEX(",
        "SIZE(",
        "FIRST(",
        "LAST(",
    ]


    date_keywords = [
        "DATEADD(",
        "DATEDIFF(",
        "DATETRUNC(",
        "DATEPART(",
        "YEAR(",
        "MONTH(",
        "DAY(",
    ]


    for calculation in calculations:

        formula = calculation.get(
            "formula",
            ""
        )


        if contains_any(
            formula,
            lod_keywords
        ):

            lod_count += 1


        if contains_any(
            formula,
            table_calc_keywords
        ):

            table_calculation_count += 1


        if (
            "[PARAMETERS]."
            in formula.upper()
        ):

            parameter_calculation_count += 1


        if contains_any(
            formula,
            date_keywords
        ):

            date_calculation_count += 1


    score = 1

    reasons = []


    # --------------------------------------------------------
    # VOLUME
    # --------------------------------------------------------

    if calculation_count > 10:

        score += 1

        reasons.append(
            f"Calculation count is "
            f"{calculation_count}."
        )


    if calculation_count > 30:

        score += 1


    # --------------------------------------------------------
    # TABLEAU-SPECIFIC COMPLEXITY
    # --------------------------------------------------------

    if lod_count > 0:

        score += 1

        reasons.append(
            f"LOD expressions detected: "
            f"{lod_count}"
        )


    if table_calculation_count > 0:

        score += 1

        reasons.append(
            f"Table calculations detected: "
            f"{table_calculation_count}"
        )


    if parameter_calculation_count > 0:

        reasons.append(
            f"Parameter-driven calculations "
            f"detected: "
            f"{parameter_calculation_count}"
        )


    if date_calculation_count > 0:

        reasons.append(
            f"Date calculations detected: "
            f"{date_calculation_count}"
        )


    # --------------------------------------------------------
    # KNOWLEDGE GRAPH COMPLEXITY
    # --------------------------------------------------------

    dependency_count = (
        graph_metrics.get(
            "calculation_dependency_count",
            0
        )
    )

    dependent_calculation_count = (
        graph_metrics.get(
            "calculations_with_dependencies",
            0
        )
    )

    max_dependency_depth = (
        graph_metrics.get(
            "max_dependency_depth",
            0
        )
    )

    cycle_detected = (
        graph_metrics.get(
            "cycle_detected",
            False
        )
    )


    if dependency_count > 0:

        reasons.append(
            f"Calculation dependency "
            f"relationships detected: "
            f"{dependency_count}"
        )


    if dependent_calculation_count > 0:

        reasons.append(
            f"Calculations depending on other "
            f"calculations: "
            f"{dependent_calculation_count}"
        )


    if max_dependency_depth > 0:

        reasons.append(
            f"Maximum calculation dependency "
            f"depth: "
            f"{max_dependency_depth}"
        )


    # Graph complexity can raise the calculation score
    # by one point when dependency structure is substantial.

    if (
        dependency_count >= 20
        or max_dependency_depth >= 3
        or cycle_detected
    ):

        score += 1


    if cycle_detected:

        reasons.append(
            "Circular calculation dependency "
            "detected."
        )


    score = min(
        score,
        5
    )


    if not reasons:

        reasons.append(
            "Low calculation complexity detected."
        )


    return {
        "score": score,

        "calculation_count": (
            calculation_count
        ),

        "lod_count": (
            lod_count
        ),

        "table_calculation_count": (
            table_calculation_count
        ),

        "parameter_calculation_count": (
            parameter_calculation_count
        ),

        "date_calculation_count": (
            date_calculation_count
        ),

        "calculation_dependency_count": (
            dependency_count
        ),

        "calculations_with_dependencies": (
            dependent_calculation_count
        ),

        "max_dependency_depth": (
            max_dependency_depth
        ),

        "cycle_detected": (
            cycle_detected
        ),

        "reasons": reasons,
    }


# ============================================================
# VISUAL COMPLEXITY
# ============================================================

def score_visuals(
    workbook
):
    """
    Score report and visualization complexity.
    """

    worksheets = workbook.get(
        "worksheets",
        []
    )

    dashboards = workbook.get(
        "dashboards",
        []
    )


    worksheet_count = len(
        worksheets
    )

    dashboard_count = len(
        dashboards
    )


    mark_classes = set()


    for worksheet in worksheets:

        for mark_class in worksheet.get(
            "mark_classes",
            []
        ):

            if mark_class:

                mark_classes.add(
                    mark_class
                )


    score = 1

    reasons = []


    if worksheet_count > 5:

        score += 1

        reasons.append(
            f"Worksheet count is "
            f"{worksheet_count}."
        )


    if worksheet_count > 15:

        score += 1


    if dashboard_count > 2:

        score += 1

        reasons.append(
            f"Dashboard count is "
            f"{dashboard_count}."
        )


    if len(mark_classes) > 4:

        score += 1

        reasons.append(
            f"Multiple visual mark types "
            f"detected: "
            f"{len(mark_classes)}"
        )


    score = min(
        score,
        5
    )


    if not reasons:

        reasons.append(
            "Visual structure appears "
            "relatively simple."
        )


    return {
        "score": score,

        "worksheet_count": (
            worksheet_count
        ),

        "dashboard_count": (
            dashboard_count
        ),

        "mark_classes": sorted(
            mark_classes
        ),

        "mark_class_count": len(
            mark_classes
        ),

        "reasons": reasons,
    }


# ============================================================
# INTERACTION COMPLEXITY
# ============================================================

def score_interactions(
    workbook,
    graph_metrics,
):
    """
    Score Tableau interaction complexity.

    Uses normal workbook metadata plus
    Knowledge Graph parameter relationships.
    """

    parameters = workbook.get(
        "parameters",
        []
    )

    worksheets = workbook.get(
        "worksheets",
        []
    )

    dashboards = workbook.get(
        "dashboards",
        []
    )


    parameter_count = len(
        parameters
    )


    filter_count = sum(
        worksheet.get(
            "filter_count",
            0
        )
        for worksheet in worksheets
    )


    canonical_dashboard_worksheet_count = sum(
        len(
            dashboard.get(
                "worksheets",
                []
            )
        )
        for dashboard in dashboards
    )


    graph_dashboard_worksheet_count = (
        graph_metrics.get(
            "dashboard_worksheet_count",
            0
        )
    )


    if (
        graph_metrics.get(
            "status"
        )
        == "AVAILABLE"
    ):

        dashboard_worksheet_count = (
            graph_dashboard_worksheet_count
        )

    else:

        dashboard_worksheet_count = (
            canonical_dashboard_worksheet_count
        )


    parameter_reference_count = (
        graph_metrics.get(
            "parameter_reference_count",
            0
        )
    )


    worksheet_parameter_use_count = (
        graph_metrics.get(
            "worksheet_parameter_use_count",
            0
        )
    )


    score = 1

    reasons = []


    if parameter_count > 0:

        score += 1

        reasons.append(
            f"Parameters detected: "
            f"{parameter_count}"
        )


    if filter_count > 5:

        score += 1

        reasons.append(
            f"Worksheet filters detected: "
            f"{filter_count}"
        )


    if filter_count > 15:

        score += 1

        reasons.append(
            "High number of worksheet "
            "filters detected."
        )


    if dashboard_worksheet_count > 8:

        score += 1

        reasons.append(
            f"Dashboard worksheet components "
            f"detected: "
            f"{dashboard_worksheet_count}"
        )


    if parameter_reference_count > 0:

        reasons.append(
            f"Calculation-to-parameter "
            f"relationships detected: "
            f"{parameter_reference_count}"
        )


    if worksheet_parameter_use_count > 0:

        reasons.append(
            f"Worksheet-to-parameter "
            f"relationships detected: "
            f"{worksheet_parameter_use_count}"
        )


    score = min(
        score,
        5
    )


    if not reasons:

        reasons.append(
            "Limited interaction complexity "
            "detected."
        )


    return {
        "score": score,

        "parameter_count": (
            parameter_count
        ),

        "filter_count": (
            filter_count
        ),

        "dashboard_worksheet_count": (
            dashboard_worksheet_count
        ),

        "parameter_reference_count": (
            parameter_reference_count
        ),

        "worksheet_parameter_use_count": (
            worksheet_parameter_use_count
        ),

        "reasons": reasons,
    }


# ============================================================
# SECURITY
# ============================================================

def score_security(
    workbook
):
    """
    Security remains explicitly unassessed
    until the canonical model contains enough
    security metadata.
    """

    return {
        "score": None,

        "status": "NOT_ASSESSED",

        "reasons": [
            (
                "Security metadata is not yet "
                "available in the canonical model."
            )
        ],
    }


# ============================================================
# CLASSIFICATION
# ============================================================

def classify_score(
    score
):
    """
    Convert numeric POC score into
    migration readiness classification.
    """

    if score is None:

        return {
            "classification": (
                "NOT_ASSESSED"
            ),

            "recommendation": (
                "Assessment unavailable"
            ),
        }


    if score <= 2.0:

        return {
            "classification": "GREEN",

            "recommendation": (
                "Highly automatable"
            ),
        }


    if score <= 3.5:

        return {
            "classification": "AMBER",

            "recommendation": (
                "Automation plus "
                "developer review"
            ),
        }


    return {
        "classification": "RED",

        "recommendation": (
            "Manual redesign recommended"
        ),
    }


def calculate_overall_score(
    scores
):
    """
    Average only categories that
    were actually assessed.
    """

    assessed_scores = [
        category.get(
            "score"
        )
        for category in scores.values()
        if category.get(
            "score"
        )
        is not None
    ]


    if not assessed_scores:

        return None


    return round(
        sum(
            assessed_scores
        )
        / len(
            assessed_scores
        ),
        2
    )


# ============================================================
# WORKBOOK ASSESSMENT
# ============================================================

def assess_workbook(
    workbook,
    knowledge_graph=None,
):
    """
    Run deterministic migration assessment
    for one workbook.
    """

    workbook_name = workbook.get(
        "name"
    )


    graph_metrics = get_graph_metrics(
        knowledge_graph,
        workbook_name,
    )


    data_model = score_data_model(
        workbook,
        graph_metrics,
    )


    calculations = score_calculations(
        workbook,
        graph_metrics,
    )


    visuals = score_visuals(
        workbook
    )


    interactions = score_interactions(
        workbook,
        graph_metrics,
    )


    security = score_security(
        workbook
    )


    scores = {
        "data_model": data_model,

        "calculations": calculations,

        "visuals": visuals,

        "interactions": interactions,

        "security": security,
    }


    overall_score = (
        calculate_overall_score(
            scores
        )
    )


    classification = classify_score(
        overall_score
    )


    assessed_categories = [
        name
        for name, result
        in scores.items()
        if result.get(
            "score"
        )
        is not None
    ]


    unassessed_categories = [
        name
        for name, result
        in scores.items()
        if result.get(
            "score"
        )
        is None
    ]


    return {
        "workbook_name": (
            workbook_name
        ),

        "graph_metrics": (
            graph_metrics
        ),

        "scores": (
            scores
        ),

        "assessed_categories": (
            assessed_categories
        ),

        "unassessed_categories": (
            unassessed_categories
        ),

        "overall_score": (
            overall_score
        ),

        "classification": (
            classification[
                "classification"
            ]
        ),

        "recommendation": (
            classification[
                "recommendation"
            ]
        ),
    }


# ============================================================
# COMPLETE ASSESSMENT
# ============================================================

def assess_complexity(
    canonical,
    knowledge_graph=None,
):
    """
    Assess all workbooks.

    knowledge_graph is optional so the
    function remains backward-compatible.
    """

    assessments = []


    for workbook in canonical.get(
        "workbooks",
        []
    ):

        assessments.append(
            assess_workbook(
                workbook,
                knowledge_graph,
            )
        )


    assessment_type = (
        "rule_and_graph_based_complexity"
        if knowledge_graph
        else "rule_based_complexity"
    )


    return {
        "schema_version": "1.2",

        "assessment_type": (
            assessment_type
        ),

        "scoring_note": (
            "POC heuristic scoring. Data-model "
            "scoring uses the strongest structural "
            "signal to reduce double-counting of "
            "correlated topology metrics. Thresholds "
            "should be calibrated using real migration "
            "outcomes before production use."
        ),

        "workbooks": (
            assessments
        ),
    }