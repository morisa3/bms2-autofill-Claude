"""背景更新本期資料：依總表「系統填寫完成」日期挑出本機掃描已過時的橋，並記住已更新過的（不重複下載）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .errors import FILE_ERRORS
from .fill_done import _safe
from .storage import atomic_write_json

SUFFIX = '-背景更新.json'


def state_path(folder, book) -> Path:
    return Path(folder) / f'{_safe(book)}{SUFFIX}'


def load_state(folder, book) -> dict:
    """{二代系統ID: 已更新到哪一個系統填寫完成日期}"""
    try:
        data = json.loads(state_path(folder, book).read_text(encoding='utf-8'))
    except FILE_ERRORS:
        return {}
    return data if isinstance(data, dict) else {}


def remember(folder, book, inventory, done):
    remember_all(folder, book, {str(inventory): done})


def remember_all(folder, book, found):
    state = {**load_state(folder, book), **found}
    atomic_write_json(state_path(folder, book), state, ensure_ascii=False, indent=1)


def due_items(items, state, this_period, limit_book='') -> list[dict]:
    """需要重新下載的紀錄（最近填寫完成的排前面）：
    總表有系統填寫完成日期、屬於本期、有本機掃描檔，且掃描檔的存檔日不晚於填寫完成日，也還沒為這個日期更新過。
    同一天掃描又填寫完成時分不出先後，所以也更新一次。人工填寫沒有日期，不處理。"""
    latest, out = {}, []
    for item in items:
        ident = str(item.get('inventory_id') or item.get('list_id') or '').strip()
        if item.get('unscanned') or item.get('exempt') or not ident or not item.get('path'):
            continue
        if limit_book and item.get('book') != limit_book:
            continue
        if ident not in latest or str(item.get('date') or '') > str(latest[ident].get('date') or ''):
            latest[ident] = item                               # 同一座橋有多筆本期：只看最新一期
    for ident, item in latest.items():
        done = str(item.get('fill_done') or '')[:10]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', done) or not this_period(item.get('date')) or state.get(ident, '') >= done:
            continue
        try:
            saved = datetime.fromtimestamp(Path(item['path']).stat().st_mtime).strftime('%Y-%m-%d')
        except OSError:
            continue
        if saved <= done:
            out.append(dict(item, fill_done=done, inventory_id=ident))
    return sorted(out, key=lambda i: i['fill_done'], reverse=True)
