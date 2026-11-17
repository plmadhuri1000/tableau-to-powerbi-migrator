"""Guard: production source must not hard-code any one workbook's names.

Every workbook is discovered from its own Tableau XML, so table, column,
parameter and worksheet names must come from the input, never from code.
"""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

# Names from the sample workbooks used during development.
FORBIDDEN = [
    "Superstore", "netflix", "sales & customer", "TABLEAU ASSIGNMENT",
    "HR Data", "financial_dashboard", "Portifolio", "Customer Dashboard",
    "Select Metric", "Parameter_Select_Year", "Parameter_Select_Metrics", "Postal Code", "Product ID",
    "show_id", "Order Date__",
    "Tableau_Migration_Project", "3323466", "C:\\Users", "/home/claude",
]

# agent_examples.py holds deliberately fictional few-shot examples (Sales,
# Customer ID, Order Date). They are labelled illustrative and are not
# workbook bindings, so they are excluded here.
ALLOWED_FILES = {"agent_examples.py"}


class SourceIsGenericTests(unittest.TestCase):
    def test_no_workbook_specific_names_in_source(self):
        hits = []
        pattern = re.compile("|".join(re.escape(name) for name in FORBIDDEN), re.IGNORECASE)
        for path in sorted(SRC.glob("*.py")):
            if path.name in ALLOWED_FILES:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                match = pattern.search(line)
                if match:
                    hits.append(f"{path.name}:{number} '{match.group(0)}'")
        self.assertEqual(hits, [], "Workbook-specific names found:\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
