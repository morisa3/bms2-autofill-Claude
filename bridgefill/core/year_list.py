"""建立新年度總表：網站查詢結果 → 判斷檢測週期、與舊總表比對、分工作表、產生新總表 Excel。

純資料處理，不讀網站、不依賴 Qt；進度存在 user_data\\schedule\\年度總表建立.json，可以中斷後接續。
state 的內容：
  settings  {year 民國年, mode 'site'|'old'|'blank', start, end, extra, old_path, sheets}
  records   {ID: {id, name, code, town, agency, spans, dates: [新到舊], extra: 只在加查那一年出現}}
  basics    {ID: {cycle 月數或 None, town, values, error}}
  cycles    {ID: 月數}（使用者確認）；choices {比對項目: 選擇}；prior {mode, year, picks}；fields [要帶入的舊資料]
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import replace
from pathlib import Path

from .bridge_list import key, mark_generated, mark_serial, note_cell, number_or_text
from .custom_schema import schema_columns
from .errors import FILE_ERRORS
from .list_fields import COLUMNS, Sources, build, compute_height_from_railing, is_height_placeholder
from .list_template import (
    add_formulas, add_guide, add_notes, bridge_rows, fit, is_guide, source_index, style_template,
)
from .scheduler import display_township, find_exempt_reason, has_meaningful_value
from .storage import atomic_write_json

FILE = '年度總表建立.json'
STRONG = '加強檢測'                                    # 檢測週期 12 個月以內的橋另外放這個工作表
TOWN_HEAD = '所在區鄉'
NO_TOWN = '未分區'
STRONG_MONTHS = 12
KEEP = ('route', 'road_lv', 'crossover', 'spans', 'total_length', 'width_max', 'bridge_name', 'county')
BASIC = ('code', 'grade', 'route', 'spans', 'length', 'width', 'crossover')    # 網站沒有值時用舊總表補
FIELDS = (('path', '下橋路徑'), ('aux', '輔助設備'), ('height', '舊總表本期淨高 → 新總表前期淨高'),
          ('railing', '欄杆高度'), ('deck', '橋面板厚'), ('girder', '大梁高度'))
GIRDER = '大梁高度(m)'
# 比對結果的處理方式：第一個是預設
CHOICES = {
    'id': (('same', '同一座，用網站的ID'), ('site', '不同橋，只加入網站這座'), ('both', '不同橋，兩座都加入')),
    'name': (('site', '用網站橋名'), ('old', '用舊總表橋名')),
    'exempt': (('skip', '不加入'), ('add', '加入')),
    'old': (('skip', '不加入'), ('add', '加入')),
}


# ---------------------------------------------------------------- 存取進度
def new_state(year) -> dict:
    return {'settings': {'year': year, 'mode': 'site', 'start': f'{year + 1909}-01-01', 'end': f'{year + 1909}-12-31',
                         'extra': True, 'old_path': '', 'sheets': ''},
            'step': 0, 'records': {}, 'searched': [], 'basics': {}, 'cycles': {}, 'choices': {},
            'prior': {'mode': 'auto', 'year': year + 1909, 'picks': {}}, 'fields': [k for k, _ in FIELDS],
            'output': '', 'made': False, 'failed': {}, 'finished': False}


def load(folder):
    """上次的進度；沒有或檔案壞掉回傳 None。"""
    try:
        data = json.loads((Path(folder) / FILE).read_text(encoding='utf-8'))
        state = new_state(int(data['settings']['year']))
    except FILE_ERRORS:
        return None
    for name in ('settings', 'prior'):
        state[name].update(data.get(name) or {})
    return {**state, **{k: v for k, v in data.items() if k in state and k not in ('settings', 'prior')}}


def save(folder, state):
    Path(folder).mkdir(parents=True, exist_ok=True)
    atomic_write_json(Path(folder) / FILE, state, ensure_ascii=False)


def unfinished(state) -> bool:
    return bool(state) and not state['finished'] and bool(state['step'] or state['records'])


# ---------------------------------------------------------------- 網站資料
def cycle_of(values):
    """基本資料的「定期檢測週期」→ 月數（24(月/次) → 24、1年 → 12）；沒有這一欄或空白回傳 None。"""
    fields = (values or {}).get('site_fields') or {}
    text = next((str(v) for k, v in fields.items() if '檢測週期' in k and '特別' not in k), '')
    found = re.search(r'\d+', unicodedata.normalize('NFKC', text))
    if not found or not int(found[0]):
        return None
    months = int(found[0])
    return months * 12 if '年' in text and '月' not in text else months


def basic_entry(values) -> dict:
    """基本資料頁只留總表用得到的欄位。"""
    fields = values.get('site_fields') or {}
    return {'cycle': cycle_of(values), 'town': str(fields.get('所在區鄉') or '').strip(),
            'values': {k: values[k] for k in KEEP if values.get(k)}}


def add_records(state, records, extra=False):
    """查詢結果併入：同一座橋（二代系統ID）只留一份，基本欄位用最新那筆，日期全部記下（新到舊）。"""
    known = state['records']
    for r in records:
        ident = str(r.inventory_id or '').strip()
        if not ident:
            continue
        item = known.setdefault(ident, {'id': ident, 'dates': [], 'extra': extra})
        item['extra'] = item['extra'] and extra
        if not item['dates'] or r.date >= item['dates'][0]:
            item.update(name=r.bridge, code=r.code, town=r.township, agency=r.agency, spans=r.spans)
        item['dates'] = sorted({*item['dates'], r.date}, reverse=True)


def cycle(state, ident):
    return state['cycles'].get(ident) or (state['basics'].get(ident) or {}).get('cycle')


def unread(state, more=()) -> list:
    """還沒讀過基本資料的橋（讀過但失敗的不算，另外列出由使用者決定）。"""
    return [i for i in dict.fromkeys((*state['records'], *more)) if i and i not in state['basics']]


def unknown_cycles(state, more=()) -> list:
    """讀過、但不知道檢測週期的橋。"""
    return [i for i in dict.fromkeys((*state['records'], *more)) if i in state['basics'] and not cycle(state, i)]


def site_bridges(state) -> dict:
    """要建立的橋：指定年度查到的全部；加查那一年才有的，只收 12 個月以內檢測一次的。"""
    return {i: r for i, r in state['records'].items()
            if not r['extra'] or (cycle(state, i) or 99) <= STRONG_MONTHS}


# ---------------------------------------------------------------- 舊總表
def plain(name) -> str:
    return re.sub(r'\s', '', unicodedata.normalize('NFKC', str(name or ''))).replace('台', '臺')


def town_key(text) -> str:
    town = plain(display_township(text))
    return town[:-1] if len(town) > 2 and town[-1] in '鄉鎮市區' else town


def read_old(path) -> list:
    """舊總表全部的橋：[{key, sheet, town, id, name, reason, values: {程式欄名: 值}}]。只讀，不存檔。"""
    from openpyxl import load_workbook
    shown, raw = load_workbook(path, data_only=True), load_workbook(path)
    wanted = {**{k: v for k, v in COLUMNS.items() if k != 'done'}, 'girder': GIRDER, 'rtb': '欄杆至河床高度(m)', 'town': TOWN_HEAD}
    found = []
    for sheet in raw.worksheets:
        if is_guide(sheet):
            continue
        heads = [c.value for c in sheet[1]]
        cols = {k: i for k, i in ((k, source_index(heads, h)) for k, h in wanted.items()) if i is not None}
        if 'name' not in cols:
            continue
        for row, ident, name in bridge_rows(sheet):
            values = {k: shown[sheet.title].cell(row, i + 1).value for k, i in cols.items()}
            now = sheet.cell(row, cols['height_now'] + 1).value if 'height_now' in cols else None
            if values.get('height_now') is None and str(now or '').startswith('='):       # 委外：公式沒有存計算結果
                made = compute_height_from_railing(*(values.get(k) for k in ('rtb', 'railing', 'deck', 'girder')))
                values['height_now'] = made['sheet_text'] if made else None
            serial = sheet.cell(row, 1).value
            reason = find_exempt_reason(values.get('special_note') or '', name, serial or '',
                                        name_strike=bool(sheet.cell(row, cols['name'] + 1).font.strike))
            found.append({'key': f'{sheet.title}!{row}', 'sheet': sheet.title, 'id': ident, 'name': name, 'reason': reason,
                          'town': str(values.pop('town', None) or '').strip() or display_township(sheet.title), 'values': values})
    return found


def compare(site, old) -> list:
    """網站與舊總表逐座對照：[{kind, key, site, old}]。
    kind：both 相同、id 橋名同但 ID 不同、name ID 同但橋名不同、exempt 舊總表標示異動、site 只有網站有、old 只有舊總表有、
    repeat 舊總表重複列。先比 ID；沒對到的再比「區鄉＋橋名」，兩邊都剛好一座才算。"""
    by_id, result, left, taken = {}, [], [], set()
    for row in sorted(old, key=lambda r: bool(r['reason'])):       # 同一個 ID 有兩列時，用沒有標示異動的那列
        if row['id'] in site:
            if row['id'] in by_id:
                result.append({'kind': 'repeat', 'key': row['key'], 'site': None, 'old': row})
            else:
                by_id[row['id']] = row
        else:
            left.append(row)

    def names(items):
        groups = {}
        for item in items:
            groups.setdefault((town_key(item['town']), plain(item['name'])), []).append(item)
        return groups

    alone = names(left)
    lone_site = names([r for i, r in site.items() if i not in by_id])
    for ident, record in site.items():
        row = by_id.get(ident)
        if row is not None:
            kind = 'exempt' if row['reason'] else 'both' if plain(row['name']) == plain(record['name']) else 'name'
        else:
            spot = (town_key(record['town']), plain(record['name']))
            same = alone.get(spot, [])
            row = same[0] if len(same) == 1 and len(lone_site[spot]) == 1 else None
            kind = 'site' if row is None else 'id'
        if row is not None:
            taken.add(row['key'])
        result.append({'kind': kind, 'key': ident, 'site': record, 'old': row})
    result += [{'kind': 'old', 'key': r['key'], 'site': None, 'old': r} for r in left if r['key'] not in taken]
    return result


def choice(state, pair) -> str:
    options = CHOICES.get(pair['kind'])
    if not options:
        return 'add' if pair['kind'] in ('both', 'site') else 'skip'
    saved = state['choices'].get(f"{pair['kind']}:{pair['key']}")
    return saved if saved in dict(options) else options[0][0]


# ---------------------------------------------------------------- 新總表的內容
def compose(state, old) -> list:
    """新總表的橋：[{id, name, code, town, sheet, cycle, record, old, added}]，已依工作表與列的順序排好。"""
    mode, rows = state['settings']['mode'], []

    def add(record, row, name='', added=False):
        ident = record['id'] if record else row['id']
        basic = state['basics'].get(ident) or {}
        town = (record or {}).get('town') or basic.get('town') or (row or {}).get('town') or ''
        rows.append({'id': ident, 'name': name or (record or row)['name'], 'code': (record or {}).get('code') or '', 'town': town,
                     'cycle': cycle(state, ident), 'record': record, 'old': row, 'added': added})

    if mode == 'old':
        for row in old:
            if not row['reason']:
                add(None, row)
    else:
        for pair in compare(site_bridges(state), old):
            kind, what, row = pair['kind'], choice(state, pair), pair['old']
            if kind in ('both', 'site'):
                add(pair['site'], row, added=kind == 'site' and bool(old))
            elif kind == 'name':
                add(pair['site'], row, row['name'] if what == 'old' else '')
            elif kind == 'id':
                add(pair['site'], row if what == 'same' else None, added=what != 'same')
                if what == 'both':
                    add(None, row)
            elif what == 'add':
                add(pair['site'], row)
    titles = list(dict.fromkeys(r['sheet'] for r in old))
    by_town = {town_key(t): t for t in reversed(titles)}
    order = {r['key']: n for n, r in enumerate(old)}
    for item in rows:
        if mode == 'old':
            item['sheet'] = item['old']['sheet']
        elif (item['cycle'] or 99) <= STRONG_MONTHS:
            item['sheet'] = STRONG
        else:
            item['sheet'] = by_town.get(town_key(item['town'])) or sheet_title(item['town'])
    rank = {t: n for n, t in enumerate([*titles, *dict.fromkeys(r['sheet'] for r in rows if r['sheet'] not in titles)])}
    if mode != 'old':
        rank[STRONG] = len(rank) + 1                       # 加強檢測固定放最後
    return sorted(rows, key=lambda r: (rank[r['sheet']], (0, order[r['old']['key']], '') if r['old'] else (1, 0, r['name'])))


def sheet_title(town) -> str:
    return re.sub(r'[\[\]:*?/\\]', '', str(town or '').strip())[:31] or NO_TOWN


def more_ids(state, old) -> list:
    """選擇加入、但查詢結果沒有的橋：也要讀基本資料才知道檢測週期。"""
    return [r['id'] for r in compose(state, old) if r['id'] and r['record'] is None] if state['settings']['mode'] == 'site' else []


def auto_date(state, item) -> str:
    """自動判斷時會用的前期日期；沒有加查最近一年就不能確定，回傳空白。"""
    before = str(state['settings']['year'] + 1911)
    dates = [d for d in (item['record'] or {}).get('dates', []) if d < before]
    return dates[0] if dates and 'extra' in state['searched'] else ''


def prior_rules(state, items) -> dict:
    """{ID: 指定的年或日期}：單座指定優先，其次整份指定的年度；自動的不列。"""
    prior = state['prior']
    every = str(prior['year']) if prior['mode'] == 'year' else ''
    return {i['id']: rule for i in items if i['id'] and (rule := prior['picks'].get(i['id']) or every) and rule != 'auto'}


def joined(before, new):
    """舊總表的「前期觀測＋當年新增」合成新的前期；有編號時重新編號。"""
    lines = [line.strip() for text in (before, new) if has_meaningful_value(text) and '無新增' not in str(text)
             for line in str(text).split('\n') if line.strip()]
    lines = list(dict.fromkeys(lines))
    if lines and all(re.match(r'\d+[.、]', line) for line in lines):
        return '\n'.join(f"{n}.{re.sub(r'^[0-9]+[.、]', '', line).strip()}" for n, line in enumerate(lines, 1))
    return '\n'.join(lines)


def cells_of(state, item) -> dict:
    """一座橋要寫入的 {程式欄名: 值}（空白不列）。"""
    record, row, picked = item['record'] or {}, item['old'], set(state['fields'])
    old = (row or {}).get('values') or {}
    basic = dict((state['basics'].get(item['id']) or {}).get('values') or {})
    basic.setdefault('spans', record.get('spans') or '')
    system, _values, _notes = build(Sources(item['id'], {'橋梁名稱': item['name'], '橋梁編號': item['code']}, basic, only_basic=True))
    cells = {**{k: old.get(k) for k in BASIC}, **{k: v for k, v in system.items() if v not in (None, '')}}
    cells.update({k: old.get(k) for k in ('path', 'aux', 'railing', 'deck', 'girder') if k in picked})
    use_old = state['prior']['mode'] == 'old' and item['id'] not in state['prior']['picks']
    if 'height' in picked or use_old:
        cells['height_prior'] = next((h for h in (old.get('height_now'), old.get('height_prior'))
                                      if h not in (None, '') and not is_height_placeholder(h)), None)
    if use_old:
        cells.update({f'prior{u}': joined(old.get(f'prior{u}'), old.get(f'new{u}')) for u in (1, 2, 3)})
        cells.update({k: old.get(k) for k in ('repairs', 'repaired')})
    return {k: v for k, v in cells.items() if v not in (None, '')}


def write(state, items, schema, path, old=()):
    """產生新總表（只寫 path；舊總表不動）。沿用舊總表前期的橋，序號標綠色，之後的前期建檔會跳過。"""
    from openpyxl import Workbook
    path, settings = Path(path), state['settings']
    if settings['old_path'] and path.resolve() == Path(settings['old_path']).resolve():
        raise ValueError('新總表不能和舊總表用同一個檔案，請換一個檔名')
    columns = schema_columns(replace(schema, year=settings['year']))
    heads_key = {key(h): n for n, (h, _w) in enumerate(columns)}
    for name, head in ((GIRDER, GIRDER), *((k, COLUMNS[k]) for k in ('id', 'name'))):
        if key(head) not in heads_key:
            raise ValueError(f'總表欄位缺少「{head}」，請先編輯欄位')
    groups = {}
    for item in items:
        groups.setdefault(item['sheet'], []).append(item)
    if settings['mode'] == 'blank':
        groups = {sheet_title(t): [] for t in re.split(r'[、,，\s]+', settings['sheets']) if t} or {'橋梁總表': []}
    if not groups:
        raise ValueError('沒有要建立的橋，請回到前面的步驟確認')
    book = Workbook()
    book.remove(book.active)
    for title, group in groups.items():
        sheet = book.create_sheet(title)
        names = [h for h, _w in columns]
        if title == STRONG:
            names.insert(heads_key[key(COLUMNS['name'])] + 1, TOWN_HEAD)
        sheet.append(names)
        style_template(sheet, max(len(group) + 1, 30 if not group else 2))
        cols, brought = {key(h): n for n, h in enumerate(names, 1)}, []
        for number, item in enumerate(group, 1):
            row, cells = number + 1, cells_of(state, item)
            sheet.cell(row, cols[key('序號')]).value = number
            if title == STRONG:
                sheet.cell(row, cols[key(TOWN_HEAD)]).value = item['town']
            for name, value in cells.items():
                col = cols.get(key(GIRDER if name == 'girder' else COLUMNS[name]))
                if col:
                    sheet.cell(row, col).value = number_or_text(value)
                    if name in ('height_prior', 'repairs', 'prior1', 'prior2', 'prior3'):
                        brought.append((row, col))
            if item['added']:
                note_cell(sheet.cell(row, cols[key(COLUMNS['name'])]), '舊總表沒有這座橋（新增）')
            if any(cells.get(k) for k in ('prior1', 'prior2', 'prior3')):
                mark_serial(sheet, row, cols, True)
        add_formulas(sheet)
        add_notes(sheet)
        fit(sheet)
        for row, col in brought:                            # 加程式備註：之後網站讀到前期時可以更新。排版會改寫內容，所以最後才加
            mark_generated(sheet.cell(row, col), '由舊總表帶入')
    add_guide(book)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path
