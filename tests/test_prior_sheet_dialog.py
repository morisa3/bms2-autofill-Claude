"""「建立前期資料」視窗：載入清單、篩選、分跨防呆、勾選、實際輸出 Word。

視窗以非模態開啟（攔截 exec），用按鈕文字與元件型別找控制項，不依賴內部變數名稱，拆分重構前後都適用。
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QLineEdit, QMessageBox, QPushButton, QTableWidget

import test_main_window as base

SCAN = {'header': {'橋梁名稱': '測試橋', '檢測日期': '2025-05-01', '所在鄉區': '斗六市'}, 'rows': [
    {'component': '主梁', 'columns': {'位置': 'S001', '編號': '1G1'}, 'deru': '2 1 2 2', 'status': '缺失',
     'keys': {'inspect_id': '9', 'component_form': 'girder', 'component_id': '7'}, 'defects': [
         {'deru': '2 1 2 2', 'status': '缺失', 'der_id': '55', 'deterioration': '剝落',
          'fields': {'deterioration': '剝落', 'remark': 'S1 剝落'}}]}]}


def entry(name, spans, path):
    return {'path': path, 'township': '斗六', 'bridge': name, 'date': '2025-05-01', 'span_count': spans,
            'is_multi': spans >= 2, 'defects': 1, 'source': '本機', 'scan': dict(SCAN, header=dict(SCAN['header'], 橋梁名稱=name)),
            'basic': {}, 'access_path': '', 'access_aux': '', 'has_file': False}


class PriorSheetDialogTests(unittest.TestCase):
    # 借用主視窗測試的模擬網站與開窗工具（不繼承，避免整組主視窗測試重跑一次）
    setUpClass = classmethod(base.MainWindowTests.setUpClass.__func__)
    tearDownClass = classmethod(base.MainWindowTests.tearDownClass.__func__)
    wait = base.MainWindowTests.wait
    open_window = base.MainWindowTests.open_window
    rules_copy = base.MainWindowTests.rules_copy
    close = base.MainWindowTests.close

    def open_dialog(self, window, mode):
        with mock.patch.object(QDialog, 'exec', lambda d: d.show()):
            window.prior_sheet_dialog(mode)
        dlg = [d for d in window.findChildren(QDialog) if d.windowTitle().startswith('建立前期資料')][-1]
        self.wait(200)                                     # 背景載入清單
        return dlg

    @staticmethod
    def button(dlg, text):
        return next(b for b in dlg.findChildren(QPushButton) if b.text().startswith(text))

    @staticmethod
    def check(dlg, text):
        return next(b for b in dlg.findChildren(QCheckBox) if b.text().startswith(text))

    @staticmethod
    def names(table):
        return [table.item(r, 2).text() for r in range(table.rowCount())]

    def test_flat_mode_lists_filters_and_exports_word(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window._discover_prior_entries = lambda: [entry('甲橋', 1, Path(folder) / 'a.json'),
                                                      entry('乙橋', 3, Path(folder) / 'b.json')]
            dlg = self.open_dialog(window, 'flat')
            table = dlg.findChild(QTableWidget)
            self.assertEqual(sorted(self.names(table)), ['乙橋', '甲橋'])
            dlg.findChildren(QLineEdit)[0].setText('甲')                 # 篩選
            self.assertEqual(self.names(table), ['甲橋'])
            dlg.findChildren(QLineEdit)[0].setText('')
            self.button(dlg, '全選顯示').click()
            self.assertTrue(all(table.item(r, 0).checkState() == Qt.CheckState.Checked for r in range(table.rowCount())))
            self.button(dlg, '全不選').click()
            self.assertTrue(all(table.item(r, 0).checkState() == Qt.CheckState.Unchecked for r in range(table.rowCount())))
            row = self.names(table).index('甲橋')
            table.item(row, 0).setCheckState(Qt.CheckState.Checked)       # 只勾一座
            out = Path(folder) / 'out'
            next(e for e in dlg.findChildren(QLineEdit) if e.text().endswith('prior_sheets')).setText(str(out))
            self.check(dlg, '產出後自動開啟資料夾').setChecked(False)
            with mock.patch.object(QMessageBox, 'information') as info, mock.patch.object(QMessageBox, 'warning') as warn:
                self.button(dlg, '▶ 產生前期資料').click()
            warn.assert_not_called()
            made = sorted(p.name for p in out.glob('*.docx'))
            self.assertEqual(made, ['2025-05-01-甲橋-前期資料(不分跨).docx'])
            self.assertIn('已產出 1 個檔案', info.call_args[0][2])
            # 沒勾任何格式：提示，不輸出
            self.check(dlg, '輸出 Word 檔').setChecked(False)
            with mock.patch.object(QMessageBox, 'information') as info:
                self.button(dlg, '▶ 產生前期資料').click()
            self.assertIn('至少勾選一種輸出格式', info.call_args[0][2])
            dlg.close()
            self.close(window)

    def test_span_mode_blocks_single_span(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window._discover_prior_entries = lambda: [entry('甲橋', 1, Path(folder) / 'a.json'),
                                                      entry('乙橋', 3, Path(folder) / 'b.json')]
            dlg = self.open_dialog(window, 'span')
            table = dlg.findChild(QTableWidget)
            self.assertEqual(self.names(table), ['乙橋'])                  # 預設只顯示多跨
            self.check(dlg, '只顯示多跨橋梁').setChecked(False)
            self.assertEqual(sorted(self.names(table)), ['乙橋', '甲橋'])
            single = self.names(table).index('甲橋')
            self.assertFalse(table.item(single, 0).flags() & Qt.ItemFlag.ItemIsUserCheckable)   # 單跨不可勾
            self.button(dlg, '全選適用').click()
            checked = [self.names(table)[r] for r in range(table.rowCount())
                       if table.item(r, 0).checkState() == Qt.CheckState.Checked]
            self.assertEqual(checked, ['乙橋'])
            with mock.patch.object(QMessageBox, 'information') as info:
                table.cellDoubleClicked.emit(single, 2)                      # 雙擊單跨：提醒
            self.assertIn('單跨橋梁', info.call_args[0][2])
            # 沒勾任何橋：提醒
            self.button(dlg, '全不選').click()
            with mock.patch.object(QMessageBox, 'information') as info:
                self.button(dlg, '▶ 產生前期資料').click()
            self.assertIn('請至少勾選一座', info.call_args[0][2])
            dlg.close()
            self.close(window)


if __name__ == '__main__':
    unittest.main()
