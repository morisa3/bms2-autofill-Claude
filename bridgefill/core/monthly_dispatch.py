"""依派工分欄的工作月報（臺中）：各次派工的進度，以及「定期檢測／內業系統資料整理」的逐日文字。

profile['dispatch'] = {'2': {'mode': 'count', 'start': '115.2.13', 'end': '', 'total': 0, 'field': 70}}，鍵是第幾次派工。
依完成座數：進度＝（外業座數 × 外業占比＋內業座數 × 其餘占比）÷ 應檢座數；手動：填一次之後沿用到下次修改。"""
from __future__ import annotations

from collections import Counter
from datetime import date

from .monthly_profile import parse_day

SLOTS = 10
NUMERALS = '一二三四五六七八九十'
BY_COUNT, BY_HAND = 'count', 'manual'
LAYOUT = 'dispatch'
FIELDS = tuple(f'p{n}' for n in range(1, SLOTS + 1))


def by_dispatch(profile: dict) -> bool:
    return profile.get('layout') == LAYOUT


def title(name: str) -> str:
    """欄位 → 表頭：p2 → 二派工作進度。"""
    return f'{NUMERALS[int(name[1:]) - 1]}派工作進度'


def used(profile: dict) -> dict[str, dict]:
    """有設定的派工：{欄位: 設定}，依次序。"""
    if not by_dispatch(profile):
        return {}
    saved = profile.get('dispatch') or {}
    return {f'p{n}': saved[str(n)] for n in range(1, SLOTS + 1)
            if isinstance(saved.get(str(n)), dict) and saved[str(n)].get('mode') in (BY_COUNT, BY_HAND)}


def in_month(profile: dict, last: date) -> list[str]:
    """這個月要列出的派工：開始日在月底以前（沒填開始日的都列）。"""
    return [name for name, plan in used(profile).items() if (parse_day(plan.get('start')) or last) <= last]


def _covers(plan: dict, day: date) -> bool:
    start, end = parse_day(plan.get('start')), parse_day(plan.get('end'))
    return (start is None or day >= start) and (end is None or day <= end)


class Tracker:
    """逐日累計各次派工的外業、內業座數。"""

    def __init__(self, profile: dict, towns: dict[str, int], total: int):
        self.plans, self.towns, self.same = used(profile), towns, bool(profile.get('indoor_same'))
        self.totals = {name: int(plan.get('total') or 0) or total for name, plan in self.plans.items()}
        self.field = {name: Counter() for name in self.plans}
        self.indoor = {name: Counter() for name in self.plans}
        self.level = dict.fromkeys(self.plans, 0.0)         # 手動填的進度

    def _owner(self, day: date) -> str:
        """這一天的檢測屬於哪一次派工（依完成座數、期間涵蓋這一天的第一個）。"""
        return next((n for n, plan in self.plans.items() if plan['mode'] == BY_COUNT and _covers(plan, day)), '')

    def step(self, day: date, inspected: list[str], filled: list[str]) -> list[str]:
        """記入一天，回傳當天的工作項目。"""
        name = self._owner(day)
        if not name:
            return []
        if self.same:
            filled = inspected
        self.field[name].update(inspected)
        self.indoor[name].update(filled)
        head, lines = f'第{NUMERALS[int(name[1:]) - 1]}次派工', []
        for town in dict.fromkeys([*inspected, *filled]):
            planned = f'{self.towns[town]}座橋梁，' if self.towns.get(town) else ''
            if town in inspected:
                lines.append(f'{head}定期檢測:{town}{planned}已檢測{self.field[name][town]}座。')
            if town in filled:
                lines.append(f'{head}內業系統資料整理:{town}{planned}已整理{self.indoor[name][town]}座。')
        return lines

    def values(self) -> dict[str, float]:
        found = {}
        for name, plan in self.plans.items():
            if plan['mode'] == BY_HAND:
                found[name] = self.level[name]
                continue
            share = float(plan.get('field', 70)) / 100
            done = self.field[name].total() * share + self.indoor[name].total() * (1 - share)
            found[name] = round(min(1.0, done / self.totals[name]), 6) if self.totals[name] else 0.0
        return found

    def settle(self, value: dict):
        """手動的派工：這一天採用的進度沿用到後面。"""
        for name in self.level:
            if self.plans[name]['mode'] == BY_HAND and isinstance(value.get(name), (int, float)):
                self.level[name] = float(value[name])


def number_lines(lines: list[str]) -> str:
    return '\n'.join(f'{i}.{line}' for i, line in enumerate(lines, 1))
