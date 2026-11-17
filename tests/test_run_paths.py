import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import run_paths


def make_run(root: Path, name: str, workbooks: list[str], manifest: bool = True) -> Path:
    run = root / name
    run.mkdir(parents=True)
    if manifest:
        (run / "run_manifest.json").write_text("{}", encoding="utf-8")
    for wb in workbooks:
        (run / wb / "canonical").mkdir(parents=True)
    return run


class RunPathsTests(unittest.TestCase):
    def test_latest_run_is_the_newest_folder_with_a_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_run(root, "20260101_000000", ["A"])
            newest = make_run(root, "20260102_000000", ["A"])
            make_run(root, "20260103_000000", ["A"], manifest=False)
            self.assertEqual(run_paths.find_latest_run(root), newest)

    def test_no_completed_run_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                run_paths.find_latest_run(tmp)

    def test_workbook_names_with_spaces_and_ampersands_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(Path(tmp), "r", ["sales & customer dashboard", "TABLEAU ASSIGNMENTS"])
            found = run_paths.resolve_workbook_dir(run, "sales & customer dashboard")
            self.assertEqual(found.name, "sales & customer dashboard")

    def test_several_workbooks_without_a_name_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(Path(tmp), "r", ["A", "B"])
            with self.assertRaises(ValueError):
                run_paths.resolve_workbook_dir(run, None)


if __name__ == "__main__":
    unittest.main()
