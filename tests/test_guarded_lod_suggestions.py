import unittest
from src.guarded_lod_candidates import add_fixed_lod_review_suggestions
from src.dax_review_resolver import safe_validated_candidate


class GuardedLODTests(unittest.TestCase):
    def doc(self, formula, source_ids=True):
        fields = []
        if source_ids:
            for name in ("Customer ID", "Order ID"):
                fields.append({"source_field_id": "[" + name + "]", "mapping_status": "PLANNED",
                               "target_table": "Orders", "target_column": name,
                               "target_reference": "'Orders'[" + name + "]"})
        return {"workbooks": [{"calculations": [{"source_calculation_id": "[X]",
            "source_formula": formula, "translation_status": "REVIEW_REQUIRED", "referenced_fields": fields}]}]}

    def test_same_table_physical_lod_stays_review_only(self):
        doc = self.doc('{ FIXED [Customer ID] : COUNTD([Order ID]) }')
        self.assertEqual(len(add_fixed_lod_review_suggestions(doc)), 1)
        calc = doc['workbooks'][0]['calculations'][0]
        self.assertIn('ALLEXCEPT', calc['review_suggestion_dax_expression'])
        self.assertIn('DISTINCTCOUNTNOBLANK', calc['review_suggestion_dax_expression'])
        self.assertNotIn('candidate_dax_expression', calc)
        self.assertFalse(safe_validated_candidate(calc, set())[0])

    def test_parameter_dependent_lod_not_guessed(self):
        doc = self.doc('{ FIXED [Calculation_1]:COUNTD([Calculation_2]) }')
        self.assertEqual(add_fixed_lod_review_suggestions(doc), [])

    def test_mixed_table_not_guessed(self):
        doc = self.doc('{ FIXED [Customer ID]: COUNTD([Order ID]) }')
        doc['workbooks'][0]['calculations'][0]['referenced_fields'][1]['target_table'] = 'Other'
        self.assertEqual(add_fixed_lod_review_suggestions(doc), [])

    def test_ambiguous_field_not_guessed(self):
        doc = self.doc('{ FIXED [Customer ID]: COUNTD([Order ID]) }')
        doc['workbooks'][0]['calculations'][0]['referenced_fields'].append(dict(doc['workbooks'][0]['calculations'][0]['referenced_fields'][0]))
        self.assertEqual(add_fixed_lod_review_suggestions(doc), [])
