import csv
from pathlib import Path
from src.powerbi_artifact_generator import _relationship_key_overlap
from src.report_coverage_audit import _field_projection_present

def make_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as f:
        writer=csv.writer(f); writer.writerow(['key']); writer.writerows([[v] for v in rows])

def test_orphaned_foreign_keys_detected(tmp_path):
    fact=tmp_path/'fact.csv'; dimension=tmp_path/'dim.csv'
    make_csv(fact,['A','B','B','','C']); make_csv(dimension,['A','C'])
    result=_relationship_key_overlap(fact,'key',dimension,'key')
    assert result['unmatched_nonblank_rows']==2
    assert result['unmatched_nonblank_keys']==1
    assert result['foreign_rows']==5

def test_complete_foreign_keys(tmp_path):
    fact=tmp_path/'fact.csv'; dimension=tmp_path/'dim.csv'
    make_csv(fact,['A','A','B']); make_csv(dimension,['A','B'])
    assert _relationship_key_overlap(fact,'key',dimension,'key')['unmatched_nonblank_rows']==0

def test_arbitrary_projection_dict_is_not_verified():
    assert not _field_projection_present({'Values': {'projections':[{'field': {'someUnknownShape': 'x'}}]}})
    assert _field_projection_present({'Values': {'projections':[{'field': {'Measure': {'Property':'Revenue'}}}]}})
