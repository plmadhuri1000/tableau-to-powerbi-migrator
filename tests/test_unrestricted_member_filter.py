"""Regression checks for Tableau unrestricted member-filter wrappers."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_review_resolver import check_filters


def make_filter(functions, groups=None, members=None):
    return {'source_visual_evidence': {'filters': [{
        'filter_key': 'F1', 'filter_class': 'categorical',
        'group_functions': functions,
        'group_filters': groups if groups is not None else [
            {'function': f, 'member': None, 'action_filter': None} for f in functions
        ],
        'members': members or [], 'target_strategy': 'POWER_BI_BASIC_FILTER',
        'migration_status': 'PLANNED',
        'binding': {'binding_kind': 'FIELD', 'binding_status': 'PLANNED',
                    'target_table': 'Orders', 'target_column': 'Product Name'},
    }]}}


def test_all_members_with_structural_wrapper_is_noop():
    assert check_filters(make_filter(['end', 'order', 'level-members'])) == []


def test_plain_level_members_still_works():
    assert check_filters(make_filter(['level-members'])) == []


def test_empty_member_filter_without_all_evidence_is_blocked():
    for functions in ([], ['order', 'end'], ['top', 'level-members']):
        assert check_filters(make_filter(functions))


def test_group_member_prevents_noop_assumption():
    groups = [{'function': 'level-members', 'member': 'some-value'}]
    assert check_filters(make_filter(['level-members'], groups=groups))


def test_incomplete_binding_never_promotion():
    v = make_filter(['end', 'level-members'])
    v['source_visual_evidence']['filters'][0]['binding']['binding_status'] = 'REVIEW_REQUIRED'
    assert check_filters(v)


def test_pbir_generator_recognizes_same_unrestricted_filter():
    from powerbi_artifact_generator import is_noop_tableau_filter
    for functions, expected in [
        (['end', 'order', 'level-members'], True),
        (['level-members'], True),
        (['end', 'order'], False),
        (['level-members', 'top'], False),
    ]:
        source_filter = make_filter(functions)['source_visual_evidence']['filters'][0]
        assert is_noop_tableau_filter(source_filter) is expected


def test_pbir_generator_does_not_ignore_explicit_member_or_action():
    from powerbi_artifact_generator import is_noop_tableau_filter
    for key in ('member', 'action_filter'):
        record = make_filter(['level-members'])['source_visual_evidence']['filters'][0]
        record['group_filters'][0][key] = 'selected'
        assert not is_noop_tableau_filter(record)
