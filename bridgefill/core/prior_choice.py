"""指定前期：哪座橋的前期要用哪一年（或哪一天）的檢測，不用程式自動判斷的最新一期。

存在 user_data\\schedule\\指定前期.json：{作業年度: {二代系統ID: '2025' 或 '2025-05-06'}}。
依作業年度而不是總表名稱存放：總表上傳成 Google 試算表、改了名稱仍然有效。"""
from __future__ import annotations

import json
from pathlib import Path

from .errors import FILE_ERRORS
from .storage import atomic_write_json

FILE = '指定前期.json'


def _all(folder) -> dict:
    try:
        data = json.loads((Path(folder) / FILE).read_text(encoding='utf-8'))
    except FILE_ERRORS:
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def load(folder, year) -> dict:
    return _all(folder).get(str(year)) or {}


def save(folder, year, rules, idents):
    """rules：{ID: 年或日期}；idents：這次處理的全部橋，沒有在 rules 裡的改回自動，其他橋的指定不動。"""
    data = _all(folder)
    kept = {k: v for k, v in (data.get(str(year)) or {}).items() if k not in {str(i) for i in idents}}
    data[str(year)] = {**kept, **{str(k): str(v) for k, v in rules.items() if v}}
    Path(folder).mkdir(parents=True, exist_ok=True)
    atomic_write_json(Path(folder) / FILE, data, ensure_ascii=False, indent=1)


def pick(history, rule, before=''):
    """歷史紀錄中符合指定年或日期、而且早於 before 的最新一筆；沒有回傳 None。"""
    found = [r for r in history if r.date.startswith(str(rule)) and (not before or r.date < before)]
    return max(found, key=lambda r: r.date) if found else None


def chosen(folder, year, inventory, history, before=''):
    """這座橋指定的前期紀錄；沒有指定回傳 None，指定的那一期不存在丟出 ValueError（不可以默默改用別期）。"""
    rule = load(folder, year).get(str(inventory))
    if not rule:
        return None
    record = pick(history, rule, before)
    if record is None:
        raise ValueError(f'指定的前期（{rule}）沒有檢測紀錄，請在「建立新年度總表」第4步改選')
    return record
