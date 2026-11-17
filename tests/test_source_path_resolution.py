import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import powerbi_artifact_generator as gen


class SourcePathTests(unittest.TestCase):
    def test_own_copy_is_preferred_over_an_absolute_path_from_an_earlier_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            earlier = root / "earlier_run" / "Orders.csv"
            earlier.parent.mkdir()
            earlier.write_text("old", encoding="utf-8")
            own = root / "this_run" / "materialized_source" / "tables" / "Orders.csv"
            own.parent.mkdir(parents=True)
            own.write_text("new", encoding="utf-8")
            manifest = root / "this_run" / "materialized_source" / "source_manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            resolved = gen.source_file(manifest, str(earlier))
            self.assertEqual(resolved, own.resolve())

    def test_saved_absolute_path_is_used_only_when_no_copy_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            only = root / "elsewhere" / "Orders.csv"
            only.parent.mkdir()
            only.write_text("x", encoding="utf-8")
            manifest = root / "this_run" / "materialized_source" / "source_manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}", encoding="utf-8")
            self.assertEqual(gen.source_file(manifest, str(only)), only.resolve())


if __name__ == "__main__":
    unittest.main()
