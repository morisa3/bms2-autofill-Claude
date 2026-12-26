"""layout.json 的讀寫：檔案暫時讀不到（防毒掃描、雲端同步、另一個程式正在讀）時不可當成「沒有設定」，
否則下一次存檔會只剩一個欄位，總表連線與金鑰就不見了。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .storage import atomic_write_json

TRIES, WAIT = 4, 0.1


class SettingsFile:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.good = ''                 # 上一次讀到或寫入的完整內容
        self.blocked = False           # 檔案存在但讀不到，也沒有上一次的內容：這時不可存檔

    def read(self) -> dict:
        self.blocked = False
        for attempt in range(TRIES):
            try:
                text = self.path.read_text(encoding='utf-8')
                settings = json.loads(text)
            except FileNotFoundError:
                return {}
            except (OSError, ValueError) as error:
                if isinstance(error, OSError) and attempt < TRIES - 1:
                    time.sleep(WAIT)
                    continue
                if self.good:
                    return json.loads(self.good)
                self.blocked = isinstance(error, OSError)      # 內容損壞沒得救：當成新的設定
                return {}
            if not isinstance(settings, dict):
                return {}
            self.good = text
            return settings
        return {}

    def write(self, settings: dict):
        """原子寫入；檔案暫時被占用時重試，仍失敗拋出 OSError。"""
        for attempt in range(TRIES):
            try:
                atomic_write_json(self.path, settings, indent=None, ensure_ascii=False)
                break
            except OSError:
                if attempt == TRIES - 1:
                    raise
                time.sleep(WAIT)
        self.good = json.dumps(settings, ensure_ascii=False)
