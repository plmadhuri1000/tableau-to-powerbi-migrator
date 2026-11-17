"""Generic aggregate recovery for safe commuted year comparisons and extrema."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from period_comparison import translate_period_aggregate, translate_wrapped_period_aggregate
from visual_aggregate_recovery import materialize_visual_period_aggregates


def inputs(source_type="real"):
    fields = [
        {"source_field_id":"[Order Date]", "source_field_name":"Order Date", "target_table":"Transactions", "target_reference":"'Transactions'[Order Date]", "source_datatype":"date"},
        {"source_field_id":"[Metric]", "source_field_name":"Metric", "target_table":"Transactions", "target_reference":"'Transactions'[Metric]", "source_datatype":source_type},
    ]
    params = [{"source_parameter_id":"[Period]", "target_binding_status":"PLANNED", "target_strategy":"POWER_BI_NUMERIC_PARAMETER", "target_reference":"'Period Parameter'[Value]", "default_value":2024}]
    return fields,params

class CommutedPeriodTests(unittest.TestCase):
    def test_reversed_previous_period_equality(self):
        fields,params=inputs()
        dax=translate_period_aggregate("SUM(IF [Parameters].[Period] - 1 = YEAR([Order Date]) THEN [Metric] END)", fields,params)
        self.assertIsNotNone(dax)
        self.assertIn("SUM('Transactions'[Metric])", dax)
        self.assertIn(" - 1", dax)

    def test_commuted_row_aggregate_recovers_exact_value(self):
        fields,params=inputs()
        calc={"source_calculation_id":"[PY]", "source_formula":"IF [Parameters].[Period]-1 = YEAR([Order Date]) THEN [Metric] ELSE NULL END", "translation_status":"REVIEW_REQUIRED", "referenced_fields":fields,"referenced_parameters":params}
        dax=translate_wrapped_period_aggregate({"source_formula":"{SUM([PY])}"},{"[PY]":calc})
        self.assertIsNotNone(dax)
        self.assertIn(" - 1",dax)

    def test_min_max_row_aggregate_materialized_from_marks(self):
        fields,params=inputs()
        calc={"source_calculation_id":"[C]", "source_formula":"IF YEAR([Order Date]) = [Parameters].[Period] THEN [Metric] END", "translation_status":"REVIEW_REQUIRED", "referenced_fields":fields,"referenced_parameters":params}
        visuals=[{"source_visual_evidence":{"mark_encodings":[{"channel":"TEXT","source_column":"[source].[min:C:qk]"},{"channel":"SIZE","source_column":"[source].[max:C:qk]"}]}}]
        result=materialize_visual_period_aggregates([calc],visuals,[])
        self.assertEqual(len(result),2)
        self.assertEqual({v['source_formula'] for v in result},{'{MIN([C])}','{MAX([C])}'})
        self.assertTrue(all('CALCULATE(' in v['dax_expression'] for v in result))

    def test_min_max_string_and_unknown_type_rejected(self):
        for datatype in ('string',''):
            fields,params=inputs(datatype)
            self.assertIsNone(translate_period_aggregate("MAX(IF YEAR([Order Date]) = [Parameters].[Period] THEN [Metric] END)",fields,params))

    def test_non_equivalent_comparators_and_date_parts_rejected(self):
        fields,params=inputs()
        for cond in ("[Parameters].[Period] > YEAR([Order Date])", "[Parameters].[Period] = MONTH([Order Date])", "[Parameters].[Period] * 2 = YEAR([Order Date])"):
            self.assertIsNone(translate_period_aggregate(f"SUM(IF {cond} THEN [Metric] END)",fields,params))

    def test_unrelated_and_ambiguous_physical_fields_rejected(self):
        fields,params=inputs()
        fields[1]['target_table']='Other'
        self.assertIsNone(translate_period_aggregate('MIN(IF YEAR([Order Date]) = [Parameters].[Period] THEN [Metric] END)',fields,params))
        fields,params=inputs()
        fields.append(dict(fields[1]))
        self.assertIsNone(translate_period_aggregate('MIN(IF YEAR([Order Date]) = [Parameters].[Period] THEN [Metric] END)',fields,params))

    def test_no_unrequested_visual_synthesis(self):
        fields,params=inputs()
        calc={"source_calculation_id":"[C]", "source_formula":"IF YEAR([Order Date]) = [Parameters].[Period] THEN [Metric] END", "translation_status":"REVIEW_REQUIRED", "referenced_fields":fields,"referenced_parameters":params}
        self.assertEqual(materialize_visual_period_aggregates([calc],[],[]),[])
        self.assertEqual(materialize_visual_period_aggregates([calc],[{'source_visual_evidence':{'mark_encodings':[{'channel':'TOOLTIP','source_column':'[source].[max:C:qk]'}]}}],[]),[])

if __name__=='__main__': unittest.main()
