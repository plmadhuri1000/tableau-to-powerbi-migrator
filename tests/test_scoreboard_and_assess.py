import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import assess
import review_signoff
import scoreboard


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def make_run(root: Path, *, run_id="20260101_000000", dax_generated=8, matches=("A",), gate="BLOCKED"):
    run = root / "output" / run_id
    wb = run / "WB1"
    write(run / "run_manifest.json", {"ai": {"call_count": 3, "cache_hits": 3}})
    write(wb / "canonical" / "canonical.json", {})
    write(wb / "assessment" / "complexity.json", {"workbooks": [{"classification": "AMBER", "overall_score": 5}]})
    write(wb / "generation" / "dax_plan.json", {"summary": {"calculation_count": 10, "generated_count": dax_generated, "review_required_count": 10 - dax_generated}})
    write(wb / "planning" / "visual_plan.json", {"summary": {"worksheet_count": 4, "planned_visual_count": 4, "review_required_count": 1}})
    write(wb / "validation" / "numerical_parity.json", {
        "summary": {"total_mismatch_count": 0, "status": "PASS_WITH_REVIEW", "runtime_checked": True},
        "calculation_checks": [{"target_name": n, "status": "MATCH"} for n in matches],
        "power_bi_runtime_validation": {"checks": [{"target_name": "B", "status": "MATCH"}]},
    })
    write(wb / "validation" / "artifact_validation.json", {"summary": {"page_count": 1}})
    write(wb / "generation" / "runtime_safe_artifact_review.json", {"visual_runtime_sanitization": {
        "calculation_bindings_removed": [{"visual": "A"}, {"visual": "B"}],
        "field_bindings_removed": [{"visual": "C"}],
        "visuals_sanitized": [{"visual": "A"}, {"visual": "B"}]}})
    write(wb / "documentation" / "documentation_manifest.json", {
        "readiness": "READY_WITH_REVIEW",
        "deployment_gate": {"status": gate, "blocker_count": 1, "must_review_count": 2, "checklist_count": 3, "signed_off_count": 0},
    })
    return run


class ScoreboardTests(unittest.TestCase):
    def test_kpis_use_stated_denominators(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = scoreboard.build_scoreboard(make_run(Path(tmp)))
        row = board["workbooks"][0]
        self.assertEqual(row["auto_dax_pct"], 80.0)
        self.assertEqual(row["auto_visual_pct"], 75.0)
        # static match A + runtime match B, out of 10 calculations
        self.assertEqual(row["calculations_verified"], 2)
        self.assertEqual(row["verified_calc_pct"], 20.0)
        self.assertEqual(row["runtime_verified"], 1)
        self.assertEqual(row["gate"], "BLOCKED")
        self.assertEqual(row["visual_bindings_removed"], 3)
        self.assertEqual(row["visuals_sanitized"], 2)
        self.assertEqual(board["totals"]["calculations"], 10)

    def test_generate_writes_only_this_runs_files_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(Path(tmp))
            # A history file from an earlier run must not be read or changed by default.
            history = run.parent / "scoreboard_history.csv"
            history.write_text("run_id,workbook\nold_run,OLD\n", encoding="utf-8")
            before = history.read_text(encoding="utf-8")
            scoreboard.generate(run)
            for name in ("scoreboard.json", "scoreboard.md"):
                self.assertTrue((run / name).exists())
            self.assertEqual(history.read_text(encoding="utf-8"), before)

    def test_history_is_written_only_on_request_and_not_duplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(Path(tmp))
            scoreboard.generate(run, keep_history=True)
            scoreboard.generate(run, keep_history=True)
            with (run.parent / "scoreboard_history.csv").open(newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 1)

    def test_compare_flags_regressions_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = scoreboard.build_scoreboard(make_run(Path(tmp), run_id="a", dax_generated=8, gate="REVIEW_PENDING"))
            same = scoreboard.build_scoreboard(make_run(Path(tmp), run_id="b", dax_generated=8, gate="REVIEW_PENDING"))
            worse = scoreboard.build_scoreboard(make_run(Path(tmp), run_id="c", dax_generated=5, gate="BLOCKED"))
        self.assertEqual(scoreboard.compare(same, old), [])
        problems = scoreboard.compare(worse, old)
        self.assertTrue(any("auto_dax_pct" in p for p in problems))
        self.assertTrue(any("gate worsened" in p for p in problems))

    def test_effort_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "effort.csv"
            path.write_text("workbook,method,hours,notes\nWB1,manual,20,\nWB1,accelerator,6,\nWB2,manual,5,\n")
            summary = scoreboard.effort_summary(path)
        self.assertEqual(len(summary["workbooks"]), 1)
        self.assertEqual(summary["workbooks"][0]["hours_saved"], 14.0)
        self.assertEqual(summary["workbooks"][0]["saved_pct"], 70.0)


class SignoffCliTests(unittest.TestCase):
    def test_cli_signoff_updates_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(Path(tmp))
            manifest_path = run / "WB1" / "documentation" / "documentation_manifest.json"
            write(manifest_path, {
                "workbook_name": "WB1", "readiness": "READY_WITH_REVIEW", "narrative": {},
                "review_items": [{"issue_id": "DAX_SEMANTIC_REVIEW", "title": "t", "deployment_blocker": True}],
            })
            code = review_signoff.main(["--run", str(run), "--workbook", "WB1", "--issue", "DAX_SEMANTIC_REVIEW",
                                        "--by", "Dev", "--note", "validated"])
            self.assertEqual(code, 0)
            manifest = json.loads(manifest_path.read_text())
            self.assertEqual(manifest["deployment_gate"]["status"], "CLEAR_FOR_RUNTIME_VALIDATION")
            self.assertTrue((run / "WB1" / "documentation" / "powerbi_developer_review.md").exists())


class AssessRecommendationTests(unittest.TestCase):
    def row(self, **kw):
        base = {"lod": 0, "table_calcs": 0, "parameters": 0, "filters": 0, "data_sources": 1,
                "dashboards": 1, "worksheets": 3, "complexity": "GREEN"}
        base.update(kw)
        return base

    def test_recommendations(self):
        self.assertEqual(assess.recommend(self.row())[0], "MIGRATE_AUTOMATED")
        self.assertEqual(assess.recommend(self.row(complexity="AMBER"))[0], "MIGRATE_WITH_REVIEW")
        self.assertEqual(assess.recommend(self.row(complexity="RED"))[0], "REDESIGN_OR_PHASED_MANUAL_HEAVY")
        self.assertEqual(assess.recommend(self.row(dashboards=0, worksheets=1))[0], "RETIREMENT_CANDIDATE_VERIFY_USAGE")

    def test_flags_mention_risky_features_and_security_caveat(self):
        _, flags = assess.recommend(self.row(lod=2, filters=20, data_sources=4))
        text = " ".join(flags)
        self.assertIn("LOD x2", text)
        self.assertIn("many filters", text)
        self.assertIn("4 data sources", text)
        self.assertIn("security not assessable", text)

    def test_assess_real_fixture(self):
        fixture = Path(__file__).resolve().parent / "fixtures" / "sample_workbook.twbx"
        if not fixture.exists():
            self.skipTest("fixture missing")
        row = assess.assess_workbook(fixture)
        self.assertEqual(row["worksheets"], 12)
        self.assertEqual(row["calculations"], 28)
        self.assertEqual(row["lod"], 8)


if __name__ == "__main__":
    unittest.main()
