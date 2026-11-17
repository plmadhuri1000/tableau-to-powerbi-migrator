import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from metadata_extractor import extract_physical_objects, parse
from discovery import parse_workbook


class CompositeRelationTopologyTests(unittest.TestCase):
    def test_join_object_inherits_columns_from_descendant_relations(self):
        xml = """
        <object-graph>
          <objects>
            <object id="JoinedObject" caption="Joined Object">
              <properties context="">
                <relation type="join" join="inner">
                  <clause type="join">
                    <expression op="=">
                      <expression op="1" />
                      <expression op="1" />
                    </expression>
                  </clause>
                  <relation type="table" name="Left" table="[Left]" connection="c1">
                    <columns>
                      <column name="left_id" datatype="integer" ordinal="0" />
                      <column name="value" datatype="real" ordinal="1" />
                    </columns>
                  </relation>
                  <relation type="table" name="Right" table="[Right]" connection="c2">
                    <columns>
                      <column name="right_id" datatype="integer" ordinal="0" />
                    </columns>
                  </relation>
                </relation>
              </properties>
            </object>
          </objects>
        </object-graph>
        """
        objects = extract_physical_objects(ET.fromstring(xml))
        self.assertEqual(len(objects), 1)
        obj = objects[0]
        self.assertEqual(obj["relation_type"], "join")
        self.assertEqual(
            {column["name"] for column in obj["columns"]},
            {"left_id", "value", "right_id"},
        )

    def test_simple_table_schema_is_unchanged(self):
        xml = """
        <object-graph>
          <object id="T" caption="T">
            <properties context="">
              <relation type="table" name="T" table="[T]" connection="c1">
                <columns>
                  <column name="id" datatype="integer" ordinal="0" />
                </columns>
              </relation>
            </properties>
          </object>
        </object-graph>
        """
        objects = extract_physical_objects(ET.fromstring(xml))
        self.assertEqual(objects[0]["columns"][0]["name"], "id")
        self.assertEqual(objects[0]["physical_table"], "[T]")
        self.assertEqual(objects[0]["connection_id"], "c1")

    def test_consistent_worksheet_scoped_calculation_is_promoted(self):
        xml = b"""
        <workbook>
          <datasources>
            <datasource name="ds" caption="DS">
              <column name="[x]" caption="X" datatype="integer" role="measure" />
            </datasource>
          </datasources>
          <worksheets>
            <worksheet name="Sheet 1">
              <table>
                <view>
                  <datasource-dependencies datasource="ds">
                    <column name="[LocalCalc]" caption="Local Calc" datatype="real" role="measure">
                      <calculation class="tableau" formula="SUM([x])" />
                    </column>
                  </datasource-dependencies>
                </view>
              </table>
            </worksheet>
          </worksheets>
        </workbook>
        """
        workbook = parse(xml)
        source = workbook["data_sources"][0]
        local = next(field for field in source["fields"] if field["id"] == "[LocalCalc]")
        self.assertTrue(local["worksheet_scoped"])
        self.assertEqual(local["worksheet_scopes"], ["Sheet 1"])
        self.assertEqual(local["datatype"], "real")
        self.assertEqual(
            local["calculation"]["attributes"]["formula"],
            "SUM([x])",
        )

    def test_conflicting_worksheet_scoped_calculation_is_not_promoted(self):
        xml = b"""
        <workbook>
          <datasources>
            <datasource name="ds" caption="DS" />
          </datasources>
          <worksheets>
            <worksheet name="A">
              <table><view><datasource-dependencies datasource="ds">
                <column name="[LocalCalc]" caption="Local Calc" datatype="real" role="measure">
                  <calculation class="tableau" formula="1" />
                </column>
              </datasource-dependencies></view></table>
            </worksheet>
            <worksheet name="B">
              <table><view><datasource-dependencies datasource="ds">
                <column name="[LocalCalc]" caption="Local Calc" datatype="real" role="measure">
                  <calculation class="tableau" formula="2" />
                </column>
              </datasource-dependencies></view></table>
            </worksheet>
          </worksheets>
        </workbook>
        """
        workbook = parse(xml)
        ids = {field["id"] for field in workbook["data_sources"][0]["fields"]}
        self.assertNotIn("[LocalCalc]", ids)

    def test_discovery_counts_consistent_worksheet_scoped_calculation(self):
        xml = b"""
        <workbook>
          <datasources>
            <datasource name="ds" caption="DS">
              <column name="[Global]" caption="Global" datatype="real" role="measure">
                <calculation class="tableau" formula="1" />
              </column>
            </datasource>
          </datasources>
          <worksheets>
            <worksheet name="A">
              <table><view><datasource-dependencies datasource="ds">
                <column name="[Local]" caption="Local" datatype="real" role="measure">
                  <calculation class="tableau" formula="2" />
                </column>
              </datasource-dependencies></view></table>
            </worksheet>
          </worksheets>
        </workbook>
        """
        inventory = parse_workbook(xml)
        calculations = inventory["data_sources"][0]["calculated_fields"]
        self.assertEqual({item["id"] for item in calculations}, {"[Global]", "[Local]"})


if __name__ == "__main__":
    unittest.main()
