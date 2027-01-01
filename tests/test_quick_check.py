"""快速檢查：挑橋、只讀兩頁、結果與掃描檔合併、停止與登入逾時（資料皆為虛構，不連真實網站）。"""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMainWindow

from bridgefill.core import quick_store
from bridgefill.ui import quick_check as qc
from bridgefill.ui.fetcher import FetchError, SessionExpiredError, StoppedError
from bridgefill.ui.history_panel import HistoryPanel, needs_data, site_text


def page(opinion='', rows=2):
    return SimpleNamespace(header={'檢測員意見': opinion, '檢測日期': '2026-11-01'}, rows=[0] * rows)


def item(ident='1', **more):
    return {'bridge': f'範例{ident}橋', 'inventory_id': ident, 'date': '2026-11-01', 'path': '', **more}


class StoreTests(unittest.TestCase):
    def test_merge_with_scan(self):
        found = {'1': {**quick_store.result_of('2026-11-01', page('A1裂縫建議追蹤')), 'at': '2026-12-02T10:00:00'}}
        old = dict(site_fill={'opinion': 'blank', 'height': False, 'blank': ['7'], 'rows': 2, 'unchecked': 1}, written=None,
                   site_gaps={'need': True, 'text': '意見空白、漏填 1 筆、漏檢 1 個', 'rank': 1, 'note': ''})
        newer = item(scanned_at='2026-12-01T10:00:00', **old)
        quick_store.apply(newer, found)
        self.assertEqual(newer['site_gaps']['text'], '漏填 1 筆')               # 意見、漏檢用新的；漏填以掃描檔為準
        self.assertIn('12-02 10:00', newer['site_gaps']['note'])
        for other in (item(scanned_at='2026-12-03T10:00:00', **old), item(scanned_at='', **old) | {'date': '2026-10-01'}):
            quick_store.apply(other, found)                                      # 掃描比較新、不是同一期：不動
            self.assertIn('意見空白', other['site_gaps']['text'])

    def test_unscanned(self):
        found = {'1': quick_store.result_of('2026-11-01', page('')), '2': quick_store.result_of(''),
                 '3': quick_store.result_of('2026-11-01', page('A1裂縫建議追蹤'))}
        rows = [item('1', unscanned=True), item('2', unscanned=True, date=''), item('3', unscanned=True, date=''),
                item('1', unscanned=True, date='2026-12-05'), item('9', unscanned=True)]
        for row in rows:
            quick_store.apply(row, found)
        self.assertEqual([site_text(r)[0] for r in rows], ['意見空白', '還沒有本期檢測', '✓ 意見與構件都有', '—', '—'])
        self.assertEqual([needs_data(r) for r in rows], [True, False, False, False, False])
        self.assertEqual(rows[2]['date'], '2026-11-01')

    def test_targets(self):
        rows = [item('1'), item('2', fill_done='2026-11-05'), item('3', exempt='已拆除'), item('4', date=''), item('', list_id=''),
                item('5'), item('5'), item('', list_id='6')]
        found, undated, no_id = qc.targets(rows, {'1': {'at': '2026-12-02'}, '5': {'at': '2026-12-01'}})
        self.assertEqual(([qc.ident_of(i) for i in found], undated, no_id), (['6', '5', '1'], 1, 1))
        self.assertEqual(len(qc.targets(rows, {}, dated=False)[0]), 4)


class Fetcher:
    """假的讀取頁：pages[二代ID] 是主頁面內容或要丟出的錯誤。"""
    def __init__(self, pages):
        self.pages, self.urls, self.stopping, self._active_loops, self.released = pages, [], False, [], False

    def get(self, url):
        self.urls.append(url)
        if self.stopping:
            raise StoppedError('停止')
        value = self.pages[url.split(':')[1]]
        if isinstance(value, Exception):
            raise value
        return url

    def release(self):
        self.released = True


class Window(QMainWindow):
    def __init__(self, folder):
        super().__init__()
        self.folder, self.logs, self.busy, self.background = Path(folder), [], False, SimpleNamespace(running='')
        self._history_panel = HistoryPanel(self, print)
        self.refreshed = 0

    log = lambda self, text: self.logs.append(text)
    _active_schedule_dir = lambda self: self.folder
    is_this_period = lambda self, date: str(date or '')[:4] >= '2026'

    def refresh_history_view(self):
        self.refreshed += 1


class RunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.win = Window(temp.name)
        self.addCleanup(self.win.deleteLater)
        self.check = qc.QuickCheck(self.win)
        self.win._history_panel.add_list_tools(print, print, print, self.check.clicked)
        history = lambda url: [] if url.endswith('none') else [SimpleNamespace(
            date='2025-03-01' if url == 'h:old' else '2026-11-01', edit_url=f"e:{url.split(':')[1]}")]
        for name, value in (('history_url', lambda ident: f'h:{ident}'), ('parse_history', history), ('is_uninspected', lambda row: row),
                            ('parse_inspection', lambda url: self.check.fetcher.pages[url.split(':')[1]])):
            patch = mock.patch.object(qc, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_loop(self, until, seconds=5):
        """在事件迴圈裡跑（和實際程式一樣，計時器觸發時只有一層迴圈）。"""
        loop, poll, end = QEventLoop(), QTimer(), time.monotonic() + seconds
        poll.timeout.connect(lambda: loop.quit() if until() or time.monotonic() > end else None)
        poll.start(10)
        loop.exec()
        poll.stop()

    def go(self, pages, idents=None):
        self.check.fetcher = Fetcher(pages)
        self.check.start([item(i) for i in idents or pages])
        self.run_loop(lambda: not self.check.active())
        return quick_store.load(self.win.folder)

    def test_two_pages_per_bridge(self):
        found = self.go({'1': page(''), '2': page('A1裂縫建議追蹤'), 'old': page()})
        self.assertEqual(self.check.fetcher.urls, ['h:1', 'e:1', 'h:2', 'e:2', 'h:old'])       # 沒有本期：不開主頁面
        self.assertEqual((found['1']['opinion'], found['2']['opinion'], found['old']['none']), ('blank', 'full', True))
        self.assertIn('完成：3／3 座，待補 1、都有 1、沒有本期 1', self.win._history_panel.list_tools['note'].toolTip())
        self.assertEqual(self.win._history_panel.list_tools['check'].text(), '快速檢查…')

    def test_login_expired_keeps_finished(self):
        found = self.go({'1': page(''), '2': SessionExpiredError('逾時'), '3': page('')})
        self.assertEqual(list(found), ['1'])
        self.assertIn('登入已逾時', self.win.logs[-1])

    def test_stops_after_repeated_failures(self):
        found = self.go({str(n): FetchError('看不到') for n in range(9)})
        self.assertEqual((found, self.check.counts['讀不到']), ({}, qc.MAX_FAILS))
        self.assertIn('帳號', self.win.logs[-1])

    def test_waits_while_busy_then_continues(self):
        self.win.busy = True
        with mock.patch.object(qc, 'WAIT', 20):
            self.check.fetcher = Fetcher({'1': page('')})
            self.check.start([item('1')])
            self.run_loop(lambda: False, .2)
            self.assertEqual(self.check.fetcher.urls, [])
            self.win.busy = False
            self.run_loop(lambda: not self.check.active())
        self.assertEqual(list(quick_store.load(self.win.folder)), ['1'])

    def test_interrupted_bridge_is_read_again_and_stop(self):
        with mock.patch.object(qc, 'WAIT', 20):
            pages = {'1': StoppedError('讓出'), '2': page('')}
            self.check.fetcher = Fetcher(pages)
            self.check.start([item('1'), item('2')])
            self.run_loop(lambda: len(self.check.fetcher.urls) > 2)
            self.assertEqual(len(self.check.queue), 2)                            # 沒讀完的留著重讀
            pages['1'] = page('')
            self.run_loop(lambda: not self.check.active())
        self.assertEqual(sorted(quick_store.load(self.win.folder)), ['1', '2'])
        self.check.start([item('1')])
        self.assertIn('停止檢查（0／1）', self.win._history_panel.list_tools['check'].text())
        self.check.clicked()
        self.assertFalse(self.check.active())
        self.assertTrue(self.check.close() and self.check.fetcher is None)

    def test_last_year_results_are_ignored(self):
        quick_store.save(self.win.folder, {'1': {'at': '2025-12-01T09:00:00', 'date': '', 'none': True},
                                           '2': {'at': '2026-12-01T09:00:00', 'date': '', 'none': True}})
        self.assertEqual(list(self.check.results()), ['2'])


if __name__ == '__main__':
    unittest.main()
