"""7.5.007：比對 Excel 新增「本期檢測紀錄提醒」工作表（本期漏檢、良好與劣化並存）。"""
import tempfile
import unittest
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


if __name__ == '__main__':
    unittest.main()
