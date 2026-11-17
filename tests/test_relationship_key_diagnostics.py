import csv
from pathlib import Path
from src.powerbi_artifact_generator import _relationship_key_profile


def test_relationship_key_profile_counts_duplicates_and_blanks(tmp_path):
    path = tmp_path / 'keys.csv'
    with path.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['key', 'value'])
        writer.writerows([['A', 1], ['A', 2], ['B', 3], ['', 4], ['', 5]])
    assert _relationship_key_profile(path, 'key') == {
        'column_found': True, 'rows': 5, 'blank_rows': 2,
        'distinct_nonblank': 2, 'duplicate_nonblank_rows': 1,
        'duplicate_nonblank_keys': 1,
    }


def test_relationship_key_profile_missing_column(tmp_path):
    path = tmp_path / 'keys.csv'
    path.write_text('other\\n123\\n', encoding='utf-8')
    assert _relationship_key_profile(path, 'key')['column_found'] is False
