"""檢測模式／完整功能、完整功能的背景更新本期資料、歷史紀錄的總表按鈕。"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QDialog, QLabel

import test_main_window as base
from bridgefill.core import fill_done, refresh_due
from bridgefill.ui.background_rescan import ON_KEY

BOOK = '115年度測試'
TODAY = datetime.now().strftime('%Y-%m-%d')


class DueTests(unittest.TestCase):
    def test_which_bridges_are_due(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            def item(ident, saved, done, date='2026-05-01', **more):
                path = Path(folder) / f'{ident}-{date}.json'
                path.write_text('{}', encoding='utf-8')
                stamp = datetime.fromisoformat(saved + 'T10:00').timestamp()
                os.utime(path, (stamp, stamp))
                return dict({'inventory_id': ident, 'bridge': f'{ident}橋', 'date': date, 'path': str(path), 'fill_done': done,
                             'book': BOOK}, **more)
            rows = [item('1', '2026-06-01', '2026-06-10'), item('2', '2026-06-10', '2026-06-10'), item('3', '2026-06-11', '2026-06-10'),
                    item('4', '2026-06-01', fill_done.MANUAL), item('5', '2026-06-01', ''), item('6', '2026-06-01', '2026-06-20', exempt='已拆除'),
                    item('7', '2026-06-01', '2026-06-20', date='2025-05-01'), item('8', '2026-06-01', '2026-06-20'),
                    item('9', '2026-06-01', '2026-06-20', book='其他總表'), item('10', '2026-06-01', '2026-06-20', unscanned=True),
                    item('', '2026-06-01', '2026-06-12', list_id='11')]
            due = refresh_due.due_items(rows, {'8': '2026-06-20'}, lambda d: d >= '2026', BOOK)
            self.assertEqual([i['inventory_id'] for i in due], ['11', '1', '2'])        # 同一天分不出先後：也更新一次
            due = refresh_due.due_items(rows[7:8], {'8': '2026-06-19'}, lambda d: True)  # 填寫完成日期又往後：再更新
            self.assertEqual(len(due), 1)


class WindowTests(unittest.TestCase):
    setUpClass = classmethod(base.MainWindowTests.setUpClass.__func__)
    tearDownClass = classmethod(base.MainWindowTests.tearDownClass.__func__)
    wait = base.MainWindowTests.wait
    open_window = base.MainWindowTests.open_window
    rules_copy = base.MainWindowTests.rules_copy
    close = base.MainWindowTests.close

    def test_inspector_mode_hides_lead_pages(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            role, switch = window.work_role, window.mode_switch
            self.assertEqual(switch.visible_labels(), ('資料下載', '填報作業', '並排檢核', '照片核對'))   # 沒選過：檢測模式
            self.assertEqual(role.button.text(), '完整功能')                        # 寫的是按下去會換成哪一種
            self.assertIn('目前是檢測模式', role.button.toolTip())
            window.set_workspace_mode(5)
            self.assertEqual(switch.current_index(), 0)
            window.remember_setting('work_role', 'lead')
            role.apply()
            self.assertEqual(len(switch.visible_labels()), 6)
            self.assertFalse(window.background.enabled())
            window.set_workspace_mode(5)
            role.choose('inspector')
            self.assertEqual(switch.visible_labels(), ('資料下載', '填報作業', '並排檢核', '照片核對'))
            self.assertEqual(switch.current_index(), 0)
            window.set_workspace_mode(2)                                      # 其他入口也不會進到隱藏的頁面
            self.assertEqual(switch.current_index(), 0)
            window.set_workspace_mode(4)
            self.assertEqual(switch.current_index(), 4)
            self.assertFalse(role.background.isEnabled())
            role.choose('lead')
            self.assertEqual(len(switch.visible_labels()), 6)
            self.assertTrue(window.background.enabled() and role.background.isChecked())   # 第一次選完整功能：一併開啟
            role.background.trigger()
            self.assertFalse(window.background.enabled())
            role.choose('lead')                                               # 自己關掉的不再自動打開
            self.assertFalse(window.background.enabled())
            role.button.click()
            self.assertEqual((role.button.text(), len(switch.visible_labels()), window.layout_ratios()['work_role']), ('完整功能', 4, 'inspector'))
            role.button.click()
            self.assertEqual((role.button.text(), len(switch.visible_labels()), window.layout_ratios()['work_role']), ('檢測模式', 6, 'lead'))
            self.assertIn('公路橋梁填報助手', [x.text() for x in window.findChildren(QLabel)])
            self.close(window)

    def test_history_panel_tools(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            called = []
            window.progress_sync.source = lambda book: called.append('sync')          # 沒有設定總表
            window.open_bridge_list_target = lambda: called.append('open')
            window.list_is_google = lambda: False
            panel = window.open_history()
            panel.list_tools['sync'].click()
            self.assertIn('還沒有設定總表', panel.list_tools['note'].text())
            self.assertEqual((panel.list_tools['sync'].text(), panel.list_tools['sync'].isEnabled()), ('進度同步', True))
            panel.list_tools['open'].click()
            with mock.patch.object(QDialog, 'exec', lambda d: called.append(d.windowTitle())):
                panel.list_tools['colors'].click()
            self.assertEqual(called, ['sync', 'open', '詳細規則與顏色說明'])
            self.assertLess(panel.list_tools['colors'].geometry().bottom(), panel.search.geometry().top())
            self.assertGreater(panel.list_tools['sync'].geometry().top(), panel.table.geometry().bottom())
            panel.close()
            self.close(window)

    def scanned(self, folder):
        """掃描好一座橋後關掉它（回到沒有開橋的狀態），並讓總表寫著今天填寫完成。"""
        window = self.open_window(folder)
        window.this_year = lambda: '2026'
        window.schedule_dir = Path(folder) / 'schedule'
        window._active_book_name = window.list_book_name = lambda: BOOK
        window.process_bridge(window.bridges_for('測試橋')[0], show=False)
        path = base.current_scan(folder)
        scan = json.loads(path.read_text(encoding='utf-8'))
        full = refresh_due_count(scan)
        next(r for r in scan['rows'] if r['defects'])['defects'] = []          # 掃描後檢測員又在網站補了缺失
        scan['header'].update({'總表名稱': BOOK, '總表鄉鎮': '01.測試鄉'})
        path.write_text(json.dumps(scan, ensure_ascii=False), encoding='utf-8')
        index = {'by_id': {'8': TODAY}, 'by_name': {}}
        fill_done.write_index(window._active_schedule_dir(), BOOK, index)
        window.remember_setting('work_role', 'lead')                            # 背景更新只有完整功能才有
        window.remember_setting(ON_KEY, True)
        return window, path, full

    def run_tick(self, window):
        with mock.patch('bridgefill.ui.background_rescan.QThread.currentThread') as thread:
            thread.return_value.loopLevel.return_value = 1                   # 測試的 wait 本身就是一層事件迴圈
            window.background.tick()

    def test_background_refresh_replaces_only_the_scan(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window, path, full = self.scanned(folder)
            before = {p for p in Path(folder).rglob('*.json')}
            window.inventory = '8'                                            # 正開著這座橋：先跳過
            stamp = path.stat().st_mtime_ns
            self.run_tick(window)
            self.assertEqual(path.stat().st_mtime_ns, stamp)
            self.assertEqual(len(window.background.queue), 1)
            window.inventory, window.background._wait_until = '', None
            url = window.view.url().toString()
            base.MockSite.requests.clear()
            self.run_tick(window)
            scan = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(refresh_due_count(scan), full)                   # 補回網站上的缺失
            self.assertEqual((scan['header']['總表名稱'], scan['header']['總表鄉鎮']), (BOOK, '01.測試鄉'))
            self.assertEqual(window.view.url().toString(), url)               # 畫面上的網站不動
            self.assertFalse(window.busy or window.background.running or window.background.queue)
            after = {p for p in Path(folder).rglob('*.json')                  # profile：內嵌瀏覽器自己的設定檔，何時寫入不一定
                     if 'profile' not in p.relative_to(folder).parts} - before
            self.assertTrue(all('背景更新' in p.name or 'layout' in p.name for p in after), after)
            self.assertFalse([p for p in base.MockSite.requests if 'delete' in p or 'update' in p])
            window.background._stamp = None                                   # 同一個填寫完成日期不重複下載
            self.run_tick(window)
            self.assertFalse(window.background.queue)
            self.assertTrue(any('背景更新本期資料：測試橋 2026-11-05 已更新' in x for x in window.output.toPlainText().splitlines()))
            self.close(window)

    def test_user_work_interrupts_background(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window, path, _full = self.scanned(folder)
            stamp, seen = path.stat().st_mtime_ns, []

            def user_starts():
                seen.append(window.background.running)
                window.set_busy(True)
                window.set_busy(False)
            original = base.screen.PageFetcher.load

            def load(fetcher, url):
                if fetcher is window.background.fetcher and len(seen) == 0 and 'der_content' in url:
                    base.QTimer.singleShot(0, window, user_starts)
                return original(fetcher, url)
            with mock.patch.object(base.screen.PageFetcher, 'load', load):
                self.run_tick(window)
            self.assertEqual(seen, ['測試橋'])
            self.assertEqual(path.stat().st_mtime_ns, stamp)                  # 沒讀完：不動原本的檔案
            self.assertEqual([i['bridge'] for i in window.background.queue], ['測試橋'])
            self.assertFalse(window.background.running or window.background.fails)
            self.run_tick(window)                                             # 作業結束後從頭再讀
            self.assertNotEqual(path.stat().st_mtime_ns, stamp)
            self.close(window)

    def test_expired_login_waits(self):
        from bridgefill.ui.fetcher import SessionExpiredError
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window, _path, _full = self.scanned(folder)
            tried = []

            def expired(_item):
                tried.append(1)
                raise SessionExpiredError('登入逾時')
            window.background._refresh = expired
            self.run_tick(window)
            self.run_tick(window)                                             # 等待期間不再嘗試
            self.assertEqual((len(tried), len(window.background.queue)), (1, 1))
            window.background._wait_until = datetime.now() - timedelta(seconds=1)
            self.run_tick(window)
            self.assertEqual(len(tried), 2)
            self.close(window)


def refresh_due_count(scan):
    from bridgefill.ui.background_rescan import defect_count
    return defect_count(scan)


if __name__ == '__main__':
    unittest.main()
