"""依派工分欄的工作月報（臺中）：各次派工的進度，以及「定期檢測／內業系統資料整理」的逐日文字。

profile['dispatch'] = {'2': {'mode': 'count', 'start': '115.2.13', 'end': '', 'total': 0, 'field': 70, 'title': '二派工作進度', 'word': '第二次派工'}}：
鍵是固定編號（年度報表的欄位 p2），排列順序就是欄位順序。
依完成座數：進度＝（外業座數 × 外業占比＋內業座數 × 其餘占比）÷ 應檢座數；手動：填一次之後沿用到下次修改。"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date

from .monthly_profile import parse_day

DIGITS = '一二三四五六七八九'
BY_COUNT, BY_HAND = 'count', 'manual'
LAYOUT = 'dispatch'
TITLE_END = '派工作進度'


def by_dispatch(profile: dict) -> bool:
    return profile.get('layout') == LAYOUT


def is_progress(name: str) -> bool:
    return bool(re.fullmatch(r'p\d+', name))


def numeral(number: int) -> str:
    """1～99 → 一、十二、二十。"""
    tens, ones = divmod(number, 10)
    return (('' if tens == 1 else DIGITS[tens - 1]) + '十' if tens else '') + (DIGITS[ones - 1] if ones else '')


NUMBERS = {numeral(n): n for n in range(1, 100)}


def default_title(number: int) -> str:
    return f'{numeral(number)}{TITLE_END}'


def default_word(number: int) -> str:
    return f'第{numeral(number)}次派工'


def title(profile: dict, name: str) -> str:
    """欄位 → 表頭：p2 → 二派工作進度（可在合約設定改）。"""
    plan = (profile.get('dispatch') or {}).get(name[1:]) or {}
    return str(plan.get('title') or default_title(int(name[1:])))


def word(profile: dict, name: str) -> str:
    """工作項目的寫法：第二次派工。"""
    plan = (profile.get('dispatch') or {}).get(name[1:]) or {}
    return str(plan.get('word') or default_word(int(name[1:])))


def plans(profile: dict) -> dict[str, dict]:
    """設定裡的派工，依欄位順序。鍵是固定編號，插入或改名時已填的進度仍跟著原本的派工；沒有標題的是 9.12 以前的設定，依編號排。"""
    saved = {str(k): v for k, v in (profile.get('dispatch') or {}).items() if re.fullmatch(r'[1-9]\d?', str(k)) and isinstance(v, dict)}
    if not any(plan.get('title') for plan in saved.values()):
        saved = dict(sorted(saved.items(), key=lambda pair: int(pair[0])))
    return saved


def used(profile: dict) -> dict[str, dict]:
    """有設定的派工：{欄位: 設定}，依欄位順序。"""
    return {f'p{k}': v for k, v in plans(profile).items() if v.get('mode') in (BY_COUNT, BY_HAND)} if by_dispatch(profile) else {}


def next_number(titles, after: str = '') -> int:
    """新派工預設第幾次：接在 after（沒有時接在最後）之後、還沒用過的次數。"""
    taken = {NUMBERS.get(str(t).removesuffix(TITLE_END)) for t in titles}
    number = (NUMBERS.get(after.removesuffix(TITLE_END)) or max((n for n in taken if n), default=0)) + 1
    while number in taken:
        number += 1
    return min(number, 99)


def free_id(taken, wanted: int = 0) -> str:
    """沒用過的固定編號。"""
    return str(wanted) if wanted and str(wanted) not in taken else next(str(n) for n in range(1, 100) if str(n) not in taken)


def add(profile: dict, new_title: str, after: str = '', **plan) -> str:
    """加入一次派工（after：接在哪個欄位後面，空白放最後），回傳欄位名稱。"""
    saved = {k: {**v, 'title': title(profile, f'p{k}'), 'word': word(profile, f'p{k}')} for k, v in plans(profile).items()}
    number = NUMBERS.get(new_title.removesuffix(TITLE_END), 0) if new_title.endswith(TITLE_END) else 0
    slot = free_id(saved, number)
    entry = {'mode': BY_HAND, 'start': '', 'end': '', 'total': 0, 'field': 70, **plan, 'title': new_title,
             'word': default_word(number) if number else new_title}
    if after == 'first' or after[1:] in saved:
        place = 0 if after == 'first' else list(saved).index(after[1:]) + 1
        rows = list(saved.items())
        saved = dict([*rows[:place], (slot, entry), *rows[place:]])
    else:
        saved[slot] = entry
    profile['dispatch'] = saved
    return f'p{slot}'


def rename(profile: dict, name: str, new_title: str):
    profile['dispatch'] = {k: {**v, 'title': new_title if f'p{k}' == name else title(profile, f'p{k}'), 'word': word(profile, f'p{k}')}
                           for k, v in plans(profile).items()}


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
        self.words = {name: word(profile, name) for name in self.plans}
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
        head, lines = self.words[name], []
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
