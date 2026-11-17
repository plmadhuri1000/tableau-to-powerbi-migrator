from src import powerbi_artifact_generator as generator


def action_filter():
    return {
        'filter_class': 'categorical',
        'action_filter': '[ActionIdentifier]',
        'included_values': None,
        'members': [],
        'group_filters': [{'function': 'level-members', 'member': None, 'action_filter': '[ActionIdentifier]'}],
    }


def test_unselected_action_has_no_fixed_filter():
    assert generator.is_unselected_dashboard_action_filter(action_filter())
    visual = {'source_visual_evidence': {'filters': [action_filter()]}}
    assert generator.visual_filter_config(visual, {}) == {'filters': []}


def test_action_with_selected_members_is_not_noop():
    f = action_filter()
    f['members'] = ['East']
    assert not generator.is_unselected_dashboard_action_filter(f)
    visual = {'source_visual_evidence': {'filters': [f]}}
    assert generator.visual_filter_config(visual, {}) is None


def test_unresolvable_filter_not_silently_removed():
    visual = {'source_visual_evidence': {'filters': [{'filter_class': 'categorical', 'included_values': None, 'members': [], 'group_filters': []}]}}
    assert generator.visual_filter_config(visual, {}) is None
