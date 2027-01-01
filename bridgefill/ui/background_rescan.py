"""完整功能的背景更新：總表出現新的「系統填寫完成」日期時，在背景重新下載那座橋的本期資料（獨立元件，不是 Mixin）。

- 只讀取網站，使用自己的隱藏頁面，不動畫面上的網站，也不鎖住操作按鈕。
- 使用者一開始掃描、回填、下載等作業就立刻讓出，等作業結束再從同一座橋重來。
- 只換掉本期掃描檔；審查、修改、意見與前期都不動。目前開著的橋先跳過。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QMenu, QToolButton

from ..core import refresh_due
from ..core.bridge_files import own_path, scan_inventory
from ..core.errors import FILE_ERRORS
from ..core.scan_index import get_scan_index
from ..core.storage import atomic_write_json
from ..site.pages import parse_history
from ..site.scan import Stopped, history_url, scan_inspection, validate_prior_scan
from .fetcher import FetchError, PageFetcher, SessionExpiredError, StoppedError

ON_KEY = 'background_rescan'
TICK, GAP = 60_000, 5_000                         # 毫秒：平時每分鐘看一次；連續更新時兩座之間的間隔
READ_LIST = timedelta(minutes=20)                 # 工作進度沒有勾「自動更新」時，多久讀一次總表
LOGIN_WAIT = timedelta(minutes=5)
MAX_FAILS = 3
KEEP = ('管理機關', '所在地', '總表鄉鎮', '總表名稱', '首次檢測')     # 掃描結果沒有、要從原本的檔案沿用的表頭
SKIPPED = 'open'


def defect_count(scan):
    return sum(d.get('status') == '缺失' for row in scan.get('rows') or [] for d in row.get('defects') or [])


class BackgroundRescan(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.fetcher = window, None
        self.running, self.paused = '', False      # running：正在更新的橋名
        self.queue, self.fails, self.done = [], {}, 0
        self._stamp, self._wait_until, self._read_at = None, None, None
        self._listed_at = 0.0                      # 排出目前清單的時間
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        self.button = QToolButton()                # 狀態列：平時隱藏
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.button.setAutoRaise(True)
        menu = QMenu(self.button)
        self.pause_action = menu.addAction('暫停', self.toggle_pause)
        menu.addAction('關閉背景更新', lambda: self.set_enabled(False))
        self.button.setMenu(menu)
        self.button.hide()

    # ---------------------------------------------------------------- 開關
    def enabled(self) -> bool:
        return bool(self.win.layout_ratios().get(ON_KEY)) and self.win.work_role.is_lead()

    def set_enabled(self, on):
        self.win.remember_setting(ON_KEY, bool(on))
        self.paused = False
        self.win.log('背景更新本期資料：' + ('已開啟' if on else '已關閉'))
        self.apply()

    def apply(self):
        """開關或使用模式改變後呼叫。"""
        self.win.work_role.sync_menu()
        if self.enabled():
            self._stamp = None
            self.timer.start(GAP)
        else:
            self.timer.stop()
            self.queue = []
            self.interrupt()
        self.show_state()

    def toggle_pause(self):
        self.paused = not self.paused
        if self.paused:
            self.interrupt()
        else:
            self.timer.start(GAP)
        self.show_state()

    def interrupt(self):
        """立刻放棄目前這座橋的讀取（尚未存檔，不影響既有資料），之後再重來。"""
        if not self.running or self.fetcher is None:
            return
        self.fetcher.stopping = True
        for loop in list(self.fetcher._active_loops):
            loop.quit()

    def close(self) -> bool:
        """關閉程式前呼叫；還在讀取時先停止並回傳 False，外層停好後再關。"""
        self.timer.stop()
        if self.running:
            self.interrupt()
            return False
        if self.fetcher is not None:
            self.fetcher.release()
            self.fetcher = None
        return True

    # ---------------------------------------------------------------- 排隊
    def tick(self):
        if not self.enabled() or self.paused or self.running:
            return
        self.timer.start(TICK)
        if self.win.busy or self.win.quick_check.active() or QApplication.activeModalWidget() is not None or QThread.currentThread().loopLevel() > 1:
            return                                 # 使用者正在作業
        self._read_list()
        self._fill_queue()
        self._drop_fresh()
        now = datetime.now()
        if not self.queue or (self._wait_until and now < self._wait_until):
            self.show_state()
            return
        if '/public/public/login' in self.win.view.url().toString():
            self.show_state('等待登入網站')
            return
        self._next()
        if self.enabled() and not self.paused:
            self.timer.start(GAP if self.queue and not self.win.busy else TICK)

    def _where(self):
        return self.win._active_schedule_dir(), self.win._active_book_name()

    def _read_list(self):
        """總表的填寫完成日期由「自動更新檢測進度」讀取；沒有勾選定時更新時，這裡每 20 分鐘請它讀一次。"""
        now = datetime.now()
        if self._read_at is None:
            self._read_at = now                    # 開啟程式時已經讀過一次
        elif now - self._read_at >= READ_LIST:
            self._read_at = now
            if not self.win.progress_dashboard.chk_auto_refresh.isChecked():
                self.win._auto_tick()

    def _fill_queue(self):
        """總表索引有更新（或剛開啟）才重新比對，平時不重讀歷史紀錄。"""
        from ..core import fill_done
        folder, book = self._where()
        try:
            stamp = (book, fill_done.index_path(folder, book).stat().st_mtime_ns)
        except OSError:
            if self._stamp and self._stamp[0] != book:     # 換成還沒讀過的總表：不繼續下載上一份總表的橋
                self.queue, self._stamp = [], None
            return
        if stamp == self._stamp:
            return
        self._stamp, self._listed_at = stamp, datetime.now().timestamp()
        sessions, _current = self.win.history_sessions()
        self.queue = [i for i in refresh_due.due_items(sessions, refresh_due.load_state(folder, book), self.win.is_this_period, book)
                      if self.fails.get(i['inventory_id'], 0) < MAX_FAILS]
        if self.queue:
            self.win.log(f'背景更新本期資料：總表「{book}」有 {len(self.queue)} 座橋在上次掃描後填寫完成，開始在背景重新下載')

    def _drop_fresh(self):
        """排入清單之後，使用者自己又下載過的橋（例如全表掃描）已是最新，不再下載一次。"""
        fresh = []
        for item in self.queue:
            try:
                if Path(item['path']).stat().st_mtime > self._listed_at:
                    fresh.append(item)
            except OSError:
                pass                               # 檔案不在：留在清單，下載時再處理
        if not fresh:
            return
        done = {id(i) for i in fresh}
        self.queue = [i for i in self.queue if id(i) not in done]
        folder, book = self._where()
        try:
            refresh_due.remember_all(folder, book, {str(i['inventory_id']): i['fill_done'] for i in fresh})
        except FILE_ERRORS as error:
            self.win.log(f'背景更新本期資料：更新紀錄沒有存成：{error}')
        self.win.log(f'背景更新本期資料：{len(fresh)} 座剛才已經下載過，不再重複下載')

    def show_state(self, text=''):
        left = len(self.queue)
        self.pause_action.setText('繼續' if self.paused else '暫停')
        if not text:
            text = '已暫停' if self.paused else f'{self.running}（還有 {left} 座）' if self.running else f'等待中（{left} 座）'
        self.button.setText(f'背景更新：{text}')
        self.button.setToolTip('完整功能：總表有新的系統填寫完成日期時，在背景重新下載該橋的本期資料（只讀取網站）')
        self.button.setVisible(self.enabled() and bool(left or self.running))

    # ---------------------------------------------------------------- 更新一座
    def _next(self):
        item = self.queue.pop(0)
        ident, name = str(item['inventory_id']), item['bridge']
        folder, book = self._where()
        self.running = name
        self.show_state()
        if self.fetcher is None:
            main = self.win.fetcher
            self.fetcher = PageFetcher(self.win.profile, self.win, delay_ms=main.delay_ms * 2, rewrite=main.rewrite)
            self.fetcher.on_retry = None           # 背景讀取不可以停掉使用者畫面上的網頁
        self.fetcher.stopping = False
        try:
            result = self._refresh(item)
        except (Stopped, StoppedError):
            self.queue.insert(0, item)
            return
        except SessionExpiredError:
            self.queue.insert(0, item)
            self._wait_until = datetime.now() + LOGIN_WAIT
            self.win.log('背景更新本期資料：網站登入已逾時，重新登入後會自動繼續')
            return
        except (FetchError, PermissionError, *FILE_ERRORS) as error:
            self.fails[ident] = self.fails.get(ident, 0) + 1
            again = self.fails[ident] < MAX_FAILS
            if again:
                self.queue.append(item)
            self._wait_until = datetime.now() + timedelta(minutes=1)
            self.win.log(f'背景更新本期資料：{name} 沒有完成：{error}' + ('，稍後再試' if again else '，這次開啟程式期間不再嘗試'))
            return
        finally:
            self.running = ''
            self.show_state()
        self._wait_until = None
        if result == SKIPPED:
            self.queue.append(item)
            self._wait_until = datetime.now() + timedelta(minutes=1)
            return
        self.fails.pop(ident, None)
        self.done += 1
        try:
            refresh_due.remember(folder, book, ident, item['fill_done'])
        except FILE_ERRORS as error:
            self.win.log(f'背景更新本期資料：更新紀錄沒有存成：{error}')
        self.win.log(f'背景更新本期資料：{name} {result}（還有 {len(self.queue)} 座）')
        self.show_state()
        panel = getattr(self.win, '_history_panel', None)
        if panel is not None and panel.isVisible():
            panel.keep_place(self.win.refresh_history_panel)

    def _is_open(self, item) -> bool:
        return str(getattr(self.win, 'inventory', '') or '') == str(item['inventory_id'])

    def _refresh(self, item) -> str:
        """唯讀重新掃描一座橋的本期並存檔；回傳結果說明，目前開著這座橋時回傳 SKIPPED。"""
        if self._is_open(item):
            return SKIPPED
        path = Path(item['path'])
        old = json.loads(path.read_text(encoding='utf-8'))
        ident = str(item['inventory_id'])
        records = parse_history(self.fetcher.get(history_url(ident)))
        latest = records[0] if records else None
        if latest is None or not self.win.is_this_period(latest.date):
            raise ValueError('網站沒有本期檢測紀錄')
        if not latest.edit_url:
            raise ValueError(f'最新一期 {latest.date} 沒有「修改」連結，無法讀取')
        html = self.fetcher.get(latest.edit_url)
        scan = scan_inspection(html, self.fetcher, stopped=lambda: self.fetcher.stopping).to_dict()
        for key in KEEP:
            if (old.get('header') or {}).get(key) and not scan['header'].get(key):
                scan['header'][key] = old['header'][key]
        ok, reason = validate_prior_scan(scan, expected_inventory_id=ident)
        if not ok:
            raise FetchError(f'{latest.date} 讀取不完整（{reason}）')
        if self._is_open(item):                    # 讀取期間使用者開了這座橋：不換掉正在用的檔案
            return SKIPPED
        before = str((old.get('header') or {}).get('檢測日期') or item.get('date') or '')
        date = str(scan['header'].get('檢測日期') or '')
        if date != before:                         # 網站有更新一期的檢測：另存新檔，舊檔保留
            path = own_path(path.with_name(path.name.replace(before, date, 1) if before and before in path.name
                                           else f"{date}-{item['bridge']}-本期.json"), scan_inventory(scan))
        atomic_write_json(path, scan, indent=2, ensure_ascii=False, default=str)
        win = self.win
        get_scan_index((win.store_dir, win.scan_dir, win.temp_dir)).record_file(path)
        was, now = defect_count(old), defect_count(scan)
        return f'{date} 已更新，缺失 ' + (f'{now} 筆' if was == now else f'{was} → {now} 筆')
