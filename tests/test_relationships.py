import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import powerbi_artifact_generator as gen
import relationship_review as rr
import review_gate as rg


def write_csv(path: Path, header: str, rows: list[str]):
    path.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")


def rel(rel_id, first, second, column):
    return {
        "source_relationship_id": rel_id, "physical_resolution_status": "RESOLVED",
        "topology_mapping_status": "PLANNED", "target_first_table": first, "target_second_table": second,
        "composite_relationship": False,
        "column_pairs": [{"operator": "=", "resolution_status": "RESOLVED",
                          "first_object_column": column, "second_object_column": column}],
    }


def field(table, column):
    return {"target_table": table, "target_field_name": column, "source_physical_column": column}


class WriteRelationshipTests(unittest.TestCase):
    def run_writer(self, orders_rows, dim_rows):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_csv(root / "orders.csv", "Key", orders_rows)
        write_csv(root / "dim.csv", "Key", dim_rows)
        review: list = []
        path = root / "relationships.tmdl"
        count = gen.write_relationships(
            path, [rel("relationship_1", "Orders", "Dim", "Key")],
            [field("Orders", "Key"), field("Dim", "Key")],
            {"Orders": root / "orders.csv", "Dim": root / "dim.csv"}, {"Orders", "Dim"}, review,
        )
        return count, (path.read_text() if path.exists() else ""), review

    def test_unique_dimension_key_gives_ordinary_many_to_one(self):
        count, text, review = self.run_writer(["a", "a", "b", "c"], ["a", "b", "c"])
        self.assertEqual(count, 1)
        self.assertNotIn("Cardinality", text)
        self.assertNotIn("crossFilteringBehavior", text)
        self.assertIn("fromColumn: Orders.Key", text)
        self.assertIn("toColumn: Dim.Key", text)
        self.assertFalse([r for r in review if "MANY_TO_MANY" in r["code"] or "NO_UNIQUE" in r["code"]])

    def test_duplicate_keys_on_both_sides_are_blocked_not_guessed(self):
        count, text, review = self.run_writer(["a", "a", "b", "b", "c", "c"], ["a", "a", "b"])
        self.assertEqual(count, 0)
        self.assertNotIn("crossFilteringBehavior: bothDirections", text)
        blockers = [r for r in review if r["code"] == "RELATIONSHIP_NO_UNIQUE_SIDE"]
        self.assertEqual(len(blockers), 1)
        self.assertIn("Orders.Key", blockers[0]["message"])
        self.assertIn("Dim.Key", blockers[0]["message"])

    def test_no_unique_side_is_blocked_independent_of_source_endpoint_order(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        write_csv(root / "orders.csv", "Key", ["a", "a", "b", "b"])
        write_csv(root / "dim.csv", "Key", ["a", "a", "b"])
        review = []
        count = gen.write_relationships(
            root / "r.tmdl", [rel("relationship_1", "Dim", "Orders", "Key")],
            [field("Orders", "Key"), field("Dim", "Key")],
            {"Orders": root / "orders.csv", "Dim": root / "dim.csv"}, {"Orders", "Dim"}, review,
        )
        self.assertEqual(count, 0)
        self.assertIn("RELATIONSHIP_NO_UNIQUE_SIDE", [r["code"] for r in review])

    def test_unresolved_relationship_is_still_not_emitted_and_recorded(self):
        review: list = []
        with tempfile.TemporaryDirectory() as tmp:
            bad = rel("relationship_9", "A", "B", "K")
            bad["physical_resolution_status"] = "UNRESOLVED"
            count = gen.write_relationships(Path(tmp) / "r.tmdl", [bad], [], {}, set(), review)
        self.assertEqual(count, 0)
        self.assertEqual(review[0]["code"], "RELATIONSHIP_TOPOLOGY_NOT_MATERIALIZED")


class RelationshipReviewTests(unittest.TestCase):
    def manifest(self, root: Path, records):
        path = root / "powerbi_artifact" / "artifact_manifest.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"review_items": records}), encoding="utf-8")

    def test_not_migrated_relationship_is_a_blocker_item_with_the_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.manifest(Path(tmp), [{"code": "RELATIONSHIP_ENDPOINT_MISSING", "source": "relationship_2", "message": "endpoint gone"}])
            items = rr.build_relationship_items(tmp)
        self.assertEqual([i["issue_id"] for i in items], ["RELATIONSHIP_NOT_MIGRATED"])
        self.assertIn("endpoint gone", items[0]["reason"])
        self.assertEqual(items[0]["affected_objects"], ["relationship_2"])
        gated = rg.finalize_items(items, security=None)
        self.assertEqual(gated[0]["tier"], rg.TIER_BLOCKER)

    def test_many_to_many_is_a_must_review_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.manifest(Path(tmp), [{"code": "RELATIONSHIP_MANY_TO_MANY_REVIEW", "source": "relationship_3", "message": "Orders -> Products"}])
            items = rr.build_relationship_items(tmp)
        self.assertEqual([i["issue_id"] for i in items], ["RELATIONSHIP_MANY_TO_MANY"])
        self.assertEqual(rg.finalize_items(items, security=None)[0]["tier"], rg.TIER_MUST_REVIEW)

    def test_clean_or_missing_manifest_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(rr.build_relationship_items(tmp), [])
            self.manifest(Path(tmp), [{"code": "RELATIONSHIP_SEMANTICS_REVIEW_RETAINED", "source": "relationship_1", "message": "m"}])
            self.assertEqual(rr.build_relationship_items(tmp), [])


if __name__ == "__main__":
    unittest.main()
