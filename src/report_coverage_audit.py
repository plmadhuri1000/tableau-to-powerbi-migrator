"""Independent read-only audit of generated PBIR visual coverage."""
import json
from collections import Counter
from pathlib import Path

DATA_VISUAL_TYPES = frozenset({
    'barChart', 'clusteredBarChart', 'stackedBarChart', 'columnChart',
    'clusteredColumnChart', 'stackedColumnChart', 'lineChart', 'areaChart',
    'stackedAreaChart', 'pieChart', 'donutChart', 'tableEx', 'matrix',
    'scatterChart', 'card', 'multiRowCard', 'kpi', 'gauge', 'treemap',
    'waterfallChart', 'funnel', 'lineClusteredColumnComboChart',
    'lineStackedColumnComboChart', 'map', 'filledMap',
})


def _field_projection_present(query_state):
    """Verify Power BI projection structure, not merely nonempty JSON.

    A field exists when it has a recognizable Column, Measure, or Aggregation
    reference. Arbitrary dicts, placeholder strings and empty wrappers do not
    count as projected business data.
    """
    if not isinstance(query_state, dict):
        return False
    for bucket in query_state.values():
        if not isinstance(bucket, dict):
            continue
        projections = bucket.get('projections')
        if not isinstance(projections, list):
            continue
        for projection in projections:
            if not isinstance(projection, dict):
                continue
            field = projection.get('field')
            if isinstance(field, dict) and any(
                isinstance(field.get(kind), dict) and field[kind]
                for kind in ('Column', 'Measure', 'Aggregation')
            ):
                return True
    return False


def _artifact_summary(root: Path):
    """Find the final artifact's authoritative worksheet identity partition."""
    candidates = [root / 'artifact_manifest.json', root.parent / 'artifact_manifest.json']
    candidates += list(root.glob('*.Report/../artifact_manifest.json'))
    for path in candidates:
        if not path.is_file():
            continue
        try:
            manifest = json.loads(path.read_text(encoding='utf-8'))
            summary = manifest.get('summary') if isinstance(manifest, dict) else None
            if isinstance(summary, dict):
                return summary
        except (ValueError, OSError):
            pass
    return None


def _identity_partition(summary, expected):
    """Conserve source keys using a final manifest, never infer source identity from chart count."""
    required = ('worksheet_visual_keys_generated', 'worksheet_visual_preview_keys',
                'worksheet_visual_keys_suppressed')
    if not isinstance(summary, dict) or any(not isinstance(summary.get(k), list) for k in required):
        return False, ['WORKSHEET_IDENTITY_EVIDENCE_UNAVAILABLE'], {}
    groups = {k: summary[k] for k in required}
    normalized = {}
    issues = []
    for name, items in groups.items():
        keys = [str(x).strip() for x in items]
        if any(not x for x in keys) or len(keys) != len(set(keys)):
            issues.append('INVALID_OR_DUPLICATE_WORKSHEET_IDENTITIES')
        normalized[name] = set(keys)
        count_name = {'worksheet_visual_keys_generated': 'worksheet_visuals_generated',
                      'worksheet_visual_preview_keys': 'worksheet_visual_previews_generated',
                      'worksheet_visual_keys_suppressed': 'worksheet_visuals_suppressed'}[name]
        if summary.get(count_name) != len(items):
            issues.append('WORKSHEET_MANIFEST_COUNT_MISMATCH')
    names = list(normalized)
    if any(normalized[names[i]] & normalized[names[j]] for i in range(3) for j in range(i+1, 3)):
        issues.append('OVERLAPPING_WORKSHEET_IDENTITIES')
    unique = set().union(*normalized.values())
    if expected is not None and len(unique) != expected:
        issues.append('SOURCE_WORKSHEET_IDENTITY_COUNT_MISMATCH')
    return not issues, sorted(set(issues)), {k: sorted(v) for k, v in normalized.items()}


def audit_report(root, expected_worksheets=None):
    """Count actual PBIR visuals, not page decorations or parameter slicers.

    `expected_worksheets` is the count discovered from Tableau, if known.
    A visual object alone does not prove correct fields or numerical parity.
    """
    root = Path(root)
    counts = Counter()
    unreadable_paths = []
    unbound_data_visual_paths = []
    bound_data_visual_count = 0
    unverified_projection_paths = []
    empty_projection_paths = []
    for path in sorted(root.rglob('visual.json')):
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
            visual = doc.get('visual')
            if not isinstance(visual, dict):
                raise ValueError('missing visual object')
            visual_type = visual.get('visualType')
            if not isinstance(visual_type, str) or not visual_type:
                raise ValueError('missing visualType')
        except (ValueError, OSError, TypeError, AttributeError):
            unreadable_paths.append(str(path.relative_to(root)))
            continue
        counts[visual_type] += 1
        if visual_type in DATA_VISUAL_TYPES:
            query = visual.get('query')
            projections = query.get('queryState') if isinstance(query, dict) else None
            has_projection = isinstance(projections, dict) and any(
                isinstance(bucket, dict) and bool(bucket.get('projections'))
                for bucket in projections.values()
            )
            if not has_projection:
                unbound_data_visual_paths.append(str(path.relative_to(root)))
                empty_projection_paths.append(str(path.relative_to(root)))
            else:
                # Preserve the historical count for existing consumers, but
                # distinguish structurally plausible fields from placeholders.
                bound_data_visual_count += 1
                if not _field_projection_present(projections):
                    unverified_projection_paths.append(str(path.relative_to(root)))
    data_count = sum(counts[k] for k in DATA_VISUAL_TYPES)
    total = sum(counts.values()) + len(unreadable_paths)
    issues = []
    if total == 0:
        issues.append('NO_VISUAL_OBJECTS')
    if unreadable_paths:
        issues.append('UNREADABLE_VISUAL_DEFINITIONS')
    if data_count == 0:
        issues.append('NO_DATA_VISUALS')
    if unbound_data_visual_paths:
        issues.append('DATA_VISUALS_WITHOUT_FIELD_BINDINGS')
    if unverified_projection_paths:
        issues.append('DATA_VISUALS_WITH_UNVERIFIED_PROJECTIONS')
    verified_projection_count = bound_data_visual_count - len(unverified_projection_paths)
    manifest_summary = _artifact_summary(root)
    identity_verified, identity_issues, identity_groups = _identity_partition(manifest_summary, expected_worksheets)
    # A manifest partition proves accounting, not that its chart keys render correctly.
    if manifest_summary is not None:
        issues.extend(identity_issues)

    if expected_worksheets is not None:
        if isinstance(expected_worksheets, bool) or not isinstance(expected_worksheets, int) or expected_worksheets < 0:
            raise ValueError('expected_worksheets must be a nonnegative integer')
        if data_count < expected_worksheets:
            issues.append('DATA_VISUAL_COUNT_BELOW_SOURCE_WORKSHEETS')
        if bound_data_visual_count < expected_worksheets:
            issues.append('BOUND_DATA_VISUAL_COUNT_BELOW_SOURCE_WORKSHEETS')
        if verified_projection_count < expected_worksheets:
            issues.append('VERIFIED_PROJECTION_COUNT_BELOW_SOURCE_WORKSHEETS')
    return {
        'total_visual_objects': total,
        'data_visual_objects': data_count,
        'bound_data_visual_objects': bound_data_visual_count,
        'non_data_visual_objects': total - data_count - len(unreadable_paths),
        'unreadable_visual_objects': len(unreadable_paths),
        'unreadable_paths': unreadable_paths,
        'unbound_data_visual_paths': unbound_data_visual_paths,
        'unverified_projection_paths': unverified_projection_paths,
        'unverified_projection_count': len(unverified_projection_paths),
        'structurally_projected_data_visual_objects': verified_projection_count,
        'structurally_projected_visual_ratio': (
            verified_projection_count / expected_worksheets
            if expected_worksheets else None
        ),
        'worksheet_identity_coverage_verified': identity_verified,
        'worksheet_identity_groups': identity_groups,
        'worksheet_identity_issues': identity_issues,
        'unbound_data_visual_count': len(unbound_data_visual_paths),
        'expected_worksheets': expected_worksheets,
        'visual_types': dict(sorted(counts.items())),
        'issues': issues,
        'requires_functional_review': bool(issues),
        'runtime_parity_verified': False,
    }


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('artifact', type=Path)
    parser.add_argument('--expected-worksheets', type=int)
    args = parser.parse_args()
    print(json.dumps(audit_report(args.artifact, args.expected_worksheets), indent=2))
