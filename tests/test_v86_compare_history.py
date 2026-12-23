"""8.6：並排檢核 U 值箭頭與儲存格右鍵複製；歷史紀錄不漏掉同名同日的另一座橋；點未掃描的橋先詢問再掃描。"""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMessageBox

from bridgefill.core import fill_done
from bridgefill.core.review import saved_sessions
from bridgefill.core.side_compare import AlignedCompareRow, CompareRow, CompareSection, SideCompareModel
from bridgefill.core.side_compare_html import legend_html, render_side_compare_html
from bridgefill.ui import dialogs_mixin
from bridgefill.ui.side_compare_dialog import SideCompareWidget


def model(before='1', after='2'):
    delta = (after > before) - (after < before)
    left, right = (CompareRow('橋頭(A1)', '2', '1', '1', u, '剝落', '修補', '1', '處', text, diff_status='changed',
                              diff_fields={'u'}, u_delta=delta, damage_url='https://example.invalid/1')
                   for u, text in ((before, '前期備註'), (after, '本期備註')))
    good = CompareRow('橋尾(A2)', '1', row_kind='good')
    rows = [AlignedCompareRow(left, right), AlignedCompareRow(good, good)]
    return SideCompareModel('甲橋', '1', '2024-01-01', '2026-01-01',
                            [CompareSection('橋台', '橋台', [left, good], [right, good], rows)], {})


class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_u_arrows_and_legend(self):
        self.assertEqual(render_side_compare_html(model()).count('<br>▲'), 2)          # 前後期兩邊都標
        self.assertEqual(render_side_compare_html(model('3', '2')).count('<br>▼'), 2)
        self.assertNotIn('▲', render_side_compare_html(model(), highlight_diff=False))
        self.assertIn('<b>橋頭(A1)</b>', render_side_compare_html(model()))
        self.assertNotIn('<b>橋尾(A2)</b>', render_side_compare_html(model()))
        for text in ('新增／變動', 'U 值上升', 'U 值下降', '已維修／已消失', '前期獨有'):
            self.assertIn(text, legend_html())

    def test_copy_cell(self):
        page = SideCompareWidget(None)
        self.addCleanup(page.deleteLater)
        page.resize(1400, 600)
        page.set_model(model())
        page.show()
        self.app.processEvents()
        seen = {page.cell_text(QPoint(x, y)) for x in range(5, page.browser.viewport().width(), 12)
                for y in range(5, 260, 8)}
        self.assertLessEqual({'前期備註', '本期備註', '橋頭(A1)', '2'}, seen)            # 不含 ▲ 與 [照片]
        self.assertFalse([t for t in seen if '▲' in t or '照片' in t])


class HistoryTests(unittest.TestCase):
    def test_same_name_same_date_other_id_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'temp'
            for town, ident in (('01.甲鎮', '901'), ('02.乙鎮', '902')):
                target = root / '某縣' / '總表' / town / 'now-brigdedata'
                target.mkdir(parents=True)
                (target / '2026-12-01-同名橋-本期.json').write_text(json.dumps(
                    {'header': {'橋梁名稱': '同名橋', '檢測日期': '2026-12-01'},
                     'rows': [{'keys': {'inventory_id': ident}, 'defects': []}]}, ensure_ascii=False), encoding='utf-8')
            scan = root / 'scan'
            scan.mkdir()
            (scan / '2026-12-01-同名橋-檢測.json').write_text(json.dumps(
                {'header': {'橋梁名稱': '同名橋', '檢測日期': '2026-12-01'},
                 'rows': [{'keys': {'inventory_id': '901'}, 'defects': []}]}, ensure_ascii=False), encoding='utf-8')
            found = saved_sessions(scan, Path(folder) / 'review')
        self.assertEqual(sorted(i['inventory_id'] for i in found), ['901', '902'])      # 舊位置的同一份仍只算一次

    def test_rebuilt_bridge_from_real_files(self):
        """從掃描檔讀到面板標示：原址改建同名兩座，舊的免檢、新的照常。"""
        rows = [{'sheet': '01.甲鎮', 'name': '同名橋', 'inventory_id': '901', 'name_strike': True, 'serial': '18'},
                {'sheet': '01.甲鎮', 'name': '同名橋', 'inventory_id': '902', 'serial': '18'}]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'temp' / '某縣' / '總表' / '01.甲鎮' / 'now-brigdedata'
            target.mkdir(parents=True)
            for day, ident in (('2026-12-01', '901'), ('2026-12-02', '902')):
                (target / f'{day}-同名橋-本期.json').write_text(json.dumps(
                    {'header': {'橋梁名稱': '同名橋', '檢測日期': day},
                     'rows': [{'keys': {'inventory_id': ident}, 'defects': []}]}, ensure_ascii=False), encoding='utf-8')
            index = fill_done.build_index(rows)
            found = [fill_done.mark(i, index) for i in saved_sessions(Path(folder) / 'temp' / 'scan', Path(folder) / 'review')]
        self.assertEqual({i['inventory_id']: i['exempt'] for i in found}, {'901': '刪除線異動', '902': ''})
        self.assertEqual(fill_done.unscanned_items(found, index), [])

    def test_open_unscanned_asks_then_scans(self):
        runs, window = [], SimpleNamespace(_history_panel=mock.Mock())
        window.run_by_name = runs.append
        scan = dialogs_mixin.DialogsMixin.scan_unscanned
        for answer in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
            with mock.patch.object(QMessageBox, 'question', return_value=answer):
                scan(window, {'bridge': '新橋', 'inventory_id': '802'})
        self.assertEqual(runs, ['802'])


if __name__ == '__main__':
    unittest.main()
