"""Stage 3 - canonical model builder.

Converts extracted Tableau metadata into a normalized, source-faithful canonical model:
data sources, physical objects, relationships, fields, calculations, parameters,
worksheets and dashboards.
"""

import re

def get_field_role(field):

    """Read the Tableau field role."""



    attributes = field.get("attributes") or {}
    return attributes.get("role") if isinstance(attributes, dict) else None





def get_calculation_formula(field):

    """Extract the Tableau calculation formula."""



    calculation = field.get("calculation")



    if not calculation:

        return None



    attributes = calculation.get("attributes", {})

    return attributes.get("formula")





def get_calculation_metadata(field):

    """Preserve Tableau calculation metadata needed for faithful translation.

    Tableau stores important semantics outside the formula text. Bins are the
    main example: the formula may simply be ``[Age]`` while ``class=bin`` plus
    ``size``/``peg`` defines the grouping.
    """

    calculation = field.get("calculation") or {}
    attributes = calculation.get("attributes", {}) or {}

    return {
        "calculation_class": attributes.get("class"),
        "bin_size": attributes.get("size"),
        "bin_peg": attributes.get("peg"),
        "bin_decimals": attributes.get("decimals"),
    }



def strip_outer_brackets(value):

    """Remove one complete outer bracket pair."""



    if value is None:

        return None



    value = str(value).strip()



    if value.startswith("[") and value.endswith("]"):

        return value[1:-1]



    return value





def metadata_record_values(record):

    """Convert a metadata-record into a tag-to-text lookup."""



    values = {}



    for child in record.get("children", []):

        tag = child.get("tag")

        text = child.get("text")



        if tag and text is not None and tag not in values:

            values[tag] = text



    return values





def get_field_physical_binding(

    field,

    physical_object_lookup,

):

    """

    Resolve a Tableau field to its physical source object.



    Resolution uses Tableau metadata only.

    No display-name guessing is used.

    """



    candidates = []



    for record in field.get("metadata_records", []):

        values = metadata_record_values(record)



        raw_object_id = values.get("object-id")



        if not raw_object_id:

            continue



        object_id = strip_outer_brackets(raw_object_id)



        candidate = {

            "object_id": object_id,

            "remote_name": values.get("remote-name"),

            "parent_name": values.get("parent-name"),

            "family": values.get("family"),

        }



        duplicate = False



        for existing in candidates:

            if (

                existing.get("object_id")

                == candidate.get("object_id")

                and existing.get("remote_name")

                == candidate.get("remote_name")

            ):

                duplicate = True

                break



        if not duplicate:

            candidates.append(candidate)



    if not candidates:

        return {

            "status": "UNBOUND",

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

            "status": "AMBIGUOUS",

            "source_object_id": None,

            "source_object_name": None,

            "remote_name": None,

            "parent_name": None,

            "family": None,

            "candidates": candidates,

        }



    object_id = next(iter(object_ids))



    physical_object = physical_object_lookup.get(

        object_id

    )



    if physical_object is None:

        first_candidate = candidates[0]



        return {

            "status": "OBJECT_NOT_FOUND",

            "source_object_id": object_id,

            "source_object_name": None,

            "remote_name": first_candidate.get(

                "remote_name"

            ),

            "parent_name": first_candidate.get(

                "parent_name"

            ),

            "family": first_candidate.get(

                "family"

            ),

        }



    first_candidate = candidates[0]



    return {

        "status": "BOUND",

        "source_object_id": object_id,

        "source_object_name": physical_object.get(

            "name"

        ),

        "remote_name": first_candidate.get(

            "remote_name"

        ),

        "parent_name": first_candidate.get(

            "parent_name"

        ),

        "family": first_candidate.get(

            "family"

        ),

    }





def normalize_physical_column(column):

    """Normalize a physical source column."""



    return {

        "name": column.get("name"),

        "datatype": column.get("datatype"),

        "ordinal": column.get("ordinal"),

    }





def normalize_physical_object(

    physical_object,

    datasource_id,

):

    """Normalize a Tableau physical object."""



    return {

        "id": physical_object.get(

            "object_id"

        ),

        "name": physical_object.get(

            "name"

        ),

        "source_id": datasource_id,

        "relation_type": physical_object.get(

            "relation_type"

        ),

        "relation_name": physical_object.get(

            "relation_name"

        ),

        "physical_table": physical_object.get(

            "physical_table"

        ),

        "connection_id": physical_object.get(

            "connection_id"

        ),

        "columns": [

            normalize_physical_column(column)

            for column in physical_object.get(

                "columns",

                [],

            )

        ],

    }





def resolve_relationship_field(

    expression,

    field_lookup,

):

    """

    Resolve a relationship expression using the exact

    Tableau field identifier.

    """



    if not expression:

        return {

            "resolution_status": (

                "MISSING_EXPRESSION"

            ),

            "expression": expression,

        }



    field = field_lookup.get(expression)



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

        "field_id": field.get("id"),

        "field_name": field.get("name"),

        "datatype": field.get("datatype"),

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





def resolve_relationship_pair(

    pair,

    first_object_id,

    first_object_name,

    second_object_id,

    second_object_name,

    field_lookup,

):

    """

    Resolve one Tableau relationship field pair.



    Expression order is not assumed to match

    relationship endpoint order.

    """



    left_expression = pair.get(

        "left_expression"

    )



    right_expression = pair.get(

        "right_expression"

    )



    operator = pair.get("operator")



    left = resolve_relationship_field(

        left_expression,

        field_lookup,

    )



    right = resolve_relationship_field(

        right_expression,

        field_lookup,

    )



    if (

        left.get("resolution_status")

        != "RESOLVED"

        or right.get("resolution_status")

        != "RESOLVED"

    ):

        return {

            "operator": operator,

            "left_expression": (

                left_expression

            ),

            "right_expression": (

                right_expression

            ),

            "resolution_status": (

                "UNRESOLVED"

            ),

            "endpoint_alignment": None,

            "left": left,

            "right": right,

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

        left_object_id == first_object_id

        and right_object_id

        == second_object_id

    ):

        return {

            "operator": operator,

            "left_expression": (

                left_expression

            ),

            "right_expression": (

                right_expression

            ),

            "resolution_status": "RESOLVED",

            "endpoint_alignment": "DIRECT",

            "left": left,

            "right": right,

            "first_object_field": {

                "object_id": first_object_id,

                "object_name": (

                    first_object_name

                ),

                "field_id": left.get(

                    "field_id"

                ),

                "field_name": left.get(

                    "field_name"

                ),

                "physical_column": left.get(

                    "physical_column"

                ),

                "datatype": left.get(

                    "datatype"

                ),

            },

            "second_object_field": {

                "object_id": second_object_id,

                "object_name": (

                    second_object_name

                ),

                "field_id": right.get(

                    "field_id"

                ),

                "field_name": right.get(

                    "field_name"

                ),

                "physical_column": right.get(

                    "physical_column"

                ),

                "datatype": right.get(

                    "datatype"

                ),

            },

        }



    if (

        right_object_id == first_object_id

        and left_object_id

        == second_object_id

    ):

        return {

            "operator": operator,

            "left_expression": (

                left_expression

            ),

            "right_expression": (

                right_expression

            ),

            "resolution_status": "RESOLVED",

            "endpoint_alignment": "REVERSED",

            "left": left,

            "right": right,

            "first_object_field": {

                "object_id": first_object_id,

                "object_name": (

                    first_object_name

                ),

                "field_id": right.get(

                    "field_id"

                ),

                "field_name": right.get(

                    "field_name"

                ),

                "physical_column": right.get(

                    "physical_column"

                ),

                "datatype": right.get(

                    "datatype"

                ),

            },

            "second_object_field": {

                "object_id": second_object_id,

                "object_name": (

                    second_object_name

                ),

                "field_id": left.get(

                    "field_id"

                ),

                "field_name": left.get(

                    "field_name"

                ),

                "physical_column": left.get(

                    "physical_column"

                ),

                "datatype": left.get(

                    "datatype"

                ),

            },

        }



    return {

        "operator": operator,

        "left_expression": left_expression,

        "right_expression": right_expression,

        "resolution_status": (

            "ENDPOINT_MISMATCH"

        ),

        "endpoint_alignment": None,

        "left": left,

        "right": right,

        "first_object_field": None,

        "second_object_field": None,

    }





def relationship_resolution_status(

    resolved_pairs,

    raw_pairs,

):

    """Summarize relationship resolution."""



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

        if pair.get("resolution_status")

        == "RESOLVED"

    )



    if resolved_count == len(raw_pairs):

        return "RESOLVED"



    if resolved_count > 0:

        return "PARTIALLY_RESOLVED"



    return "UNRESOLVED"





def normalize_relationship(

    relationship,

    datasource_id,

    field_lookup,

):

    """

    Normalize one Tableau relationship.



    Source topology is preserved without inferring

    target cardinality, filter direction, keys,

    or active/inactive behavior.

    """



    raw_pairs = []



    for pair in relationship.get(

        "field_pairs",

        [],

    ):

        raw_pairs.append(

            {

                "left_expression": pair.get(

                    "left_expression"

                ),

                "right_expression": pair.get(

                    "right_expression"

                ),

                "operator": pair.get(

                    "operator"

                ),

            }

        )



    first_object_id = relationship.get(

        "first_object_id"

    )



    first_object_name = relationship.get(

        "first_object_name"

    )



    second_object_id = relationship.get(

        "second_object_id"

    )



    second_object_name = relationship.get(

        "second_object_name"

    )



    resolved_pairs = [

        resolve_relationship_pair(

            pair,

            first_object_id,

            first_object_name,

            second_object_id,

            second_object_name,

            field_lookup,

        )

        for pair in raw_pairs

    ]



    resolution_status = (

        relationship_resolution_status(

            resolved_pairs,

            raw_pairs,

        )

    )



    return {

        "id": relationship.get(

            "relationship_id"

        ),

        "source_id": datasource_id,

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

        "field_pairs": raw_pairs,

        "resolved_field_pairs": (

            resolved_pairs

        ),

        "physical_resolution_status": (

            resolution_status

        ),

        "expression": relationship.get(

            "expression"

        ),

        "relationship_status": (

            "SOURCE_DEFINED"

        ),

    }





def normalize_parameter_value(

    value,

    datatype,

):

    """Normalize Tableau parameter values."""



    if value is None:

        return None



    if isinstance(

        value,

        (int, float, bool),

    ):

        return value



    text = str(value).strip()



    if (

        len(text) >= 2

        and text[0] == text[-1]

        and text[0] in {'"', "'"}

    ):

        text = text[1:-1]



    datatype = str(

        datatype or ""

    ).strip().lower()



    if datatype in {

        "integer",

        "int",

    }:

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



    if datatype in {

        "boolean",

        "bool",

    }:

        lowered = text.lower()



        if lowered == "true":

            return True



        if lowered == "false":

            return False



    return text





def extract_parameter_range(

    parameter,

    datatype,

):

    """Extract Tableau parameter range metadata."""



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

                    and child.get("tag")

                    == "range"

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

            attributes.get(

                "granularity"

            ),

            datatype,

        ),

    }






def normalize_integer(value):
    """Convert a source integer-like value when possible."""

    if value is None:
        return None

    if isinstance(value, bool):
        return value

    if isinstance(value, int):
        return value

    text = str(value).strip()

    try:
        return int(text)
    except ValueError:
        return value


def normalize_boolean(value):
    """Convert a source boolean-like value when possible."""

    if value is None:
        return None

    if isinstance(value, bool):
        return value

    text = str(value).strip().lower()

    if text == "true":
        return True

    if text == "false":
        return False

    return value


def normalize_match_name(value):
    """Create a whitespace-normalized display name for matching."""

    if value is None:
        return None

    normalized = " ".join(
        str(value).split()
    )

    return normalized or None


def walk_definition_nodes(value):
    """Yield nested Tableau definition nodes."""

    if isinstance(value, dict):
        yield value

        for child in value.get(
            "children",
            [],
        ):
            yield from walk_definition_nodes(
                child
            )

    elif isinstance(value, list):
        for item in value:
            yield from walk_definition_nodes(
                item
            )


def first_definition_text(
    definition,
    tag_name,
):
    """Return the first text value for a nested definition tag."""

    for node in walk_definition_nodes(
        definition
    ):
        if node.get("tag") == tag_name:
            return node.get("text")

    return None


def normalize_filter(filter_definition):
    """
    Preserve a Tableau worksheet filter with deterministic
    normalized evidence and the raw source definition.
    """

    attributes = (
        filter_definition.get(
            "attributes",
            {},
        )
        or {}
    )

    group_filters = []

    for node in walk_definition_nodes(
        filter_definition
    ):
        if node.get("tag") != "groupfilter":
            continue

        group_attributes = (
            node.get(
                "attributes",
                {},
            )
            or {}
        )

        action_filter = None
        for attribute_name, attribute_value in group_attributes.items():
            # Tableau's user namespace is expanded by ElementTree to
            # ``{...}ui-action-filter``. Preserve action-filter evidence
            # without depending on a particular namespace URI/version.
            if str(attribute_name).split("}")[-1] == "ui-action-filter":
                action_filter = attribute_value
                break

        group_filters.append(
            {
                "function": group_attributes.get(
                    "function"
                ),
                "level": group_attributes.get(
                    "level"
                ),
                "member": group_attributes.get(
                    "member"
                ),
                "action_filter": action_filter,
                # A Tableau end/order/level-members chain is a real Top-N
                # predicate when the end node supplies a count. Losing these
                # attributes made it look like an unrestricted All filter.
                "count": group_attributes.get("count"),
                "end": group_attributes.get("end"),
                "units": group_attributes.get("units"),
                "expression": group_attributes.get("expression"),
                "direction": group_attributes.get("direction"),
            }
        )

    return {
        "filter_class": attributes.get(
            "class"
        ),
        "column": attributes.get(
            "column"
        ),
        "included_values": attributes.get(
            "included-values"
        ),
        "min": first_definition_text(
            filter_definition,
            "min",
        ),
        "max": first_definition_text(
            filter_definition,
            "max",
        ),
        "group_filters": group_filters,
        "raw_filter": filter_definition,
    }


def extract_mark_encodings(panes):
    """Extract Tableau Marks-card field references from a worksheet pane tree.

    Rows and columns are the strongest visual evidence, but Tableau often keeps
    supporting or even primary mark semantics on Size, Color, Text, Detail/LOD,
    and related channels.  Preserve those references so downstream Power BI
    generation can prefer actual visual evidence over the full dependency list.
    """

    supported_channels = {
        "angle",
        "color",
        "detail",
        "label",
        "lod",
        "path",
        "shape",
        "size",
        "text",
        "tooltip",
    }

    encodings = []
    seen = set()

    def walk(node):
        if isinstance(node, dict):
            tag = str(node.get("tag") or "").strip().lower()
            attributes = node.get("attributes") or {}
            column = attributes.get("column")

            if tag in supported_channels and column:
                key = (tag, str(column))
                if key not in seen:
                    seen.add(key)
                    encodings.append(
                        {
                            "channel": tag.upper(),
                            "source_column": column,
                        }
                    )

            for child in node.get("children", []) or []:
                walk(child)

        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(panes)
    return encodings


def extract_computed_sorts(definition):
    """Preserve Tableau computed-sort evidence from a worksheet definition."""
    result = []
    seen = set()
    for node in walk_definition_nodes(definition):
        if str(node.get("tag") or "").strip().lower() != "computed-sort":
            continue
        attrs = node.get("attributes") or {}
        item = {
            "column": attrs.get("column"),
            "direction": attrs.get("direction"),
            "using": attrs.get("using"),
        }
        key = (item["column"], item["direction"], item["using"])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def extract_reference_lines(definition):
    """Preserve constant Tableau reference-line evidence for PBIR analytics."""
    result = []
    seen = set()
    for node in walk_definition_nodes(definition):
        if str(node.get("tag") or "").strip().lower() != "reference-line":
            continue
        attrs = node.get("attributes") or {}
        item = {
            "id": attrs.get("id"),
            "axis_column": attrs.get("axis-column"),
            "value_column": attrs.get("value-column"),
            "formula": attrs.get("formula"),
            "value": attrs.get("value"),
            "scope": attrs.get("scope"),
            "label_type": attrs.get("label-type"),
            "z_order": attrs.get("z-order"),
        }
        key = (item["axis_column"], item["formula"], item["value"], item["scope"])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def normalize_dashboard_static_zone(zone):
    """Normalize non-worksheet Tableau dashboard zones such as bitmap/home art."""
    return {
        "id": zone.get("id"),
        "zone_type": zone.get("_normalized_type") or zone.get("type-v2") or zone.get("type"),
        "asset_path": zone.get("_asset_path") or zone.get("param"),
        "title_text": zone.get("_title_text"),
        "text_runs": list(zone.get("_text_runs") or []),
        "x": normalize_integer(zone.get("x")),
        "y": normalize_integer(zone.get("y")),
        "width": normalize_integer(zone.get("w")),
        "height": normalize_integer(zone.get("h")),
        "is_scaled": normalize_boolean(zone.get("is-scaled")),
        "raw_zone": zone,
    }


def normalize_dashboard_size(size_definition):
    """Normalize Tableau dashboard size evidence."""

    if not isinstance(
        size_definition,
        dict,
    ):
        return None

    attributes = (
        size_definition.get(
            "attributes",
            {},
        )
        or {}
    )

    return {
        "sizing_mode": attributes.get(
            "sizing-mode"
        ),
        "min_width": normalize_integer(
            attributes.get(
                "minwidth"
            )
        ),
        "min_height": normalize_integer(
            attributes.get(
                "minheight"
            )
        ),
        "max_width": normalize_integer(
            attributes.get(
                "maxwidth"
            )
        ),
        "max_height": normalize_integer(
            attributes.get(
                "maxheight"
            )
        ),
        "preset_index": normalize_integer(
            attributes.get(
                "preset-index"
            )
        ),
        "raw_size": size_definition,
    }


def normalize_dashboard_placement(
    placement,
):
    """
    Preserve source worksheet placement without assuming
    that Tableau coordinates equal Power BI coordinates.
    """

    return {
        "id": placement.get(
            "id"
        ),
        "worksheet_name": placement.get(
            "name"
        ),
        "normalized_worksheet_name": (
            normalize_match_name(
                placement.get(
                    "name"
                )
            )
        ),
        "x": normalize_integer(
            placement.get(
                "x"
            )
        ),
        "y": normalize_integer(
            placement.get(
                "y"
            )
        ),
        "width": normalize_integer(
            placement.get(
                "w"
            )
        ),
        "height": normalize_integer(
            placement.get(
                "h"
            )
        ),
        "show_title": normalize_boolean(
            placement.get(
                "show-title"
            )
        ),
        "raw_placement": placement,
    }


def normalize_parameter_reference(value):
    """Normalize Tableau dashboard parameter-control references.

    Tableau dashboard zones usually store references as
    ``[Parameters].[Parameter 1]`` while canonical parameter IDs use
    ``[Parameter 1]``. Preserve unknown forms rather than guessing.
    """

    if value is None:
        return None

    text = str(value).strip()
    match = re.search(r"\[Parameters\]\.\[([^\]]+)\]", text, re.IGNORECASE)
    if match:
        return f"[{match.group(1)}]"

    if text.startswith("[") and text.endswith("]"):
        return text

    return text or None



def normalize_dashboard_parameter_control(control):
    """Preserve Tableau parameter-control layout and behavior evidence."""

    return {
        "id": control.get("id"),
        "source_parameter_id": normalize_parameter_reference(
            control.get("param")
        ),
        "mode": control.get("mode"),
        "custom_title": normalize_boolean(
            control.get("custom-title")
        ),
        "title_text": control.get("_title_text"),
        "x": normalize_integer(control.get("x")),
        "y": normalize_integer(control.get("y")),
        "width": normalize_integer(control.get("w")),
        "height": normalize_integer(control.get("h")),
        "fixed_size": normalize_integer(
            control.get("fixed-size")
        ),
        "raw_control": control,
    }


def build_canonical_model(metadata):

    """Build the normalized migration model."""



    canonical = {

        "schema_version": "1.4",

        "source": {

            "platform": "Tableau",

            "input_file": metadata.get(

                "input_file"

            ),

            "metadata_schema_version": (

                metadata.get(

                    "schema_version"

                )

            ),

        },

        "workbooks": [],

    }



    for workbook in metadata.get(

        "workbooks",

        [],

    ):

        workbook_attributes = workbook.get(

            "workbook_attributes",

            {},

        )



        definition_file = workbook.get(

            "definition_file"

        )



        workbook_name = None



        if definition_file:

            workbook_name = (

                definition_file.rsplit(

                    ".",

                    1,

                )[0]

            )



        canonical_workbook = {

            "name": workbook_name,

            "definition_file": (

                definition_file

            ),

            "tableau_version": (

                workbook_attributes.get(

                    "version"

                )

            ),

            "source_build": (

                workbook_attributes.get(

                    "source-build"

                )

            ),

            "data_sources": [],

            "fields": [],

            "calculations": [],

            "parameters": [],

            "worksheets": [],

            "dashboards": [],

        }



        for datasource in workbook.get(

            "data_sources",

            [],

        ):

            datasource_id = datasource.get(

                "id"

            )



            physical_objects = [

                normalize_physical_object(

                    physical_object,

                    datasource_id,

                )

                for physical_object

                in datasource.get(

                    "physical_objects",

                    [],

                )

            ]



            physical_object_lookup = {

                physical_object.get(

                    "id"

                ): physical_object

                for physical_object

                in physical_objects

                if physical_object.get(

                    "id"

                )

            }



            datasource_fields = []

            datasource_calculations = []



            for field in datasource.get(

                "fields",

                [],

            ):

                field_id = field.get("id")



                formula = (

                    get_calculation_formula(

                        field

                    )

                )



                physical_binding = (

                    get_field_physical_binding(

                        field,

                        physical_object_lookup,

                    )

                )



                canonical_field = {

                    "id": field_id,

                    "name": field.get(

                        "name"

                    ),

                    "datatype": field.get(

                        "datatype"

                    ),

                    "role": get_field_role(

                        field

                    ),

                    "source_id": (

                        datasource_id

                    ),

                    "physical_binding_status": (

                        physical_binding.get(

                            "status"

                        )

                    ),

                    "source_object_id": (

                        physical_binding.get(

                            "source_object_id"

                        )

                    ),

                    "source_object_name": (

                        physical_binding.get(

                            "source_object_name"

                        )

                    ),

                    "remote_name": (

                        physical_binding.get(

                            "remote_name"

                        )

                    ),

                    "parent_name": (

                        physical_binding.get(

                            "parent_name"

                        )

                    ),

                    "family": (

                        physical_binding.get(

                            "family"

                        )

                    ),

                }



                if (

                    physical_binding.get(

                        "status"

                    )

                    == "AMBIGUOUS"

                ):

                    canonical_field[

                        "physical_binding_candidates"

                    ] = physical_binding.get(

                        "candidates",

                        [],

                    )



                datasource_fields.append(

                    canonical_field

                )



                if formula:

                    datasource_calculations.append(

                        {

                            "id": field_id,

                            "name": field.get(

                                "name"

                            ),

                            "formula": formula,

                            "datatype": (

                                field.get(

                                    "datatype"

                                )

                            ),

                            "role": (

                                get_field_role(

                                    field

                                )

                            ),

                            "source_id": (

                                datasource_id

                            ),

                            "physical_binding_status": (

                                physical_binding.get(

                                    "status"

                                )

                            ),
                            **get_calculation_metadata(field),

                        }

                    )



            field_lookup = {

                field.get("id"): field

                for field

                in datasource_fields

                if field.get("id")

            }



            relationships = [

                normalize_relationship(

                    relationship,

                    datasource_id,

                    field_lookup,

                )

                for relationship

                in datasource.get(

                    "relationships",

                    [],

                )

            ]



            canonical_workbook[

                "data_sources"

            ].append(

                {

                    "id": datasource_id,

                    "name": datasource.get(

                        "name"

                    ),

                    "physical_objects": (

                        physical_objects

                    ),

                    "relationships": (

                        relationships

                    ),

                    "mapped_images": (

                        datasource.get("mapped_images", [])

                    ),

                }

            )



            canonical_workbook[

                "fields"

            ].extend(

                datasource_fields

            )



            canonical_workbook[

                "calculations"

            ].extend(

                datasource_calculations

            )



        for parameter in workbook.get(

            "parameters",

            [],

        ):

            attributes = parameter.get(

                "attributes",

                {},

            )



            datatype = attributes.get(

                "datatype"

            )



            allowed_values = [

                normalize_parameter_value(

                    value,

                    datatype,

                )

                for value

                in parameter.get(

                    "allowed_values",

                    [],

                )

            ]



            canonical_workbook[

                "parameters"

            ].append(

                {

                    "id": parameter.get(

                        "id"

                    ),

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

                    "allowed_values": (

                        allowed_values

                    ),

                    "range": (

                        extract_parameter_range(

                            parameter,

                            datatype,

                        )

                    ),

                }

            )



        for worksheet in workbook.get(

            "worksheets",

            [],

        ):

            dependencies = []



            for dependency in worksheet.get(

                "dependencies",

                [],

            ):

                dependencies.append(

                    {

                        "source_id": (

                            dependency.get(

                                "source_id"

                            )

                        ),

                        "fields": [

                            column.get("id")

                            for column

                            in dependency.get(

                                "columns",

                                [],

                            )

                            if column.get("id")

                        ],

                    }

                )



            canonical_workbook[

                "worksheets"

            ].append(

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

                            [],

                        )

                    ),

                    "mark_encodings": extract_mark_encodings(
                        worksheet.get("panes")
                    ),

                    "computed_sorts": extract_computed_sorts(
                        worksheet.get("definition")
                    ),

                    "reference_lines": extract_reference_lines(
                        worksheet.get("definition")
                    ),

                    "tooltip_sheet_references": list(
                        worksheet.get("tooltip_sheet_references", []) or []
                    ),

                    "filters": [

                        normalize_filter(
                            filter_definition
                        )

                        for filter_definition
                        in worksheet.get(
                            "filters",
                            [],
                        )

                    ],

                    "filter_count": len(

                        worksheet.get(

                            "filters",

                            [],

                        )

                    ),

                    "data_source_dependencies": (

                        dependencies

                    ),

                }

            )



        for dashboard in workbook.get(

            "dashboards",

            [],

        ):

            canonical_workbook[

                "dashboards"

            ].append(

                {

                    "name": dashboard.get(

                        "name"

                    ),

                    "worksheets": (

                        dashboard.get(

                            "worksheet_names",

                            [],

                        )

                    ),

                    "size": normalize_dashboard_size(
                        dashboard.get(
                            "size"
                        )
                    ),

                    "worksheet_placements": [

                        normalize_dashboard_placement(
                            placement
                        )

                        for placement
                        in dashboard.get(
                            "worksheet_placements_raw",
                            [],
                        )

                    ],

                    "parameter_controls": [

                        normalize_dashboard_parameter_control(
                            control
                        )

                        for control
                        in dashboard.get(
                            "parameter_controls_raw",
                            [],
                        )

                        if control.get("param")

                    ],

                    "static_zones": [
                        normalize_dashboard_static_zone(zone)
                        for zone in dashboard.get(
                            "static_zones_raw",
                            [],
                        )
                    ],

                }

            )



        canonical[

            "workbooks"

        ].append(

            canonical_workbook

        )



    return canonical