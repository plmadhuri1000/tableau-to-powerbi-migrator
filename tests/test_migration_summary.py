import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import migration_summary as ms


def write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def projection(name, kind="Column"):
    return {"field": {kind: {"Expression": {"SourceRef": {"Entity": "t"}}, "Property": name}}}


def visual_json(title, visual_type, names):
    return {
        "visual": {
            "visualType": visual_type,
            "visualContainerObjects": {"title": [{"properties": {"text": {"expr": {"Literal": {"Value": f"'{title}'"}}}}}]},
            "query": {"queryState": {"Values": {"projections": [projection(n) for n in names]}}},
        }
    }


def make_workbook(root: Path):
    """Two dashboards-worth of facts: 4 calcs, 3 worksheets, 1 dashboard, 2 helper pages."""

    write(root / "metadata" / "discovery.json", {"input_file": "wb.twbx", "hyper_files": ["a"], "packaged_files": []})
    write(root / "metadata" / "metadata.json", {
        "packaged_assets": [],
        "workbooks": [{
            "data_sources": [{"name": "ds", "fields": [1, 2, 3], "physical_objects": [{"name": "Orders"}],
                              "relationships": [], "source_filters": [], "mapped_images": []}],
            "worksheets": [
                {"name": "Sales", "mark_classes": ["Bar"]},
                {"name": "Colored", "mark_classes": ["Bar"]},
                {"name": "Standalone", "mark_classes": ["Line"]},
            ],
            "dashboards": [{"name": "Main", "size": {"attributes": {"maxwidth": "1200", "maxheight": "800"}},
                            "worksheet_names": ["Sales", "Colored"], "static_zones_raw": [{"_normalized_type": "text"}],
                            "parameter_controls_raw": []}],
            "actions": {"children": []},
        }],
    })
    write(root / "canonical" / "canonical.json", {"workbooks": [{"tableau_version": "18.1", "parameters": [],
          "calculations": [{"id": "[Calculation_1]", "formula": "SUM([Sales])"}]}]})
    write(root / "assessment" / "complexity.json", {"workbooks": [{"classification": "AMBER", "overall_score": 3.0,
          "scores": {"data_model": {"source_relationship_count": 0},
                     "calculations": {"lod_count": 1, "table_calculation_count": 0}, "security": {"status": "NOT_ASSESSED"}}}]})
    write(root / "planning" / "security_plan.json", {"security_status": "NOT_ASSESSED", "summary": {"evidence_count": 0}})
    calc = lambda name, cid, status, review, available=True, formula="SUM([Sales])": {
        "target_name": name, "source_calculation_id": f"[{cid}]", "source_formula": formula,
        "translation_status": status, "artifact_semantic_review_required": review,
        "artifact_dax_available": available, "semantic_review_reasons": ["TABLEAU_LOD_FILTER_CONTEXT"] if review else []}
    write(root / "generation" / "dax_plan.json", {"workbooks": [{"calculations": [
        calc("Trusted", "Calculation_1", "GENERATED", False),
        calc("NeedsReview", "Calculation_2", "REVIEW_REQUIRED", True, formula="{FIXED [Region]: SUM([Sales])}"),
        calc("Missing", "Calculation_3", "REVIEW_REQUIRED", True, available=False, formula="RUNNING_SUM(SUM([Sales]))"),
        calc("StatusText", "Calculation_4", "GENERATED", False, formula='IF SUM([Amount])<0 THEN "Low" END'),
    ]}]})
    write(root / "generation" / "dax_review_resolution.json", {"promoted_dax": [], "blocked_dax": [
        {"source_calculation_name": "Missing", "blockers": ["NO_CANDIDATE_DAX"]}]})
    evidence = lambda rows, extra=None: {"rows": rows, "columns": None, "mark_encodings": extra or [], "filters": []}
    write(root / "planning" / "visual_plan.json", {"workbooks": [{"visuals": [
        {"source_worksheet_name": "Sales", "visual_key": "V1", "target_title": "Sales", "target_visual_type": "CLUSTERED_BAR_CHART",
         "status": "PLANNED", "source_visual_evidence": evidence("[ds].[sum:Sales:qk]")},
        {"source_worksheet_name": "Colored", "visual_key": "V2", "target_title": "Colored", "target_visual_type": "CLUSTERED_BAR_CHART",
         "status": "PLANNED", "source_visual_evidence": evidence("[ds].[sum:Sales:qk]",
                                  [{"channel": "COLOR", "source_column": "[ds].[usr:Calculation_4:nk]"}])},
        {"source_worksheet_name": "Standalone", "visual_key": "V3", "target_title": "Standalone", "target_visual_type": "LINE_CHART",
         "status": "PLANNED", "source_visual_evidence": evidence("[ds].[sum:Sales:qk]")},
    ]}]})
    write(root / "powerbi_artifact" / "artifact_manifest.json", {"summary": {
        "semantic_tables_generated": 2, "physical_columns_generated": 5, "calculated_columns_generated": 0,
        "measures_generated": 3, "parameters_generated": 0, "visuals_generated": 3, "worksheet_visuals_generated": 3,
        "worksheet_visual_keys_generated": ["V1", "V2", "V3"], "worksheet_visual_keys_suppressed": [],
        "parameter_controls_generated": 0, "static_zones_generated": 1}})
    write(root / "validation" / "artifact_validation.json", {"summary": {"relationship_count": 0},
          "coverage": {"planned_table_count": 1, "missing_table_count": 0}})
    write(root / "validation" / "numerical_parity.json", {
        "summary": {"status": "PASS_WITH_REVIEW", "data_tables_checked": 1, "calculation_checks": 4,
                    "calculation_matches": 1, "calculation_mismatches": 0, "runtime_checked": False},
        "calculation_checks": [{"target_name": "Trusted", "status": "MATCH"}]})
    write(root / "generation" / "runtime_safe_artifact_review.json", {"visual_runtime_sanitization": {
        "calculation_bindings_removed": [
            {"visual": "Colored", "calculation": "StatusText", "reason": "NOT_NUMERIC_CHART_VALUE"},
            {"visual": "Sales", "calculation": "Missing", "reason": "DAX_NOT_RUNTIME_SAFE"},
            {"visual": "Sales", "calculation": "FilterCalc", "reason": "FILTER_ONLY_CALCULATION"}],
        "field_bindings_removed": []}})
    report = root / "powerbi_artifact" / "wb.Report" / "definition" / "pages"
    pages = {"p1": "Main", "p2": "Standalone Planned Visuals", "p3": "Migration Review - Layout"}
    for folder, name in pages.items():
        write(report / folder / "page.json", {"displayName": name})
    write(report / "pages.json", {"pageOrder": ["p1", "p2", "p3"]})
    write(report / "p1" / "visuals" / "a" / "visual.json", visual_json("Sales", "clusteredBarChart", ["Sales"]))
    write(report / "p1" / "visuals" / "b" / "visual.json", visual_json("Colored", "clusteredBarChart", ["Sales"]))
    write(report / "p2" / "visuals" / "c" / "visual.json", visual_json("Standalone", "lineChart", ["Sales"]))
    write(root / "documentation" / "documentation_manifest.json", {"readiness": "READY_WITH_REVIEW",
          "deployment_gate": {"status": "REVIEW_PENDING", "blocker_count": 0, "must_review_count": 1,
                              "checklist_count": 0, "signed_off_count": 0},
          "review_items": [
              {"issue_id": "DAX_SEMANTIC_REVIEW", "tier": "MUST_REVIEW", "title": "Review DAX",
               "reason": "r", "developer_action": "a", "affected_objects": ["NeedsReview"]},
              {"issue_id": "VISUAL_SEMANTIC_REVIEW", "tier": "MUST_REVIEW", "title": "Verify visuals",
               "reason": "AI says Missing was removed from Sales", "developer_action": "a", "affected_objects": []}]})


class CalculationKindTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(ms.calculation_kind("{FIXED [R]: SUM([S])}", False), "LOD expression")
        self.assertEqual(ms.calculation_kind("RUNNING_SUM(SUM([S]))", False), "Table calculation")
        self.assertEqual(ms.calculation_kind("SUM([S]) * [Parameters].[x]", True), "Parameter-driven")
        self.assertEqual(ms.calculation_kind("SUM([S])/COUNTD([O])", False), "Aggregate measure")
        self.assertEqual(ms.calculation_kind("[A] + [B]", False), "Row-level calculation")


class SummaryDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "run1" / "wb"
        make_workbook(self.root)
        self.data = ms.build_summary_data(self.root)
        self.rates = self.data["migrated"]["rates"]

    def test_calculation_ladder(self):
        self.assertEqual(self.rates["calc_converted"], (3, 4))  # trusted x2 + needs review x1
        self.assertEqual(self.rates["calc_trusted"], (2, 4))  # Trusted + StatusText
        self.assertEqual(self.rates["calc_needs_review"], (1, 4))
        self.assertEqual(self.rates["calc_not_converted"], (1, 4))
        self.assertEqual(self.rates["calc_verified"], (1, 4))

    def test_every_calculation_is_in_exactly_one_bucket(self):
        # Trusted, StatusText, NeedsReview have DAX; Missing does not.
        total = sum(self.rates[k][0] for k in ("calc_trusted", "calc_needs_review", "calc_not_converted"))
        self.assertEqual(total, 4)
        self.assertEqual(self.rates["calc_converted"][0], self.rates["calc_trusted"][0] + self.rates["calc_needs_review"][0])

    def test_helper_pages_are_not_counted_as_dashboards(self):
        self.assertEqual(self.rates["pages"], (1, 1))
        self.assertEqual(self.data["migrated"]["report"]["helper_pages"],
                         ["Standalone Planned Visuals", "Migration Review - Layout"])

    def test_pages_follow_report_order(self):
        self.assertEqual(self.data["migrated"]["report"]["pages"][0], "Main")

    def test_visible_drop_counts_but_filter_only_and_hidden_do_not(self):
        sheets = {w["name"]: w for w in self.data["migrated"]["worksheets"]}
        self.assertEqual(len(sheets["Colored"]["dropped"]), 1)          # colour encoding really lost
        self.assertFalse(sheets["Colored"]["clean"])
        self.assertEqual(sheets["Sales"]["dropped"], [])                # Missing was never displayed
        self.assertEqual(sheets["Sales"]["background_removed"], 1)
        self.assertTrue(sheets["Sales"]["clean"])
        self.assertEqual(self.data["migrated"]["filter_only_calculations"], ["FilterCalc"])
        self.assertEqual(self.rates["visuals_clean"], (2, 3))

    def test_used_on_marks_undisplayed_calculations(self):
        calcs = {c["name"]: c for c in self.data["migrated"]["calculations"]}
        self.assertEqual(calcs["StatusText"]["used_on"], ["Colored"])
        self.assertEqual(calcs["Missing"]["used_on"], [])
        self.assertIn("not displayed", calcs["Missing"]["note"])

    def test_object_level_coverage(self):
        # 1 table + 0 rel + 0 params + 4 calcs + 3 worksheets + 1 dashboard = 9 objects
        self.assertEqual(self.rates["objects_converted"], (8, 9))   # all but the unconverted calc
        self.assertEqual(self.rates["objects_trusted"], (1 + 2 + 2 + 1, 9))


class RenderingTests(unittest.TestCase):
    def test_markdown_has_every_section_and_stated_percentages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run1" / "wb"
            make_workbook(root)
            ms.generate(root)
            text = ms.render_markdown(ms.build_summary_data(root))
            self.assertFalse((root / "documentation" / "migration_summary.json").exists())
            self.assertFalse((root / "documentation" / "migration_summary.md").exists())
        for heading in ("## 1. At a glance", "## 2. What Tableau contained", "## 3. What was migrated",
                        "## 4. Conversion percentages", "## 5. Calculations in detail",
                        "## 6. Worksheets in detail", "## 7. What did not convert", "## 8. Review required"):
            self.assertIn(heading, text)
        self.assertIn("| Dashboards converted to pages | 1 / 1 | **100.0%**", text)
        self.assertIn("| Calculations confirmed to match Tableau | 1 / 4 | **25.0%**", text)
        self.assertIn("Helper pages added by the migration", text)

    def test_review_items_are_cross_checked_against_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run1" / "wb"
            make_workbook(root)
            ms.generate(root)
            text = ms.render_markdown(ms.build_summary_data(root))
        # Visual item: the colour encoding is a visible loss; the 'Missing' removal was background only.
        self.assertIn("Worksheets where something a viewer can see is missing: Colored: StatusText", text)
        self.assertIn("1 hidden helper reference(s) were removed; they had no visible effect", text)
        self.assertIn("filter-only calculations (FilterCalc) are applied as visual filters", text)
        # DAX item: states which open calculations are not displayed anywhere.
        self.assertIn("Missing (not converted; not displayed on any worksheet)", text)

    def test_empty_folder_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "run1" / "empty"
            root.mkdir(parents=True)
            text = ms.render_markdown(ms.build_summary_data(root))
        self.assertIn("## 4. Conversion percentages", text)
        self.assertIn("n/a", text)


if __name__ == "__main__":
    unittest.main()
