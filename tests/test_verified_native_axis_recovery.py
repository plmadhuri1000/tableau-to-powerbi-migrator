"""A verified emitted measure can recover source-bound chart axes, not missing labels."""
from copy import deepcopy
from powerbi_artifact_generator import recover_verified_primary_axis_charts


def fixture():
    source = 'source-1'
    field = {'raw_expression': '[source-1].[none:Group:nk]', 'source_id': source,
             'source_field_id': '[Group]', 'binding_kind': 'FIELD',
             'binding_status': 'PLANNED', 'target_table': 'Fact',
             'target_column': 'Group', 'source_datatype': 'string',
             'source_role': 'dimension'}
    measure = {'raw_expression': '[source-1].[usr:CalculatedValue:qk]',
               'source_id': source, 'source_field_id': '[CalculatedValue]',
               'binding_kind': 'CALCULATION', 'binding_status': 'PLANNED',
               'source_role': 'measure', 'source_datatype': 'real',
               'artifact_dax_available': True}
    plan = {'visuals': [{'visual_key': 'V1', 'source_worksheet_name': 'Generic Chart',
            'status': 'REVIEW_REQUIRED', 'target_visual_type': 'CLUSTERED_BAR_CHART',
            'review_reasons': ['AXIS_CALCULATION_REVIEW_REQUIRED'],
            'source_visual_evidence': {'rows': field['raw_expression'],
            'columns': measure['raw_expression'],
            'row_axis_components': [field], 'column_axis_components': [measure],
            'mark_classes': ['Automatic'], 'filters': [],
            'mark_encodings': [{'channel': 'COLOR', 'source_column': field['raw_expression']},
                               {'channel': 'TEXT', 'source_column': '[source-1].[pcto:sum:Other:qk]'}]}}]}
    semantic = {'tables': ['Fact', 'Metrics'], 'calc_map': {
        '[CalculatedValue]': {'table': 'Metrics', 'name': 'CalculatedValue',
        'object_type': 'MEASURE', 'dax_expression': "SUM('Fact'[Value])"}}}
    return plan, semantic


def test_source_bound_axis_generates_native_chart_with_explicit_label_review():
    plan, sem = fixture()
    result = recover_verified_primary_axis_charts(plan, sem)
    visual = result['visuals'][0]
    assert visual['status'] == 'PLANNED'
    assert visual['developer_review_required'] is True
    assert visual['_source_label_review_required'] is True
    assert visual['review_resolution']['blockers'] == ['TABLEAU_TEXT_LABEL_NOT_TRANSLATED']
    assert plan['visuals'][0]['status'] == 'REVIEW_REQUIRED'


def test_rejects_incomplete_or_unvalidated_axes_and_filters():
    base, semantic = fixture()
    edits = (
        lambda v: v['source_visual_evidence'].update(filters=[{'filter_class': 'categorical'}]),
        lambda v: v['source_visual_evidence'].update(computed_sorts=[{'direction': 'ASC'}]),
        lambda v: v['source_visual_evidence'].update(mark_classes=['Line', 'Circle']),
        lambda v: v['source_visual_evidence'].update(compound_row_axis=True),
        lambda v: v['source_visual_evidence']['mark_encodings'].append({'channel': 'SIZE', 'source_column': 'x'}),
        lambda v: v['review_reasons'].append('UNRESOLVED_RELATIONSHIP'),
        lambda v: v['source_visual_evidence']['column_axis_components'][0].update(artifact_dax_available=False),
        lambda v: v['source_visual_evidence']['row_axis_components'][0].update(target_table='Unknown'),
        lambda v: v['source_visual_evidence']['mark_encodings'][0].update(source_column='other'),
    )
    for edit in edits:
        case = deepcopy(base)
        edit(case['visuals'][0])
        assert recover_verified_primary_axis_charts(case, semantic)['visuals'][0]['status'] == 'REVIEW_REQUIRED'
    no_measure = deepcopy(semantic)
    no_measure['calc_map']['[CalculatedValue]']['dax_expression'] = None
    assert recover_verified_primary_axis_charts(base, no_measure)['visuals'][0]['status'] == 'REVIEW_REQUIRED'
