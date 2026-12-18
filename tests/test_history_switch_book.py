"""8.3.000：從歷史紀錄開橋時，依這座橋所屬的總表自動切換 Google 試算表或本機 Excel；找不到時詢問。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from bridgefill.ui import dialogs_mixin
from bridgefill.ui.dialogs_mixin import DialogsMixin


class Host(QWidget, DialogsMixin):
    def __init__(self, local=None):
        super().__init__()
        self.settings = {'list_mode': 'google', 'google_active': '甲總表', 'list_path': str(local or '')}
        self.logs, self.refreshed = [], 0

    def layout_ratios(self):
        return dict(self.settings)

    def remember_setting(self, key, value):
        self.settings[key] = value

    def google_profiles(self):
        return {'甲總表': {'url': 'u1'}, '乙總表': {'url': 'u2'}}

    def use_google_profile(self, name):
        self.settings['google_active'] = name

    def list_book_name(self):
        if self.settings['list_mode'] == 'google':
            return self.settings['google_active']
        return Path(self.settings['list_path']).stem

    def list_path(self):
        return Path(self.settings['list_path']) if self.settings['list_path'] else None

    def refresh_list_status(self):
        self.refreshed += 1

    def log(self, text):
        self.logs.append(text)


class SwitchBookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sheets = Path(self.tmp.name) / 'sheets'
        self.sheets.mkdir()
        (self.sheets / '丙總表.xlsx').write_bytes(b'x')
        patcher = mock.patch.object(dialogs_mixin, 'SHEETS_DIR', self.sheets)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.toasts = mock.patch.object(dialogs_mixin.theme, 'show_toast').start()
        self.addCleanup(mock.patch.stopall)

    def test_same_book_or_old_record_does_nothing(self):
        host = Host()
        self.assertTrue(host.switch_list_for_book('甲總表'))
        self.assertTrue(host.switch_list_for_book(''))
        self.assertTrue(host.switch_list_for_book('未分總表（舊資料）'))
        self.assertEqual((host.settings['google_active'], host.refreshed), ('甲總表', 0))

    def test_switch_to_other_google_profile(self):
        host = Host()
        self.assertTrue(host.switch_list_for_book('乙總表'))
        self.assertEqual((host.settings['list_mode'], host.settings['google_active']), ('google', '乙總表'))
        self.assertTrue(self.toasts.called)

    def test_switch_to_local_excel(self):
        host = Host()
        self.assertTrue(host.switch_list_for_book('丙總表'))
        self.assertEqual(host.settings['list_mode'], 'local')
        self.assertEqual(Path(host.settings['list_path']), self.sheets / '丙總表.xlsx')

    def test_missing_book_asks(self):
        host = Host()
        with mock.patch.object(QMessageBox, 'exec', lambda self: None), \
                mock.patch.object(QMessageBox, 'clickedButton', lambda self: self.buttons()[-1]):   # 取消
            self.assertFalse(host.switch_list_for_book('丁總表'))
        with mock.patch.object(QMessageBox, 'exec', lambda self: None), \
                mock.patch.object(QMessageBox, 'clickedButton',
                                  lambda self: next(b for b in self.buttons() if b.text() == '用目前總表繼續')):
            self.assertTrue(host.switch_list_for_book('丁總表'))
        self.assertEqual(host.settings['google_active'], '甲總表')                # 沒有切換


if __name__ == '__main__':
    unittest.main()
