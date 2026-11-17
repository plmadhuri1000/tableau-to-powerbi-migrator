import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from knowledge_graph_builder import quality_allows_downstream


class KnowledgeGraphQualityGateTests(unittest.TestCase):
    def test_pass_allows_downstream(self):
        self.assertTrue(quality_allows_downstream("PASS"))

    def test_warn_allows_downstream(self):
        self.assertTrue(quality_allows_downstream("WARN"))

    def test_fail_stops_downstream(self):
        self.assertFalse(quality_allows_downstream("FAIL"))

    def test_unknown_status_fails_closed(self):
        self.assertFalse(quality_allows_downstream(None))
        self.assertFalse(quality_allows_downstream("UNKNOWN"))


if __name__ == "__main__":
    unittest.main()
