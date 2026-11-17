import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from main import parse_args


class MainCliTests(unittest.TestCase):
    def test_non_interactive_is_default(self):
        args = parse_args([])
        self.assertFalse(args.open_powerbi)

    def test_open_powerbi_requires_explicit_flag(self):
        args = parse_args(["--open-powerbi"])
        self.assertTrue(args.open_powerbi)

    def test_dax_resolution_precedes_visual_resolution(self):
        source = (
            Path(__file__).resolve().parents[1] / "src" / "main.py"
        ).read_text(encoding="utf-8-sig")

        dax_marker = '"DAX Review Resolution"'
        visual_marker = '"Visual Review Resolution"'
        self.assertIn(dax_marker, source)
        self.assertIn(visual_marker, source)
        self.assertLess(source.index(dax_marker), source.index(visual_marker))


if __name__ == "__main__":
    unittest.main()
