"""8.9：自動更新檢測進度——開啟時各份 Google 總表各讀一次、勾選後定時讀目前這一份。"""
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication, QLabel, QWidget

from bridgefill.core import fill_done
from bridgefill.core.google_sync import GoogleSyncError
from bridgefill.ui import auto_refresh_mixin
from bridgefill.ui.auto_refresh_mixin import AutoRefreshMixin
from bridgefill.ui.list_progress_mixin import ListProgressMixin
from bridgefill.ui.progress_dashboard import ProgressDashboardWidget


def bridges(done=''):
    return {'bridges': [{'sheet': '01.甲鄉', 'name': '甲橋', 'inventory_id': '1', 'spans': '1', 'inspect_date': '2026-11-01',
                         'done': done, 'done_date': done, 'done_kind': 'program' if done else '', 'access_path': ''}]}


class Host(AutoRefreshMixin, ListProgressMixin, QWidget):
    busy = False

    def __init__(self, folder, settings=None):
        super().__init__()
        self.folder, self.settings, self.logs, self.mode = Path(folder), dict(settings or {}), [], 'google'
        self.profiles = {'甲表': {'url': 'https://example.invalid/a'}, '乙表': {'url': 'https://example.invalid/b'}}
        self.list_status = QLabel(self)
        for name in ('list_mode_changed', 'use_google_profile', 'open_bridge_list_target', 'pick_list_file',
                     'google_settings_dialog', 'export_cloud_xlsx', 'open_new_list_workflow_dialog',
                     '_on_list_batch_action_clicked', 'open_schedule_dir'):
            setattr(self, name, lambda *a, **k: None)
        self.progress_dashboard = ProgressDashboardWidget(self)
        self.load_auto_refresh()

    def layout_ratios(self):
        return dict(self.settings)

    def remember_setting(self, key, value):
        self.settings[key] = value

    def log(self, text):
        self.logs.append(text)

    def list_is_google(self):
        return self.mode == 'google'

    def google_profiles(self):
        return self.profiles

    def google_active(self):
        return '甲表'

    def google_client(self):
        return mock.Mock(url='https://example.invalid/a')

    def active_sheet_schema(self):
        return None

    def _active_schedule_dir(self):
        return self.folder


class AutoRefreshTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.read, self.result = [], bridges()
        for name, value in (('load_list_bridges', self.fake_load), ('START_DELAY', 0), ('POLL', 5)):
            patcher = mock.patch.object(auto_refresh_mixin, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_load(self, google_client):
        self.read.append(google_client.url[-1])
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def host(self, **settings):
        host = Host(self.temp.name, settings)
        self.addCleanup(host.deleteLater)
        self.addCleanup(host.stop_auto_refresh)
        return host

    def settle(self, host, seconds=0.3):
        end = time.time() + 5
        time_min = time.time() + seconds
        while time.time() < time_min or (host._auto_job is not None and time.time() < end):
            self.app.processEvents()
            time.sleep(0.005)

    def test_every_book_read_once_at_start(self):
        host = self.host()
        host.start_auto_refresh()
        self.settle(host)
        self.assertEqual(self.read, ['a', 'b'])
        self.assertFalse(host._auto_timer.isActive())                       # 沒勾選：之後不再定時讀
        for book in ('甲表', '乙表'):
            self.assertEqual(fill_done.load_index(self.temp.name, book)['bridges'][0]['name'], '甲橋')
        self.assertIn('更新於', host.list_status.text())

    def test_write_during_read_is_reread_once(self):
        """讀取期間程式寫入過這份總表：讀到的可能是舊的，丟掉重讀一次；再遇到寫入就等下一次。"""
        from bridgefill.core import google_sync
        host = self.host()
        url = host.google_profiles()['甲表']['url']
        self.addCleanup(google_sync._writes.clear)
        writes = [1]
        old = self.fake_load

        def load(google_client):
            if writes:
                google_sync._writes[url] = google_sync.write_seq(url) + writes.pop()
            return old(google_client)
        with mock.patch.object(auto_refresh_mixin, 'load_list_bridges', load):
            host._auto_add(['甲表'])
            self.settle(host)
            self.assertEqual(self.read, ['a', 'a'])
            self.assertTrue(fill_done.load_index(self.temp.name, '甲表')['bridges'])
            self.read.clear()
            writes[:] = [1, 1, 1]
            host._auto_add(['甲表'])
            self.settle(host)
            self.assertEqual(self.read, ['a', 'a'])

    def test_only_writes_change_sequence(self):
        from bridgefill.core import google_sync
        client = google_sync.GoogleSheetClient('https://example.invalid/seq')
        self.addCleanup(google_sync._writes.clear)
        with mock.patch.object(client, '_send', return_value={}):
            client._call({'action': 'list_bridges'})
            self.assertEqual(google_sync.write_seq(client.url), 0)
            client._call({'action': 'sync_bridge'})
            self.assertEqual(google_sync.write_seq(client.url), 2)

    def test_checkbox_and_interval_remembered(self):
        host = self.host()
        dash = host.progress_dashboard
        self.assertEqual(dash.auto_minutes.currentData(), 20)
        self.assertFalse(dash.auto_minutes.isEnabled())
        dash.chk_auto_refresh.setChecked(True)
        self.settle(host)
        self.assertEqual(self.read, ['a'])                                  # 只讀目前這一份
        self.assertEqual(host._auto_timer.interval(), 1_200_000)
        dash.auto_minutes.setCurrentIndex(dash.auto_minutes.findData(30))
        self.assertEqual(host._auto_timer.interval(), 1_800_000)
        again = self.host(**host.settings)
        self.assertTrue(again.progress_dashboard.chk_auto_refresh.isChecked())
        self.assertEqual(again.progress_dashboard.auto_minutes.currentData(), 30)
        self.assertFalse(again._auto_timer.isActive())                      # 建立視窗時不計時，start_auto_refresh 才開始
        again.start_auto_refresh()
        self.assertTrue(again._auto_timer.isActive())
        again.stop_auto_refresh()
        self.settle(again)
        dash.chk_auto_refresh.setChecked(False)
        self.assertFalse(host._auto_timer.isActive())
        host.mode = 'local'
        self.read.clear()
        host._auto_tick()
        self.settle(host, 0.05)
        self.assertEqual(self.read, [])                                     # 本機 Excel 模式不讀

    def test_waits_while_busy(self):
        host = self.host()
        host.busy = True
        host._auto_tick()
        self.settle(host, 0.05)
        self.assertEqual(self.read, [])
        self.assertTrue(host._auto_wait.isActive())
        host.busy = False
        host._auto_next()
        self.settle(host)
        self.assertEqual(self.read, ['a'])

    def test_failure_keeps_old_data_and_reports_once(self):
        host = self.host()
        host._auto_tick()
        self.settle(host)
        for self.result in (GoogleSyncError('逾時'), GoogleSyncError('逾時'), {'bridges': []}):
            host._auto_tick()
            self.settle(host, 0.05)
        self.assertEqual(len([t for t in host.logs if '失敗' in t]), 1)
        self.assertTrue(fill_done.load_index(self.temp.name, '甲表')['bridges'])
        self.result = bridges('2026-11-05')
        host._auto_tick()
        self.settle(host)
        self.assertIn('已恢復', host.logs[-1])
        self.assertEqual(fill_done.load_index(self.temp.name, '甲表')['by_id'], {'1': '2026-11-05'})

    def test_does_not_overwrite_newer_local_record(self):
        host = self.host()
        host._auto_tick()
        self.settle(host)
        self.result = bridges()

        def load(google_client):
            fill_done.record_done(self.temp.name, '甲表', '1', '甲鄉', '甲橋', '2026-11-06')   # 讀取途中剛寫入總表
            return bridges()
        with mock.patch.object(auto_refresh_mixin, 'load_list_bridges', load):
            host._auto_tick()
            self.settle(host)
        self.assertEqual(fill_done.load_index(self.temp.name, '甲表')['by_id'], {'1': '2026-11-06'})

    def test_history_panel_refreshed_only_when_changed(self):
        host = self.host()
        host._history_panel, host.refresh_history_panel = mock.Mock(), mock.Mock()
        for _ in range(2):
            host._auto_tick()
            self.settle(host)
        self.assertEqual(host._history_panel.keep_place.call_count, 1)

    def test_history_panel_keeps_selection(self):
        from bridgefill.ui.history_panel import NAME_COL, HistoryPanel
        panel = HistoryPanel(None, lambda item: None)
        self.addCleanup(panel.deleteLater)
        items = [{'bridge': f'{n}橋', 'inventory_id': str(i), 'township': '甲鄉', 'date': '2026-11-01', 'book': '甲表', 'path': f'{i}.json',
                  'pending': 0, 'edits': 0, 'filled': 0, 'unsure': 0, 'updated': datetime(2026, 11, 1), 'completed': False}
                 for i, n in enumerate('甲乙丙')]
        panel.load(items, '甲表')
        row = next(r for r in range(3) if panel.table.item(r, NAME_COL).text() == '丙橋')
        panel.table.selectRow(row)
        panel.keep_place(lambda: panel.load(items[1:], '甲表'))
        self.assertEqual(panel.table.item(panel.table.currentRow(), NAME_COL).text(), '丙橋')


if __name__ == '__main__':
    unittest.main()
