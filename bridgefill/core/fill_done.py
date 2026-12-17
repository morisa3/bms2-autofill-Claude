"""總表「系統填寫完成」日期索引：檢測進度計算時存一份到 user_data\\schedule\\{總表}-系統填寫完成.json，
歷史紀錄選單據此把已由程式填寫完成的橋標為「已審查、已填寫」（綠色），開選單不必連網。"""
import json
import re
from pathlib import Path

from .errors import FILE_ERRORS
from .scheduler import display_township
from .storage import atomic_write_json

SUFFIX = '-系統填寫完成.json'


def _safe(text):
    return ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in str(text or '').strip()) or '未命名總表'


def index_path(folder, book):
    return Path(folder) / f'{_safe(book)}{SUFFIX}'


def _name_key(township, name):
    return f'{display_township(str(township or "").strip())}|{str(name or "").strip()}'


def build_index(bridges):
    """總表橋梁清單（load_list_bridges 的 bridges）→ {'by_id': {二代ID: 日期}, 'by_name': {'鄉鎮|橋名': 日期}}；
    只收「系統填寫完成」有日期（程式填寫）的橋，手動填寫、免檢不算。"""
    by_id, by_name = {}, {}
    for b in bridges or []:
        if not isinstance(b, dict) or not b.get('done_program') or b.get('exempt'):
            continue
        when = str(b.get('done_date') or '').strip()[:10]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', when):
            continue
        if str(b.get('inventory_id') or '').strip():
            by_id[str(b['inventory_id']).strip()] = when
        if str(b.get('name') or '').strip():
            by_name[_name_key(b.get('township') or b.get('sheet'), b['name'])] = when
    return {'by_id': by_id, 'by_name': by_name}


def save_index(folder, book, bridges):
    index = build_index(bridges)
    try:
        atomic_write_json(index_path(folder, book), index, ensure_ascii=False, indent=1)
    except FILE_ERRORS:
        return None
    return index


def load_index(folder, book):
    try:
        data = json.loads(index_path(folder, book).read_text(encoding='utf-8'))
    except FILE_ERRORS:
        return {}
    return data if isinstance(data, dict) else {}


def record_done(folder, book, inventory_id, township, name, when):
    """同步總表時 ①②③ 都完成（剛填入系統填寫完成日期）：先記到索引，不必等下次檢測進度計算。"""
    index = load_index(folder, book) or {'by_id': {}, 'by_name': {}}
    if str(inventory_id or '').strip():
        index.setdefault('by_id', {})[str(inventory_id).strip()] = when
    if str(name or '').strip():
        index.setdefault('by_name', {})[_name_key(township, name)] = when
    try:
        atomic_write_json(index_path(folder, book), index, ensure_ascii=False, indent=1)
    except FILE_ERRORS:
        return False
    return True


def match_done(item, index):
    """歷史紀錄一筆 → 系統填寫完成日期（沒有回傳空白）。先比二代系統 ID，再比鄉鎮＋橋名；
    填寫完成日期早於這筆的檢測日期（前一期的填寫）不算。"""
    if not index:
        return ''
    inv = str(item.get('inventory_id') or '').strip()
    when = (index.get('by_id') or {}).get(inv, '') if inv else ''
    if not when:
        when = (index.get('by_name') or {}).get(_name_key(item.get('township'), item.get('bridge')), '')
    date = str(item.get('date') or '').strip()[:10]
    if when and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) and when < date:
        return ''
    return when
