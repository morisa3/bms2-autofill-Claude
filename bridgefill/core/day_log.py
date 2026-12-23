"""操作紀錄存檔：user_data\\log\\操作紀錄-YYYY-MM-DD.txt，每天一個檔，保留最近 14 天。"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

KEEP_DAYS = 14
PREFIX = '操作紀錄-'


class DayLog:
    """逐行附加；寫不進去（磁碟滿、權限）就略過，不影響操作。"""

    def __init__(self, folder, keep_days: int = KEEP_DAYS):
        self.folder, self.keep_days, self.day = Path(folder), keep_days, None

    def path(self, day=None) -> Path:
        return self.folder / f'{PREFIX}{day or date.today():%Y-%m-%d}.txt'

    def write(self, line: str, now: datetime | None = None):
        today = (now or datetime.now()).date()
        try:
            if today != self.day:                      # 開程式後第一筆、或跨日：清掉過期的檔
                self.folder.mkdir(parents=True, exist_ok=True)
                self.clean(today)
                self.day = today
            with open(self.path(today), 'a', encoding='utf-8') as handle:
                handle.write(str(line).rstrip('\n') + '\n')
        except OSError:
            pass

    def clean(self, today: date) -> int:
        removed, limit = 0, today - timedelta(days=self.keep_days)
        for path in self.folder.glob(f'{PREFIX}*.txt'):
            match = re.fullmatch(re.escape(PREFIX) + r'(\d{4}-\d{2}-\d{2})\.txt', path.name)
            try:
                if match and date.fromisoformat(match[1]) <= limit:
                    path.unlink()
                    removed += 1
            except (OSError, ValueError):
                continue
        return removed
