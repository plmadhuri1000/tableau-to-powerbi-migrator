"""Full source-grain recovery must remain restricted to categorical text tables."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from visual_grain_recovery import recover_visual_grain


def binding(table, column):
    return dict(source_id='ds', source_field_id=f'[{column}]',
                source_field_name=column, source_datatype='string',
                kind='FIELD', target_table=table, target_column=column,
                target_reference=f"'{table}'[{column}]")


def relationship(a,b):
    return dict(physical_resolution_status='RESOLVED',
                target_first_table=a, target_second_table=b,
                column_pairs=[dict(operator='=', resolution_status='RESOLVED',
                                   first_object_column='id', second_object_column='id')])


def visual():
    return dict(visual_key='V1', status='PLANNED', target_visual_type='TABLE',
                target_context=dict(fields=[binding('A','title'), binding('B','actor'),
                                            binding('C','category')], calculations=[],
                                    unresolved_references=[]),
                source_visual_evidence=dict(mark_classes=['Automatic'],
                   computed_sorts=[], reference_lines=[], filters=[
                       dict(filter_class='categorical', action_filter=None,
                            binding=binding('C','category'), members=['Sports'],
                            group_filters=[dict(function='member')])]))


class VisualGrainRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        tables={
           'A':[('id','title'),('1','Movie One'),('2','Movie Two'),('', 'Null Key')],
           'B':[('id','actor'),('1','Actor A'),('1','Actor B'),('2','Actor C')],
           'C':[('id','category'),('1','Sports'),('1','Drama'),('2','Drama')],
        }
        self.sources={}
        self.fields=[]
        for table, rows in tables.items():
            p=root/(table+'.csv')
            with p.open('w',newline='') as handle:
                csv.writer(handle).writerows(rows)
            self.sources[table]=p
            for column in rows[0]:
                self.fields.append(dict(target_table=table,target_field_name=column,
                                        source_physical_column=column))
        self.relationships=[relationship('A','B'),relationship('B','C')]

    def run_recovery(self, v=None):
        return recover_visual_grain(v or visual(),self.relationships,self.sources,self.fields)

    def test_exact_filter_pushdown_and_distinct_join_grain(self):
        result=self.run_recovery()
        self.assertIsNotNone(result)
        updated, columns, rows=result
        self.assertEqual(len(rows),2)
        self.assertIn(['Movie One','Actor A','Sports'],rows)
        self.assertIn(['Movie One','Actor B','Sports'],rows)
        self.assertEqual(updated['_visual_grain_labels']['A__title'],'title')
        self.assertEqual(updated['source_visual_evidence']['filters'][0]['binding']['target_table'],updated['_visual_grain_table'])
        self.assertNotEqual(visual()['target_context']['fields'][0]['target_table'],updated['_visual_grain_table'])

    def test_rejects_measures(self):
        v=visual();v['target_context']['fields'][0]['source_datatype']='real'
        self.assertIsNone(self.run_recovery(v))

    def test_rejects_action_filter(self):
        v=visual();v['source_visual_evidence']['filters'][0]['action_filter']='Action1'
        self.assertIsNone(self.run_recovery(v))

    def test_rejects_cross_datasource(self):
        v=visual();v['target_context']['fields'][0]['source_id']='ds-other'
        self.assertIsNone(self.run_recovery(v))

    def test_rejects_disconnected_relationship_graph(self):
        self.assertIsNone(recover_visual_grain(visual(),self.relationships[:1],self.sources,self.fields))

    def test_rejects_calculations(self):
        v=visual();v['target_context']['calculations']=[{'source_formula':'SUM([x])'}]
        self.assertIsNone(self.run_recovery(v))

    def test_rejects_unsupported_aggregation_or_marks(self):
        v=visual();v['source_visual_evidence']['mark_classes']=['Line','Circle']
        self.assertIsNone(self.run_recovery(v))

if __name__=='__main__':
    unittest.main()

class VisualGrainPerformanceTests(VisualGrainRecoveryTests):
    """Regression coverage for source joins with repeated physical rows."""

    def test_duplicate_rows_do_not_multiply_distinct_visual_grain(self):
        # This fixture would create >8 million combinations without
        # projection deduplication despite producing one distinct row.
        for table in ('A', 'B', 'C'):
            path = self.sources[table]
            field = {'A': 'title', 'B': 'actor', 'C': 'category'}[table]
            value = {'A': 'Movie One', 'B': 'Actor A', 'C': 'Sports'}[table]
            with path.open('w', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(['id', field])
                writer.writerows([('1', value)] * 210)
        result = self.run_recovery()
        self.assertIsNotNone(result)
        self.assertEqual(result[2], [['Movie One', 'Actor A', 'Sports']])

    def test_unique_join_beyond_output_limit_rejected_before_product(self):
        # A 400x400 distinct Cartesian product exceeds the supported output
        # size; it must be rejected without constructing all 160,000 rows.
        for table, count in (('A', 400), ('B', 400), ('C', 1)):
            path = self.sources[table]
            field = {'A': 'title', 'B': 'actor', 'C': 'category'}[table]
            with path.open('w', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(['id', field])
                writer.writerows([('1', f'{field}{i}' if table != 'C' else 'Sports') for i in range(count)])
        self.assertIsNone(self.run_recovery())
