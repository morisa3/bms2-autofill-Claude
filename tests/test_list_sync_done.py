"""7.8：系統填寫完成日期——同步總表時 ③ 未完成先唯讀回讀網站意見；先前同步時未完成、之後 ①②③ 都完成時補寫日期。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtWidgets import QMessageBox

from bridgefill.core.review import Review
from bridgefill.ui import bridge_list_mixin as M
from bridgefill.ui.bridge_list_mixin import OPINION_PENDING, BridgeListMixin


class Fake(BridgeListMixin):
    def __init__(self, pending=(), auto=True, live=None):
        self.logs, self.synced, self.pending = [], [], list(pending)
        self.review = Review('王測試橋', '2026-11-20', '2025-10-01')
        self.review_file = None
        self.pairs = [object()]
        self.busy = False
        self.current_header = {'橋梁名稱': '王測試橋', '檢測員意見': ''}
        self.current_main = 'https://bms2.iot.gov.tw/bms3/inspect/inspect/der_content/inspect_id,1/inventory_id,2/from,result/'
        self.list_auto = SimpleNamespace(isChecked=lambda: auto)
        self.fetcher = SimpleNamespace(get=lambda url: '<html></html>')
        self.live = live or {}
        self.schedule = tempfile.mkdtemp()

    def _active_schedule_dir(self):
        return Path(self.schedule)

    def _active_book_name(self):
        return '測試總表'

    def log(self, text):
        self.logs.append(text)

    def session_pending(self):
        return list(self.pending)

    def sync_bridge_list(self, ask=True, warn_on_error=None):
        self.synced.append(ask)
        return True

    def isVisible(self):
        return False


class FinishListSyncTests(unittest.TestCase):
    def test_review_keeps_list_sync(self):
        review = Review('王測試橋', '2026-11-20', '2025-10-01', list_sync={'time': 't', 'pending': ['② 還有 1 筆送出失敗']})
        with tempfile.TemporaryDirectory() as td:
            path = review.save(Path(td) / 'r.json')
            self.assertEqual(Review.load(path).list_sync['pending'], ['② 還有 1 筆送出失敗'])

    def test_auto_resync_when_now_done(self):
        win = Fake()
        win.remember_list_sync(['② 還有 1 筆送出失敗'])      # 上次同步時 ② 有失敗
        self.assertTrue(win.maybe_finish_list_sync())       # 重新送出後 ①②③ 都完成：自動重新同步
        self.assertEqual(win.synced, [False])

    def test_done_sync_records_fill_index(self):
        from bridgefill.core import fill_done
        win = Fake()
        win.inventory, win.list_sheet = '123', '01.斗六'
        win.remember_list_sync([])
        index = fill_done.load_index(win.schedule, '測試總表')
        self.assertIn('123', index['by_id'])
        self.assertIn('斗六|王測試橋', index['by_name'])
        win = Fake()
        win.remember_list_sync([OPINION_PENDING])            # 未完成：不記
        self.assertEqual(fill_done.load_index(win.schedule, '測試總表'), {})

    def test_no_resync_when_still_pending_or_was_done(self):
        win = Fake(pending=[OPINION_PENDING])
        win.remember_list_sync([OPINION_PENDING])
        self.assertFalse(win.maybe_finish_list_sync())
        win = Fake()
        win.remember_list_sync([])                          # 上次同步時已完成（已有日期）
        self.assertFalse(win.maybe_finish_list_sync())
        self.assertEqual(win.synced, [])

    def test_ask_when_auto_off_and_decline_once(self):
        win = Fake(auto=False)
        win.remember_list_sync([OPINION_PENDING])
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as ask:
            self.assertFalse(win.maybe_finish_list_sync())
            self.assertFalse(win.maybe_finish_list_sync())  # 選「否」之後不再詢問
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(win.synced, [])
        win = Fake(auto=False)
        win.remember_list_sync([OPINION_PENDING])
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(win.maybe_finish_list_sync())
        self.assertEqual(win.synced, [True])

    def test_skip_fix_asks_instead_of_auto(self):
        win = Fake(auto=True)
        win.review.skipped['fix'] = 't'                     # 認可 ①② 的橋不自動同步總表
        win.remember_list_sync([OPINION_PENDING])
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes) as ask:
            win.maybe_finish_list_sync()
        self.assertEqual(ask.call_count, 1)


class RefreshSiteOpinionTests(unittest.TestCase):
    def run_refresh(self, win, header):
        with mock.patch.object(M, 'parse_inspection', return_value=SimpleNamespace(header=header)):
            return win.refresh_site_opinion()

    def test_manual_opinion_on_site_counts(self):
        win = Fake(pending=[OPINION_PENDING])
        self.assertTrue(self.run_refresh(win, {'橋梁名稱': '王測試橋', '檢測員意見': '1.本橋良好'}))
        self.assertEqual(win.current_header['檢測員意見'], '1.本橋良好')

    def test_not_read_when_done_or_other_bridge_or_empty(self):
        win = Fake(pending=[])
        win.fetcher = SimpleNamespace(get=mock.Mock())
        self.assertFalse(self.run_refresh(win, {'檢測員意見': 'x'}))
        win.fetcher.get.assert_not_called()                 # ③ 已完成：不讀網站
        win = Fake(pending=[OPINION_PENDING])
        self.assertFalse(self.run_refresh(win, {'橋梁名稱': '別的橋', '檢測員意見': 'x'}))
        self.assertFalse(self.run_refresh(win, {'橋梁名稱': '王測試橋', '檢測員意見': ''}))
        self.assertEqual(win.current_header['檢測員意見'], '')

    def test_read_error_keeps_scan_value(self):
        win = Fake(pending=[OPINION_PENDING])

        def boom(url):
            raise OSError('斷線')
        win.fetcher = SimpleNamespace(get=boom)
        self.assertFalse(win.refresh_site_opinion())
        self.assertTrue(any('回讀網站檢測員意見失敗' in m for m in win.logs))


if __name__ == '__main__':
    unittest.main()
