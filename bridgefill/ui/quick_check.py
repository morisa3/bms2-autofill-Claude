"""歷史紀錄的「快速檢查」：每座橋只讀歷史頁與本期主頁面，先找出意見空白、構件漏檢的橋（獨立元件，不是 Mixin）。

- 只讀取網站，用自己的隱藏頁面，可以一邊核對其他橋；開始掃描、送出等作業時自動讓出，做完再接著檢查。
- 不產生掃描檔；結果另存一份，隨時可以停止，下次從沒檢查過的橋接著做。
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from ..core import quick_store
from ..core.errors import FILE_ERRORS
from ..site.pages import parse_history, parse_inspection
from ..site.scan import history_url, is_uninspected
from . import theme
from .fetcher import FetchError, PageFetcher, SessionExpiredError, StoppedError
from .history_panel import skipped

GAP, WAIT = 50, 1_000                              # 毫秒：兩座之間；使用者正在作業時多久後再看一次
REDRAW = 5                                         # 秒：檢查途中多久更新一次清單
MAX_FAILS = 5                                      # 連續失敗幾座就停（多半是登入的帳號看不到這個縣市）


def ident_of(item) -> str:
    return str(item.get('inventory_id') or item.get('list_id') or '').strip()


def targets(items, results, dated=True):
    """要檢查的橋：還沒填寫完成、不是免檢或較早紀錄、有二代系統ID；dated：總表或掃描檔要有本期檢測日期。
    沒檢查過的排前面，其次是最久沒檢查的。回傳 (清單, 沒有檢測日期而略過的座數, 沒有 ID 而略過的座數)。"""
    found, undated, no_id, seen = [], 0, 0, set()
    for item in items:
        if item.get('fill_done') or skipped(item):
            continue
        ident = ident_of(item)
        if not ident:
            no_id += 1
        elif dated and not item.get('date'):
            undated += 1
        elif ident not in seen:
            seen.add(ident)
            found.append(item)
    return sorted(found, key=lambda i: (results.get(ident_of(i)) or {}).get('at', '')), undated, no_id


class QuickCheck(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.fetcher, self.closed = window, None, False
        self.queue, self.total, self.reading = [], 0, False
        self.counts, self.misses, self._drawn = {}, 0, 0.0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._next)

    # ---------------------------------------------------------------- 開始與停止
    def active(self) -> bool:
        return bool(self.queue) or self.reading

    def results(self) -> dict:
        """本期的檢查結果（去年度的不用）。"""
        saved = quick_store.load(self.win._active_schedule_dir())
        return {k: v for k, v in saved.items() if v.get('at') and self.win.is_this_period(v.get('date') or v['at'])}

    def clicked(self):
        """歷史紀錄的按鈕：沒在檢查時開始，檢查中則停止。"""
        if self.active():
            self.stop('已停止')
            return
        panel = self.win._history_panel
        results = self.results()
        shown, undated, no_id = targets(panel.shown, results)
        chosen = targets(panel.selected(), results, dated=False)[0]
        if not shown and not chosen:
            QMessageBox.information(panel, '快速檢查', '目前清單沒有要檢查的橋。\n\n已填寫完成、免檢、沒有二代系統ID 或總表還沒有檢測日期的橋不檢查；'
                                    '選取一座橋後可以單獨檢查。')
            return
        picked = self.ask(panel, shown, chosen, undated, no_id)
        if picked:
            self.start(picked)

    def ask(self, panel, shown, chosen, undated, no_id):
        left = [text for n, text in ((undated, f'{undated} 座還沒有檢測日期'), (no_id, f'{no_id} 座沒有二代系統ID')) if n]
        box = QMessageBox(QMessageBox.Icon.Question, '快速檢查',
                          '每座橋只讀歷史頁與本期主頁面，找出檢測員意見空白、只有淨高，或構件漏檢的橋。\n'
                          '看不到每筆缺失的欄位有沒有漏填，也不會修改網站。\n\n需要先登入網站；檢查時可以繼續核對其他橋。'
                          + (f"\n\n略過：{'、'.join(left)}。" if left else ''), parent=panel)
        every = box.addButton(f'檢查清單 {len(shown)} 座', QMessageBox.ButtonRole.AcceptRole) if shown else None
        some = box.addButton(f'只檢查選取的 {len(chosen)} 座', QMessageBox.ButtonRole.AcceptRole) if chosen else None
        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(every or some)
        box.exec()
        button = box.clickedButton()
        return shown if every is not None and button is every else chosen if some is not None and button is some else []

    def start(self, items):
        self.queue, self.total, self.closed = list(items), len(items), False
        self.counts, self.misses, self._drawn = {'待補': 0, '都有': 0, '沒有本期': 0, '讀不到': 0}, 0, time.monotonic()
        self.win.log(f'快速檢查：開始（{self.total} 座）')
        self.show_state()
        self.timer.start(GAP)

    def stop(self, why, ok=False):
        self.timer.stop()
        done = sum(self.counts.values())
        self.queue = []
        self.interrupt()
        text = f"快速檢查{why}：{done}／{self.total} 座，" + '、'.join(f'{k} {n}' for k, n in self.counts.items() if n or k == '待補')
        self.win.log(text)
        self.win.refresh_history_view()
        self.show_state(text, ok)

    def interrupt(self):
        """放棄正在讀的這座（還沒存，之後重讀），立刻讓出網站。"""
        if self.reading and self.fetcher is not None:
            self.fetcher.stopping = True
            for loop in list(self.fetcher._active_loops):
                loop.quit()

    def close(self) -> bool:
        """關閉程式前呼叫；還在讀取時先停止並回傳 False，外層停好後再關。"""
        self.closed, self.queue = True, []
        self.timer.stop()
        if self.reading:
            self.interrupt()
            return False
        if self.fetcher is not None:
            self.fetcher.release()
            self.fetcher = None
        return True

    def show_state(self, text='', ok=True):
        panel = getattr(self.win, '_history_panel', None)
        tools = getattr(panel, 'list_tools', None) or {}
        running = f'{self.total - len(self.queue)}／{self.total}'
        if 'check' in tools:
            tools['check'].setText(f'停止檢查（{running}）' if self.active() else '快速檢查…')
        if text and panel is not None and hasattr(panel, 'show_note'):
            panel.show_note(text, ok)
        self.win.statusBar().showMessage(text or f'快速檢查 {running}', 8000)

    # ---------------------------------------------------------------- 檢查一座
    def _next(self):
        if not self.queue or self.reading or self.closed:
            return
        win = self.win
        if win.busy or win.background.running or QApplication.activeModalWidget() is not None or QThread.currentThread().loopLevel() > 1:
            self.timer.start(WAIT)                 # 使用者正在作業：等做完
            return
        item = self.queue[0]
        if self.fetcher is None:
            main = win.fetcher
            self.fetcher = PageFetcher(win.profile, win, delay_ms=main.delay_ms, rewrite=main.rewrite)
            self.fetcher.on_retry = None           # 背景讀取不可以停掉使用者畫面上的網頁
        self.fetcher.stopping, self.reading = False, True
        found = error = None
        try:
            found = self._read(ident_of(item))
        except StoppedError:
            pass                                   # 讓出網站或按了停止
        except SessionExpiredError:
            error = 'login'
        except (FetchError, PermissionError, *FILE_ERRORS) as problem:
            error = str(problem)
        finally:
            self.reading = False
        if self.closed or not self.queue:          # 讀取途中停止或關閉
            return
        if error == 'login':
            self.stop('暫停（網站登入已逾時，登入後再按一次會接著做）')
            return
        if found is None and error is None:
            self.timer.start(WAIT)
            return
        self.queue.pop(0)
        self._keep(item, found, error)
        if self.misses >= MAX_FAILS:
            self.stop(f'停止（連續 {MAX_FAILS} 座讀不到，請確認登入的是這個縣市的帳號）')
        elif not self.queue:
            self.stop('完成', ok=True)
            if self.counts['待補']:
                theme.show_toast(win, f"快速檢查完成：{self.counts['待補']} 座待補，按「待補資料」查看", kind='warn', ms=6000)
        else:
            if time.monotonic() - self._drawn > REDRAW:
                self._drawn = time.monotonic()
                win.refresh_history_view()
            self.show_state()
            self.timer.start(GAP)

    def _keep(self, item, found, error):
        if error:
            self.counts['讀不到'] += 1
            self.misses += 1
            self.win.log(f"快速檢查：{item['bridge']} 讀不到：{error}")
            return
        self.misses = 0
        folder = self.win._active_schedule_dir()
        try:
            quick_store.save(folder, {**quick_store.load(folder), ident_of(item): found})
        except FILE_ERRORS as problem:
            self.win.log(f'快速檢查：結果沒有存成：{problem}')
        gaps = quick_store.gaps_of(found)
        self.counts['沒有本期' if found.get('none') else '待補' if gaps['need'] else '都有'] += 1
        if gaps['need']:
            self.win.log(f"快速檢查：{item['bridge']}：{gaps['text']}")

    def _read(self, ident) -> dict:
        records = parse_history(self.fetcher.get(history_url(ident)))
        if not records:
            raise ValueError('歷史頁沒有檢測紀錄')
        latest = records[0]
        if not self.win.is_this_period(latest.date):
            return quick_store.result_of('')
        if not latest.edit_url:
            raise ValueError(f'最新一期 {latest.date} 沒有「修改」連結')
        page = parse_inspection(self.fetcher.get(latest.edit_url))
        if not page.rows or not page.header.get('檢測日期'):
            raise ValueError('讀到的不是本期主頁面')
        return quick_store.result_of(latest.date, page, sum(1 for r in page.rows if is_uninspected(r)))
