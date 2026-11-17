"""Regression: validated parameter-dependent DAX must reach the Power BI model.

The DAX resolver promotes parameter-driven calculations (artifact_dax_available)
but the artifact generator previously accepted only planned MEASURE objects, so
those measures were silently discarded (DAX_OBJECT_TYPE_DEFERRED).
"""

import unittest

from src.powerbi_artifact_generator import (
    parameter_dependent_measure_is_validated,
    prune_measures_with_unmaterialized_references,
    readable_calculation_label,
    readable_calculation_label_map,
    rename_calculation_for_model,
)


def _calculation(**overrides):
    base = {
        "source_calculation_name": "Select Metric",
        "planned_target_object_type": "PARAMETER_DEPENDENT",
        "target_table": None,
        "artifact_dax_available": True,
        "dax_expression": "SWITCH(SELECTEDVALUE('Parameter_A'[Value], \"X\"), \"X\", SUM('T'[C]))",
    }
    base.update(overrides)
    return base


class ParameterDependentMaterializationTest(unittest.TestCase):
    def test_validated_parameter_dependent_candidate_is_materialized(self):
        self.assertTrue(parameter_dependent_measure_is_validated(_calculation()))

    def test_not_promoted_by_resolver_stays_deferred(self):
        self.assertFalse(parameter_dependent_measure_is_validated(_calculation(artifact_dax_available=False)))
        self.assertFalse(parameter_dependent_measure_is_validated(_calculation(artifact_dax_available=None)))

    def test_fixed_table_placement_is_not_overridden(self):
        self.assertFalse(parameter_dependent_measure_is_validated(_calculation(target_table="Orders")))

    def test_empty_dax_body_is_not_materialized(self):
        self.assertFalse(parameter_dependent_measure_is_validated(_calculation(dax_expression="   ")))
        self.assertFalse(parameter_dependent_measure_is_validated(_calculation(dax_expression=None)))

    def test_other_object_types_are_not_affected(self):
        for object_type in ("REVIEW_REQUIRED", "CALCULATED_COLUMN", "MEASURE", None):
            with self.subTest(object_type=object_type):
                self.assertFalse(
                    parameter_dependent_measure_is_validated(
                        _calculation(planned_target_object_type=object_type)
                    )
                )


class StrandedMeasureReferenceTest(unittest.TestCase):
    def _measure(self, name, expression):
        return {"target_name": name, "dax_expression": expression, "source_calculation_name": name}

    def test_measure_referring_to_unmaterialized_calculation_is_withheld(self):
        measures = [
            self._measure("Ok", "SUM('T'[C])"),
            self._measure("Broken", "DIVIDE([Missing Base], 2)"),
        ]
        kept, review = prune_measures_with_unmaterialized_references(
            measures, {"Ok", "Broken", "Missing Base"}
        )
        self.assertEqual([m["target_name"] for m in kept], ["Ok"])
        self.assertEqual(review[0]["code"], "DAX_REFERENCES_UNMATERIALIZED_MEASURE")
        self.assertIn("Missing Base", review[0]["message"])

    def test_column_references_are_not_treated_as_measures(self):
        measures = [self._measure("Ok", "SUM('Orders'[Sales]) + SUM('Orders'[Missing])")]
        kept, review = prune_measures_with_unmaterialized_references(measures, {"Missing", "Sales"})
        self.assertEqual(len(kept), 1)
        self.assertEqual(review, [])

    def test_references_outside_the_plan_are_left_alone(self):
        measures = [self._measure("Ok", "[Something Else] + 1")]
        kept, review = prune_measures_with_unmaterialized_references(measures, {"Ok"})
        self.assertEqual(len(kept), 1)
        self.assertEqual(review, [])

    def test_removal_cascades_until_stable(self):
        measures = [
            self._measure("A", "[Gone] * 2"),
            self._measure("B", "[A] + 1"),
            self._measure("C", "1"),
        ]
        kept, review = prune_measures_with_unmaterialized_references(
            measures, {"A", "B", "C", "Gone"}
        )
        self.assertEqual([m["target_name"] for m in kept], ["C"])
        self.assertEqual(len(review), 2)


class ReadableCalculationLabelTest(unittest.TestCase):
    def test_single_aggregate_formula_names_become_readable(self):
        cases = {
            "{SUM([CY Sales])}": "Sum of CY Sales",
            "{COUNTD([CY Customers])}": "Distinct count of CY Customers",
            "{AVG([Discount])}": "Average of Discount",
            "{[% Diff Sales]}": "% Diff Sales",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(readable_calculation_label(source), expected)

    def test_ordinary_and_complex_names_are_left_alone(self):
        for name in ("CY Sales", "Profit Margin", "{FIXED [Product Name] : SUM([Sales])}",
                     "{SUM([A]) + SUM([B])}", "{UNKNOWNFN([A])}", "Calculation1"):
            with self.subTest(name=name):
                self.assertIsNone(readable_calculation_label(name))

    def test_map_avoids_collisions_and_rename_updates_references(self):
        calculations = [
            {"target_name": "{SUM([CY Sales])}", "dax_expression": "SUM('O'[Sales])"},
            {"target_name": "Sum of CY Sales", "dax_expression": "1"},
            {"target_name": "KPI", "dax_expression": "[{SUM([CY Sales])}] * 2"},
        ]
        mapping = readable_calculation_label_map(calculations)
        self.assertEqual(mapping, {})  # the readable label already exists: keep original name
        calculations[1]["target_name"] = "Other"
        mapping = readable_calculation_label_map(calculations)
        self.assertEqual(mapping, {"{SUM([CY Sales])}": "Sum of CY Sales"})
        renamed = rename_calculation_for_model(calculations[2], mapping)
        self.assertEqual(renamed["dax_expression"], "[Sum of CY Sales] * 2")
        self.assertEqual(rename_calculation_for_model(calculations[0], mapping)["target_name"], "Sum of CY Sales")


if __name__ == "__main__":
    unittest.main()
