import csv
import json
import tempfile
import unittest
from pathlib import Path
from powerbi_artifact_generator import write_relationships

class DistinctKeyBridgeTests(unittest.TestCase):
    def test_repeated_nonblank_keys_generate_bridge_without_losing_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); sources={}
            for table, values in {'A':['a','a','b'], 'B':['a','b','b']}.items():
                p=base/(table+'.csv')
                with p.open('w',newline='') as f:
                    w=csv.writer(f);w.writerow(['id']);w.writerows(([x] for x in values))
                sources[table]=p
            rel=[{'source_relationship_id':'r1','physical_resolution_status':'RESOLVED','topology_mapping_status':'PLANNED','column_pairs':[{'operator':'=','resolution_status':'RESOLVED','first_object_column':'id','second_object_column':'id'}], 'target_first_table':'A','target_second_table':'B'}]
            fields=[{'target_table':t,'target_field_name':'id','source_physical_column':'id'} for t in sources]
            review=[]; bridges=[]
            count=write_relationships(base/'rels.tmdl',rel,fields,sources,set(sources),review,bridge_tables_dir=base,bridge_data_dir=base,bridge_table_names=bridges)
            self.assertEqual(count,2)
            self.assertEqual(len(bridges),1)
            with (base/(bridges[0]+'.csv')).open() as f: self.assertEqual(list(csv.reader(f)),[['RelationshipKey'],['a'],['b']])
            self.assertEqual((base/'rels.tmdl').read_text().count('relationship '),2)
            self.assertTrue(any(x['code']=='RELATIONSHIP_DISTINCT_KEY_BRIDGE_REVIEW' for x in review))
            self.assertEqual(list(csv.DictReader(sources['A'].open())),[{'id':'a'},{'id':'a'},{'id':'b'}])

    def test_blank_keys_do_not_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); sources={}
            for table, values in {'A':['a','a',''], 'B':['a','a']}.items():
                p=base/(table+'.csv')
                with p.open('w',newline='') as f:
                    w=csv.writer(f);w.writerow(['id']);w.writerows(([x] for x in values))
                sources[table]=p
            rel=[{'physical_resolution_status':'RESOLVED','topology_mapping_status':'PLANNED','column_pairs':[{'operator':'=','resolution_status':'RESOLVED','first_object_column':'id','second_object_column':'id'}], 'target_first_table':'A','target_second_table':'B'}]
            fields=[{'target_table':t,'target_field_name':'id','source_physical_column':'id'} for t in sources]
            review=[]; bridges=[]
            count=write_relationships(base/'rels.tmdl',rel,fields,sources,set(sources),review,bridge_tables_dir=base,bridge_data_dir=base,bridge_table_names=bridges)
            self.assertEqual(count,0)
            self.assertEqual(bridges,[])
            self.assertTrue(any(x['code']=='RELATIONSHIP_NO_UNIQUE_SIDE' for x in review))
