import math
import json
import tempfile
import unittest
from pathlib import Path
from src.runtime_parity import parse_number
from src.numerical_parity_validator import load_json
from src.guarded_lod_candidates import _physical_field
from src.unsafe_dax_guard import reads_data_column_as_single_value
from src.period_comparison import _field, _parameter
from src.knowledge_graph_builder import add_node
from src.canonical_model_builder import get_field_role
from src.dax_null_semantics import apply_tableau_count_semantics
from src.main import load_json_file

class NextTenHardening(unittest.TestCase):
    def test_nonfinite_runtime_values_not_parity_numbers(self):
        for value in (float('inf'),float('-inf'),float('nan'),'NaN','Infinity','-Infinity'):
            self.assertIsNone(parse_number(value))
    def test_parity_root_must_be_object(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'plan.json';p.write_text('[]')
            with self.assertRaises(ValueError):load_json(p)
            with self.assertRaises(ValueError):load_json_file(p)
    def test_bad_referenced_field_does_not_crash(self):
        self.assertIsNone(_physical_field({'referenced_fields':[None,'bad']},'A'))
    def test_string_literal_not_selectedvalue(self):
        self.assertFalse(reads_data_column_as_single_value('"SELECTEDVALUE(\'Orders\'[Id])"'))
    def test_invalid_period_mapping_is_not_trusted(self):
        self.assertIsNone(_field([None,'x'],'X'))
        self.assertIsNone(_parameter([None,'x'],'P'))
    def test_graph_node_identity(self):
        with self.assertRaises(ValueError):add_node([],set(),{'id':''})
    def test_missing_field_attributes(self):
        self.assertIsNone(get_field_role({'attributes':None}))
    def test_malformed_count_record(self):
        self.assertEqual(apply_tableau_count_semantics({'workbooks':[{'calculations':[None]}]}),[])
if __name__=='__main__':unittest.main()
