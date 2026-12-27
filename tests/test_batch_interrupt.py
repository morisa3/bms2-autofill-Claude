"""批次、監看、排程中途停止或登入逾時：剩下的橋不可遺失，也不可以動到畫面上開著的那座橋的存放位置。"""
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import test_main_window as base
from bridgefill.core.scheduler import WatchItem
from bridgefill.ui import schedule_mixin
from bridgefill.ui.fetcher import FetchError, SessionExpiredError

OPEN = ('01.甲鄉', ('01.甲鄉', '114年度測試總表'))


def bridge(name='乙橋', ident='2'):
    return SimpleNamespace(name=name, inventory_id=ident, agency='', place='', records=[])


class BatchInterruptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base.MainWindowTests.setUpClass()
        cls.host = base.MainWindowTests('test_opinion_flow_position')

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.win = win = self.host.open_window(folder.name)
        self.addCleanup(lambda: self.host.close(win))
        win.show_site = lambda *_a: None
        win.view.open = lambda *_a: None
        win.fetcher.pause = lambda *_a: None
        win.list_sheet, win._sheet_book = OPEN

    def still_open(self):
        self.assertEqual((self.win.list_sheet, self.win._sheet_book), OPEN)

    def watch(self, pipeline, **entry):
        win = self.win
        win.watch_queue.enabled = True
        win.watch_queue.add_items([{'name': '乙橋', 'inventory_id': '2', 'sheet': '02.乙鄉', **entry}])
        win.find_bridge, win.fetcher.get, win.run_pipeline = (lambda *a, **k: bridge()), (lambda _u: ''), pipeline
        record = SimpleNamespace(date=f'{win.this_year()}-05-01', edit_url='u')
        with mock.patch.multiple(schedule_mixin, parse_history=lambda _h: [record], parse_inspection=lambda _h: None,
                                 page_fingerprint=lambda _p: ('fp', 5, 3)):
            return win.run_watch_pass(force_immediate=True)

    def test_old_stop_does_not_cancel_the_schedule(self):
        """使用者先前按過停止，晚上的排程仍要執行。"""
        self.win.stop()
        self.win.find_bridge = lambda *a, **k: bridge()
        self.win.process_bridge = lambda *a, **k: 'scanned'
        self.assertEqual(self.win.run_batch(['乙橋'], unattended=True), {'乙橋': '已掃描'})

    def test_run_remaining_ignores_an_old_stop(self):
        """先前按過停止，之後按「立即掃描剩餘排程」仍要掃監看的橋；這次執行中按的停止才算。"""
        win, passes = self.win, []
        win.watch_queue.add_items([{'name': '乙橋', 'inventory_id': '2', 'sheet': '02.乙鄉'}])
        win.run_watch_pass = lambda **k: passes.append(k)
        win.stop()
        win.run_remaining_schedule_now()
        self.assertEqual(passes, [{'force_immediate': True}])
        win.schedules = [{'names': ['丙橋']}]
        win.run_batch = lambda *_a, **_k: win.stop()
        win.run_remaining_schedule_now()
        self.assertEqual(len(passes), 1)

    def test_stop_while_searching_counts(self):
        """查詢橋梁的當下按停止：這一座與後面的都停，沒掃完的留在模式 A。"""
        win, asked = self.win, []

        def find(name, **_k):
            asked.append(name)
            win.stop_requested = True
            return bridge(name)
        win.find_bridge = find
        win.fetcher.get = lambda _u: ''
        with mock.patch.multiple('bridgefill.ui.scan_pipeline_mixin', parse_history=lambda _h: [
                SimpleNamespace(date=f'{win.this_year()}-05-01', edit_url='u', inspect_id='9')]):
            win.run_pipeline = lambda *_a: self.assertTrue(win.stop_requested) or False
            found = win.run_batch_entries([{'name': '乙橋'}, {'name': '丙橋'}], unattended=True)
        self.assertEqual((asked, found), (['乙橋'], {'乙橋': '已停止', '丙橋': '已停止'}))
        self.assertEqual([e['name'] for e in win._schedule_mode_a_entries], ['乙橋', '丙橋'])
        self.still_open()

    def test_expired_login_keeps_failed_ones(self):
        """逾時前已連線失敗的橋，續跑時一起補掃。"""
        def find(name, **_k):
            raise FetchError('逾時') if name == '乙橋' else SessionExpiredError('登出')
        self.win.find_bridge = find
        self.win.run_batch_entries([{'name': n} for n in ('乙橋', '丙橋', '丁橋')], unattended=True)
        self.assertEqual([e['name'] for e in self.win._paused_session['remaining']], ['乙橋', '丙橋', '丁橋'])

    def test_second_expiry_keeps_the_first_list(self):
        """暫停期間監看或保持登入又發現逾時：原本剩下的橋還在，續跑後監看也恢復。"""
        win = self.win
        win.watch_queue.enabled = True
        win.pause_for_session_expired('batch_names', remaining=['乙橋'])
        win.pause_for_session_expired('watch')
        self.assertEqual((win._paused_session['remaining'], win.watch_queue.enabled), (['乙橋'], False))
        win.pause_for_session_expired('batch_entries', remaining=[{'name': '丙橋'}])
        self.assertEqual(win._paused_session['remaining'], [{'name': '乙橋'}, {'name': '丙橋'}])
        ran = []
        win.run_batch_entries = lambda entries, **_k: ran.extend(entries)
        win.run_remaining_schedule_now()
        self.assertEqual((ran, win.watch_queue.enabled, win._paused_session), ([{'name': '乙橋'}, {'name': '丙橋'}], True, None))

    def test_scan_remaining_now_after_stop(self):
        """按過「停止」、只剩監看中的橋：按「立即掃描剩餘排程」要照常掃描。"""
        win, ran = self.win, []
        win.watch_queue.add_items([{'name': '乙橋', 'inventory_id': '1'}])
        win.stop_requested = True
        win.run_watch_pass = lambda force_immediate=False: ran.append(force_immediate)
        win.run_remaining_schedule_now()
        self.assertEqual(ran, [True])

        win.schedules = [{'at': None, 'names': ['丙橋']}]               # 掃排程時才按停止：監看就不接著跑
        win.run_batch = lambda *_a, **_k: setattr(win, 'stop_requested', True)
        win.update_schedule_label = lambda: None
        win.run_remaining_schedule_now()
        self.assertEqual(ran, [True])

    def test_watch_interrupted_is_scanned_again(self):
        """監看掃到一半停止或登入逾時：放回等待，不會一直停在「掃描中」。"""
        def expired(*_a, **_k):
            raise SessionExpiredError('登出')

        def stopped(*_a, **_k):
            self.win.stop_requested = True
            return False
        for pipeline in (expired, stopped):
            self.win.watch_queue.clear()
            self.watch(pipeline)
            self.assertEqual(len(self.win.watch_queue.pending_items()), 1)
            self.still_open()

    def test_bridges_go_to_the_list_they_were_picked_from(self):
        """選橋後改用別份總表：掃描檔仍存到選橋時的那一份；開著的橋不受影響。"""
        seen = []
        self.watch(lambda *_a, **_k: seen.append(self.win.list_book()) or True, book='115年度測試總表')
        self.win.process_bridge = lambda _b, show, sheet, book: seen.append((self.win.list_book(), sheet, book)) or 'scanned'
        self.win.run_batch_entries([{'name': '乙橋', 'inventory_id': '2', 'sheet': '02.乙鄉', 'book': '115年度測試總表'}], unattended=True)
        self.assertEqual(seen, ['115年度測試總表', ('115年度測試總表', '02.乙鄉', '115年度測試總表')])
        self.still_open()

    def test_prescan_uses_its_own_township(self):
        """先掃前期：存到這座橋的鄉鎮，不是目前開著的那座。"""
        win, seen = self.win, []
        win.watch_queue.items.append(WatchItem('乙橋', '2', '02.乙鄉', book='115年度測試總表'))
        win.find_bridge = lambda *a, **k: bridge()
        win.prescan_prior = lambda _b: seen.append((win.list_sheet, win.list_book())) or '完成'
        win.prescan_priors(['2'])
        self.assertEqual(seen, [('02.乙鄉', '115年度測試總表')])
        self.still_open()


if __name__ == '__main__':
    unittest.main()
