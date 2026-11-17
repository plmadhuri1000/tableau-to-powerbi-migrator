"""Source-driven regression: a fact table has two different relationship keys."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_grain_recovery import recover_visual_grain


def binding(table, column):
    return dict(source_id='ds', source_field_id='['+column+']',
                source_field_name=column, source_datatype='string', kind='FIELD',
                target_table=table, target_column=column,
                target_reference=f"'{table}'[{column}]")


def rel(a, ak, b, bk):
    return dict(target_first_table=a, target_second_table=b,
                physical_resolution_status='RESOLVED', column_pairs=[dict(
                    operator='=', resolution_status='RESOLVED',
                    first_object_column=ak, second_object_column=bk)])


class DifferentRelationshipKeysTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.data = {
            'Sales': [('customer_id', 'product_id', 'order_name'),
                      ('C1', 'P1', 'First'), ('C1', 'P2', 'Second')],
            'Customers': [('id', 'customer'), ('C1', 'Alice')],
            'Products': [('id', 'product'), ('P1', 'Bike'), ('P2', 'Gloves')],
        }
        self.paths = {}
        self.fields = []
        for table, rows in self.data.items():
            p = base / (table + '.csv')
            with p.open('w', newline='') as f: csv.writer(f).writerows(rows)
            self.paths[table] = p
            self.fields.extend(dict(target_table=table,target_field_name=c,
                                    source_physical_column=c) for c in rows[0])
        self.edges = [rel('Sales','customer_id','Customers','id'),
                      rel('Sales','product_id','Products','id')]
        self.visual = dict(visual_key='V1', status='PLANNED',target_visual_type='TABLE',
            target_context=dict(fields=[binding('Customers','customer'),
                                        binding('Products','product'),
                                        binding('Sales','order_name')],
                                calculations=[],unresolved_references=[]),
            source_visual_evidence=dict(mark_classes=['Text'], filters=[],
                                        computed_sorts=[],reference_lines=[]))

    def test_distinct_native_table_from_two_different_keys(self):
        result = recover_visual_grain(self.visual,self.edges,self.paths,self.fields)
        self.assertIsNotNone(result)
        mapped, columns, data = result
        self.assertEqual(data,[['Alice','Bike','First'],['Alice','Gloves','Second']])
        self.assertEqual(len(columns),3)
        self.assertTrue(mapped['_visual_grain_table'].startswith('VisualGrain_'))

    def test_unverified_relationship_is_not_assumed(self):
        edges = [dict(self.edges[0],physical_resolution_status='UNRESOLVED'),self.edges[1]]
        self.assertIsNone(recover_visual_grain(self.visual,edges,self.paths,self.fields))

    def test_cycle_is_ambiguous(self):
        edges = self.edges+[rel('Customers','id','Products','id')]
        self.assertIsNone(recover_visual_grain(self.visual,edges,self.paths,self.fields))

    def test_missing_join_key_refuses_recovery(self):
        fields = [f for f in self.fields if not (f['target_table']=='Sales' and f['target_field_name']=='product_id')]
        self.assertIsNone(recover_visual_grain(self.visual,self.edges,self.paths,fields))

    def test_measure_bearing_worksheet_not_eligible(self):
        v = dict(self.visual, target_context=dict(self.visual['target_context']))
        v['target_context']['fields'] = [*v['target_context']['fields'],dict(binding('Sales','amount'),source_datatype='real')]
        self.assertIsNone(recover_visual_grain(v,self.edges,self.paths,self.fields))

if __name__ == '__main__': unittest.main()
