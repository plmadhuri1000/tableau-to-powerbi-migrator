import unittest

import period_review_suggestions as prs
import powerbi_artifact_generator as g
import summary_outputs as so


def _plan():
    return {"workbooks": [{"calculations": [
        {"source_calculation_name": "Current Year", "source_formula": "[Parameters].[Parameter 1]",
         "candidate_dax_expression": "SELECTEDVALUE('P'[Value], 2023)", "referenced_fields": []},
        {"source_calculation_name": "CY Orders",
         "source_formula": "IF YEAR([Order Date]) = [Parameters].[Parameter 1] THEN [Order ID]\r\nEND",
         "candidate_dax_expression": None, "referenced_fields": [
             {"source_field_name": "[Order Date]", "target_table": "Orders", "target_column": "Order Date"},
             {"source_field_name": "[Order ID]", "target_table": "Orders", "target_column": "Order ID"}]},
        {"source_calculation_name": "PY Orders ",
         "source_formula": "IF YEAR([Order Date]) = [Parameters].[Parameter 1]-1 THEN [Order ID]\r\nEND",
         "candidate_dax_expression": None, "referenced_fields": [
             {"source_field_name": "[Order Date]", "target_table": "Orders", "target_column": "Order Date"},
             {"source_field_name": "[Order ID]", "target_table": "Orders", "target_column": "Order ID"}]},
        {"source_calculation_name": "Plain Sum", "source_formula": "SUM([Sales])",
         "candidate_dax_expression": None, "referenced_fields": []},
    ]}]}


class PeriodDistinctSuggestionTests(unittest.TestCase):
    def test_cy_and_py_distinct_counts_get_suggestions(self):
        plan = _plan()
        added = prs.add_period_distinct_review_suggestions(plan)
        names = {a["source_calculation_name"] for a in added}
        self.assertEqual(names, {"CY Orders", "PY Orders "})
        calcs = {c["source_calculation_name"]: c for c in plan["workbooks"][0]["calculations"]}
        self.assertIn("DISTINCTCOUNTNOBLANK('Orders'[Order ID])", calcs["CY Orders"]["review_suggestion_dax_expression"])
        self.assertIn("(SELECTEDVALUE('P'[Value], 2023) - 1)", calcs["PY Orders "]["review_suggestion_dax_expression"])

    def test_suggestion_is_never_marked_proven(self):
        plan = _plan()
        prs.add_period_distinct_review_suggestions(plan)
        calc = plan["workbooks"][0]["calculations"][1]
        self.assertFalse(calc["review_suggestion_context"]["semantic_equivalence_proven"])

    def test_calculations_with_a_candidate_are_left_alone(self):
        plan = _plan()
        plan["workbooks"][0]["calculations"][1]["candidate_dax_expression"] = "X"
        added = prs.add_period_distinct_review_suggestions(plan)
        self.assertNotIn("CY Orders", {a["source_calculation_name"] for a in added})

    def test_missing_parameter_or_field_means_no_suggestion(self):
        plan = _plan()
        plan["workbooks"][0]["calculations"][0]["candidate_dax_expression"] = None
        self.assertEqual(prs.add_period_distinct_review_suggestions(plan), [])


class ReviewMeasureTests(unittest.TestCase):
    def test_suggestions_become_review_measures_with_description(self):
        calcs = [{"source_calculation_name": "CY Orders",
                  "review_suggestion_dax_expression": "CALCULATE(DISTINCTCOUNTNOBLANK('Orders'[Order ID]))"}]
        measures = g.review_only_suggestion_measures(calcs)
        self.assertEqual(measures[0]["target_name"], "REVIEW - CY Orders")
        self.assertTrue(measures[0]["review_only"])
        lines = "\n".join(g.measure_lines(measures[0]))
        self.assertIn("description: Review only.", lines)
        self.assertIn("measure 'REVIEW - CY Orders'", lines)


class PlainNextStepTests(unittest.TestCase):
    def test_step_uses_plain_title_not_code(self):
        data = {
            "workbook": "w", "run_id": "r", "generated_at": "t",
            "migrated": {"rates": {"objects_converted": (1, 2), "objects_trusted": (1, 2), "calc_verified": (0, 2)},
                         "calculations": [], "worksheets": []},
            "review": {"readiness": "BLOCKED", "gate": {"status": "BLOCKED"}, "items": [
                {"tier": "BLOCKER", "issue_id": "RELATIONSHIP_NOT_MIGRATED", "title": "t", "reason": "",
                 "developer_action": "Inspect profiles in artifact_manifest.json. More.", "affected_objects": [],
                 "signed_off": False}]},
            "review_suggestions": [],
        }
        text = so.render_summary_markdown(data)
        self.assertNotIn("RELATIONSHIP_NOT_MIGRATED", text.split("## Why review is needed")[0])
        self.assertIn("A table link could not be created", text)


if __name__ == "__main__":
    unittest.main()
