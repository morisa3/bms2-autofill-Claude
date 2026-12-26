"""人工填寫校正的總表讀寫：Google 試算表（Code.gs 6.12.0 起）與本機 Excel 用同一種資料格式。

寫入前核對三格仍是比對時的內容；有人剛改過就不寫。原內容留在附註，三格標淺黃底。"""
from __future__ import annotations

from datetime import datetime

from . import bridge_list as bl
from .list_fields import key, same_value
from .manual_fix import COLS, FIX_FILL, FIX_TAG, _text, cell_state

BATCH = 20                                    # Google 每次呼叫寫入幾座（一次太多容易逾時）
OLD = '原內容：'
CHANGED = '總表內容剛被修改，沒有寫入，請重新比對'
MISSING = '總表找不到這座橋，沒有寫入'


def note_text(old, before='') -> str:
    """附註：重複校正時保留最早的原內容；別人寫的附註接在後面。"""
    before = str(before or '')
    if FIX_TAG in before and OLD in before:
        kept = before.split(OLD, 1)[1]
    else:
        kept = (str(old or '').strip() or '（空白）') + (f'\n原附註：{before}' if before.strip() else '')
    return f'{FIX_TAG} {datetime.now():%Y-%m-%d}｜請檢查，確認後清除底色\n{OLD}{kept}'


def read_google(client) -> dict:
    cells = {}
    for sheet in client.read_new_defects().get('sheets') or []:
        for row in sheet.get('rows') or []:
            cells.setdefault((sheet['name'], bl.ident_text(row[0])), cell_state(row[1:4], row[4:7], row[7:10]))
    return cells


def write_google(client, items) -> list[str]:
    """items：[{'sheet','inventory_id','values','old'}] → 每座的結果（空白＝已寫入）。"""
    found = client.write_new_defects([
        {'sheet': i['sheet'], 'inventory_id': i['inventory_id'], 'values': i['values'], 'expect': i['old']} for i in items])
    words = {'ok': '', 'changed': CHANGED, 'missing': MISSING}
    states = list(found.get('results') or [])
    return [words.get(s, str(s)) for s in states] + ['沒有收到寫入結果，請開啟試算表確認'] * (len(items) - len(states))


def _columns(sheet):
    heads = {key(c.value): c.column for c in sheet[1] if c.value}
    return heads.get(key(bl.COLUMNS['id'])), [heads.get(key(bl.COLUMNS[c])) for c in COLS]


def _fill(cell):
    return str(cell.fill.fgColor.rgb or '') if cell.fill is not None and cell.fill.fill_type == 'solid' else ''


def read_local(path) -> dict:
    book, cells = bl.open_book(path), {}
    for sheet in book.worksheets:
        ident, cols = _columns(sheet)
        if not ident or not all(cols):
            continue
        for row in range(2, sheet.max_row + 1):
            inv = bl.ident_text(sheet.cell(row, ident).value)
            if inv:
                three = [sheet.cell(row, c) for c in cols]
                cells.setdefault((sheet.title, inv), cell_state(
                    [c.value for c in three], [c.comment.text if c.comment else '' for c in three], [_fill(c) for c in three]))
    return cells


def write_local(path, items, backup_dir=None) -> list[str]:
    from openpyxl.styles import Alignment
    book, results, touched = bl.open_book(path), [], {}
    for item in items:
        sheet = book[item['sheet']] if item['sheet'] in book.sheetnames else None
        ident, cols = _columns(sheet) if sheet is not None else (None, [None])
        row = next((r for r in range(2, sheet.max_row + 1) if same_value(sheet.cell(r, ident).value, item['inventory_id'])), None) \
            if ident and all(cols) else None
        if row is None:
            results.append(MISSING)
            continue
        three = [sheet.cell(row, c) for c in cols]
        if any(_text(cell.value) != _text(item['old'][c]) for c, cell in zip(COLS, three)):
            results.append(CHANGED)
            continue
        for c, cell in zip(COLS, three):
            bl.note_cell(cell, note_text(cell.value, cell.comment.text if cell.comment else ''))
            cell.value = item['values'][c]
            bl.paint(cell, 'FF' + FIX_FILL[1:].upper())
            align = cell.alignment
            cell.alignment = Alignment(horizontal=align.horizontal, vertical=align.vertical, wrap_text=True)
        touched.setdefault(sheet.title, []).append(row)
        results.append('')
    for title, rows in touched.items():
        for row in rows:
            bl.widen(book[title], row)
        bl.fit_rows(book[title], rows)
    if touched:
        bl.save_book(book, path, backup_dir)
    return results
