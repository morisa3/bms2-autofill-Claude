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


class RebuiltBridgeTests(unittest.TestCase):
    REBUILT = BASIC.replace('</table>', '<tr><th>資料原始紀錄日期</th><td>2026-12-04 10:09:53</td></tr></table>')

    @staticmethod
    def host(page, urls):
        from types import SimpleNamespace
        from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin

        class Host(ScanPipelineMixin):
            pass
        host = Host()
        host.fetcher = SimpleNamespace(get=lambda url: urls.append(url) or page)
        return host

    def test_rebuilt_id_has_no_prior(self):
        """改建後新建的 ID（有原橋ID、2026-12-04 才建檔）：2024-09-11 那筆是原橋的檢測，不當前期；一般箱涵不受影響。"""
        from types import SimpleNamespace
        normal = BASIC.replace('<tr><th>原橋ID</th><td>93378</td></tr>', '').replace(
            '</table>', '<tr><th>資料原始紀錄日期</th><td>2001-07-01 00:00:00</td></tr></table>')
        urls = []
        record = SimpleNamespace(date='2024-09-11')
        self.assertTrue(self.host(self.REBUILT, urls).rebuilt_after('96059', record))
        self.assertFalse(self.host(self.REBUILT, urls).rebuilt_after('96059', SimpleNamespace(date='2026-12-10')))
        self.assertFalse(self.host(normal, urls).rebuilt_after('93513', record))
        self.assertFalse(self.host(self.REBUILT, urls).rebuilt_after('', record))
        self.assertTrue(all('/basic/inventory/' in u for u in urls))          # 只讀基本資料頁

    def test_basic_page_read_once(self):
        """基本資料頁本次讀過（建總表、掃描本期都會讀）就沿用，判斷改建不再多讀一次。"""
        from types import SimpleNamespace
        from bridgefill.site.pages_basic import parse_basic_data
        urls = []
        host = self.host(self.REBUILT, urls)
        host.remember_basic_fields('96059', parse_basic_data(self.REBUILT).values)
        self.assertTrue(host.rebuilt_after('96059', SimpleNamespace(date='2024-09-11')))
        self.assertEqual(urls, [])
        self.assertTrue(host.rebuilt_after('96059', SimpleNamespace(date='2024-01-01')))
        self.assertEqual(urls, [])

    def test_cached_scan_refuses_old_bridge_record(self):
        """建總表／前期資料表／外業前期資料：改建後新建的 ID，舊橋那筆即使掃描完整也不當前期（不讀、不存）。"""
        from types import SimpleNamespace
        from bridgefill.site.scan import RebuiltBridge
        urls = []
        host = self.host(self.REBUILT, urls)
        host.prebuilt_prior = lambda record, bridge: self.fail('不應沿用原橋的前期快取')
        record = SimpleNamespace(date='2024-09-11', inventory_id='96059', edit_url='')
        with self.assertRaises(RebuiltBridge):
            host.cached_scan(record, '甲橋', inventory='96059')
        saved = {'header': {}}
        host.prebuilt_prior = lambda record, bridge: saved          # 維修前檢測（repair_trigger）不做改建判斷
        self.assertIs(host.cached_scan(record, '甲橋', repair_trigger=True)[0], saved)
        self.assertIs(host.cached_scan(record, '甲橋')[0], saved)   # 沒給 inventory：照舊

    def test_batch_rebuilt_becomes_new_bridge(self):
        """建立前期劣化資料：改建後新建的 ID 寫「新建橋梁，未有前期資料」，不再報「前期掃描不完整」。"""
        from types import SimpleNamespace
        from bridgefill.site.scan import RebuiltBridge
        from bridgefill.ui.list_batch_mixin import ListBatchMixin
        old = SimpleNamespace(date='2024-09-11', inspect_id='1', bridge='', agency='')
        calls = {}

        class Host(ListBatchMixin):
            def history_records(self, inventory):
                return [old]

            def this_year(self):
                return '2026'

            def chosen_prior(self, inventory, history, before=''):
                return None

            def fetch_basic_values(self, inventory, name='', agency='', date=''):
                calls['basic'] = calls.get('basic', 0) + 1
                return {'bridge_name': name}

            def cached_scan(self, record, bridge, **kw):
                calls['inventory'] = kw.get('inventory')
                raise RebuiltBridge('前期 2024-09-11 是改建前原橋的檢測')

            def new_bridge_sources(self, inventory, name, latest, basic=None):
                return ('new', latest, basic)

            def log(self, message):
                calls.setdefault('log', []).append(message)
        self.assertEqual(Host().prior_only_sources('96059', '甲橋'), ('new', None, {'bridge_name': '甲橋'}))
        self.assertEqual(calls['inventory'], '96059')
        self.assertEqual(calls['basic'], 1)                                   # 基本資料只讀一次


if __name__ == '__main__':
    unittest.main()


class RebuiltOldRowTests(unittest.TestCase):
    def test_new_id_note_is_exempt(self):
        """總表舊 ID 那一列寫「原址改建，新ID 96059」：免檢（已改建換新ID）；只寫「原址改建中」照常檢測。"""
        from bridgefill.core.scheduler import find_exempt_reason
        self.assertEqual(find_exempt_reason('原址改建，新ID\n96059'), '已改建（換新ID）')
        self.assertEqual(find_exempt_reason('改建後新 id：96059'), '已改建（換新ID）')
        self.assertEqual(find_exempt_reason('原址改建中'), '')

    def test_unreadable_record_of_rebuilt_id(self):
        """改建後新建的 ID（有原橋ID）讀到原橋那筆檢測、表頭讀不到：視為沒有前期，不報「掃描不完整」。"""
        from types import SimpleNamespace
        from bridgefill.site.pages_basic import parse_basic_data
        from bridgefill.site.scan import RebuiltBridge
        import bridgefill.ui.scan_pipeline_mixin as spm
        host = RebuiltBridgeTests.host(BASIC, [])
        host.remember_basic_fields('96059', parse_basic_data(BASIC).values)        # 有原橋ID、沒有建檔日期
        host.prebuilt_prior = lambda record, bridge: None
        host.progress, host.stop_requested = (lambda *a: None), False
        record = SimpleNamespace(date='2024-09-11', inventory_id='', edit_url='', agency='', place='')
        real = spm.scan_record
        spm.scan_record = lambda *a, **k: SimpleNamespace(to_dict=lambda: {'header': {}, 'rows': []})
        try:
            with self.assertRaises(RebuiltBridge):
                host.cached_scan(record, '甲橋', inventory='96059')
            host._basic_fields = {}
            host.dump_failed_pages = lambda *a: ''
            with self.assertRaises(spm.FetchError):                                # 一般橋：照舊報掃描不完整
                host.cached_scan(record, '甲橋', inventory='')
        finally:
            spm.scan_record = real
