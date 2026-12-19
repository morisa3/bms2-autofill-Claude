"""8.3.001：改建後建成「箱涵」的 ID，網頁欄位用「箱涵名稱、箱涵編號、是否為跨水箱涵…」取代「橋梁」：照樣讀得到；
改建後新建的 ID（有原橋ID，建檔晚於那筆檢測）：那筆是原橋的檢測，不當前期，視為沒有前期。"""
import unittest

from bridgefill.site.pages import bridge_label, parse_inspection
from bridgefill.site.pages_basic import parse_basic_data
from bridgefill.site.scan import validate_prior_scan

INSPECT = """<html><body><table>
<tr><th>箱涵名稱</th><td><input type="text" value="王測試箱涵"></td><th>箱涵編號</th><td>06-999BOX</td></tr>
<tr><th>管理機關</th><td>雲林縣政府</td><th>箱涵總長</th><td>7.2</td></tr>
<!-- 網站註解夾在表格裡 -->
<tr><th>檢測日期</th><td><input type="text" value="2024-09-11"></td></tr>
</table></body></html>"""

BASIC = """<html><body><table>
<tr><th>箱涵名稱</th><td>王測試箱涵</td></tr><tr><th>箱涵編號</th><td>06-999BOX</td></tr>
<tr><th>*是否為跨水箱涵</th><td>是</td></tr><tr><th>箱涵頭GPS經度</th><td>120.22</td></tr>
<tr><th>箱涵總長圖</th><td>7.2 M</td></tr><tr><th>原橋ID</th><td>93378</td></tr>
</table></body></html>"""


class BoxCulvertTests(unittest.TestCase):
    def test_inspection_header(self):
        header = parse_inspection(INSPECT).header
        self.assertEqual((header['橋梁名稱'], header['橋梁編號'], header['檢測日期']), ('王測試箱涵', '06-999BOX', '2024-09-11'))
        ok, reason = validate_prior_scan({'header': header, 'rows': [{'component': 'A1', 'defects': []}]})
        self.assertNotEqual(reason, '表頭缺少橋梁名稱')

    def test_basic_page_fields(self):
        values = parse_basic_data(BASIC).values
        fields, cad = values['site_fields'], values['cad']
        self.assertEqual((cad['橋梁名稱'], cad['橋梁編號'], cad['橋頭GPS經度']), ('王測試箱涵', '06-999BOX', '120.22'))
        self.assertEqual((fields['是否為跨水橋'], fields['箱涵名稱']), ('是', '王測試箱涵'))   # 原欄名也保留

    def test_label_mapping(self):
        self.assertEqual([bridge_label(x) for x in ('箱涵名稱', '箱涵頭里程', '是否為跨水箱涵', '箱涵總長圖', '管理機關')],
                         ['橋梁名稱', '橋頭里程', '是否為跨水橋', '橋梁總長', '管理機關'])


if __name__ == '__main__':
    unittest.main()


class RebuiltBridgeTests(unittest.TestCase):
    def test_rebuilt_id_has_no_prior(self):
        """改建後新建的 ID（有原橋ID、2026-12-04 才建檔）：2024-09-11 那筆是原橋的檢測，不當前期；一般箱涵不受影響。"""
        from types import SimpleNamespace
        from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin
        rebuilt = BASIC.replace('</table>', '<tr><th>資料原始紀錄日期</th><td>2026-12-04 10:09:53</td></tr></table>')
        normal = BASIC.replace('<tr><th>原橋ID</th><td>93378</td></tr>', '').replace(
            '</table>', '<tr><th>資料原始紀錄日期</th><td>2001-07-01 00:00:00</td></tr></table>')
        urls = []

        def host(page):
            return SimpleNamespace(fetcher=SimpleNamespace(get=lambda url: urls.append(url) or page))
        check = ScanPipelineMixin.rebuilt_after
        record = SimpleNamespace(date='2024-09-11')
        self.assertTrue(check(host(rebuilt), '96059', record))
        self.assertFalse(check(host(rebuilt), '96059', SimpleNamespace(date='2026-12-10')))   # 建檔後的檢測：正常前期
        self.assertFalse(check(host(normal), '93513', record))
        self.assertFalse(check(host(rebuilt), '', record))
        self.assertTrue(all('/basic/inventory/' in u for u in urls))          # 只讀基本資料頁
