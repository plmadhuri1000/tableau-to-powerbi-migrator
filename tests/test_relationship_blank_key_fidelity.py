import csv
from pathlib import Path
from powerbi_artifact_generator import _csv_column_is_unique

def write_csv(tmp_path, values):
    p=tmp_path/'keys.csv'
    with p.open('w', newline='', encoding='utf-8') as f:
        w=csv.writer(f); w.writerow(['id']); w.writerows(([v] for v in values))
    return p

def test_empty_source_not_unique(tmp_path):
    assert _csv_column_is_unique(write_csv(tmp_path, []), 'id') == (False, 0, 0)

def test_one_blank_not_eligible_one_side(tmp_path):
    assert _csv_column_is_unique(write_csv(tmp_path, ['1','']), 'id') == (False,2,2)

def test_whitespace_blank_not_eligible(tmp_path):
    assert _csv_column_is_unique(write_csv(tmp_path, ['1','   ']), 'id') == (False,2,2)

def test_unique_keys_allowed(tmp_path):
    assert _csv_column_is_unique(write_csv(tmp_path, ['1','2']), 'id') == (True,2,2)
