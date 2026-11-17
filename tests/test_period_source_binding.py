import unittest
from src.period_comparison import _field, translate_period_aggregate

class PeriodSourceBindingTests(unittest.TestCase):
    def test_renamed_physical_columns(self):
        fields = [
            {"source_field_id":"[Order Date]","source_field_name":"Order Date","target_table":"Sales","target_column":"OrderTimestamp","target_reference":"'Sales'[OrderTimestamp]","mapping_status":"PLANNED"},
            {"source_field_id":"[Customer ID]","source_field_name":"Customer ID","target_table":"Sales","target_column":"CustomerKey","target_reference":"'Sales'[CustomerKey]","mapping_status":"PLANNED"},
        ]
        params=[{"source_parameter_id":"[Year]","target_binding_status":"PLANNED","target_strategy":"POWER_BI_NUMERIC_PARAMETER","target_reference":"'Year'[Value]","default_value":2023}]
        dax=translate_period_aggregate("COUNTD(IF YEAR([Order Date]) = [Parameters].[Year] - 1 THEN [Customer ID] END)",fields,params)
        self.assertIn("'Sales'[OrderTimestamp]",dax)
        self.assertIn("'Sales'[CustomerKey]",dax)
        self.assertIn(" - 1",dax)
    def test_ambiguous_sources_never_bind(self):
        f={"source_field_id":"[Order Date]","target_reference":"'Sales'[OrderTimestamp]","mapping_status":"PLANNED"}
        self.assertIsNone(_field([f,dict(f)],"Order Date"))
    def test_no_confusing_source_and_target_names(self):
        f={"source_field_id":"[Original]","source_field_name":"Original","target_column":"Order Date","target_reference":"'T'[Order Date]","mapping_status":"PLANNED"}
        self.assertIsNone(_field([f],"Order Date"))
    def test_review_field_not_approved(self):
        f={"source_field_id":"[Order Date]","target_reference":"'T'[Date]","mapping_status":"REVIEW_REQUIRED"}
        self.assertIsNone(_field([f],"Order Date"))

if __name__=="__main__": unittest.main()
