"""確認的新劣化先等 8 秒再寫入 Google 規則表：剛確認就發現打錯時可以直接改，錯的內容不會進規則表（獨立元件，不是 Mixin）。

等待與寫入中的內容同時記在設定檔，8 秒內關閉程式也不會遺失，下次開啟時補寫。"""
from PySide6.QtCore import QTimer

from .ui_constants import start_bg

SETTING = 'rules_waiting'


class RuleWriter:
    SECONDS = 8

    def __init__(self, window):
        self.win = window
        self.waiting, self.writing = [], []     # 每筆：{pair, key, kind: new／expand, row, fresh}
        self.confirmed = []                     # 等待期間確認過的項目：前一筆改掉時，要重新判斷它們需不需要新增規則
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(self.SECONDS * 1000)
        self.timer.timeout.connect(self.flush)

    def resume(self):
        """上次關閉前還沒寫完的：開啟後補寫（規則表已有的，雲端會略過）。"""
        saved = [e for e in self.win.layout_ratios().get(SETTING) or [] if isinstance(e, dict) and e.get('row')]
        for entry in saved:
            key = tuple(entry.get('key') or ())
            self.win._cloud_reported_rules.add(key)
            self.waiting.append({'pair': None, 'key': key, 'kind': entry.get('kind'), 'row': entry['row'], 'fresh': []})
        if saved:
            self.timer.start()

    def _remember(self):
        rows = [{'key': list(e['key']), 'kind': e['kind'], 'row': e['row']} for e in (*self.writing, *self.waiting)]
        if rows != (self.win.layout_ratios().get(SETTING) or []):
            self.win.remember_setting(SETTING, rows)

    def add(self, entries):
        self.waiting += entries
        self._remember()
        self.timer.start()                      # 連續確認時從最後一筆起算，一次寫入

    def is_waiting(self, pair):
        return any(e['pair'] is pair for e in self.waiting)

    def note(self, pairs):
        self.confirmed += [p for p in pairs if not any(p is q for q in self.confirmed)]

    def confirmed_with(self, pairs):
        return [*pairs, *(p for p in self.confirmed if not any(p is q for q in pairs))]

    def withdraw(self, pairs):
        """這幾筆又改過：還沒寫出去的收回，合併在本機的規則也拿掉。回傳有沒有收回。"""
        gone = [e for e in self.waiting if any(e['pair'] is p for p in pairs)]
        if not gone:
            return False
        self.waiting = [e for e in self.waiting if not any(e is g for g in gone)]
        self.win._cloud_reported_rules -= {e['key'] for e in gone}
        fresh = [rule for e in gone for rule in e['fresh']]
        self.win._cloud_rules_cache = [r for r in self.win._cloud_rules_cache or () if not any(r is f for f in fresh)]
        self._remember()
        return True

    def forget(self, pairs):
        """按了復原：收回還沒寫出去的，這幾筆也不再算確認過。"""
        gone = self.withdraw(pairs)
        self.confirmed = [q for q in self.confirmed if not any(q is p for p in pairs)]
        return gone

    def flush(self):
        """寫入等待中的全部內容；結果寫在紀錄與狀態列。"""
        win, entries = self.win, self.waiting
        client = win.rules_cloud_client() if entries else None
        if client is None:                      # 規則表連線被移除：留著，設定好後下次開啟再寫
            return
        self.waiting, self.confirmed = [], []
        self.writing += entries
        new_rows = [e['row'] for e in entries if e['kind'] == 'new']
        more_rows = [e['row'] for e in entries if e['kind'] == 'expand']

        def write():
            if new_rows:
                client.append_rules(new_rows)
            if more_rows:
                client.append_expansions(more_rows)

        def finish():
            self.writing = [e for e in self.writing if not any(e is x for x in entries)]
            self._remember()

        def done(_):
            finish()
            parts = [f'{label} {len(rows)} 條' for label, rows in (('新增規則清單', new_rows), ('既有規則擴建', more_rows)) if rows]
            message = f"☁ 已將確認的新劣化記錄至 Google 規則表（{'、'.join(parts)}；本機 Excel 未更動）"
            win.log(message)
            win.statusBar().showMessage(message, 8000)

        def failed(error):
            finish()
            win._cloud_reported_rules -= {e['key'] for e in entries}     # 沒寫成功：下次確認同樣的劣化再試
            win.log(f'寫入 Google 規則表失敗：{error}')
        start_bg(win, write, done, failed)

    def close(self):
        self.timer.stop()                       # 沒寫完的已記在設定檔，下次開啟補寫
