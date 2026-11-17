import csv
import tempfile
import unittest
from pathlib import Path

import powerbi_artifact_generator as g


class BlankKeyTests(unittest.TestCase):
    def _write(self, rows):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8", newline="")
        writer = csv.writer(tmp)
        writer.writerow(["show_id", "title"])
        writer.writerows(rows)
        tmp.close()
        return Path(tmp.name)

    def test_counts_blank_keys(self):
        path = self._write([["s1", "A"], ["", "B"], ["  ", "C"], ["s2", "D"]])
        self.assertEqual(g._blank_key_rows(path, "show_id"), 2)
        path.unlink()

    def test_note_names_table_and_column(self):
        path = self._write([["", "B"]])
        note = g._blank_key_note("netflix_titles", path, "show_id")
        self.assertIn("netflix_titles.show_id has 1 row(s) with a blank key", note)
        path.unlink()

    def test_no_note_without_blanks(self):
        path = self._write([["s1", "A"]])
        self.assertEqual(g._blank_key_note("t", path, "show_id"), "")
        path.unlink()


if __name__ == "__main__":
    unittest.main()
