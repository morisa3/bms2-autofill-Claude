"""大型對話框冒煙測試：逐一開啟、觸發勾選／下拉／輸入／按鈕，任何 slot 例外都算失敗。

涵蓋拆分後沒有其他測試會開到的對話框（總表選橋與排程、自訂總表、導入前期總表等）。
不連線、不寫正式檔：所有檔案／訊息對話框都被替換，可能連線或寫入的按鈕不按，規則表用暫存複本。
"""
import os
import shutil
import sys
import tempfile
import traceback
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if sys.platform.startswith('linux') and hasattr(os, 'geteuid') and os.geteuid() == 0:
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

try:
    import PySide6.QtWebEngineWidgets  # noqa: F401  （WebEngine 要在 QApplication 之前載入）
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox,
        QPushButton, QRadioButton, QTableWidget, QToolButton, QWidget,
    )
    import bridgefill.ui.main_window as screen
except ImportError as error:
    raise unittest.SkipTest(f'QtWebEngine 無法載入：{error}')

# 可能連線、寫網站或寫檔的按鈕一律不按
SKIP_WORDS = ('刪除', '開始', '掃描', '寫入', '導入', '送出', '立即', '下載', '同步', '新增至', '加入規則', '發佈', '雲端更新')
ROOT = Path(__file__).resolve().parents[1]
LIST_XLSX = ROOT / 'templates' / 'sheets' / '預設標準總表-115年橋梁總表.xlsx'


class DialogSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.log, self.errors, self.depth = [], [], 0
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        rules = self.folder / 'rules' / '規則v3.xlsx'
        rules.parent.mkdir(parents=True)
        shutil.copy(screen.rules_file(), rules)

        def hook(t, v, tb):
            self.errors.append(f'{t.__name__}: {v}\n' + ''.join(traceback.format_tb(tb)[-3:]))
        old_hook = sys.excepthook
        sys.excepthook = hook
        self.addCleanup(setattr, sys, 'excepthook', old_hook)

        rec = self.log.append
        title = lambda a: str(a[1]) if len(a) > 1 else ''          # noqa: E731
        ok = QMessageBox.StandardButton.Ok
        patches = [
            mock.patch.object(QMessageBox, 'information', staticmethod(lambda *a, **k: rec(('info', title(a))) or ok)),
            mock.patch.object(QMessageBox, 'warning', staticmethod(lambda *a, **k: rec(('warn', title(a))) or ok)),
            mock.patch.object(QMessageBox, 'critical', staticmethod(lambda *a, **k: rec(('crit', title(a))) or ok)),
            mock.patch.object(QMessageBox, 'question',
                              staticmethod(lambda *a, **k: rec(('ask', title(a))) or QMessageBox.StandardButton.No)),
            mock.patch.object(QMessageBox, 'exec', lambda box: rec(('msgbox', box.windowTitle())) or 0),
            mock.patch.object(QFileDialog, 'getOpenFileName', staticmethod(self._open_file)),
            mock.patch.object(QFileDialog, 'getSaveFileName', staticmethod(lambda *a, **k: (rec(('save', title(a))) or ('', '')))),
            mock.patch.object(QFileDialog, 'getExistingDirectory', staticmethod(lambda *a, **k: rec(('dir',)) or '')),
            mock.patch.object(QInputDialog, 'getText', staticmethod(lambda *a, **k: (rec(('input', title(a))) or ('', False)))),
            mock.patch.object(QInputDialog, 'getItem', staticmethod(lambda *a, **k: (rec(('item', title(a))) or ('', False)))),
            mock.patch.object(QDialog, 'exec', lambda dlg: self._exercise(dlg)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        f = self.folder
        self.win = screen.MainWindow('about:blank', f / 'profile', f / 'scan', f / 'review', delay_ms=0,
                                     output_dir=f / 'output', rules_path=rules, supervisor_path=f / 'sup.json',
                                     rewrite=lambda url: url.replace('https://bms2.iot.gov.tw', 'http://127.0.0.1:9'))   # 不連正式網站
        self.addCleanup(self.win.deleteLater)
        self.addCleanup(self.win.close)
        self.app.processEvents()

    def _open_file(self, *a, **k):
        caption = str(a[1]) if len(a) > 1 else ''
        self.log.append(('open', caption))
        if '總表' in caption and self.depth == 0 and LIST_XLSX.is_file():
            return str(LIST_XLSX), ''
        return '', ''

    def _exercise(self, dlg):
        """替代 QDialog.exec：把對話框裡的控制項逐一觸發（巢狀對話框只記錄不展開）。"""
        self.log.append(('dialog', dlg.windowTitle()))
        if self.depth:
            return 0
        self.depth += 1
        try:
            for w in dlg.findChildren(QWidget):
                try:
                    if isinstance(w, (QCheckBox, QRadioButton)):
                        w.toggle()
                    elif isinstance(w, QComboBox) and w.count() > 1:
                        w.setCurrentIndex(w.count() - 1)
                    elif isinstance(w, QLineEdit) and not w.isReadOnly() \
                            and w.echoMode() == QLineEdit.EchoMode.Normal:
                        w.setText('王測試')
                        w.editingFinished.emit()
                        w.returnPressed.emit()
                    elif isinstance(w, QTableWidget) and w.rowCount():
                        w.cellClicked.emit(0, 0)
                        w.cellDoubleClicked.emit(0, 0)
                    self.app.processEvents()
                except RuntimeError:                 # 觸發後元件已被重建
                    pass
            for w in dlg.findChildren(QPushButton) + dlg.findChildren(QToolButton):
                try:
                    text = w.text()
                    if any(k in text for k in SKIP_WORDS):
                        continue
                    w.click()
                    self.app.processEvents()
                except RuntimeError:
                    pass
        finally:
            self.depth -= 1
        return 0

    def run_dialog(self, opener, expect_dialog=True):
        opener()
        self.app.processEvents()
        self.assertEqual(self.errors, [], '\n'.join(self.errors))
        if expect_dialog:
            self.assertTrue(any(kind == 'dialog' for kind, *_ in self.log), self.log)

    def test_rules_dialog(self):
        self.run_dialog(self.win.rules_dialog)

    def test_new_rule_of_a_locked_user_goes_only_to_the_cloud_list(self):
        """已連雲端、沒有管理員金鑰：新增規則不改本機正式規則表。"""
        sent = []
        client = mock.Mock(append_rules=lambda rows: sent.extend(rows) or {'added': len(rows)},
                           list_rules=lambda: {'rows': sent})
        self.win.rules_cloud_client = lambda: client
        self.assertTrue(self.win.rules_locked())
        before = Path(self.win.rules_path).read_bytes()
        status, cleared = mock.Mock(), []
        self.win._rules_dialog_send_new_rule(
            {'component': '主梁', '劣化類型': '其他損傷', '劣化樣態': '測試新樣態', '維修工法': '測試工法', '維修單位': '處', '單價': 100},
            add_status=status, clear_form=lambda: cleared.append(1), dialog=self.win, refresh_overview=lambda: None)
        self.assertEqual([r['劣化樣態'] for r in sent], ['測試新樣態'])
        self.assertTrue(cleared)
        self.assertEqual(Path(self.win.rules_path).read_bytes(), before)
        self.assertTrue(any(r.get('pattern') == '測試新樣態' for r in self.win.rules))

    def test_schedule_dialog(self):
        self.run_dialog(self.win.schedule_dialog)

    def test_custom_schema_dialog(self):
        self.run_dialog(self.win.custom_schema_dialog)

    def test_import_prior_list(self):
        self.run_dialog(self.win.import_prior_list)

    def test_resolve_missing_rules_dialog(self):
        self.run_dialog(lambda: self.win.resolve_missing_rules_dialog(
            [{'component': '橋面版', 'deterioration': '王測試新劣化', 'method': '', 'unit': ''}]))

    def test_pick_from_bridge_list(self):
        # 範本總表沒有橋：應提示而不是出錯
        self.run_dialog(self.win.pick_from_bridge_list, expect_dialog=False)

    def test_import_excel_to_google_dialog(self):
        # 沒有 Google 連線設定：應提示而不是出錯
        self.run_dialog(self.win.import_excel_to_google_dialog, expect_dialog=False)


if __name__ == '__main__':
    unittest.main()
