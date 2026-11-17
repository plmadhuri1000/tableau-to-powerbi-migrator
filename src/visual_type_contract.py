"""Single source of truth for PBIR visual types supported by artifact writer."""
PBIR_VISUAL_TYPES = {
    "CLUSTERED_BAR_CHART": "clusteredBarChart",
    "CLUSTERED_COLUMN_CHART": "clusteredColumnChart",
    "LINE_CHART": "lineChart",
    "TABLE": "tableEx",
    "MATRIX": "pivotTable",
    "PIE_CHART": "pieChart",
    "DONUT_CHART": "donutChart",
    "AREA_CHART": "areaChart",
    "MULTI_ROW_CARD": "multiRowCard",
    "KPI": "multiRowCard",
    "SLICER": "slicer",
    "SCATTER_CHART": "scatterChart",
    "FILLED_MAP": "filledMap",
    "LINE_AND_CLUSTERED_COLUMN_CHART": "lineClusteredColumnComboChart",
}
PBIR_SUPPORTED_TYPES = frozenset(PBIR_VISUAL_TYPES)

def supported_visual_types_prompt():
    return "\n".join(sorted(PBIR_SUPPORTED_TYPES))

def unsupported_visual_type_reason(value):
    # Keep the exact enum contract: never convert an unknown type into a supported one.
    if not isinstance(value, str) or not value.strip():
        return "TARGET_VISUAL_TYPE_MISSING"
    return None if value in PBIR_SUPPORTED_TYPES else "TARGET_VISUAL_TYPE_NOT_WRITABLE:" + value


def canonical_visual_type(value):
    """Normalize an exact supported enum or PBIR wire type, never infer a chart.

    The writer has one canonical target enum for each native visual shape.
    Vendor casing and separators are lexical differences, not visual semantics.
    Unknown chart families remain unknown and must undergo review.
    """
    if not isinstance(value, str):
        return None
    token = value.strip()
    if not token:
        return None
    compact = "".join(character for character in token if character.isalnum()).casefold()
    for enum, wire_type in PBIR_VISUAL_TYPES.items():
        if compact in (
            "".join(c for c in enum if c.isalnum()).casefold(),
            "".join(c for c in wire_type if c.isalnum()).casefold(),
        ):
            return enum
    return None
