import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from archive_safety import ArchiveLimits, is_safe_archive_member, validate_archive


class ArchiveSafetyTests(unittest.TestCase):
    def test_member_path_validation(self):
        self.assertTrue(is_safe_archive_member("Data/extract.hyper"))
        self.assertFalse(is_safe_archive_member("../escape.hyper"))
        self.assertFalse(is_safe_archive_member("/absolute/file.twb"))
        self.assertFalse(is_safe_archive_member("C:/windows/file.twb"))

    def test_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unsafe.twbx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("../escape.twb", "<workbook />")

            with zipfile.ZipFile(path) as archive:
                with self.assertRaisesRegex(ValueError, "Unsafe path"):
                    validate_archive(archive)

    def test_rejects_excessive_total_size(self):
        limits = ArchiveLimits(
            max_members=10,
            max_total_uncompressed_bytes=20,
            max_single_member_bytes=100,
            max_hyper_bytes=100,
            max_compression_ratio=1000.0,
        )
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "large.twbx"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("a.txt", "a" * 15)
                archive.writestr("b.txt", "b" * 15)

            with zipfile.ZipFile(path) as archive:
                with self.assertRaisesRegex(ValueError, "total uncompressed size"):
                    validate_archive(archive, limits=limits)


if __name__ == "__main__":
    unittest.main()
