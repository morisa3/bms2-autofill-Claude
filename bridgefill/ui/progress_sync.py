"""歷史紀錄的「進度同步」：在背景讀一次總表，只更新歷史紀錄用的索引（填寫完成日期、序號、底色、各鄉鎮座數）。

不查詢 BMS2 網站、不寫入總表，也不重算「工作進度」的圖表，所以比工作進度的「檢測進度計算」快，讀取時也不擋畫面。"""
from __future__ import annotations

import json
from datetime import datetime

from PySide6.QtCore import QObject

from ..core import fill_done, progress_tracker
from ..core.errors import FILE_ERRORS
from ..core.google_sync import GoogleSheetClient, GoogleSyncError, write_seq
from ..core.list_loader import load_list_bridges
from .auto_refresh_mixin import _stamp
from .ui_constants import start_bg


class ProgressSync(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.running = window, False

    def source(self, book):
        """要讀的總表 → (名稱, 讀取參數, 網址)；歷史紀錄正在看的那一份優先，沒有連線時用目前的總表。沒有設定回傳 None。"""
        win = self.win
        profiles = win.google_profiles()
        name = book if book in profiles else win.google_active() if win.list_is_google() else ''
        if book not in profiles and not win.list_is_google():
            path = win.list_path()
            return (path.stem, {'local_path': path}, '') if path and path.is_file() else None
        profile = profiles.get(name) or {}
        url = (profile.get('url') or '').strip()
        return (name, {'google_client': GoogleSheetClient(url, (profile.get('token') or '').strip())}, url) if url else None

    def run(self, book, finish, retry=True):
        """finish(訊息, 是否成功)：完成後呼叫一次。"""
        if self.running:
            finish('正在同步，請稍候', False)
            return
        found = self.source(book)
        if found is None:
            finish('還沒有設定總表，請到「其他功能 → 設定與管理 → 同步設定」設定', False)
            return
        name, where, url = found
        folder = self.win._active_schedule_dir()
        before = (_stamp(fill_done.index_path(folder, name)), write_seq(url) if url else 0)
        self.running = True

        def work():
            bridges = load_list_bridges(**where).get('bridges') or []
            index = fill_done.build_index(bridges, progress_tracker.load_schedule_cache(folder, name))
            return bool(bridges), json.loads(json.dumps(index, ensure_ascii=False))

        def done(result):
            self.running = False
            ok, index = result
            if not ok:
                finish(f'「{name}」沒有讀到橋梁資料，保留原本的內容', False)
                return
            if (_stamp(fill_done.index_path(folder, name)), write_seq(url) if url else 0) != before:
                if retry:                              # 讀取途中程式寫入過總表：讀到的可能是舊的，重讀一次
                    self.run(book, finish, retry=False)
                else:
                    finish('同步途中總表又有更新，請再按一次', False)
                return
            if index != fill_done.load_index(folder, name):
                fill_done.write_index(folder, name, index)
            filled = len(index['by_name'])
            self.win.log(f'進度同步：已讀取總表「{name}」，已填寫 {filled} 座')
            self.win.refresh_history_view()
            finish(f'✓ {datetime.now():%H:%M} 已同步「{name}」', True)

        def failed(error):
            self.running = False
            if not isinstance(error, (GoogleSyncError, *FILE_ERRORS)):
                raise error
            self.win.log(f'進度同步失敗（{name}）：{error}')
            finish(f'⚠ 同步失敗：{error}', False)
        start_bg(self, work, done, failed)
