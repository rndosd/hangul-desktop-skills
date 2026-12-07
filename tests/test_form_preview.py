"""Regression tests for borders, blank title bands, and inset tables in form previews."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

VENDOR = Path(__file__).resolve().parents[1] / "plugins/hancom-desktop/skills/hwpx/vendor"
sys.path.insert(0, str(VENDOR))
from hwpx.tools.layout_preview import render_layout_preview


class FormPreviewTest(unittest.TestCase):
    def test_empty_band_and_nested_cell(self):
        hp = "http://www.hancom.co.kr/hwpml/2011/paragraph"
        hh = "http://www.hancom.co.kr/hwpml/2011/head"
        header = f"""<h:head xmlns:h="{hh}">
            <h:charPr id="1" height="100"/>
            <h:borderFill id="6"><h:topBorder type="SOLID" width="0.12 mm"
            color="#000000"/></h:borderFill></h:head>"""
        nested = """<hp:tbl><hp:tr><hp:tc><hp:subList><hp:p><hp:run>
            <hp:t>inside</hp:t></hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl>"""
        section = f"""<section xmlns:hp="{hp}"><hp:p><hp:run><hp:tbl>
            <hp:tr><hp:tc borderFillIDRef="6"><hp:cellSz width="48190" height="497"/>
            <hp:subList><hp:p><hp:run charPrIDRef="1"/></hp:p></hp:subList></hp:tc></hp:tr>
            <hp:tr><hp:tc><hp:subList><hp:p><hp:run>{nested}</hp:run></hp:p>
            </hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p></section>"""
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("Contents/header.xml", header)
            z.writestr("Contents/section0.xml", section)
        html = render_layout_preview(buf.getvalue()).html
        start = html.index('<table class="hwpx-table"')
        end = html.rindex("</table>") + len("</table>")
        table = ET.fromstring(html[start:end].replace("&nbsp;", "&#160;"))
        band = table.find("./tbody/tr/td")
        self.assertIn("border-top: 0.12mm solid", band.get("style"))
        self.assertIn("height: 1.75mm", band.get("style").split("; "))
        self.assertIn("font-size: 1.00pt", band.find("p").get("style"))
        self.assertEqual(len(table.findall(".//td/table")), 1)
        self.assertEqual(html.count("inside"), 1)


if __name__ == "__main__":
    unittest.main()

