import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# The Hyper API is only needed to read extracts; the helpers tested here are pure functions.
if "tableauhyperapi" not in sys.modules:
    stub = types.ModuleType("tableauhyperapi")
    for name in ("Connection", "HyperProcess", "Telemetry"):
        setattr(stub, name, type(name, (), {}))
    sys.modules["tableauhyperapi"] = stub

import source_materializer as sm


class NameHelperTests(unittest.TestCase):
    def test_illegal_path_characters_are_replaced(self):
        self.assertEqual(sm._safe_name('a/b:c*"d"'), "a_b_c__d_")

    def test_empty_name_gets_a_placeholder(self):
        self.assertEqual(sm._safe_name("   "), "unnamed")

    def test_csv_file_name_stays_inside_the_tables_folder(self):
        name = sm._csv_file_name(1, "../etc", "../../passwd")
        self.assertNotIn("/", name)
        self.assertNotIn("\\", name)
        self.assertTrue(name.endswith(".csv"))


class ReferenceParserTests(unittest.TestCase):
    def test_quoted_schema_and_table(self):
        self.assertEqual(sm._parse_table_reference('"public"."Orders"'), ("public", "Orders"))

    def test_plain_table_name(self):
        self.assertEqual(sm._parse_table_reference("Orders"), (None, "Orders"))

    def test_bracketed_reference_keeps_dots_inside_a_part(self):
        self.assertEqual(sm._parse_table_reference("[ds].[Sales.Amount]"), ("ds", "Sales.Amount"))


class ArchiveMemberTests(unittest.TestCase):
    def test_path_traversal_is_rejected(self):
        self.assertFalse(sm._safe_archive_member("../escape.hyper"))
        self.assertFalse(sm._safe_archive_member("/absolute/path.hyper"))

    def test_plain_member_name_is_accepted(self):
        self.assertTrue(sm._safe_archive_member("Data/Extract/Orders.hyper"))


if __name__ == "__main__":
    unittest.main()
