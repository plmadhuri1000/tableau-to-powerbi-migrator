from __future__ import annotations

import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

import metadata_extractor


class TooltipSheetReferenceTests(unittest.TestCase):
    def test_extracts_viz_in_tooltip_sheet_name_from_formatted_text(self) -> None:
        sheet = ET.fromstring(
            """<worksheet name='Source'><table><panes><pane>
            <customized-tooltip><formatted-text>
              <run><![CDATA[<Sheet name="Detail Helper" maxwidth="600">]]></run>
            </formatted-text></customized-tooltip>
            </pane></panes></table></worksheet>"""
        )
        self.assertEqual(
            metadata_extractor.tooltip_sheet_references(sheet),
            ["Detail Helper"],
        )

    def test_deduplicates_repeated_tooltip_sheet_references(self) -> None:
        sheet = ET.fromstring(
            """<worksheet><run><![CDATA[<Sheet name='Helper'>]]></run>
            <run><![CDATA[<Sheet name='Helper'>]]></run></worksheet>"""
        )
        self.assertEqual(metadata_extractor.tooltip_sheet_references(sheet), ["Helper"])


if __name__ == "__main__":
    unittest.main()
