"""總表「系統填寫完成」日期索引：讀取總表（進度同步、檢測進度計算、自動更新）時存一份到 user_data\\schedule\\{總表}-系統填寫完成.json，
歷史紀錄選單據此把已由程式填寫完成的橋標為「已審查、已填寫」（綠色），開選單不必連網。"""
import json
import re
from pathlib import Path

from .errors import FILE_ERRORS
from .scheduler import display_township
from .sheet_colors import EXEMPT_COLOR, hex_color, name_color
from .storage import atomic_write_json

SUFFIX = '-系統填寫完成.json'
MANUAL = 'manual'          # 人工填寫完成（總表沒有程式填寫日期，但工作進度算已填寫）


def _safe(text):
    return ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in str(text or '').strip()) or '未命名總表'


def index_path(folder, book):
    return Path(folder) / f'{_safe(book)}{SUFFIX}'


def _name_key(township, name):
    return f'{display_township(str(township or "").strip())}|{str(name or "").strip()}'


def _by_name(item, index, table):
    """用鄉鎮＋橋名查索引；這筆有二代系統 ID、總表同名的列也都有 ID 時不用橋名（同名的另一座橋，例：原址改建換新 ID）。"""
    key = _name_key(item.get('township'), item.get('bridge'))
    ids = (index.get('name_ids') or {}).get(key)
    if ids and '' not in ids and str(item.get('inventory_id') or '').strip():
        return ''
    return (index.get(table) or {}).get(key, '')


def build_index(bridges, schedule_cache=None):
    """總表橋梁清單（load_list_bridges 的 bridges）→ {'by_id': {二代ID: 日期}, 'by_name': {'鄉鎮|橋名': 日期}, ...}。
    判斷與「工作進度」完全相同（dashboard_metrics.bridge_fill_state）：「系統填寫完成」有日期 → 記日期（程式填寫）；
    沒日期但總表已手填完成 → 記 MANUAL（人工填寫完成）；免檢、手填但網站尚無本期檢測紀錄的不算。"""
    from .dashboard_metrics import bridge_fill_states
    by_id, by_name, towns = {}, {}, {}
    for b, state in bridge_fill_states(bridges, schedule_cache):
        town = display_township(str(b.get('township') or b.get('sheet') or '').strip())   # 歷史紀錄鄉鎮分母（免檢已排除）
        towns.setdefault(town, []).append([str(b.get('inventory_id') or b.get('id') or '').strip(),
                                           _name_key(b.get('township') or b.get('sheet'), b['name'])])
        if not (state['program'] or state['manual']):
            continue
        when = state['done_date'] if state['program'] and state['done_date'] else MANUAL
        inv = str(b.get('inventory_id') or b.get('id') or '').strip()
        if inv:
            by_id[inv] = when
        by_name[_name_key(b.get('township') or b.get('sheet'), b['name'])] = when
    from .dashboard_metrics import exempt_reason
    serial_id, serial_name = {}, {}                    # 總表序號（歷史紀錄單一鄉鎮顯示用）：全部橋都收
    exempt_id, exempt_name = {}, {}                    # 免檢／異動（重複建檔、已拆除…）：歷史紀錄不算進度
    listed = []                                        # 總表全部橋（歷史紀錄列出未掃描的橋）
    color_id, color_name = {}, {}                      # 總表橋名底色：歷史紀錄用同樣的顏色
    name_ids, active = {}, set()                       # 鄉鎮＋橋名 → 總表各列的 ID（缺 ID 記空白）；仍要檢測的橋名
    for b in bridges or []:
        reason = exempt_reason(b) if isinstance(b, dict) and str(b.get('name') or '').strip() else ''
        if reason:
            if str(b.get('inventory_id') or b.get('id') or '').strip():
                exempt_id[str(b.get('inventory_id') or b.get('id')).strip()] = reason
            exempt_name[_name_key(b.get('township') or b.get('sheet'), b['name'])] = reason
        if isinstance(b, dict) and str(b.get('name') or '').strip():
            key = _name_key(b.get('township') or b.get('sheet'), b['name'])
            listed.append({'id': str(b.get('inventory_id') or b.get('id') or '').strip(), 'name': str(b['name']).strip(),
                           'sheet': str(b.get('sheet') or b.get('township') or '').strip(),
                           'date': str(b.get('inspect_date') or '').strip()[:10],
                           'spans': str(b.get('spans') or '').strip(), 'exempt': bool(reason)})      # 新橋偵測用
            name_ids.setdefault(key, []).append(str(b.get('inventory_id') or b.get('id') or '').strip())
            if not reason:
                active.add(key)
            color = (hex_color(b.get('name_bg')) or EXEMPT_COLOR) if reason else name_color(b)
            if color and name_ids[key][-1]:
                color_id[name_ids[key][-1]] = color
            if not reason or key not in active:        # 同名有免檢也有要檢測的：以要檢測的為準
                color_name[key] = color
        serial = str((b or {}).get('serial') or '').strip() if isinstance(b, dict) else ''
        serial = serial[:-2] if serial.endswith('.0') and serial[:-2].isdigit() else serial   # Excel 數字 6.0 → 6
        if not serial:
            continue
        if str(b.get('inventory_id') or '').strip():
            serial_id[str(b['inventory_id']).strip()] = serial
        if str(b.get('name') or '').strip():
            serial_name[_name_key(b.get('township') or b.get('sheet'), b['name'])] = serial
    exempt_name = {k: v for k, v in exempt_name.items() if k not in active}   # 同名還有要檢測的橋：只憑橋名分不出，不標免檢
    return {'by_id': by_id, 'by_name': by_name, 'serial_by_id': serial_id, 'serial_by_name': serial_name,
            'exempt_by_id': exempt_id, 'exempt_by_name': exempt_name, 'town_bridges': towns,
            'name_ids': name_ids, 'bridges': listed, 'color_by_id': color_id, 'color_by_name': color_name}


def unscanned_by_town(items, index):
    """總表各鄉鎮（免檢除外）的橋數與尚未掃描座數：{鄉鎮(去序號): (總數, 尚未掃描)}；索引沒有就回傳空 dict。
    已掃描＝歷史紀錄有這座橋（先比二代系統 ID；任一邊缺 ID 才比鄉鎮＋橋名）。"""
    towns = (index or {}).get('town_bridges') or {}
    scanned = _scanned_check(items)
    return {town: (len(rows), sum(1 for inv, key in rows if not scanned(inv, key))) for town, rows in towns.items()}


def _scanned_check(items):
    """→ 函式(二代ID, 鄉鎮|橋名)：歷史紀錄有沒有這座橋。"""
    ids = {str(i.get('inventory_id') or '').strip() for i in items} - {''}
    names = {_name_key(i.get('township'), i.get('bridge')) for i in items}
    no_id = {_name_key(i.get('township'), i.get('bridge')) for i in items if not str(i.get('inventory_id') or '').strip()}
    return lambda inv, key: inv in ids or key in (no_id if inv else names)


def unscanned_items(items, index, book=''):
    """總表有、歷史紀錄沒有的橋 → 歷史紀錄格式的項目（unscanned=True、沒有檔案；本期日期＝總表的系統檢測完成日期）。
    鄉鎮名稱沿用歷史紀錄裡同一鄉鎮的寫法，才會歸在同一組。"""
    index = index or {}
    rows = index.get('bridges')
    if rows is None:                                   # 舊索引只有免檢以外的橋
        rows = [{'id': inv, 'name': key.partition('|')[2], 'sheet': town}
                for town, group in (index.get('town_bridges') or {}).items() for inv, key in group]
    towns = {display_township(str(i.get('township') or '')): i.get('township') for i in items}
    scanned, found = _scanned_check(items), []
    for row in rows:
        inv, name, sheet = (str(row.get(k) or '').strip() for k in ('id', 'name', 'sheet'))
        if scanned(inv, _name_key(sheet, name)):
            continue
        item = {'bridge': name, 'inventory_id': inv, 'date': row.get('date') or '', 'book': book, 'county': '',
                'township': towns.get(display_township(sheet)) or sheet, 'path': '', 'pending': None, 'edits': None,
                'filled': None, 'unsure': None, 'updated': None, 'completed': False, 'unscanned': True}
        found.append(mark(item, index))
    return found


def mark(item, index):
    """歷史紀錄一筆補上總表資訊：填寫完成、序號、免檢原因。"""
    item['fill_done'], item['serial'], item['exempt'] = match_done(item, index), match_serial(item, index), match_exempt(item, index)
    item['sheet_color'] = match_color(item, index)
    ids = (index.get('name_ids') or {}).get(_name_key(item.get('township'), item.get('bridge'))) or []
    item['list_id'] = ids[0] if len(ids) == 1 else ''  # 紀錄本身沒有 ID 時顯示總表的（同名多座分不出，不顯示）
    return item


def filled_by_day(index):
    """索引 → {系統填寫完成日期: [(鄉鎮, 二代ID, 橋名), …]}（每座橋一筆；人工填寫沒有日期，不列）。工作月報用。"""
    index = index or {}
    names = index.get('by_name') or {}
    where = {str(b.get('id') or ''): (str(b.get('sheet') or ''), str(b.get('name') or '')) for b in index.get('bridges') or []}
    rows, listed = [], set()
    for inv, when in (index.get('by_id') or {}).items():
        if inv in where:
            sheet, name = where[inv]
            rows.append((display_township(sheet), inv, name, when))
            listed.add(_name_key(sheet, name))
    rows += [(key.partition('|')[0], '', key.partition('|')[2], when) for key, when in names.items() if key not in listed]   # 總表沒有 ID 的橋
    days = {}
    for *bridge, when in rows:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(when)[:10]):
            days.setdefault(str(when)[:10], []).append(tuple(bridge))
    return days


def match_exempt(item, index):
    """歷史紀錄一筆 → 總表標示的免檢／異動原因（先比二代系統 ID，再比鄉鎮＋橋名）；不是回傳空白。"""
    if not index:
        return ''
    inv = str(item.get('inventory_id') or '').strip()
    found = (index.get('exempt_by_id') or {}).get(inv, '') if inv else ''
    return found or _by_name(item, index, 'exempt_by_name')


def match_color(item, index):
    """歷史紀錄一筆 → 總表橋名底色；沒有底色、索引還沒有顏色時回傳空白。"""
    if not index:
        return ''
    inv = str(item.get('inventory_id') or '').strip()
    found = (index.get('color_by_id') or {}).get(inv, '') if inv else ''
    return found or _by_name(item, index, 'color_by_name')


def match_serial(item, index):
    """歷史紀錄一筆 → 總表序號（先比二代系統 ID，再比鄉鎮＋橋名）；沒有回傳空白。"""
    if not index:
        return ''
    inv = str(item.get('inventory_id') or '').strip()
    found = (index.get('serial_by_id') or {}).get(inv, '') if inv else ''
    return found or _by_name(item, index, 'serial_by_name')


def save_index(folder, book, bridges, schedule_cache=None):
    return write_index(folder, book, build_index(bridges, schedule_cache))


def write_index(folder, book, index):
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
    """同步總表時 ①②③ 都完成（剛填入系統填寫完成日期）：先記到索引，不必等下次讀取總表。"""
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
    """歷史紀錄一筆 → 系統填寫完成日期、MANUAL（人工填寫完成）或空白。先比二代系統 ID，再比鄉鎮＋橋名；
    填寫完成日期早於這筆的檢測日期（前一期的填寫）不算。"""
    if not index:
        return ''
    inv = str(item.get('inventory_id') or '').strip()
    when = (index.get('by_id') or {}).get(inv, '') if inv else ''
    if not when:
        when = _by_name(item, index, 'by_name')
    date = str(item.get('date') or '').strip()[:10]
    if when and when != MANUAL and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) and when < date:
        return ''
    return when
