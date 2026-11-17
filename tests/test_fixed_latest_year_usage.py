import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from src.period_comparison import translate_wrapped_period_aggregate


def child(formula="IF YEAR([When]) = {FIXED : MAX(YEAR([When]))} THEN [Amount] END", same_source=True):
    return {
        "source_formula": formula,
        "referenced_fields": [
            {"source_field_id": "[When]", "target_reference": "'Fact'[When]", "target_table": "Fact", "source_id": "ds", "mapping_status": "PLANNED"},
            {"source_field_id": "[Amount]", "target_reference": "'Fact'[Amount]", "target_table": "Fact", "source_id": "ds" if same_source else "other", "source_datatype": "real", "mapping_status": "PLANNED"},
        ]
    }


def wrapped(calc, agg="SUM"):
    return translate_wrapped_period_aggregate({"source_formula": f"{agg}([Calc])"}, {"[Calc]": calc})


def test_current_year_fixed_aggregate():
    dax = wrapped(child())
    assert "MAXX(ALL('Fact'), YEAR('Fact'[When]))" in dax
    assert "SUM('Fact'[Amount])" in dax
    assert "KEEPFILTERS" in dax


def test_previous_year_fixed_aggregate():
    c = child("IF YEAR([When]) = {FIXED : MAX(YEAR([When])) - 1} THEN [Amount] END")
    assert "__LatestYear - 1" in wrapped(c)


def test_ambiguous_fixed_date_rejected():
    c = child("IF YEAR([When]) = {FIXED : MAX(YEAR([Other]))} THEN [Amount] END")
    assert wrapped(c) is None


def test_other_source_rejected():
    assert wrapped(child(same_source=False)) is None


def test_partial_or_extra_formula_rejected():
    c = child("IF YEAR([When]) = {FIXED : MAX(YEAR([When]))} THEN [Amount] END + 12")
    assert wrapped(c) is None


def test_unsupported_type_or_aggregate_rejected():
    c = child()
    c["referenced_fields"][1]["source_datatype"] = "string"
    assert wrapped(c, "SUM") is None
    assert wrapped(c, "MEDIAN") is None


def test_planned_numeric_type_recovery_enables_visual_usage():
    from visual_aggregate_recovery import materialize_visual_period_aggregates
    calc = child()
    calc['referenced_fields'][1].pop('source_datatype')
    calc['referenced_fields'][1]['target_column'] = 'Amount'
    calc.update(source_calculation_id='[Calc]', source_data_source_id='sales',
                translation_status='REVIEW_REQUIRED')
    for ref in calc['referenced_fields']:
        ref['source_id'] = 'sales'
    visual = {'source_visual_evidence': {'measure_names_member_bindings': [
        {'binding_kind': 'CALCULATION', 'source_field_id': '[Calc]',
         'source_id': 'sales', 'aggregation_token': 'sum'}]}}
    fields = [dict(status='PLANNED', source_data_source_id='sales',
                   source_field_id='[Amount]', target_table='Fact',
                   target_field_name='Amount', datatype='real')]
    recovered = materialize_visual_period_aggregates([calc], [visual], [], planned_fields=fields)
    assert len(recovered) == 1
    assert 'MAXX(ALL' in recovered[0]['dax_expression']
    assert 'SUM(' in recovered[0]['dax_expression']
    # The incoming DAX plan is never mutated by physical type enrichment.
    assert 'source_datatype' not in calc['referenced_fields'][1]


def test_ambiguous_physical_type_does_not_promote():
    from visual_aggregate_recovery import materialize_visual_period_aggregates
    calc = child()
    calc['referenced_fields'][1].pop('source_datatype')
    calc['referenced_fields'][1]['target_column'] = 'Amount'
    calc.update(source_calculation_id='[Calc]', source_data_source_id='sales',
                translation_status='REVIEW_REQUIRED')
    for ref in calc['referenced_fields']:
        ref['source_id'] = 'sales'
    visual = {'source_visual_evidence': {'measure_names_member_bindings': [
        {'binding_kind': 'CALCULATION', 'source_field_id': '[Calc]',
         'source_id': 'sales', 'aggregation_token': 'sum'}]}}
    mapping = dict(status='PLANNED', source_data_source_id='sales',
                   source_field_id='[Amount]', target_table='Fact',
                   target_field_name='Amount', datatype='real')
    assert materialize_visual_period_aggregates([calc], [visual], [],
                                               planned_fields=[mapping, dict(mapping)]) == []
