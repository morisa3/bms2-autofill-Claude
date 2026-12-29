"""歷史紀錄「近期檢測」：依本期檢測日期挑出最近的橋，並依日期分組。"""
from __future__ import annotations

import re
from datetime import date, timedelta

LATEST, DAYS_3, DAYS_7 = 'latest', '3', '7'
RANGES = ((LATEST, '最近一個檢測日'), (DAYS_3, '近 3 天'), (DAYS_7, '近 7 天'))
WEEKDAYS = '一二三四五六日'


def day_of(item):
    """一筆紀錄的本期檢測日期；沒有或不是日期＝None。民國年（115/12/28）也認得。"""
    found = re.match(r'\s*(\d{2,4})\D(\d{1,2})\D(\d{1,2})(?!\d)', str(item.get('date') or ''))
    if not found:
        return None
    year, month, day = (int(n) for n in found.groups())
    try:
        return date(year + 1911 if year < 1000 else year, month, day)
    except ValueError:
        return None


def by_day(items):
    """[(日期, [紀錄…])]，新的在前；沒有日期的不列。"""
    groups = {}
    for item in items:
        day = day_of(item)
        if day is not None:
            groups.setdefault(day, []).append(item)
    return sorted(groups.items(), reverse=True)


def pick(items, choice, today=None, counts=lambda item: True):
    """依選擇（RANGES 的代碼，或 'YYYY-MM-DD'）挑出紀錄，格式同 by_day。
    近 N 天含今天；最近一個檢測日不看未來的日期（多半是日期填錯），也不看不算進度的紀錄（counts）。"""
    today = today or date.today()
    groups = by_day(items)
    if choice == LATEST:
        days = [day for day, group in groups if day <= today and any(counts(i) for i in group)][:1]
    elif choice in (DAYS_3, DAYS_7):
        first = today - timedelta(days=int(choice) - 1)
        days = [day for day, _ in groups if first <= day <= today]
    else:
        days = [day for day, _ in groups if day.isoformat() == choice]
    return [(day, group) for day, group in groups if day in days]


def day_text(day):
    return f'{day.isoformat()}（{WEEKDAYS[day.weekday()]}）'
