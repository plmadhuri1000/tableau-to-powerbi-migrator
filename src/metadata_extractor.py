"""Stage 2 - metadata extraction.

Parses the Tableau workbook XML into structured metadata: data sources, physical objects,
relationships, fields, calculations, parameters, worksheets, dashboards, actions and
packaged assets.
"""

from pathlib import Path
import re
import base64
import mimetypes
import zipfile
import xml.etree.ElementTree as ET

from archive_safety import validate_archive


MAX_XML = 30 * 1024 * 1024
MAX_DASHBOARD_ASSET = 12 * 1024 * 1024


# ============================================================
# XML TAG HELPERS
# ============================================================

def local_name(tag):
    """
    Normalize a Tableau XML tag.

    Handles:

    1. Standard XML namespaces:
       {namespace}tag
       ->
       tag

    2. Tableau feature-control tags:
       _.fcp.SomeFeature.true...tag
       ->
       tag

       _.fcp.SomeFeature.false...tag
       ->
       tag
    """

    if not isinstance(tag, str):
        return tag

    # Standard XML namespace.
    if "}" in tag:
        tag = tag.split(
            "}",
            1
        )[1]

    # Tableau feature-control wrapper.
    if (
        tag.startswith("_.fcp.")
        and "..." in tag
    ):
        tag = tag.rsplit(
            "...",
            1
        )[1]

    return tag


def node(element):
    """
    Preserve an XML element as a JSON-friendly dictionary.

    Keeps:
    - normalized tag
    - attributes
    - text
    - child order
    """

    if element is None:
        return None

    result = {
        "tag": local_name(
            element.tag
        ),
        "attributes": dict(
            element.attrib
        ),
    }

    if (
        element.text
        and element.text.strip()
    ):
        result["text"] = (
            element.text.strip()
        )

    if len(element):
        result["children"] = [
            node(child)
            for child in element
        ]

    return result


def children_by_name(
    element,
    name
):
    """
    Return direct children matching a normalized tag name.
    """

    if element is None:
        return []

    return [
        child
        for child in element
        if local_name(
            child.tag
        ) == name
    ]


def child_by_name(
    element,
    name
):
    """
    Return the first direct child matching
    a normalized tag name.
    """

    if element is None:
        return None

    for child in element:

        if local_name(
            child.tag
        ) == name:
            return child

    return None


def descendants_by_name(
    element,
    name
):
    """
    Return all descendant elements matching
    a normalized tag name.
    """

    if element is None:
        return []

    return [
        child
        for child in element.iter()
        if local_name(
            child.tag
        ) == name
    ]


def attribute_by_local_name(element, name, default=None):
    """Return an attribute by normalized local name.

    Tableau feature-control attributes can be namespace-qualified or use the
    ``_.fcp.*...`` wrapper, so direct ``element.get()`` calls are not enough
    for attributes such as ``type-v2`` on dashboard zones.
    """

    if element is None:
        return default

    for key, value in element.attrib.items():
        if local_name(key) == name:
            return value

    return default




def formatted_text_value(element):
    """Return compact visible text from a Tableau formatted-text descendant."""

    if element is None:
        return None

    formatted = next(
        (
            item
            for item in element.iter()
            if local_name(item.tag) == "formatted-text"
        ),
        None,
    )
    if formatted is None:
        return None

    text = "".join(formatted.itertext())
    # Tableau can serialize an internal formatted-text line-break sentinel as
    # the visible character ``Æ``.  It is layout metadata, not dashboard text.
    # Normalize it before compacting whitespace so derived titles/captions do
    # not preserve the sentinel even when styled runs are unavailable.
    text = text.replace("Æ", " ")
    text = " ".join(text.split())
    return text or None


def formatted_text_runs(element):
    """Preserve Tableau dashboard text runs with lightweight style evidence."""
    if element is None:
        return []
    formatted = next(
        (item for item in element.iter() if local_name(item.tag) == "formatted-text"),
        None,
    )
    if formatted is None:
        return []

    runs = []
    for run in formatted.iter():
        if local_name(run.tag) != "run":
            continue
        value = run.text or ""
        if not value:
            continue
        # Tableau sometimes serializes an internal formatted-text line-break
        # sentinel as the otherwise-visible character ``Æ`` followed by
        # whitespace/newline.  It is not dashboard content and should never
        # surface literally in Power BI (for example ``Total VolumeÆ``).
        if value.strip() == "Æ":
            value = " "
        else:
            value = value.replace("Æ\n", "\n").replace("Æ\r\n", "\r\n")
        runs.append(
            {
                "text": value,
                "fontcolor": run.get("fontcolor"),
                "fontsize": run.get("fontsize"),
                "fontname": run.get("fontname"),
                "bold": run.get("bold"),
                "italic": run.get("italic"),
                "underline": run.get("underline"),
            }
        )
    return runs

def find_child_text(
    element,
    name
):
    """
    Return text from the first direct child
    matching a normalized name.
    """

    child = child_by_name(
        element,
        name
    )

    if (
        child is not None
        and child.text
    ):
        return child.text.strip()

    return None


# ============================================================
# FIELD / COLUMN EXTRACTION
# ============================================================

def column(element):
    """
    Convert a Tableau column definition into
    a reusable metadata structure.
    """

    calculation = child_by_name(
        element,
        "calculation"
    )

    return {
        "id": element.get(
            "name"
        ),

        "name": (
            element.get(
                "caption"
            )
            or element.get(
                "name"
            )
        ),

        "attributes": dict(
            element.attrib
        ),

        "calculation": node(
            calculation
        ),

        "definition": node(
            element
        ),
    }


# ============================================================
# RELATIONSHIP EXPRESSION EXTRACTION
# ============================================================

def expression_tree(
    expression
):
    """
    Convert a Tableau relationship expression
    into a normalized recursive structure.

    Example:

        Orders.Region = People.Region

    may appear as:

        expression op="="
            expression op="[Region]"
            expression op="[Region (People)]"
    """

    if expression is None:
        return None

    operands = [
        expression_tree(child)
        for child in children_by_name(
            expression,
            "expression"
        )
    ]

    result = {
        "operator": expression.get(
            "op"
        ),

        "attributes": dict(
            expression.attrib
        ),
    }

    if operands:
        result["operands"] = operands

    if (
        expression.text
        and expression.text.strip()
    ):
        result["text"] = (
            expression.text.strip()
        )

    return result


def relationship_field_pairs(
    expression
):
    """
    Extract simple equality field pairs from
    Tableau relationship expressions.

    This is evidence extraction only.

    It does not guess cardinality, keys,
    relationship direction, or Power BI behavior.
    """

    if expression is None:
        return []

    pairs = []

    children = children_by_name(
        expression,
        "expression"
    )

    operator = expression.get(
        "op"
    )

    if (
        operator == "="
        and len(children) == 2
    ):

        left = children[0].get(
            "op"
        )

        right = children[1].get(
            "op"
        )

        if left and right:

            pairs.append(
                {
                    "left_expression": left,
                    "right_expression": right,
                    "operator": "=",
                }
            )

    # Handle compound expressions such as
    # AND / OR containing multiple equality clauses.
    for child in children:

        pairs.extend(
            relationship_field_pairs(
                child
            )
        )

    return pairs


# ============================================================
# PHYSICAL OBJECT EXTRACTION
# ============================================================

def select_source_relation(
    object_element
):
    """
    Select the physical/source relation belonging
    to a Tableau object.

    Tableau may include both:

        context=""
        context="extract"

    We prefer the original/source relation rather
    than the Hyper extract representation.
    """

    properties = children_by_name(
        object_element,
        "properties"
    )

    # First preference:
    # source context.
    for item in properties:

        context = item.get(
            "context",
            ""
        )

        if context == "":

            relation = child_by_name(
                item,
                "relation"
            )

            if relation is not None:
                return relation

    # Second preference:
    # any non-extract context.
    for item in properties:

        context = item.get(
            "context",
            ""
        )

        if context != "extract":

            relation = child_by_name(
                item,
                "relation"
            )

            if relation is not None:
                return relation

    # Final fallback.
    for item in properties:

        relation = child_by_name(
            item,
            "relation"
        )

        if relation is not None:
            return relation

    return None


def extract_relation_columns(relation):
    """
    Return the physical columns exposed by a Tableau relation tree.

    Simple table relations keep their columns directly under the relation.
    Composite relations (for example joins/unions) expose the source columns
    on descendant relation nodes instead.  Tableau still binds fields to the
    enclosing logical object id, so the logical object's physical schema must
    include columns contributed by all descendant source relations.

    The traversal is generic and does not depend on workbook/table names.
    """

    if relation is None:
        return []

    columns = []
    seen = set()

    for relation_node in [relation, *descendants_by_name(relation, "relation")]:
        columns_container = child_by_name(
            relation_node,
            "columns",
        )

        if columns_container is None:
            continue

        for column_element in children_by_name(
            columns_container,
            "column",
        ):
            item = {
                "name": column_element.get("name"),
                "datatype": column_element.get("datatype"),
                "ordinal": column_element.get("ordinal"),
                "attributes": dict(column_element.attrib),
            }

            # A relation tree can repeat metadata while wrapping source
            # relations.  Preserve deterministic schema evidence without
            # duplicating an identical physical column definition.
            key = (
                item.get("name"),
                item.get("datatype"),
                item.get("ordinal"),
            )

            if key in seen:
                continue

            seen.add(key)
            columns.append(item)

    return columns


def extract_physical_objects(
    object_graph
):
    """
    Extract Tableau logical/physical objects
    represented in the object graph.

    No table names are hardcoded.
    """

    if object_graph is None:
        return []

    objects = []

    for object_element in descendants_by_name(
        object_graph,
        "object"
    ):

        object_id = object_element.get(
            "id"
        )

        caption = (
            object_element.get(
                "caption"
            )
            or object_element.get(
                "name"
            )
            or object_id
        )

        relation = select_source_relation(
            object_element
        )

        physical_columns = (
            extract_relation_columns(
                relation
            )
        )

        objects.append(
            {
                "object_id": object_id,

                "name": caption,

                "relation_type": (
                    relation.get(
                        "type"
                    )
                    if relation is not None
                    else None
                ),

                "relation_name": (
                    relation.get(
                        "name"
                    )
                    if relation is not None
                    else None
                ),

                "physical_table": (
                    relation.get(
                        "table"
                    )
                    if relation is not None
                    else None
                ),

                "connection_id": (
                    relation.get(
                        "connection"
                    )
                    if relation is not None
                    else None
                ),

                "columns": (
                    physical_columns
                ),

                "definition": node(
                    object_element
                ),
            }
        )

    return objects


# ============================================================
# RELATIONSHIP EXTRACTION
# ============================================================

def extract_relationships(
    object_graph,
    physical_objects
):
    """
    Extract Tableau object relationships from
    the object graph.

    Relationship evidence is retained exactly.

    We do NOT infer:
    - cardinality
    - filter direction
    - primary keys
    - Power BI relationship behavior
    """

    if object_graph is None:
        return []

    object_lookup = {
        item.get(
            "object_id"
        ): item
        for item in physical_objects
        if item.get(
            "object_id"
        )
    }

    relationships_containers = (
        descendants_by_name(
            object_graph,
            "relationships"
        )
    )

    relationships = []

    relationship_number = 0

    for container in relationships_containers:

        for relationship in (
            children_by_name(
                container,
                "relationship"
            )
        ):

            relationship_number += 1

            first_endpoint = (
                child_by_name(
                    relationship,
                    "first-end-point"
                )
            )

            second_endpoint = (
                child_by_name(
                    relationship,
                    "second-end-point"
                )
            )

            expression = child_by_name(
                relationship,
                "expression"
            )

            first_object_id = (
                first_endpoint.get(
                    "object-id"
                )
                if first_endpoint is not None
                else None
            )

            second_object_id = (
                second_endpoint.get(
                    "object-id"
                )
                if second_endpoint is not None
                else None
            )

            first_object = (
                object_lookup.get(
                    first_object_id,
                    {}
                )
            )

            second_object = (
                object_lookup.get(
                    second_object_id,
                    {}
                )
            )

            relationships.append(
                {
                    "relationship_id": (
                        f"relationship_"
                        f"{relationship_number}"
                    ),

                    "first_object_id": (
                        first_object_id
                    ),

                    "first_object_name": (
                        first_object.get(
                            "name"
                        )
                    ),

                    "second_object_id": (
                        second_object_id
                    ),

                    "second_object_name": (
                        second_object.get(
                            "name"
                        )
                    ),

                    "expression": (
                        expression_tree(
                            expression
                        )
                    ),

                    "field_pairs": (
                        relationship_field_pairs(
                            expression
                        )
                    ),

                    "definition": node(
                        relationship
                    ),
                }
            )

    return relationships



def tooltip_sheet_references(element):
    """Return Tableau viz-in-tooltip worksheet names referenced by an XML node.

    Tableau serializes a viz-in-tooltip target inside formatted tooltip text as
    ``<Sheet name="..." ...>`` text (usually CDATA within a ``run`` node).
    Preserve only the referenced worksheet names; no workbook-specific names or
    layout assumptions are used.
    """
    if element is None:
        return []

    pattern = re.compile(r"<Sheet\s+name\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
    result = []
    seen = set()
    for descendant in element.iter():
        for text in (descendant.text, descendant.tail):
            if not text:
                continue
            for match in pattern.finditer(text):
                name = match.group(1).strip()
                if name and name not in seen:
                    seen.add(name)
                    result.append(name)
    return result

# ============================================================
# WORKBOOK PARSING
# ============================================================

def parse(xml):
    """
    Parse one Tableau TWB XML document.
    """

    if len(xml) > MAX_XML:

        raise ValueError(
            "Workbook XML exceeds "
            "the POC size limit."
        )

    # Fail closed on entity declarations: no external entity resolution should
    # be possible when processing an untrusted Tableau workbook.
    if b'<!DOCTYPE' in xml.upper() or b'<!ENTITY' in xml.upper():
        raise ValueError('Tableau workbook XML contains forbidden DTD/entity declarations')

    root = ET.fromstring(
        xml
    )

    if local_name(
        root.tag
    ) != "workbook":

        raise ValueError(
            f"Unexpected root element: "
            f"{local_name(root.tag)}"
        )


    sources = []
    parameters = []


    # ========================================================
    # DATASOURCES
    # ========================================================

    datasources_container = (
        child_by_name(
            root,
            "datasources"
        )
    )


    if datasources_container is not None:

        for source in children_by_name(
            datasources_container,
            "datasource"
        ):

            # ------------------------------------------------
            # PARAMETERS
            # ------------------------------------------------

            if source.get(
                "name"
            ) == "Parameters":

                for c in children_by_name(
                    source,
                    "column"
                ):

                    item = column(
                        c
                    )

                    members = (
                        descendants_by_name(
                            c,
                            "member"
                        )
                    )

                    item[
                        "allowed_values"
                    ] = [
                        member.get(
                            "value"
                        )
                        for member in members
                    ]

                    item["range"] = node(
                        child_by_name(
                            c,
                            "range"
                        )
                    )

                    parameters.append(
                        item
                    )

                continue


            # ------------------------------------------------
            # FIELD METADATA
            # ------------------------------------------------

            fields = {}


            for record in descendants_by_name(
                source,
                "metadata-record"
            ):

                if record.get(
                    "class"
                ) != "column":
                    continue

                field_id = find_child_text(
                    record,
                    "local-name"
                )

                if not field_id:
                    continue

                remote_name = (
                    find_child_text(
                        record,
                        "remote-name"
                    )
                )

                datatype = (
                    find_child_text(
                        record,
                        "local-type"
                    )
                )

                item = fields.setdefault(
                    field_id,
                    {
                        "id": field_id,

                        "name": (
                            remote_name
                            or field_id
                        ),

                        "metadata_records": [],
                    }
                )

                item[
                    "metadata_records"
                ].append(
                    node(
                        record
                    )
                )

                if (
                    datatype
                    and not item.get(
                        "datatype"
                    )
                ):

                    item[
                        "datatype"
                    ] = datatype


            # ------------------------------------------------
            # EXPLICIT DATASOURCE COLUMNS
            # ------------------------------------------------

            for c in children_by_name(
                source,
                "column"
            ):

                field_id = c.get(
                    "name"
                )

                if not field_id:
                    continue


                # Tableau object-model table markers are
                # internal pseudo-columns.
                #
                # Example:
                #
                # [__tableau_internal_object_id__].[Orders_...]
                #
                # They identify Tableau object-model tables
                # and must not become normal analytical fields.
                #
                # The corresponding table information is
                # already retained under physical_objects.
                if (
                    c.get(
                        "datatype"
                    ) == "table"
                    and field_id.startswith(
                        "[__tableau_internal_object_id__]."
                    )
                ):
                    continue


                item = fields.setdefault(
                    field_id,
                    {
                        "metadata_records": []
                    }
                )

                item.update(
                    column(
                        c
                    )
                )

                if c.get(
                    "datatype"
                ):

                    item[
                        "datatype"
                    ] = c.get(
                        "datatype"
                    )


            # ------------------------------------------------
            # CONNECTION + OBJECT GRAPH
            # ------------------------------------------------

            connection_element = (
                child_by_name(
                    source,
                    "connection"
                )
            )

            extract_element = (
                child_by_name(
                    source,
                    "extract"
                )
            )

            object_graph_element = (
                child_by_name(
                    source,
                    "object-graph"
                )
            )


            # Some Tableau versions may nest the
            # object graph deeper than a direct child.
            if object_graph_element is None:

                object_graph_candidates = (
                    descendants_by_name(
                        source,
                        "object-graph"
                    )
                )

                if object_graph_candidates:

                    object_graph_element = (
                        object_graph_candidates[0]
                    )


            # ------------------------------------------------
            # STRUCTURED PHYSICAL MODEL
            # ------------------------------------------------

            physical_objects = (
                extract_physical_objects(
                    object_graph_element
                )
            )

            relationships = (
                extract_relationships(
                    object_graph_element,
                    physical_objects
                )
            )


            # ------------------------------------------------
            # MAPPED IMAGES
            # ------------------------------------------------

            mapped_images = []
            seen_mapped_images = set()

            for mapped_image in descendants_by_name(
                source,
                "mapped-image",
            ):
                expression = mapped_image.get("expression")
                asset_path = None
                if isinstance(expression, str) and expression.lower().startswith("file:"):
                    asset_path = expression[5:]

                mapping_element = child_by_name(
                    mapped_image,
                    "mapping",
                )
                image_options_element = child_by_name(
                    mapped_image,
                    "image-options",
                )

                mapping_attributes = (
                    dict(mapping_element.attrib)
                    if mapping_element is not None
                    else {}
                )
                key = (
                    mapped_image.get("name"),
                    expression,
                    tuple(sorted(mapping_attributes.items())),
                )
                if key in seen_mapped_images:
                    continue
                seen_mapped_images.add(key)

                mapped_images.append(
                    {
                        "name": mapped_image.get("name"),
                        "caption": mapped_image.get("caption"),
                        "expression": expression,
                        "asset_path": asset_path,
                        "mapping": mapping_attributes,
                        "image_options": (
                            dict(image_options_element.attrib)
                            if image_options_element is not None
                            else {}
                        ),
                    }
                )

            # ------------------------------------------------
            # DATASOURCE RESULT
            # ------------------------------------------------

            sources.append(
                {
                    "id": source.get(
                        "name"
                    ),

                    "name": (
                        source.get(
                            "caption"
                        )
                        or source.get(
                            "name"
                        )
                    ),

                    "fields": list(
                        fields.values()
                    ),

                    # Tableau dynamic sets/groups (including explicit Top-N
                    # membership) are distinct from calculated columns. Keep
                    # their source definitions so the semantic compiler can
                    # reconstruct only fully specified, source-authorized sets.
                    "groups": [node(group) for group in children_by_name(source, "group")],

                    # Raw source structures are retained
                    # for auditing and future interpretation.
                    "connection_definition": node(
                        connection_element
                    ),

                    "extract_definition": node(
                        extract_element
                    ),

                    "object_graph": node(
                        object_graph_element
                    ),

                    # Structured migration-ready topology.
                    "physical_objects": (
                        physical_objects
                    ),

                    "relationships": (
                        relationships
                    ),

                    "mapped_images": (
                        mapped_images
                    ),

                    "source_filters": [
                        node(
                            filter_element
                        )
                        for filter_element
                        in children_by_name(
                            source,
                            "filter"
                        )
                    ],
                }
            )


    # ========================================================
    # WORKSHEETS
    # ========================================================

    worksheets = []

    worksheets_container = (
        child_by_name(
            root,
            "worksheets"
        )
    )


    if worksheets_container is not None:

        for sheet in children_by_name(
            worksheets_container,
            "worksheet"
        ):

            dependencies = []


            for dep in descendants_by_name(
                sheet,
                "datasource-dependencies"
            ):

                dependency_columns = []
                column_instances = []


                for child in dep:

                    tag = local_name(
                        child.tag
                    )

                    if tag == "column":

                        dependency_columns.append(
                            column(
                                child
                            )
                        )

                    elif tag == "column-instance":

                        column_instances.append(
                            node(
                                child
                            )
                        )


                dependencies.append(
                    {
                        "source_id": dep.get(
                            "datasource"
                        ),

                        "columns": (
                            dependency_columns
                        ),

                        "column_instances": (
                            column_instances
                        ),
                    }
                )


            table = child_by_name(
                sheet,
                "table"
            )


            rows = None
            columns_text = None
            filters = []
            panes = None
            mark_classes = []


            if table is not None:

                rows = find_child_text(
                    table,
                    "rows"
                )

                columns_text = (
                    find_child_text(
                        table,
                        "cols"
                    )
                )

                panes = child_by_name(
                    table,
                    "panes"
                )


                view = child_by_name(
                    table,
                    "view"
                )

                if view is not None:

                    filters = [
                        node(
                            filter_element
                        )
                        for filter_element
                        in children_by_name(
                            view,
                            "filter"
                        )
                    ]


                if panes is not None:

                    mark_classes = [
                        mark.get(
                            "class"
                        )
                        for mark
                        in descendants_by_name(
                            panes,
                            "mark"
                        )
                        if mark.get(
                            "class"
                        )
                    ]


            worksheets.append(
                {
                    "name": sheet.get(
                        "name"
                    ),

                    "rows": rows,

                    "columns": (
                        columns_text
                    ),

                    "dependencies": (
                        dependencies
                    ),

                    "filters": (
                        filters
                    ),

                    "panes": node(
                        panes
                    ),

                    "mark_classes": (
                        mark_classes
                    ),

                    "tooltip_sheet_references": tooltip_sheet_references(sheet),

                    "definition": node(
                        sheet
                    ),
                }
            )


    # ========================================================
    # WORKSHEET-SCOPED FIELD/CALC PROMOTION
    # ========================================================

    # Tableau may define ad-hoc calculated fields inside a worksheet's
    # <datasource-dependencies> block instead of declaring them as top-level
    # datasource columns.  Those calculations are still real semantic
    # dependencies and must be available to the canonical model, KG, DAX
    # planner, and visual binding logic.
    #
    # Promote only definitions that are absent from the datasource and whose
    # repeated worksheet definitions are semantically consistent.  If the
    # same (datasource, field id) has conflicting worksheet definitions we do
    # not guess: it remains worksheet-scoped evidence for developer review.
    source_lookup = {
        source.get("id"): source
        for source in sources
        if source.get("id")
    }

    dependency_candidates = {}

    for worksheet in worksheets:
        worksheet_name = worksheet.get("name")

        for dependency in worksheet.get("dependencies", []):
            source_id = dependency.get("source_id")

            if not source_id or source_id == "Parameters":
                continue

            source = source_lookup.get(source_id)

            if source is None:
                continue

            existing_ids = {
                field.get("id")
                for field in source.get("fields", [])
                if field.get("id")
            }

            for dependency_column in dependency.get("columns", []):
                field_id = dependency_column.get("id")

                if not field_id or field_id in existing_ids:
                    continue

                calculation = dependency_column.get("calculation") or {}
                formula = (calculation.get("attributes", {}) or {}).get("formula")

                # Non-calculated local aliases without physical binding
                # evidence are retained on the worksheet, but are not
                # promoted into the datasource semantic inventory.
                if formula is None:
                    continue

                attributes = dependency_column.get("attributes", {}) or {}
                signature = (
                    dependency_column.get("name"),
                    formula,
                    attributes.get("datatype"),
                    attributes.get("role"),
                )

                key = (source_id, field_id)
                candidate = dependency_candidates.setdefault(
                    key,
                    {
                        "column": dependency_column,
                        "signatures": set(),
                        "worksheets": [],
                    },
                )
                candidate["signatures"].add(signature)

                if worksheet_name and worksheet_name not in candidate["worksheets"]:
                    candidate["worksheets"].append(worksheet_name)

    for (source_id, field_id), candidate in dependency_candidates.items():
        if len(candidate.get("signatures", set())) != 1:
            continue

        source = source_lookup.get(source_id)
        if source is None:
            continue

        if any(field.get("id") == field_id for field in source.get("fields", [])):
            continue

        promoted = dict(candidate.get("column") or {})
        attributes = promoted.get("attributes", {}) or {}
        promoted.setdefault("metadata_records", [])
        promoted["datatype"] = promoted.get("datatype") or attributes.get("datatype")
        promoted["worksheet_scoped"] = True
        promoted["worksheet_scopes"] = list(candidate.get("worksheets", []))
        source.setdefault("fields", []).append(promoted)

    # ========================================================
    # DASHBOARDS
    # ========================================================

    worksheet_names = {
        worksheet.get(
            "name"
        )
        for worksheet in worksheets
        if worksheet.get(
            "name"
        )
    }


    dashboards = []

    dashboards_container = (
        child_by_name(
            root,
            "dashboards"
        )
    )


    if dashboards_container is not None:

        for dashboard in children_by_name(
            dashboards_container,
            "dashboard"
        ):

            placements = []
            parameter_controls = []
            static_zones = []


            # Build the desktop/default dashboard from the dashboard's primary
            # <zones> tree only. Tableau can embed additional device-specific
            # zone trees (for example an auto-generated Phone layout) under
            # <devicelayouts>; merging those into the desktop canvas duplicates
            # or misplaces objects when their geometry differs. Device layouts
            # remain source metadata, but they are not mixed into the desktop
            # Power BI page.
            primary_zones = child_by_name(dashboard, "zones")
            zone_scope = primary_zones if primary_zones is not None else dashboard

            for zone in descendants_by_name(
                zone_scope,
                "zone"
            ):

                zone_name = zone.get(
                    "name"
                )

                if (
                    zone_name
                    in worksheet_names
                ):

                    placements.append(
                        dict(
                            zone.attrib
                        )
                    )

                zone_type = (
                    attribute_by_local_name(
                        zone,
                        "type-v2",
                    )
                    or attribute_by_local_name(
                        zone,
                        "type",
                    )
                    or ""
                )

                parameter_ref = zone.get(
                    "param"
                )

                if (
                    str(zone_type).casefold()
                    == "paramctrl"
                    or str(parameter_ref or "").strip().lower().startswith(
                        "[parameters]."
                    )
                ):
                    control = dict(
                        zone.attrib
                    )
                    control[
                        "_normalized_type"
                    ] = zone_type
                    control[
                        "_title_text"
                    ] = formatted_text_value(zone)
                    parameter_controls.append(
                        control
                    )

                normalized_zone_type = str(zone_type or "").strip().casefold()
                image_path = None
                image_path_nodes = descendants_by_name(zone, "image-path")
                if image_path_nodes:
                    image_path = (image_path_nodes[0].text or "").strip() or None

                if normalized_zone_type in {
                    "bitmap",
                    "navigation",
                    "nav-button",
                    "navigation-button",
                    "button",
                    "text",
                    "dashboard-object",
                }:
                    # A generic dashboard-object is only useful here when it
                    # contains a packaged visual state (for example Tableau's
                    # export/download button). Other dashboard objects remain
                    # review evidence rather than being guessed.
                    if normalized_zone_type == "dashboard-object" and not image_path:
                        continue

                    static_zone = dict(zone.attrib)
                    static_zone["_normalized_type"] = zone_type
                    static_zone["_title_text"] = formatted_text_value(zone)
                    static_zone["_text_runs"] = formatted_text_runs(zone)
                    if image_path:
                        static_zone["_asset_path"] = image_path
                    static_zones.append(static_zone)


            deduped_parameter_controls = []
            seen_parameter_controls = set()

            for control in parameter_controls:
                key = (
                    control.get("id"),
                    control.get("param"),
                    control.get("x"),
                    control.get("y"),
                    control.get("w"),
                    control.get("h"),
                )
                if key in seen_parameter_controls:
                    continue
                seen_parameter_controls.add(key)
                deduped_parameter_controls.append(control)


            dashboards.append(
                {
                    "name": dashboard.get(
                        "name"
                    ),

                    "size": node(
                        child_by_name(
                            dashboard,
                            "size"
                        )
                    ),

                    "worksheet_names": sorted(
                        {
                            placement[
                                "name"
                            ]
                            for placement
                            in placements
                            if placement.get(
                                "name"
                            )
                        }
                    ),

                    "worksheet_placements_raw": (
                        placements
                    ),

                    "parameter_controls_raw": (
                        deduped_parameter_controls
                    ),

                    "static_zones_raw": (
                        static_zones
                    ),

                    "definition": node(
                        dashboard
                    ),
                }
            )


    # ========================================================
    # ACTIONS
    # ========================================================

    actions = child_by_name(
        root,
        "actions"
    )


    # ========================================================
    # WORKBOOK RESULT
    # ========================================================

    return {
        "workbook_attributes": dict(
            root.attrib
        ),

        "data_sources": (
            sources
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

        "actions": node(
            actions
        ),

        "notes": [
            (
                "Source metadata, not a completed "
                "canonical model or knowledge graph."
            ),

            (
                "Tableau feature-control XML tags "
                "are normalized during extraction."
            ),

            (
                "Tableau internal object-model table "
                "marker columns are excluded from "
                "analytical datasource fields."
            ),

            (
                "Physical Tableau objects and explicit "
                "object-graph relationships are retained "
                "when present in the TWB."
            ),

            (
                "Relationship extraction preserves "
                "source expressions but does not infer "
                "Power BI cardinality or filter direction."
            ),

            (
                "Automatic mark classes require "
                "interpretation before visual mapping."
            ),

            (
                "Layout coordinates are retained as "
                "stored, not converted to pixels."
            ),

            (
                "Worksheet dependency declarations "
                "may include indirect calculation "
                "dependencies."
            ),

            (
                "Source metadata should be reconciled "
                "with extract/database schema where "
                "appropriate."
            ),
        ],
    }


# ============================================================
# FILE EXTRACTION
# ============================================================

def extract(path):
    """
    Extract Tableau metadata from either:

    - .twb
    - .twbx

    Returns one normalized metadata document.
    """

    path = Path(
        path
    )

    suffix = path.suffix.lower()

    if suffix not in {
        ".twb",
        ".twbx"
    }:

        raise ValueError(
            "Only .twb and .twbx files "
            "are supported."
        )


    workbooks = []
    hyper_files = []
    packaged_assets = []


    # ========================================================
    # PACKAGED WORKBOOK
    # ========================================================

    if suffix == ".twbx":

        try:

            with zipfile.ZipFile(
                path
            ) as archive:

                validate_archive(archive)

                members = [
                    item
                    for item
                    in archive.infolist()
                    if not item.is_dir()
                ]


                definitions = [
                    item
                    for item in members
                    if item.filename
                    .lower()
                    .endswith(
                        ".twb"
                    )
                ]


                if not definitions:

                    raise ValueError(
                        "No TWB found "
                        "inside TWBX package."
                    )


                hyper_files = [
                    item.filename
                    for item in members
                    if item.filename
                    .lower()
                    .endswith(
                        ".hyper"
                    )
                ]


                for info in definitions:

                    if info.file_size > MAX_XML:

                        raise ValueError(
                            "Workbook XML exceeds "
                            "the POC size limit."
                        )


                    xml = archive.read(
                        info
                    )


                    data = parse(
                        xml
                    )


                    data[
                        "definition_file"
                    ] = info.filename


                    workbooks.append(
                        data
                    )

                asset_names = set()
                for workbook in workbooks:
                    for dashboard in workbook.get("dashboards", []) or []:
                        for zone in dashboard.get("static_zones_raw", []) or []:
                            member_name = str(
                                zone.get("_asset_path") or zone.get("param") or ""
                            ).strip()
                            if member_name:
                                asset_names.add(member_name)

                    # Tableau mapped images live under datasource metadata, not
                    # dashboard zones. Preserve those packaged files as report
                    # assets as well so a full-page mapped-image worksheet can
                    # become a faithful Power BI background.
                    for datasource in workbook.get("data_sources", []) or []:
                        for mapped in datasource.get("mapped_images", []) or []:
                            member_name = str(mapped.get("asset_path") or "").strip()
                            if member_name:
                                asset_names.add(member_name)

                member_lookup = {item.filename: item for item in members}
                for member_name in sorted(asset_names):
                    info = member_lookup.get(member_name)
                    if info is None or info.file_size > MAX_DASHBOARD_ASSET:
                        continue
                    payload = archive.read(info)
                    mime_type = mimetypes.guess_type(member_name)[0] or "application/octet-stream"
                    packaged_assets.append({
                        "member_path": member_name,
                        "file_name": Path(member_name).name,
                        "mime_type": mime_type,
                        "size_bytes": len(payload),
                        "base64": base64.b64encode(payload).decode("ascii"),
                    })


        except zipfile.BadZipFile as error:

            raise ValueError(
                f"Invalid TWBX ZIP package: "
                f"{path.name}"
            ) from error


    # ========================================================
    # STANDALONE WORKBOOK
    # ========================================================

    else:

        if path.stat().st_size > MAX_XML:

            raise ValueError(
                "Workbook XML exceeds "
                "the POC size limit."
            )


        data = parse(
            path.read_bytes()
        )


        data[
            "definition_file"
        ] = path.name


        workbooks.append(
            data
        )


    # ========================================================
    # FINAL DOCUMENT
    # ========================================================

    return {
        "schema_version": "0.2",

        "input_file": (
            path.name
        ),

        "hyper_files": (
            hyper_files
        ),

        "packaged_assets": (
            packaged_assets
        ),

        "workbooks": (
            workbooks
        ),
    }