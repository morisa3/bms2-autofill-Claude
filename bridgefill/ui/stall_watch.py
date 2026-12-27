"""畫面停住時記下停在哪一段程式（只寫進每日紀錄檔，不跳訊息），供查「無回應」的原因（獨立元件，不是 Mixin）。"""
from __future__ import annotations

import os
import sys
import threading
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, QTimer

STEP, LIMIT = 0.5, 6            # 每 0.5 秒看一次；連續 6 次（約 3 秒）沒有動靜就記錄


class StallWatch(QObject):
    def __init__(self, window, write):
        super().__init__(window)
        self.write, self._beat, self._seen, self._stop = write, 0, [], threading.Event()
        self.timer = QTimer(self)
        self.timer.setInterval(int(STEP * 1000))
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self.destroyed.connect(self._stop.set)
        threading.Thread(target=self._run, args=(threading.get_ident(),), daemon=True).start()

    def close(self):
        self.timer.stop()
        self._stop.set()

    def _tick(self):
        self._beat += 1
        while self._seen:                              # 恢復後才寫：由主執行緒寫檔
            count, where = self._seen.pop(0)
            self.write(f'{datetime.now():%H:%M:%S} 畫面停住約 {count * STEP:.0f} 秒，位置：{where}')

    def _run(self, main):
        last, still, where = -1, 0, ''
        while not self._stop.wait(STEP):               # 數次數而不看時鐘：電腦睡眠不會誤記
            beat = self._beat
            if beat != last:
                if still >= LIMIT:
                    self._seen.append((still, where))
                last, still = beat, 0
                continue
            still += 1
            if still == LIMIT:
                where = where_is(sys._current_frames().get(main))


def where_is(frame) -> str:
    """目前執行位置：最內層的 6 個函式（檔名:行號 函式），不含任何資料內容。"""
    if frame is None:
        return '不明'
    stack = traceback.extract_stack(frame)[-6:]
    return ' ← '.join(f'{os.path.basename(f.filename)}:{f.lineno} {f.name}' for f in reversed(stack))
