"""7.5.007：比對 Excel 新增「本期檢測紀錄提醒」工作表（本期漏檢、良好與劣化並存）；
7.8：再加無法檢測與劣化並存、良好與無法檢測並存、兩筆以上無法檢測。"""
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from openpyxl import load_workbook

from bridgefill.core.bridge_list import read_report
from bridgefill.core.report import NOTICE_SHEET, write_report
from bridgefill.core.review import Review


def scan_rows():
    cols = {'位置': 'A2'}
    return {'rows': [
        {'component': '引道路堤護欄', 'columns': cols, 'uninspected': True},
        {'component': '橋台', 'columns': {'位置': 'A1'}, 'mixed_good': True},
        {'component': '伸縮縫', 'columns': {'位置': 'A1'}},
    ]}


class RecordIssueRowsTests(unittest.TestCase):
    def test_rows_for_check_tab(self):
        from bridgefill.core.report import record_issue_rows
        scan = {'rows': [
            {'component': '護欄', 'label': 'A2', 'uninspected': True, 'detail_url': 'x'},
            {'component': '橋台', 'label': 'A1', 'detail_url': 'list-url', 'defects': [{'status': '良好'}, {'status': '缺失'}]},
            {'component': '伸縮縫', 'label': 'A1', 'defects': [{'status': '缺失'}, {'status': '缺失'}]},
        ]}
        rows = record_issue_rows(scan)
        self.assertEqual([(r['component'], r['kind'], r['records'], r['url']) for r in rows],
                         [('護欄', '漏檢', '沒有紀錄', ''), ('橋台', '良好與劣化並存', '良好 1 筆、缺失 1 筆', 'list-url')])
        self.assertEqual(record_issue_rows(None), [])


class LoadPairsGuardTests(unittest.TestCase):
    def test_second_bridge_waits_until_first_finishes(self):
        """載入 A 橋途中（等 Google 總表時畫面可操作）點 B、再點 C：A 先完整載完，接著只開最後點的 C。"""
        from PySide6.QtWidgets import QApplication
        from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin
        app = QApplication.instance() or QApplication([])
        events = []

        def scan(name):
            return {'header': {'橋梁名稱': name}}

        class Fake(ScanPipelineMixin):
            card = mock.MagicMock()
            tabs = mock.MagicMock()
            review_share = mock.MagicMock()

            def _load_pairs_now(self, prior, current):
                current = current['header']['橋梁名稱']
                events.append(('start', current))
                assert self.index == -1 and self.tabs.setEnabled.call_args.args == (False,)   # 載入中不可操作
                if current == 'A':
                    self.load_pairs(None, scan('B'))
                    self.load_pairs(None, scan('C'))
                events.append(('end', current))
        win = Fake()
        win.load_pairs(None, scan('A'))
        for _ in range(5):
            app.processEvents()
        self.assertEqual(events, [('start', 'A'), ('end', 'A'), ('start', 'C'), ('end', 'C')])
        self.assertEqual(win.tabs.setEnabled.call_args.args, (True,))


class LateListAccessTests(unittest.TestCase):
    """換橋時背景讀到的下橋路徑，只能套用在原本那座橋、且使用者還沒自己填。"""

    def fetch(self, change=None):
        from bridgefill.ui import access_path_mixin as m
        applied, box = [], {}

        class Fake(m.AccessPathMixin):
            _load_seq = 3
            access_bridge = None
            review_dir = Path('.')
            review = mock.Mock(bridge='A', current_date='2026-12-01')
            access_path_edit = mock.Mock()
            log = mock.Mock()

            def _apply_list_access(self, found, label):
                applied.append((found, label))
        win = Fake()
        win.access_path_edit.toPlainText.return_value = ''
        client = mock.Mock()
        client.list_bridges.return_value = {'bridges': [{'id': '1', 'name': 'A', 'access_path': 'D：路徑'}]}
        with mock.patch.object(m, 'start_bg', lambda owner, fn, done, failed: box.update(fn=fn, done=done)), \
                mock.patch.object(m.access_mod, 'load', return_value=None):
            win._fetch_access_later(client, '1', '', 'A', '')
            if change:
                change(win)
            box['done'](box['fn']())
        return applied

    def test_applies_only_to_same_untouched_bridge(self):
        self.assertEqual(self.fetch(), [(('D：路徑', ''), 'A')])
        self.assertEqual(self.fetch(lambda w: setattr(w, '_load_seq', 4)), [])                     # 已換別座橋
        self.assertEqual(self.fetch(lambda w: setattr(w, 'access_bridge', {'name': 'C'})), [])     # 改選別座目標
        self.assertEqual(self.fetch(lambda w: setattr(w.access_path_edit.toPlainText, 'return_value', '我填的')), [])


class CurrentScanNoticesTests(unittest.TestCase):
    def test_notices_from_current_scan(self):
        from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin

        class Fake(ScanPipelineMixin):
            current_scan = scan_rows()
        notices = Fake().current_scan_notices()
        kinds = [k for k, _ in notices]
        self.assertEqual(kinds, ['漏檢', '良好與劣化並存'])
        self.assertTrue(notices[0][1].endswith('引道路堤護欄'))
        self.assertNotIn('未有檢測紀錄', notices[0][1])
        self.assertEqual(Fake().current_scan_notices({'rows': [{'component': '伸縮縫'}]}), [])

        class NoScan(ScanPipelineMixin):
            pass
        self.assertEqual(NoScan().current_scan_notices(), [])

    def test_sheet_written_and_report_still_readable(self):
        review = Review('王測試橋', '2026-11-20', '2025-10-01')
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / '2026-11-20-王測試橋-前後期比對.xlsx'
            write_report([], target, review, notices=[('漏檢', 'A2引道路堤護欄'), ('良好與劣化並存', 'A1橋台')])
            book = load_workbook(target)
            self.assertIn(NOTICE_SHEET, book.sheetnames)
            ws = book[NOTICE_SHEET]
            self.assertIn('2 筆', ws['A1'].value)
            self.assertIn('2026-11-20', ws['A1'].value)
            self.assertEqual([c.value for c in ws[4]][:3], ['漏檢', 'A2引道路堤護欄未有檢測紀錄', '請到網站補登本期檢測紀錄'])
            self.assertEqual(ws['B5'].value, 'A1橋台有良好與劣化並存之檢測紀錄')
            self.assertIn('刪除良好那筆', ws['C5'].value)
            self.assertIsNotNone(read_report(target))           # 多一張工作表不影響總表同步讀回

            plain = Path(td) / 'plain.xlsx'
            write_report([], plain, review)
            self.assertNotIn(NOTICE_SHEET, load_workbook(plain).sheetnames)   # 沒有提醒就不輸出


def recs(*statuses):
    return [{'status': s} for s in statuses]


class StatusComboTests(unittest.TestCase):
    def test_row_kinds(self):
        from bridgefill.core.report import row_notice_kinds
        self.assertEqual(row_notice_kinds({'defects': recs('無法檢測', '無法檢測')}), ['無法檢測重複'])
        self.assertEqual(row_notice_kinds({'defects': recs('良好', '無法檢測')}), ['良好與無法檢測並存'])
        self.assertEqual(row_notice_kinds({'defects': recs('無法檢測', '缺失')}), ['無法檢測與劣化並存'])
        self.assertEqual(row_notice_kinds({'defects': recs('缺失', '良好')}), ['良好與劣化並存'])   # 舊掃描檔沒有旗標也判得出
        self.assertEqual(row_notice_kinds({'defects': recs('良好', '無法檢測', '缺失')}),
                         ['良好與劣化並存', '無法檢測與劣化並存'])
        for ok in (recs('缺失', '缺失'), recs('良好'), recs('無法檢測'), recs('良好', '良好'), []):
            self.assertEqual(row_notice_kinds({'defects': ok}), [], ok)
        self.assertEqual(row_notice_kinds({'uninspected': True}), ['漏檢'])

    def test_notice_dialog_sheet_and_order(self):
        from types import SimpleNamespace
        from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin
        scan = {'rows': [
            {'component': '橋台', 'columns': {'位置': 'A1'}, 'defects': recs('無法檢測', '缺失')},
            {'component': '伸縮縫', 'columns': {'位置': 'A1'}, 'defects': recs('良好', '無法檢測')},
            {'component': '排水設施', 'columns': {}, 'defects': recs('無法檢測', '無法檢測')},
            {'component': '橋面板', 'columns': {}, 'defects': recs('缺失')},
        ]}
        logs = []
        win = SimpleNamespace(log=logs.append)
        notices = ScanPipelineMixin.current_scan_notices(win, scan)
        self.assertEqual([k for k, _ in notices], ['無法檢測與劣化並存', '良好與無法檢測並存', '無法檢測重複'])
        text = ScanPipelineMixin.current_scan_notice(win, scan)
        self.assertIn('刪除無法檢測那筆', text)
        self.assertIn('確認哪一筆才正確', text)
        self.assertIn('只保留一筆', text)
        self.assertEqual(len(logs), 3)
        review = Review('王測試橋', '2026-11-20', '2025-10-01')
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'x.xlsx'
            write_report([], target, review, notices=notices)
            ws = load_workbook(target)[NOTICE_SHEET]
            self.assertTrue(ws['B4'].value.endswith('有無法檢測與劣化並存之檢測紀錄'))
            self.assertEqual(ws['A6'].value, '無法檢測重複')


if __name__ == '__main__':
    unittest.main()
