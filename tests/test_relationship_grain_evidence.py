import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from powerbi_artifact_generator import _relationship_duplicate_grain_profile

def test_conflicting_product_names():
    with TemporaryDirectory() as d:
        path=Path(d)/'products.csv'
        with path.open('w',newline='') as h:
            w=csv.writer(h);w.writerow(['Product ID','Product Name']);w.writerows([['P1','Chair'],['P1','Sofa'],['P2','Desk']])
        result=_relationship_duplicate_grain_profile(path,'Product ID')
        assert result['classification']=='CONFLICTING_ATTRIBUTES'
        assert result['conflicting_attribute_keys']==1

def test_identical_duplicates_still_not_unique():
    with TemporaryDirectory() as d:
        path=Path(d)/'location.csv'
        with path.open('w',newline='') as h:
            w=csv.writer(h);w.writerow(['Postal Code','City']);w.writerows([['A','X'],['A','X']])
        result=_relationship_duplicate_grain_profile(path,'Postal Code')
        assert result['classification']=='IDENTICAL_ATTRIBUTES_ONLY'
        assert result['identical_attribute_duplicate_keys']==1
