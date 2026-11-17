import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import model_enrichment as me
import powerbi_artifact_generator as gen

TMDL = (
    "table T\n"
    "\tmeasure 'Ratio %' = DIVIDE(1, 2)\n"
    "\t\tlineageTag: a\n"
    "\n"
    "\tmeasure 'Multi' =\n"
    "\t\t\tVAR x = 1\n"
    "\t\t\tRETURN x\n"
    "\t\tlineageTag: b\n"
    "\n"
    "\tcolumn State\n"
    "\t\tdataType: string\n"
    "\t\tlineageTag: c\n"
    "\t\tsourceColumn: \"State\"\n"
    "\n"
    "\tcolumn Sales\n"
    "\t\tdataType: double\n"
    "\t\tformatString: 0\n"
    "\t\tlineageTag: d\n"
)
PROPS = {
    "Ratio %": {"format": "p0.0%"},
    "Multi": {"format": "n#,##0.0;-#,##0.0"},
    "State": {"semantic_role": "[State].[Name]"},
    "Sales": {"format": "C1033%"},
}


class FormatMappingTests(unittest.TestCase):
    def test_known_formats(self):
        self.assertEqual(me.tableau_format_to_tmdl("p0.0%"), "0.0%")
        self.assertEqual(me.tableau_format_to_tmdl("p0%"), "0%")
        self.assertEqual(me.tableau_format_to_tmdl("C1033%"), r"\$#,0.00")
        self.assertEqual(me.tableau_format_to_tmdl("n#,##0.0;-#,##0.0"), "#,##0.0;-#,##0.0")

    def test_unknown_or_text_formats_are_not_guessed(self):
        for fmt in ("*00000", "weird", "", None, "C2057%"):
            self.assertIsNone(me.tableau_format_to_tmdl(fmt))

    def test_semantic_roles(self):
        self.assertEqual(me.role_to_category("[State].[Name]"), "StateOrProvince")
        self.assertEqual(me.role_to_category("[Country].[ISO3166_2]"), "Country")
        self.assertIsNone(me.role_to_category("[Unknown].[Name]"))


class TmdlEnrichmentTests(unittest.TestCase):
    def test_properties_inserted_before_lineage_tag(self):
        text, changes = me.enrich_tmdl_text(TMDL, PROPS)
        self.assertIn("\tmeasure 'Ratio %' = DIVIDE(1, 2)\n\t\tformatString: 0.0%\n\t\tlineageTag: a", text)
        self.assertIn("RETURN x\n\t\tformatString: #,##0.0;-#,##0.0\n\t\tlineageTag: b", text)
        self.assertIn("column State\n\t\tdataType: string\n\t\tdataCategory: StateOrProvince\n\t\tlineageTag: c", text)
        self.assertEqual(len(changes), 3)

    def test_existing_format_is_never_overwritten_and_rerun_is_stable(self):
        text, _ = me.enrich_tmdl_text(TMDL, PROPS)
        self.assertEqual(text.count("formatString:"), 3)  # 2 added + the existing one on Sales
        again, changes = me.enrich_tmdl_text(text, PROPS)
        self.assertEqual(again, text)
        self.assertEqual(changes, [])


class MonthColumnTypeTests(unittest.TestCase):
    def test_month_start_query_type_matches_the_model_datetime(self):
        source = Path(gen.__file__).read_text(encoding="utf-8")
        self.assertIn("DateTime.From(Date.StartOfMonth(Date.From(v)))", source)
        self.assertIn('output_type = "type datetime"', source)
        self.assertNotIn('output_type = "type date"', source)


class GeoMapTests(unittest.TestCase):
    def test_only_finest_geographic_level_is_kept(self):
        items = [({"target_name": "Country"}, None), ({"target_name": "State"}, None)]
        kept = gen.finest_geo_items(items)
        self.assertEqual([b["target_name"] for b, _ in kept], ["State"])

    def test_tableau_semantic_role_works_for_non_english_column_names(self):
        items = [({"source_field_name": "[Land]"}, None), ({"source_field_name": "[Bundesland]"}, None)]
        roles = gen.geo_roles_from_metadata({"fields": [
            {"name": "[Land]", "semantic-role": "[Country].[ISO3166_2]"},
            {"name": "[Bundesland]", "semantic-role": "[State].[Name]"},
        ]})
        self.assertEqual(roles, {"Land": 0, "Bundesland": 1})
        kept = gen.finest_geo_items(items, roles)
        self.assertEqual([b["source_field_name"] for b, _ in kept], ["[Bundesland]"])
        # without roles, unrecognised names are left alone (no guessing)
        self.assertEqual(gen.finest_geo_items(items), items)

    def test_single_level_and_non_geo_fields_untouched(self):
        items = [({"target_name": "State"}, None)]
        self.assertEqual(gen.finest_geo_items(items), items)
        mixed = [({"target_name": "Region"}, None), ({"target_name": "Segment"}, None)]
        self.assertEqual(gen.finest_geo_items(mixed), mixed)


if __name__ == "__main__":
    unittest.main()
