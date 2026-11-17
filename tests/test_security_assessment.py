import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import security_assessment as sa


class SecurityClassificationTests(unittest.TestCase):
    def test_high_confidence_evidence_requires_developer_review(self):
        status, _ = sa.classify_security_status([{"confidence": "HIGH"}])
        self.assertEqual(status, "REVIEW_REQUIRED")

    def test_medium_evidence_alone_is_not_assessed(self):
        status, reason = sa.classify_security_status([{"confidence": "MEDIUM"}])
        self.assertEqual(status, "NOT_ASSESSED")
        self.assertIn("not sufficient", reason)

    def test_no_evidence_is_not_assessed_and_not_proof_of_absence(self):
        status, reason = sa.classify_security_status([])
        self.assertEqual(status, "NOT_ASSESSED")
        self.assertIn("Absence of evidence is not", reason)

    def test_high_outranks_medium(self):
        status, _ = sa.classify_security_status([{"confidence": "MEDIUM"}, {"confidence": "HIGH"}])
        self.assertEqual(status, "REVIEW_REQUIRED")

    def test_confidence_values_are_case_sensitive(self):
        # Known limit: a value written as "High" is not recognised and is ignored.
        status, _ = sa.classify_security_status([{"confidence": "High"}])
        self.assertEqual(status, "NOT_ASSESSED")


if __name__ == "__main__":
    unittest.main()
