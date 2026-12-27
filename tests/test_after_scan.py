"""全表掃描之後：背景更新不重複下載、畫面停住時留下位置（資料皆為虛構）。"""
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from bridgefill.core import refresh_due
from bridgefill.ui import schedule_mixin, stall_watch
from bridgefill.ui.background_rescan import BackgroundRescan
from bridgefill.ui.schedule_mixin import ScheduleMixin

app = QApplication.instance() or QApplication([])


class Window(QWidget):
    def __init__(self, folder):
        super().__init__()
        self.logs, self.folder = [], folder

    log = lambda self, text: self.logs.append(text)
    _active_schedule_dir = lambda self: Path(self.folder)
    _active_book_name = lambda self: '範例'


class BackgroundQueueTests(unittest.TestCase):
    def test_bridges_downloaded_by_hand_are_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            win = Window(folder)
            self.addCleanup(win.deleteLater)
            back = BackgroundRescan(win)
            now = datetime.now().timestamp()
            back._listed_at = now - 100
            for ident, saved in (('1', now - 10), ('2', now - 1000)):
                path = Path(folder) / f'{ident}.json'
                path.write_text('{}', encoding='utf-8')
                os.utime(path, (saved, saved))
                back.queue.append({'inventory_id': ident, 'path': path, 'fill_done': '2026-12-01'})
            back._drop_fresh()
            self.assertEqual([i['inventory_id'] for i in back.queue], ['2'])
            self.assertEqual(refresh_due.load_state(folder, '範例'), {'1': '2026-12-01'})


class ScanAll(ScheduleMixin):
    """只有批次掃描用到的介面；bad：第一次會失敗的二代系統ID，補掃時成功。"""
    busy = stop_requested = False
    list_sheet = _sheet_book = ''
    scan_dir = review_dir = Path('.')

    def __init__(self, bad):
        self.bad, self.logs, self.summary, self.opened = set(bad), [], QLabel(), []
        self.bar = SimpleNamespace(showMessage=lambda *a: None)

    log = lambda self, text: self.logs.append(text)
    statusBar = lambda self: self.bar
    set_busy = lambda self, busy: None
    this_year = lambda self: '2026'
    resume = lambda self, path: self.opened.append(path)

    def find_bridge(self, name, unattended=False, inventory_id='', township=''):
        return SimpleNamespace(name=name, inventory_id=inventory_id, agency='', place='')

    def process_bridge(self, bridge, show=True, sheet=None, book=""):
        if bridge.inventory_id in self.bad:
            self.bad.discard(bridge.inventory_id)
            return 'failed'
        return 'scanned'


class WholeListScanTests(unittest.TestCase):
    def test_summary_stays_short_and_counts_every_bridge(self):
        win = ScanAll(bad={'5'})
        entries = [{'name': f'範例{n}橋', 'inventory_id': str(n), 'sheet': '01.甲鄉'} for n in range(300)]
        entries += [{'name': '同名橋', 'inventory_id': '900', 'sheet': '01.甲鄉'}, {'name': '同名橋', 'inventory_id': '901', 'sheet': '02.乙鄉'}]
        sessions = [{'bridge': '範例0橋', 'inventory_id': '777', 'path': '別座'}, {'bridge': '範例0橋', 'inventory_id': '0', 'path': '對的'}]
        with mock.patch.object(schedule_mixin, 'saved_sessions', lambda *a: sessions), \
                mock.patch.object(schedule_mixin.theme, 'show_toast'):
            results = win.run_batch_entries(entries, unattended=True)
        self.assertEqual((len(results), set(results.values())), (302, {'已掃描'}))       # 同名橋各算一座；補掃成功蓋掉失敗
        self.assertIn('已掃描 302 座', win.summary.text())
        self.assertLess(len(win.summary.text()), 80)
        self.assertLess(max(map(len, win.logs)), 300)
        self.assertEqual(win.opened, ['對的'])


class StallWatchTests(unittest.TestCase):
    def test_records_where_the_window_froze(self):
        lines, win = [], QWidget()
        with mock.patch.object(stall_watch, 'STEP', .02):
            watch = stall_watch.StallWatch(win, lines.append)

            def pump():
                end = time.monotonic() + .2
                while time.monotonic() < end:
                    app.processEvents()
            pump()
            self.assertEqual(lines, [])
            time.sleep(.5)
            pump()
            watch.close()
        self.assertEqual(len(lines), 1)
        self.assertIn('test_records_where_the_window_froze', lines[0])
        win.deleteLater()


if __name__ == '__main__':
    unittest.main()
