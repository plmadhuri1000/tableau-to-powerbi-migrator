import unittest
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "Templates"


class TemplateSkeletonTests(unittest.TestCase):
    def test_no_sample_pages_visuals_or_tables(self):
        pages = [p for p in (TEMPLATE / "StarterTemplate.Report" / "definition" / "pages").glob("*/page.json")]
        visuals = list(TEMPLATE.rglob("visual.json"))
        tables = list(TEMPLATE.rglob("*.tmdl")) and [
            p for p in TEMPLATE.rglob("*.tmdl") if p.parent.name == "tables"
        ]
        self.assertEqual(pages, [])
        self.assertEqual(visuals, [])
        self.assertEqual(tables, [])

    def test_template_has_no_sample_references(self):
        for path in TEMPLATE.rglob("*"):
            if path.is_file() and path.suffix in {".json", ".tmdl", ".pbip", ".pbir", ".pbism"}:
                text = path.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn("DemoSales", text, str(path))


if __name__ == "__main__":
    unittest.main()
