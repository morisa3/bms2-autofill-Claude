"""自動更新檢測進度：開啟程式時把每一份 Google 總表各讀一次；勾選後每隔一段時間再讀目前這一份。

只讀試算表（與按「檢測進度計算」相同，每份 1 次請求），不查詢 BMS2 網站，也不寫入試算表。
"""
import json
import threading
from datetime import datetime

from PySide6.QtCore import QTimer

from ..core import fill_done, progress_tracker
from ..core.dashboard_metrics import compute_dashboard_metrics
from ..core.errors import FILE_ERRORS
from ..core.google_sync import GoogleSheetClient, GoogleSyncError, write_seq
from ..core.list_loader import load_list_bridges

ON_KEY, MINUTES_KEY = 'auto_progress', 'auto_progress_minutes'
CHOICES, DEFAULT_MINUTES = (5, 10, 15, 20, 30, 60), 20
START_DELAY, POLL, BUSY_RETRY = 3000, 200, 60_000        # 毫秒


def _stamp(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


class AutoRefreshMixin:
    _auto_timer = _auto_poll = _auto_wait = _auto_job = None
    _auto_failed = frozenset()                           # 上次讀取失敗的總表：同一份連續失敗只提醒一次

    def load_auto_refresh(self):
        """帶入上次的勾選與間隔（不連線）。"""
        self._auto_queue, self._auto_failed, self._auto_again = [], set(), set()
        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._auto_tick)
        self._auto_poll = QTimer(self)
        self._auto_poll.setInterval(POLL)
        self._auto_poll.timeout.connect(self._auto_check)
        self._auto_wait = QTimer(self)
        self._auto_wait.setSingleShot(True)
        self._auto_wait.timeout.connect(self._auto_next)
        dash, saved = self.progress_dashboard, self.layout_ratios()
        minutes = saved.get(MINUTES_KEY)
        dash.auto_minutes.setCurrentIndex(CHOICES.index(minutes if minutes in CHOICES else DEFAULT_MINUTES))
        dash.chk_auto_refresh.setChecked(bool(saved.get(ON_KEY)))
        dash.auto_minutes.setEnabled(dash.chk_auto_refresh.isChecked())
        dash.chk_auto_refresh.toggled.connect(self._auto_toggled)
        dash.auto_minutes.currentIndexChanged.connect(self._auto_minutes_changed)

    def start_auto_refresh(self):
        """程式開啟後呼叫一次：所有已設定的 Google 總表各讀一次，並依勾選開始計時。"""
        QTimer.singleShot(START_DELAY, self, lambda: self._auto_add(list(self.google_profiles())))
        self._auto_restart()

    def stop_auto_refresh(self):
        for timer in (self._auto_timer, self._auto_poll, self._auto_wait):
            if timer is not None:
                timer.stop()
        self._auto_queue, self._auto_job = [], None

    def _auto_restart(self):
        self._auto_timer.stop()
        if self.progress_dashboard.chk_auto_refresh.isChecked():
            self._auto_timer.start(self.progress_dashboard.auto_minutes.currentData() * 60_000)

    def _auto_toggled(self, on):
        self.remember_setting(ON_KEY, bool(on))
        self.progress_dashboard.auto_minutes.setEnabled(on)
        self._auto_restart()
        if on:
            self._auto_tick()

    def _auto_minutes_changed(self, _index):
        self.remember_setting(MINUTES_KEY, self.progress_dashboard.auto_minutes.currentData())
        self._auto_restart()

    def _auto_tick(self):
        if self.list_is_google() and self.google_active():
            self._auto_add([self.google_active()])

    def _auto_add(self, names):
        self._auto_queue += [n for n in names if n not in self._auto_queue]
        self._auto_next()

    def _auto_next(self):
        """一次只讀一份；掃描、回填等作業進行中先等，避免讀到寫一半的資料。"""
        if self._auto_job is not None or not self._auto_queue:
            return
        if self.busy:
            self._auto_wait.start(BUSY_RETRY)
            return
        name = self._auto_queue.pop(0)
        profile = self.google_profiles().get(name) or {}
        url = (profile.get('url') or '').strip()
        if not url:
            self._auto_next()
            return
        client, folder = GoogleSheetClient(url, (profile.get('token') or '').strip()), self._active_schedule_dir()
        job = self._auto_job = {'name': name, 'url': url, 'folder': folder, 'done': threading.Event(), 'seq': write_seq(url),
                                'stamp': _stamp(fill_done.index_path(folder, name))}
        schema = self.active_sheet_schema()

        def work():
            try:
                bridges = load_list_bridges(google_client=client).get('bridges') or []
                cache = progress_tracker.load_schedule_cache(folder, name)
                metrics = compute_dashboard_metrics(bridges, cache, schema=schema)
                job['stats'] = self._metrics_to_legacy_stats(metrics, updated_at=datetime.now().strftime('%H:%M'))
                job['index'] = json.loads(json.dumps(fill_done.build_index(bridges, cache), ensure_ascii=False))
                job['ok'] = bool(bridges)
            except (GoogleSyncError, *FILE_ERRORS) as error:
                job['error'] = str(error)
            finally:
                job['done'].set()

        threading.Thread(target=work, daemon=True).start()
        self._auto_poll.start()

    def _auto_check(self):
        job = self._auto_job
        if job is None or not job['done'].is_set():
            return
        self._auto_poll.stop()
        self._auto_job = None
        self._auto_apply(job)
        self._auto_next()

    def _auto_apply(self, job):
        name, dash = job['name'], self.progress_dashboard
        if not job.get('ok'):                            # 讀不到或讀到空的：保留原本資料，不跳視窗
            if name not in self._auto_failed:
                reason = job.get('error') or '沒有讀到橋梁資料'
                self.log(f'自動更新檢測進度失敗（{name}）：{reason}')
                dash.show_scan_feedback(f'⚠ 自動更新檢測進度失敗（{name}）：{reason}', kind='error')
            self._auto_failed.add(name)
            return
        if name in self._auto_failed:
            self._auto_failed.discard(name)
            dash.clear_scan_feedback()
            self.log(f'自動更新檢測進度已恢復（{name}）')
        if _stamp(fill_done.index_path(job['folder'], name)) != job['stamp'] or write_seq(job['url']) != job['seq']:
            if name not in self._auto_again:             # 讀取期間程式寫入過這份總表：讀到的可能是舊的，丟掉重讀一次
                self._auto_again.add(name)
                self._auto_queue.append(name)
            else:
                self._auto_again.discard(name)           # 又遇到寫入：等下一次定時更新
            return
        self._auto_again.discard(name)
        changed = job['index'] != fill_done.load_index(job['folder'], name)
        if changed:
            fill_done.write_index(job['folder'], name, job['index'])
        self.__dict__.setdefault('_cloud_stats_cache', {})[job['url']] = job['stats']
        if self.list_is_google() and name == self.google_active():
            self.list_status.setText(self._format_cloud_status_text(self.google_client()))
            self.render_progress_thermometer(job['stats'], source_label=name)
        panel = getattr(self, '_history_panel', None)
        if changed and panel is not None and panel.isVisible():
            panel.keep_place(self.refresh_history_panel)
