"""工作月報的年度活頁簿（workspace\\report\\{縣市政府}）：建立、讀回人工修改、更新，以及單月輸出。

隱藏工作表「程式紀錄」記下程式上次填的值；格子內容和它不同就是人工改過的，不論在程式或 Excel 裡改都會保留。
同一縣市有好幾份合約時共用一個檔案，各有自己的工作表與程式紀錄（第二份是「程式紀錄2」）。"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as letter_of
from openpyxl.workbook.defined_name import DefinedName

from . import monthly_dispatch
from .monthly_calc import HOURS, SUMMARY, MonthReport
from .monthly_profile import contract_begin, contract_end, government_name, roc_text, parse_day
from .monthly_style import KAI, Style, row_height, style_of
from .storage import safe_segment

LOG_SHEET = '程式紀錄'
FORMAT = 2                                                 # 年度報表版面的版次；較舊的檔案在下次存檔時重排
MARK = 'BMS_MONTH'                                         # 記在工作表裡的名稱，工作表改名後仍認得是哪個月
_COMMON = {'am': 2, 'pm': 3, 'cal': 6, 'work': 7, 'abnormal': 11, 'action': 12}
_FIRST_PROGRESS = 13
FIRST_ROW = 7
NOTE = '當月成果說明：'
DISPATCH_NOTE = '備註說明：(如橋下占用、河道植生…等)'
_NOTE_HEAD = re.compile(r'^\s*(當月成果(說明|報告)|備註說明)\s*[：:]?\s*(\(如橋下[^\n)]*\)[ \t]*)?\n?\s*')
_THIN, _MEDIUM = Side(style='thin'), Side(style='medium')
_OFF_FILL = PatternFill('solid', fgColor='FFEFEFEF')
_NO_FILL = PatternFill(fill_type=None)


@dataclass(frozen=True)
class Layout:
    """欄位位置；到備註為止，之後沒有其他欄位。"""
    columns: dict                                          # {欄位: 第幾欄}
    progress: tuple                                        # 進度欄的欄位，依序
    titles: tuple                                          # 進度欄的表頭
    dispatch: bool
    term: bool                                             # 有工程期限那一格；沒有時日期欄上下合併

    @property
    def last(self) -> int:
        return self.columns['remark']

    def saved(self) -> dict:
        return {'columns': self.columns, 'titles': list(self.titles), 'term': self.term}


def layout_of(profile: dict, month_end: date) -> Layout:
    """派工格式只列這個月以前開始的派工。"""
    dispatch = monthly_dispatch.by_dispatch(profile)
    progress = tuple(monthly_dispatch.in_month(profile, month_end)) if dispatch else ('plan', 'actual')
    titles = tuple(monthly_dispatch.title(profile, n) for n in progress) if dispatch else ('預定進度', '實際進度')
    columns = {**_COMMON, **{name: _FIRST_PROGRESS + i for i, name in enumerate(progress)}, 'remark': _FIRST_PROGRESS + len(progress)}
    return Layout(columns, progress, titles, dispatch, bool(profile['term_text']))


def _old_columns(profile: dict) -> dict:
    """9.12 以前的欄位：臺中固定留 10 次派工，其他縣市的基本進度在 T 欄。"""
    if monthly_dispatch.by_dispatch(profile):
        return {**_COMMON, **{f'p{n}': 12 + n for n in range(1, 11)}, 'remark': 23}
    return {**_COMMON, 'plan': 13, 'actual': 14, 'remark': 15, 'base': 20}


def book_path(report_dir: str | Path, county: str, year: int) -> Path:
    gov = government_name(county)
    return Path(report_dir) / safe_segment(gov) / f'{year - 1911}年度{gov}工作月報表.xlsx'


def sheet_name(profile: dict, year: int, month: int) -> str:
    """工作表標題，依合約設定的寫法（{年}.{月2} → 115.01、{年}-{月}(後擴) → 115-1(後擴)）。"""
    text = str(profile.get('sheet_title') or '{年}.{月2}')
    for key, value in (('{年}', year - 1911), ('{月2}', f'{month:02d}'), ('{月}', month)):
        text = text.replace(key, str(value))
    return re.sub(r"[\[\]:*?/\\]|^'|'$", '_', text).strip()[:31]


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    clean = [str(x or '').replace('\r\n', '\n').strip() if not isinstance(x, (int, float)) else x for x in (a, b)]
    return clean[0] == clean[1]


def _plain(value):
    if isinstance(value, str):
        return value.replace('\r\n', '\n').strip() or None
    return int(value) if isinstance(value, float) and value.is_integer() and abs(value) > 1 else value


# ---------------------------------------------------------------- 讀回
@dataclass
class Saved:
    """年度報表裡這份合約的內容。"""
    manual: dict = field(default_factory=dict)             # 人工改過的格子
    found: bool = False                                    # 檔案裡已有這份合約
    current: bool = True                                   # False：舊版面，需要重排
    renamed: dict = field(default_factory=dict)            # 在 Excel 改過的派工標題 {欄位: 新標題}
    added: list = field(default_factory=list)              # 在 Excel 插入的派工欄 [(標題, 接在哪個欄位後面, 第一次出現的日期)]


def _log_name(profile: dict) -> str:
    return LOG_SHEET + str(profile.get('contract') or '')


def _logged(book, profile: dict) -> dict:
    name = _log_name(profile)
    return {str(k): json.loads(v) for k, v in book[name].iter_rows(max_col=2, values_only=True) if k and v} if name in book.sheetnames else {}


def _mark(profile: dict, year: int, month: int) -> str:
    return f'"{profile.get("contract") or 1}|{year}|{month}"'


def _month_sheets(book, profile: dict, log: dict) -> dict[tuple[int, int], tuple]:
    """這份合約的工作表：{(年, 月): (工作表, 紀錄)}。在 Excel 改名的用工作表裡的記號找；複製出來的工作表不算。"""
    found = {}
    if 'format' not in log:                                # 舊版只有一份合約，標題固定是 115.11
        for sheet in book if log else ():
            named = re.fullmatch(r'(\d{2,3})\.(\d{1,2})', sheet.title)
            if named:
                found[int(named[1]) + 1911, int(named[2])] = (sheet, {'title': sheet.title, 'columns': _old_columns(profile), 'titles': []})
        return found
    for key, info in log.items():
        if not key.startswith('sheet|'):
            continue
        year, month = map(int, key.split('|')[1:])
        marked = [s for s in book if MARK in s.defined_names and s.defined_names[MARK].attr_text == _mark(profile, year, month)]
        sheet = next((s for s in marked if s.title == info['title']), marked[0] if marked else None)
        if sheet is None and info['title'] in book.sheetnames and MARK not in book[info['title']].defined_names:
            sheet = book[info['title']]                    # 記號被其他軟體拿掉
        if sheet is not None:
            found[year, month] = (sheet, info)
    return found


def _headers(sheet) -> list[tuple[int, str]]:
    """派工格式實際的進度欄：[(第幾欄, 標題)]，最後一個是備註；找不到備註時回傳空的。"""
    cells = []
    for column in range(_FIRST_PROGRESS, _FIRST_PROGRESS + 100):
        text = re.sub(r'\s+', '', ''.join(str(sheet.cell(row, column).value or '') for row in (5, 6)))
        cells.append((column, text))
        if text == '備註':
            return cells
    return []


def _dispatch_columns(sheet, info: dict, profile: dict, first: date, state: Saved) -> dict:
    """依表頭找派工欄位；在 Excel 改標題、插入欄位時記到 state，由頁面更新合約設定。"""
    logged = {name: title for name, title in zip([n for n in info['columns'] if monthly_dispatch.is_progress(n)], info['titles'])}
    headers = _headers(sheet)
    if not headers:
        return info['columns']
    known = {re.sub(r'\s+', '', t): n for n, t in [*((n, monthly_dispatch.title(profile, n)) for n in monthly_dispatch.used(profile)), *logged.items()]}
    columns, before = {**_COMMON, 'remark': headers[-1][0]}, 'first'
    present = {known[text] for _c, text in headers[:-1] if text in known}
    kept_place = len(headers) - 1 == len(logged)
    for index, (column, text) in enumerate(headers[:-1]):
        name = known.get(text)
        if name is None and text:
            old = list(logged)[index] if kept_place else ''
            if old and old not in present:                 # 欄數沒變、原本的標題不見：改名
                name = old
                state.renamed.setdefault(name, text)
            elif text.endswith('進度') and text not in [a[0] for a in state.added]:
                state.added.append((text, before, first))
        if name and name not in columns:
            columns[name] = column
            before = name
    return columns


def read_book(path: str | Path, profile: dict) -> Saved:
    """讀回年度報表裡這份合約人工改過的格子。"""
    path, state = Path(path), Saved()
    if not path.is_file():
        return state
    book = load_workbook(path, data_only=True)
    if not any(name.startswith(LOG_SHEET) for name in book.sheetnames):
        raise ValueError(f'{path.name} 不是本程式建立的年度報表，請改名或移到別的資料夾')
    log = _logged(book, profile)
    state.found, state.current = bool(log), log.get('format') == FORMAT
    manual = state.manual
    for (year, month), (sheet, info) in sorted(_month_sheets(book, profile, log).items()):
        first = date(year, month, 1)
        columns = _dispatch_columns(sheet, info, profile, first, state) if info['titles'] and monthly_dispatch.by_dispatch(profile) else info['columns']
        for row in range(FIRST_ROW, FIRST_ROW + 31):
            number = sheet.cell(row, 1).value
            if not isinstance(number, int):
                break
            day = date(year, month, number)
            for name, column in columns.items():
                value = _plain(sheet.cell(row, column).value)
                if not _same(value, log.get(f'{day}|{name}')):
                    manual[day, name] = value
        rows = [r for r in range(FIRST_ROW + 28, FIRST_ROW + 36) if _NOTE_HEAD.match(str(sheet.cell(r, 1).value or ''))]
        if rows:
            text = _NOTE_HEAD.sub('', str(sheet.cell(rows[0], 1).value)).strip()
            if not _same(text, log.get(f'{first}|{SUMMARY}')):
                manual[first, SUMMARY] = text
    for key, value in log.items():                         # 沒有列在表格裡的人工內容（基本進度、還沒開始的派工）
        if key.startswith('keep|'):
            day, name = key.split('|')[1:]
            manual.setdefault((date.fromisoformat(day), name), value)
    book.close()
    return state


def read_manual(path: str | Path, profile: dict) -> dict:
    return read_book(path, profile).manual


# ---------------------------------------------------------------- 版面
def _put(cell, text=None, size=12, align='center', wrap=True, border=True, font=KAI, bold=False):
    if text is not None:
        cell.value = text
    cell.font = Font(name=font, size=size, bold=bold)
    cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap)
    if border:
        cell.border = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _draw(sheet, count: int, layout: Layout, style: Style):
    """建立一個月的空白版面（儲存格合併、框線、字級、列印設定），之後只更新內容。"""
    last, end = layout.last, letter_of(layout.last)
    for index, width in enumerate((*style.widths, *[style.progress_width] * len(layout.progress), style.remark_width), 1):
        sheet.column_dimensions[letter_of(index)].width = width
    page, total, note = FIRST_ROW + count, FIRST_ROW + count + 1, FIRST_ROW + count + 2
    for row in range(3, FIRST_ROW):
        for column in range(1, last + 1):
            _put(sheet.cell(row, column), size=style.head)
    fonts = {1: (style.day, style.day_font), **{c: (style.people, style.number_font) for c in range(2, 7)},
             11: (style.side[0], KAI), 12: (style.side[1], KAI), last: (style.remark, KAI),
             **{layout.columns[name]: (style.progress, style.number_font) for name in layout.progress}}
    for row in range(FIRST_ROW, page):
        for column in range(1, last + 1):
            size, font = fonts.get(column, (style.work, KAI))
            _put(sheet.cell(row, column), size=size, font=font, align='left' if column in (7, last) else 'center')
        sheet.merge_cells(start_row=row, end_row=row, start_column=7, end_column=10)
    for row, label, size, height in ((page, '本頁合計', style.page_label, style.total_rows[0]), (total, '彙計', style.total_label, style.total_rows[1])):
        for column in range(1, last + 1):
            _put(sheet.cell(row, column), size=style.totals, font=style.number_font)
        _put(sheet.cell(row, 1), label, size)
        sheet.row_dimensions[row].height = height
    for area in ('A3:C4', 'D3:G4', f'K3:{end}3', f'K4:{end}4', 'B5:C5', 'D5:E5', 'G5:J6',
                 *(f'{letter_of(c)}5:{letter_of(c)}6' for c in range(11, last + 1)),
                 *(() if layout.term else ('H3:H4', 'I3:I4')), f'G{page}:J{page}', f'G{total}:J{total}', f'A{note}:{end}{note + 1}'):
        sheet.merge_cells(area)
    for ref, text in (('A3', '工   程   名   稱'), ('J3', '承 包 商'), ('J4', '電    話'), ('A5', '日'), ('A6', '期'), ('B5', '工作人數'),
                      ('D5', '工作時數'), ('B6', '上午'), ('C6', '下午'), ('D6', '上午'), ('E6', '下午'), ('F5', '累計日'), ('F6', '曆天數'),
                      ('G5', '主   要   工   作   項   目'), ('K5', '異常狀況'), ('L5', '因應對策'),
                      *((f'{letter_of(_FIRST_PROGRESS + i)}5', text) for i, text in enumerate(layout.titles)), (f'{end}5', '備註')):
        sheet[ref] = text
    for column in (6, *(() if layout.dispatch else range(11, last))):         # 欄位窄時縮小，不斷成兩行
        for row in (5, 6) if column == 6 else (5,):
            sheet.cell(row, column).alignment = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)
    _put(sheet['D3'], size=style.title, align='left')
    _put(sheet['I4'], size=style.term)
    _put(sheet['G1'], '工 作 月 報 表', 20, None, False, False, bold=style.bold)
    for ref, text in (('K1', None), ('K2', None), (f'B{note + 2}', '承攬包商')):
        _put(sheet[ref], text, style.head, None, False, False)
    for row in (note, note + 1):
        for column in range(1, last + 1):
            sheet.cell(row, column).border = Border(top=_THIN if row == note else None, bottom=_MEDIUM if row > note else None,
                                                    left=_THIN if column == 1 else None, right=_THIN if column == last else None)
    sheet.cell(note, 1).font = Font(name=KAI, size=style.note)
    sheet.cell(note, 1).alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
    for row, height in (*enumerate(style.top_rows, 1), (note, style.note_rows[0]), (note + 1, style.note_rows[1])):
        sheet.row_dimensions[row].height = height
    sheet.page_setup.paperSize, sheet.page_setup.orientation = 9, 'portrait'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0 if layout.dispatch else 1
    if layout.dispatch:                                    # 列高不一，分頁列印、每頁重複表頭
        sheet.print_title_rows = '1:6'
        sheet.oddHeader.right.text = '第&P頁，共&N頁'
    margins = sheet.page_margins
    margins.left, margins.right, margins.top, margins.bottom = style.margins
    sheet.print_options.horizontalCentered = True
    sheet.print_area = f'A1:{end}{note + 2}'
    sheet.freeze_panes = 'A7'


def _fill(sheet, profile: dict, report: MonthReport, layout: Layout, *, plain: bool, previous: str = ''):
    """填入一個月的內容。plain：單月輸出用，全部寫數值、不加底色。"""
    page, style = FIRST_ROW + len(report.days), style_of(profile)
    sheet['K1'] = f'中華民國：{report.year - 1911} 年 {report.month} 月份'
    sheet['K2'] = f'地    點：{government_name(profile["county"])[:3]}'
    sheet['D3'], sheet['K3'], sheet['K4'] = profile['title'], profile['contractor'], profile['phone']
    sheet['H3'], sheet['I3'] = profile['sign_label'], roc_text(parse_day(profile['sign_date']))
    if layout.term:
        sheet['H4'], sheet['I4'] = '工程期限', profile['term_text']
    digits = '0.' + '0' * int(profile['decimals']) + '%' if profile['decimals'] else '0%'
    for index, day in enumerate(report.days):
        row = FIRST_ROW + index
        sheet.cell(row, 1, day.day.day).number_format = '0"."' if layout.dispatch else 'General'
        for name, column in layout.columns.items():
            sheet.cell(row, column).value = day.value[name]
        for hours, people in ((4, 2), (5, 3)):
            number = sheet.cell(row, people).value
            sheet.cell(row, hours).value = (number * HOURS if isinstance(number, (int, float)) else None) if plain \
                else f'={"BC"[people - 2]}{row}*{HOURS}'
        for name in layout.progress:
            sheet.cell(row, layout.columns[name]).number_format = digits
        sheet.row_dimensions[row].height = row_height(style, day.value)
        if not plain:
            for column in range(1, layout.last + 1):
                sheet.cell(row, column).fill = _OFF_FILL if day.off else _NO_FILL
    for column, letter in ((2, 'B'), (3, 'C'), (4, 'D'), (5, 'E')):
        half, times = (column % 2), (HOURS if column > 3 else 1)
        if plain:
            sheet.cell(page, column).value = report.people[half] * times
            sheet.cell(page + 1, column).value = report.people_total[half] * times
        else:
            sheet.cell(page, column).value = f'=SUM({letter}{FIRST_ROW}:{letter}{page - 1})'
            before = report.people_total[half] - report.people[half]
            sheet.cell(page + 1, column).value = f"={letter}{page}+{previous.format(letter) if previous else before * times}"
    sheet.cell(page + 2, 1).value = (DISPATCH_NOTE if layout.dispatch else NOTE) + '\n' + report.summary


def _save(book, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'~{path.stem}.tmp.xlsx')
    try:
        book.save(temp)
        os.replace(temp, path)
    except PermissionError as error:
        raise PermissionError(f'無法寫入「{path.name}」，請先關閉 Excel 再試一次') from error
    finally:
        temp.unlink(missing_ok=True)


# ---------------------------------------------------------------- 寫入
def _free_title(book, title: str, own=None) -> str:
    taken, wanted, number = {s.title.lower() for s in book if s is not own}, title, 2
    while wanted.lower() in taken:
        wanted, number = f'{title[:27]}({number})', number + 1
    return wanted


def _in_contract(profile: dict, report: MonthReport) -> bool:
    """要不要建立這個月的工作表：合約結束後的月份不建；第二份以後的合約，開始前的月份也不建。"""
    begin, end = contract_begin(profile), contract_end(profile)
    return not (end and end < report.days[0].day) and not (profile.get('contract') and begin and begin > report.days[-1].day)


def _intact(sheet, layout: Layout) -> bool:
    """派工欄位和設定一致；在 Excel 插入、刪除過欄位時要重排。"""
    return not layout.dispatch or [t for _c, t in _headers(sheet)[:-1]] == [re.sub(r'\s+', '', t) for t in layout.titles] and \
        _headers(sheet)[-1:] == [(layout.last, '備註')]


def _place(book, sheets: dict, key: tuple) -> int:
    """新工作表接在同一份合約的上個月後面；沒有時排在所有月報之後。"""
    before = [k for k in sheets if k < key]
    return book.index(sheets[max(before)][0]) + 1 if before else len([s for s in book if not s.title.startswith(LOG_SHEET)])


def write_year(path: str | Path, profile: dict, data: dict, reports: dict[int, MonthReport]) -> Path:
    """建立或更新整年度報表；已存在的檔案只更新內容，使用者另外加的工作表與格式保留。版面或派工欄位有變的月份重排，並先留一份備份。"""
    path = Path(path)
    existed = path.is_file()
    book = load_workbook(path) if existed else Workbook()
    if not existed:
        book.remove(book.active)
    old = _logged(book, profile)
    sheets, style, redrawn = _month_sheets(book, profile, old), style_of(profile), False
    name = _log_name(profile)
    log = book[name] if name in book.sheetnames else book.create_sheet(name)
    log.sheet_state = 'hidden'
    log.delete_rows(1, log.max_row)
    log.append(['format', json.dumps(FORMAT)])

    def note(key, value):
        log.append([key, json.dumps(value, ensure_ascii=False)])

    for month, report in reports.items():
        key, layout = (report.year, month), layout_of(profile, report.days[-1].day)
        for day in report.days:                            # 表格沒有這一欄的人工內容另外記下，之後仍讀得回來
            for field_name in sorted(day.manual - set(layout.columns)):
                note(f'keep|{day.day}|{field_name}', day.value[field_name])
        if key not in sheets and not _in_contract(profile, report):
            continue
        wanted = sheet_name(profile, *key)
        sheet, info = sheets.get(key, (None, {}))
        given = info.get('title')
        if sheet is not None and (old.get('format') != FORMAT or info != {'title': given, **layout.saved()} or not _intact(sheet, layout)):
            title, place, redrawn = sheet.title, book.index(sheet), True
            book.remove(sheet)
            sheet = book.create_sheet(title, place)
            _draw(sheet, len(report.days), layout, style)
        if sheet is None:
            sheet = book.create_sheet(_free_title(book, wanted), _place(book, sheets, key))
            _draw(sheet, len(report.days), layout, style)
        elif sheet.title == given:                         # 在 Excel 自己改過標題的不動
            sheet.title = _free_title(book, wanted, sheet)
        if given is None or sheet.title == _free_title(book, wanted, sheet):
            given = sheet.title
        sheet.defined_names[MARK] = DefinedName(MARK, attr_text=_mark(profile, *key), hidden=True)
        sheets[key] = (sheet, info)
        earlier = sheets.get((report.year, month - 1))
        previous = "'{}'!{{}}{}".format(earlier[0].title.replace("'", "''").replace('{', '{{').replace('}', '}}'),
                                        FIRST_ROW + len(reports[month - 1].days) + 1) if earlier else ''
        _fill(sheet, profile, report, layout, plain=False, previous=previous)
        note(f'sheet|{key[0]}|{key[1]}', {'title': given, **layout.saved()})
        for day in report.days:
            for field_name in layout.columns:
                if day.auto.get(field_name) is not None:
                    note(f'{day.day}|{field_name}', day.auto[field_name])
        note(f'{report.days[0].day}|{SUMMARY}', report.summary_auto)
    if redrawn:
        shutil.copy2(path, path.with_name(f'{path.stem}(重排前備份).xlsx'))
    _save(book, path)
    return path


def write_month(path: str | Path, profile: dict, data: dict, report: MonthReport) -> Path:
    """單月輸出：獨立檔案，全部是數值，列印範圍以外沒有內容。"""
    book = Workbook()
    sheet = book.active
    sheet.title = sheet_name(profile, report.year, report.month)
    layout = layout_of(profile, report.days[-1].day)
    _draw(sheet, len(report.days), layout, style_of(profile))
    _fill(sheet, profile, report, layout, plain=True)
    path = Path(path)
    _save(book, path)
    return path


# ---------------------------------------------------------------- 匯入舊月報
_LABELS = {'title': r'工程名稱', 'sign_date': r'(簽訂約|訂約|簽約|開工)日期', 'contractor': r'承包商', 'phone': r'電話',
           'term_text': r'工程期限'}


def _month_blocks(book):
    """逐一找出活頁簿裡的月報（一張工作表可有多個月）：產生 (年, 月, 工作表, 標題列)。"""
    for sheet in book:
        if sheet.title == LOG_SHEET:
            continue
        for cells in sheet.iter_rows(max_col=16):
            for cell in cells:
                found = re.search(r'中華民國\s*[：:]\s*(\d{2,3})\s*年\s*(\d{1,2})\s*月', cell.value) if isinstance(cell.value, str) else None
                if found and 1 <= int(found[2]) <= 12:
                    yield int(found[1]) + 1911, int(found[2]), sheet, cell.row


def _header(sheet, top: int) -> dict:
    values = {}
    for row in range(top, top + 5):
        cells = [c.value for c in sheet[row][:16]]
        for index, text in enumerate(cells):
            label = re.sub(r'\s+', '', text) if isinstance(text, str) else ''
            for key, pattern in _LABELS.items():
                if re.fullmatch(pattern, label):
                    value = next((v for v in cells[index + 1:] if v not in (None, '')), '')
                    values[key] = roc_text(value) if hasattr(value, 'year') else str(value).strip()
                    if key == 'sign_date':
                        values['sign_label'] = label
    return values


def _own_blocks(book, year: int, profile: dict) -> list[tuple]:
    """這份合約各月的月報：[(月, 工作表, 標題列)]。同一個月有好幾張時依工作表標題、工程名稱對應合約；都對不上時，
    第一份合約取標題最短的一張（115-3 而不是 115-3(後擴)），其他合約不匯入。"""
    months: dict[int, list] = {}
    for found_year, month, sheet, top in _month_blocks(book):
        if found_year == year:
            months.setdefault(month, []).append((sheet, top))
    def work(block):
        return re.sub(r'\s+', '', _header(*block).get('title', ''))

    chosen, wanted, names = [], re.sub(r'\s+', '', str(profile.get('title') or '')), set()
    for month, blocks in sorted(months.items(), key=lambda pair: -pair[0]):
        own = [b for b in blocks if re.sub(r'\s+', '', b[0].title) == re.sub(r'\s+', '', sheet_name(profile, year, month))] or \
            [b for b in blocks if wanted and work(b) == wanted]
        names.update(work(b) for b in own)
        if not own and not profile.get('contract'):
            own = sorted(blocks, key=lambda b: len(b[0].title.strip()))
        if own:
            chosen.append((month, *own[0]))
    # 標題有括號、工程名稱又不同的是後續合約（例：114-5(後擴)），第一份合約已找到自己的月份時不算
    return [c for c in chosen if not names or not re.search(r'[(（]', c[1].title) or work(c[1:]) in names]


def read_old_report(path: str | Path, year: int, profile: dict | None = None) -> tuple[dict, dict, list[int]]:
    """讀取以前手工做的月報，回傳 (表頭設定, {(日期, 欄位): 值}, 有內容的月份)。累計日曆天不匯入，由起算日重新計算。
    設定裡沒有的派工列在表頭設定的 dispatch：[(標題, 接在哪個欄位後面)]，依序加入合約設定就會得到相同的欄位名稱。"""
    profile = profile or {}
    names = {re.sub(r'\s+', '', monthly_dispatch.title(profile, f'p{n}')): f'p{n}' for n in monthly_dispatch.plans(profile)}
    fresh: list[tuple[str, str]] = []
    path = Path(path)
    if path.suffix.lower() == '.xls':
        raise ValueError('這是舊版 .xls 檔，請先用 Excel 開啟，另存成 .xlsx 再匯入')
    book = load_workbook(path, data_only=True)
    header, values, months = {}, {}, []
    try:
        for month, sheet, top in _own_blocks(book, year, profile):
            row = next((r for r in range(top, top + 9) if re.fullmatch(r'0?1\.?', str(sheet.cell(r, 1).value or '').strip())), None)
            if row is None:
                continue
            titles = {re.sub(r'\s+', '', str(c.value)): c.column for r in range(row - 2, row) for c in sheet[r][:26] if c.value}
            columns = {'am': 2, 'pm': 3, 'work': titles.get('主要工作項目', 7), 'abnormal': titles.get('異常狀況'),
                       'action': titles.get('因應對策'), 'plan': titles.get('預定進度'), 'actual': titles.get('實際進度'),
                       'remark': titles.get('備註') or titles.get('備')}
            slots, before = {}, 'first'
            for title, column in sorted(titles.items(), key=lambda pair: pair[1]):
                if title not in names and title.endswith(monthly_dispatch.TITLE_END):
                    number = monthly_dispatch.NUMBERS.get(title.removesuffix(monthly_dispatch.TITLE_END), 0)
                    names[title] = 'p' + monthly_dispatch.free_id([n[1:] for n in names.values()], number)
                    fresh.append((title, before))
                if title in names:
                    slots[names[title]] = column
                    before = names[title]
            columns.update(slots)
            if not columns['plan'] and not slots:         # 沒有進度欄的格式不處理
                continue
            months.append(month)
            if month >= max(months):
                header = _header(sheet, top)
            while re.fullmatch(r'\d{1,2}\.?', str(sheet.cell(row, 1).value or '').strip()):
                try:
                    day = date(year, month, int(str(sheet.cell(row, 1).value).strip(' .')))
                except ValueError:
                    break
                for name, column in columns.items():
                    if column:
                        values[day, name] = _plain(sheet.cell(row, column).value)
                row += 1
            for r in range(row, row + 5):
                text = str(sheet.cell(r, 1).value or '')
                if _NOTE_HEAD.match(text):
                    values[date(year, month, 1), SUMMARY] = _NOTE_HEAD.sub('', text).strip()
    finally:
        book.close()
    if fresh:
        header['dispatch'] = fresh
    return header, values, sorted(months)


def differences(reports: dict[int, MonthReport], values: dict, begin: date | None, today: date, carried=()) -> dict:
    """匯入值與程式算出的不同才當作人工內容；相同的繼續由程式更新。合約開始前與今天以後的日期不匯入。"""
    kept, before = {}, {}                                  # before：派工進度前一天的匯入值，沒有變動就不必逐日記成人工內容
    for report in reports.values():
        for day in report.days:
            if day.day > today or (begin and day.day < begin):
                continue
            for name in day.auto:
                if monthly_dispatch.is_progress(name) and (day.day, name) in values:
                    value, last = values[day.day, name], before.get(name, 0)
                    before[name] = value
                    if value is not None and name in carried and not _same(value, last):
                        kept[day.day, name] = value        # 手動的派工：和前一天不同就記，歸零也算
                    if value is None or name in carried:
                        continue
                if (day.day, name) in values and not _same(values[day.day, name], day.auto.get(name)):
                    kept[day.day, name] = values[day.day, name]
        first = (date(report.year, report.month, 1), SUMMARY)
        if first in values and values[first] and first[0] <= today and (not begin or report.days[-1].day >= begin) and not _same(values[first], report.summary_auto):
            kept[first] = values[first]
    return kept
