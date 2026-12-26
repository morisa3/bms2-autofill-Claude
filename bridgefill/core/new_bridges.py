"""總表新增橋梁的偵測：比對「這次讀到的總表橋梁」與「以前看過的橋梁」，找出還沒建置基本資料的新橋。

例：原橋改建，在總表加上新橋名與新的二代系統ID。狀態存在 user_data\\schedule\\{總表}-新橋.json（每份總表各一份）：
known 看過的橋、pending 待建置、handled 已建置或使用者選「不是新橋」的。只讀總表索引，不連網。
"""
import json
from datetime import datetime
from pathlib import Path

from .errors import FILE_ERRORS
from .fill_done import _name_key, _safe
from .storage import atomic_write_json

SUFFIX = '-新橋.json'
ADDED, BLANK = '新加入總表', '總表的基本資料是空白'
BLANK_LIMIT, BLANK_RATIO = 20, 0.1      # 空白的橋太多＝整份總表還在建置；全部空白＝總表沒有跨數欄，都不當成新橋


def state_path(folder, book):
    return Path(folder) / f'{_safe(book)}{SUFFIX}'


def load_state(folder, book):
    """沒有檔案或內容損壞 → 空的；檔案暫時讀不到（被占用）拋出 OSError，不可當成第一次使用。"""
    path = state_path(folder, book)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _place(row):
    return _name_key(row.get('sheet'), row.get('name'))


def _key(row):
    return str(row.get('id') or '').strip() or f'?{_place(row)}'


def detect(index, state):
    """回傳 (待建置的橋 [{id, name, sheet, reason}], 新狀態, 這次才發現的橋)。第一次使用只記下現有的橋，不當成新橋。"""
    rows = [r for r in (index or {}).get('bridges') or [] if str(r.get('name') or r.get('id') or '').strip()]
    if not rows:
        return [], state, []
    first = not state.get('known')
    known, handled = dict(state.get('known') or {}), dict(state.get('handled') or {})
    waiting = dict(state.get('pending') or {})
    filled, exempt = index.get('by_id') or {}, index.get('exempt_by_id') or {}
    now_keys = {_key(r) for r in rows}
    gone = {place: key for key, place in known.items() if key not in now_keys and not key.startswith('?')}
    retired = {_place(r): str(r['id']) for r in rows if r.get('id') and str(r['id']) in exempt}
    active = [r for r in rows if not r.get('exempt') and str(r.get('id') or '') not in exempt]
    blank = {_key(r) for r in active if r.get('id') and 'spans' in r and not str(r['spans'] or '').strip()}
    if len(blank) > max(BLANK_LIMIT, len(rows) * BLANK_RATIO) or not any(str(r.get('spans') or '').strip() for r in rows):
        blank = set()
    found, fresh = [], []
    for row in active:
        key, place = _key(row), _place(row)
        if key in handled or key in filled:
            continue
        reason = waiting.get(key) or waiting.get(f'?{place}', '')     # 原本缺 ID 的新橋補上 ID 後仍待建置
        if not reason and not first and key not in known and f'?{place}' not in known:   # 只是補上 ID 的不算新橋
            old = gone.get(place) or retired.get(place)
            reason = f'換新的二代系統ID（原 {old}）' if old else ADDED
        if not reason and key in blank:
            reason = BLANK
        if not reason:
            continue
        item = {'id': str(row.get('id') or '').strip(), 'name': str(row.get('name') or '').strip(),
                'sheet': str(row.get('sheet') or '').strip(), 'reason': reason}
        found.append(item)
        if key not in waiting and f'?{place}' not in waiting:
            fresh.append(item)
    known.update({_key(r): _place(r) for r in rows})     # 只增加不刪除：總表偶爾少讀幾列時不會誤判
    return found, {'known': known, 'pending': {_key(i): i['reason'] for i in found}, 'handled': handled}, fresh


def refresh(folder, book, index):
    """讀索引、更新狀態檔。回傳 (待建置, 這次才發現的)；狀態檔讀寫不了時不提示，下次再比對。"""
    try:
        state = load_state(folder, book)
        found, new, fresh = detect(index, state)
        if new != state:
            atomic_write_json(state_path(folder, book), new, ensure_ascii=False, indent=1)
    except FILE_ERRORS:
        return [], []
    return found, fresh


def mark_handled(folder, book, rows, how):
    """已建置完成、或使用者選「不是新橋」：之後不再提示。"""
    state = load_state(folder, book)
    stamp = f'{how} {datetime.now():%Y-%m-%d %H:%M}'
    for row in rows:
        state.setdefault('handled', {})[_key(row)] = stamp
        state.setdefault('pending', {}).pop(_key(row), None)
    atomic_write_json(state_path(folder, book), state, ensure_ascii=False, indent=1)
