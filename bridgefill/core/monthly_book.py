"""工作月報的年度活頁簿（workspace\\report\\{縣市政府}）：建立、讀回人工修改、更新，以及單月輸出。

隱藏工作表「程式紀錄」記下程式上次填的值；格子內容和它不同就是人工改過的，不論在程式或 Excel 裡改都會保留。"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as letter_of

from . import monthly_dispatch
from .monthly_calc import HOURS, SUMMARY, MonthReport, bridge_total
from .monthly_profile import government_name, roc_text, parse_day
from .storage import safe_segment

LOG_SHEET = '程式紀錄'
_COMMON = {'am': 2, 'pm': 3, 'cal': 6, 'work': 7, 'abnormal': 11, 'action': 12}
FIRST_ROW = 7
WIDTHS = (5.4, 8.9, 8.7, 8.6, 8.7, 8.9, 13.7, 14.6, 15.6, 14.7, 12.3, 12.3)
NOTE = '當月成果說明：'
DISPATCH_NOTE = '備註說明：(如橋下占用、河道植生…等)'
_NOTE_HEAD = re.compile(r'^\s*(當月成果(說明|報告)|備註說明)\s*[：:]?\s*(\(如橋下[^\n)]*\)[ \t]*)?\n?\s*')
_THIN, _MEDIUM = Side(style='thin'), Side(style='medium')
_OFF_FILL = PatternFill('solid', fgColor='FFEFEFEF')
_NO_FILL = PatternFill(fill_type=None)


@dataclass(frozen=True)
class Layout:
    """欄位位置。派工格式（臺中）的年度報表固定留 10 次派工的位置、沒用到的隱藏，中途增加派工時舊月份不必搬欄。"""
    columns: dict                                          # {欄位: 第幾欄}
    progress: tuple                                        # 進度欄的欄位，依序
    last: int                                              # 備註（最後一個列印的欄）
    dispatch: bool

    @property
    def helpers(self) -> int:
        return self.last + 2                               # 當日座數、累計座數、應檢座數（與基本進度）


def layout_of(profile: dict, month_end: date | None = None) -> Layout:
    """month_end：單月輸出，派工格式只列這個月以前開始的派工。"""
    dispatch = monthly_dispatch.by_dispatch(profile)
    if dispatch:
        progress = tuple(monthly_dispatch.in_month(profile, month_end)) if month_end else monthly_dispatch.FIELDS
    else:
        progress = ('plan', 'actual')
    columns = {**_COMMON, **{name: 13 + i for i, name in enumerate(progress)}, 'remark': 13 + len(progress)}
    last = columns['remark']
    return Layout(columns if dispatch else {**columns, 'base': last + 5}, progress, last, dispatch)


def _titles(layout: Layout) -> list[str]:
    return [monthly_dispatch.title(n) for n in layout.progress] if layout.dispatch else ['預定進度', '實際進度']


def book_path(report_dir: str | Path, county: str, year: int) -> Path:
    gov = government_name(county)
    return Path(report_dir) / safe_segment(gov) / f'{year - 1911}年度{gov}工作月報表.xlsx'


def sheet_name(year: int, month: int) -> str:
    return f'{year - 1911}.{month:02d}'


def _same(a, b) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    clean = [str(x or '').replace('\r\n', '\n').strip() if not isinstance(x, (int, float)) else x for x in (a, b)]
    return clean[0] == clean[1]


def _plain(value):
    if isinstance(value, str):
        return value.replace('\r\n', '\n').strip() or None
    return int(value) if isinstance(value, float) and value.is_integer() and abs(value) > 1 else value


def read_manual(path: str | Path, profile: dict) -> dict:
    """讀回年度報表裡人工改過的格子。"""
    columns = layout_of(profile).columns
    path = Path(path)
    if not path.is_file():
        return {}
    book = load_workbook(path, data_only=True)
    if LOG_SHEET not in book.sheetnames:
        raise ValueError(f'{path.name} 不是本程式建立的年度報表，請改名或移到別的資料夾')
    auto = {str(k): json.loads(v) for k, v in book[LOG_SHEET].iter_rows(max_col=2, values_only=True) if k and v}
    manual = {}
    for sheet in book:
        found = re.fullmatch(r'(\d{2,3})\.(\d{1,2})', sheet.title)
        if not found:
            continue
        year, month = int(found[1]) + 1911, int(found[2])
        for row in range(FIRST_ROW, FIRST_ROW + 31):
            number = sheet.cell(row, 1).value
            if not isinstance(number, int):
                break
            day = date(year, month, number)
            for name, column in columns.items():
                value = _plain(sheet.cell(row, column).value)
                if not _same(value, auto.get(f'{day}|{name}')):
                    manual[day, name] = value
        rows = [r for r in range(FIRST_ROW + 28, FIRST_ROW + 36) if _NOTE_HEAD.match(str(sheet.cell(r, 1).value or ''))]
        if rows:
            text = _NOTE_HEAD.sub('', str(sheet.cell(rows[0], 1).value)).strip()
            first = date(year, month, 1)
            if not _same(text, auto.get(f'{first}|{SUMMARY}')):
                manual[first, SUMMARY] = text
    book.close()
    return manual


def _style(cell, size=12, align='center', wrap=True, border=True):
    cell.font = Font(name='標楷體', size=size)
    cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=wrap)
    if border:
        cell.border = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _layout(sheet, count: int, layout: Layout):
    """建立一個月的空白版面（儲存格合併、框線、列高、列印設定），之後只更新內容。"""
    last, end = layout.last, letter_of(layout.last)
    widths = (*WIDTHS, *[12.3] * len(layout.progress), 12.3 if layout.dispatch else 31.1, 4, 16, 16, 16)
    if layout.dispatch:
        widths = (*widths[:6], 9.8, 12.2, 18.9, 43.5, *widths[10:])
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[sheet.cell(1, index).column_letter].width = width
    page, total, note = FIRST_ROW + count, FIRST_ROW + count + 1, FIRST_ROW + count + 2
    for row in range(3, note):
        for column in range(1, last + 1):
            _style(sheet.cell(row, column))
    for row in range(FIRST_ROW, page):
        sheet.row_dimensions[row].height = 40
        for column in (7, last):
            sheet.cell(row, column).alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
        for name in layout.progress:
            sheet.cell(row, layout.columns[name]).number_format = '0.00%'
        sheet.merge_cells(start_row=row, end_row=row, start_column=7, end_column=10)
        for column in range(layout.helpers, layout.helpers + 3):
            _style(sheet.cell(row, column))
    for area in ('A3:C4', 'D3:G4', f'K3:{end}3', f'K4:{end}4', 'B5:C5', 'D5:E5', 'G5:J6',
                 *(f'{letter_of(c)}5:{letter_of(c)}6' for c in range(11, last + 1)),
                 f'G{page}:J{page}', f'G{total}:J{total}', f'A{note}:{end}{note + 1}'):
        sheet.merge_cells(area)
    for ref, text, size in (('G1', '工 作 月 報 表', 20), ('A3', '工   程   名   稱', 14), ('J3', '承 包 商', 14), ('J4', '電    話', 14),
                            ('A5', '日', 14), ('A6', '期', 14), ('B5', '工作人數', 14), ('D5', '工作時數', 14), ('B6', '上午', 14),
                            ('C6', '下午', 14), ('D6', '上午', 14), ('E6', '下午', 14), ('F5', '累計日', 14), ('F6', '曆天數', 14),
                            ('G5', '主   要   工   作   項   目', 14), ('K5', '異常狀況', 14), ('L5', '因應對策', 14),
                            *((f'{letter_of(13 + i)}5', text, 14) for i, text in enumerate(_titles(layout))), (f'{end}5', '備註', 14),
                            (f'A{page}', '本頁合計', 10), (f'A{total}', '彙計', 12),
                            *((f'{letter_of(layout.helpers + i)}6', text, 12)
                              for i, text in enumerate(('實際檢測橋數', '累計檢測橋數', '預計檢測橋數')))):
        sheet[ref] = text
        _style(sheet[ref], size, border=ref not in ('G1',), wrap=ref != 'G1')
    sheet['G1'].alignment = Alignment(vertical='center')
    for ref in ('K1', 'K2', f'B{note + 2}'):
        _style(sheet[ref], 14, None, wrap=False, border=False)
    sheet[f'B{note + 2}'] = '承攬包商'
    for row in (note, note + 1):
        for column in range(1, last + 1):
            sheet.cell(row, column).border = Border(top=_THIN if row == note else None, bottom=_MEDIUM if row > note else None,
                                                    left=_THIN if column == 1 else None, right=_THIN if column == last else None)
    sheet.cell(note, 1).font = Font(name='標楷體', size=14)
    sheet.cell(note, 1).alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
    sheet.row_dimensions[1].height, sheet.row_dimensions[2].height, sheet.row_dimensions[6].height = 28, 20, 28
    sheet.row_dimensions[note + 1].height = 108
    sheet.page_setup.paperSize, sheet.page_setup.orientation = 9, 'portrait'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0 if layout.dispatch else 1
    if layout.dispatch:                                    # 列高不一，分頁列印、每頁重複表頭
        sheet.print_title_rows = '1:6'
        sheet.oddHeader.right.text = '第&P頁，共&N頁'
    sheet.page_margins.left = sheet.page_margins.right = 0.5
    sheet.page_margins.top, sheet.page_margins.bottom = 0.4, 0.4
    sheet.print_area = f'A1:{end}{note + 2}'
    sheet.freeze_panes = 'A7'


def _height(row, layout: Layout) -> float:
    lines = max(sum(max(1, -(-len(part) // width)) for part in str(row.value[name] or '').split('\n'))
                for name, width in (('work', 38 if layout.dispatch else 27), ('remark', 5 if layout.dispatch else 14), ('abnormal', 5), ('action', 5)))
    return max(40, lines * 17 + 6)


def _fill(sheet, profile: dict, data: dict, report: MonthReport, layout: Layout, *, plain: bool, previous: str = ''):
    """填入一個月的內容。plain：單月輸出用，全部寫數值、不加底色與輔助欄。"""
    count, total = len(report.days), bridge_total(profile, data)
    page = FIRST_ROW + count
    sheet['K1'] = f'中華民國：{report.year - 1911} 年 {report.month} 月份'
    sheet['K2'] = f'地    點：{government_name(profile["county"])[:3]}'
    sheet['D3'], sheet['K3'], sheet['K4'] = profile['title'], profile['contractor'], profile['phone']
    sheet['H3'], sheet['I3'] = profile['sign_label'], roc_text(parse_day(profile['sign_date']))
    sheet['H4'], sheet['I4'] = ('工程期限', profile['term_text']) if profile['term_text'] else (None, None)
    if 'base' in layout.columns:
        sheet.cell(6, layout.columns['base']).value = '基本進度'
    if layout.dispatch and not plain:
        shown = monthly_dispatch.used(profile)
        for name in layout.progress:
            sheet.column_dimensions[letter_of(layout.columns[name])].hidden = name not in shown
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
        if 'base' in layout.columns:
            sheet.cell(row, layout.columns['base']).number_format = '0.00##%'
        sheet.row_dimensions[row].height = min(409, _height(day, layout))
        if not plain:
            for column in range(1, layout.last + 1):
                sheet.cell(row, column).fill = _OFF_FILL if day.off else _NO_FILL
            begun = day.value['am'] is not None or day.done
            for column, value in enumerate((day.done, day.total_done, total), layout.helpers):
                sheet.cell(row, column).value = value if begun else None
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


def write_year(path: str | Path, profile: dict, data: dict, reports: dict[int, MonthReport]) -> Path:
    """建立或更新整年度報表；已存在的檔案只更新內容，使用者另外加的工作表與格式保留。"""
    path = Path(path)
    if path.is_file():
        book = load_workbook(path)
    else:
        book = Workbook()
        book.remove(book.active)
    log = book[LOG_SHEET] if LOG_SHEET in book.sheetnames else book.create_sheet(LOG_SHEET)
    log.sheet_state = 'hidden'
    log.delete_rows(1, log.max_row)
    layout = layout_of(profile)
    for month, report in reports.items():
        name = sheet_name(report.year, month)
        if name not in book.sheetnames:
            _layout(book.create_sheet(name, month - 1), len(report.days), layout)
        previous = f"'{sheet_name(report.year, month - 1)}'!{{}}{FIRST_ROW + len(reports[month - 1].days) + 1}" if month > 1 else ''
        _fill(book[name], profile, data, report, layout, plain=False, previous=previous)
        for day in report.days:
            for field in layout.columns:
                if day.auto.get(field) is not None:
                    log.append([f'{day.day}|{field}', json.dumps(day.auto[field], ensure_ascii=False)])
        log.append([f'{report.days[0].day}|{SUMMARY}', json.dumps(report.summary_auto, ensure_ascii=False)])
    _save(book, path)
    return path


def write_month(path: str | Path, profile: dict, data: dict, report: MonthReport) -> Path:
    """單月輸出：獨立檔案，全部是數值，不連到年度報表。"""
    book = Workbook()
    sheet = book.active
    sheet.title = sheet_name(report.year, report.month)
    layout = layout_of(profile, report.days[-1].day)
    _layout(sheet, len(report.days), layout)
    _fill(sheet, profile, data, report, layout, plain=True)
    for row in range(5, FIRST_ROW + 31):
        for column in range(layout.helpers, layout.helpers + 4):
            sheet.cell(row, column).value, sheet.cell(row, column).border = None, Border()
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


def read_old_report(path: str | Path, year: int) -> tuple[dict, dict, list[int]]:
    """讀取以前手工做的月報，回傳 (表頭設定, {(日期, 欄位): 值}, 有內容的月份)。累計日曆天不匯入，由起算日重新計算。"""
    path = Path(path)
    if path.suffix.lower() == '.xls':
        raise ValueError('這是舊版 .xls 檔，請先用 Excel 開啟，另存成 .xlsx 再匯入')
    book = load_workbook(path, data_only=True)
    header, values, months, slots = {}, {}, [], set()
    try:
        for found_year, month, sheet, top in _month_blocks(book):
            if found_year != year or month in months:
                continue
            row = next((r for r in range(top, top + 9) if re.fullmatch(r'0?1\.?', str(sheet.cell(r, 1).value or '').strip())), None)
            if row is None:
                continue
            titles = {re.sub(r'\s+', '', str(c.value)): c.column for r in range(row - 2, row) for c in sheet[r][:26] if c.value}
            columns = {'am': 2, 'pm': 3, 'work': titles.get('主要工作項目', 7), 'abnormal': titles.get('異常狀況'),
                       'action': titles.get('因應對策'), 'plan': titles.get('預定進度'), 'actual': titles.get('實際進度'),
                       'remark': titles.get('備註') or titles.get('備')}
            columns.update({f'p{n}': titles.get(f'{word}派工作進度') for n, word in enumerate(monthly_dispatch.NUMERALS, 1)})
            slots.update(n for n in range(1, monthly_dispatch.SLOTS + 1) if columns[f'p{n}'])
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
    if slots:
        header['dispatch'] = sorted(slots)
    return header, values, sorted(months)


def differences(reports: dict[int, MonthReport], values: dict, begin: date | None, today: date, carried=()) -> dict:
    """匯入值與程式算出的不同才當作人工內容；相同的繼續由程式更新。合約開始前與今天以後的日期不匯入。"""
    kept, before = {}, {}                                  # before：派工進度前一天的匯入值，沒有變動就不必逐日記成人工內容
    for report in reports.values():
        for day in report.days:
            if day.day > today or (begin and day.day < begin):
                continue
            for name in day.auto:
                if name in monthly_dispatch.FIELDS and (day.day, name) in values:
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
