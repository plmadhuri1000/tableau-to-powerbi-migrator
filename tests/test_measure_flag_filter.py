import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import powerbi_artifact_generator as gen

FLAG_DAX = """
VAR __Latest = MAXX(ALL('Orders'), 'Orders'[Order Date])
RETURN
    IF(
        MAX('Orders'[Order Date]) >= EDATE(__Latest, -11),
        1,
        0
    )
"""
BOOL_DAX = "[a] <= 6 || [b] <= 6"


def make(dax, member=True):
    semantic = {"calc_map": {"[Calc_1]": {"table": "MigrationMeasures", "name": "M", "dax_expression": dax}}}
    source_filter = {
        "filter_class": "categorical",
        "target_strategy": "POWER_BI_ADVANCED_FILTER",
        "migration_status": "PLANNED",
        "members": [member],
        "binding": {
            "binding_kind": "CALCULATION",
            "artifact_dax_available": True,
            "source_calculation_id": "[Calc_1]",
            "target_name": "M",
            "source_datatype": "boolean",
        },
    }
    return gen.build_calculation_scalar_filter(source_filter, semantic)


def right_value(result):
    return result["filter"]["Where"][0]["Condition"]["Comparison"]["Right"]["Literal"]["Value"]


class MeasureFlagFilterTests(unittest.TestCase):
    def test_numeric_flag_measure_filters_on_one(self):
        self.assertEqual(right_value(make(FLAG_DAX, True)), "1L")
        self.assertEqual(right_value(make(FLAG_DAX, False)), "0L")

    def test_boolean_measure_still_filters_on_true(self):
        self.assertEqual(right_value(make(BOOL_DAX, True)), "true")

    def test_flag_detection(self):
        self.assertTrue(gen.dax_returns_numeric_flag("IF(a>b, 1, 0)"))
        self.assertTrue(gen.dax_returns_numeric_flag(FLAG_DAX))
        self.assertFalse(gen.dax_returns_numeric_flag("IF(a>b, 10, 0)"))
        self.assertFalse(gen.dax_returns_numeric_flag(BOOL_DAX))
        self.assertFalse(gen.dax_returns_numeric_flag(None))


if __name__ == "__main__":
    unittest.main()


class OverlayRelocationTests(unittest.TestCase):
    def test_overlay_sheet_is_returned_for_relocation_not_dropped(self):
        def pos(x, y, w, h):
            return {"x": x, "y": y, "width": w, "height": h, "z": 0}

        overlay = {"visual_key": "V9", "source_worksheet_name": "Sheet 6",
                   "target_visual_type": "TABLE", "_dashboard_show_title": False}
        bar_a = {"visual_key": "V1", "source_worksheet_name": "A", "target_visual_type": "CLUSTERED_BAR_CHART"}
        bar_b = {"visual_key": "V2", "source_worksheet_name": "B", "target_visual_type": "CLUSTERED_BAR_CHART"}
        entries = [
            (bar_a, pos(0, 400, 600, 500)),
            (bar_b, pos(600, 400, 600, 500)),
            (overlay, pos(0, 380, 1200, 100)),
        ]
        review = []
        kept, handled, overlays = gen.suppress_auxiliary_overlays(entries, "Dash", 1280, 1000, review)
        self.assertEqual([v["visual_key"] for v, _ in kept], ["V1", "V2"])
        self.assertEqual([v["visual_key"] for v, _ in overlays], ["V9"])
        self.assertEqual(handled, {"V9"})
        self.assertEqual(review[0]["code"], "AUXILIARY_OVERLAY_REVIEW_GATE")
        self.assertIn("Migration Review - Layout", review[0]["message"])
