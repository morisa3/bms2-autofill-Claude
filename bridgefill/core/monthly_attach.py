"""工作月報附件：苗栗逐橋清單（Excel）、雲林定期檢測進度報告（Word）。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

from . import monthly_rail, paper_records
from .monthly_calc import MonthReport, bridge_total, percent, required, town_counts, town_of, walk_total
from .monthly_profile import contract_begin, duration_of, government_name, parse_day, short_town

LIST_COLUMNS = ('項次', '日期', '鄉鎮', '橋梁名稱', '檢測人員', '備註')
TOWN_COLUMNS = ('項次', '行政區', '應檢車行', '應檢人行', '累積完成', '差異', '異動簡述')


def bridge_rows(profile: dict, report: MonthReport) -> list[tuple]:
    rows = []
    for number, record in enumerate(report.records, 1):
        day = date.fromisoformat(record['inspect_date'][:10])
        rows.append((number, f'{day.year}/{day.month}/{day.day}', short_town(town_of(profile, record)), record.get('name', ''),
                     '、'.join(paper_records.people_of(record.get('inspectors', ''))), ''))
    return rows


def town_rows(profile: dict, data: dict, report: MonthReport) -> list[tuple]:
    """各行政區應檢與截至月底的累積完成；最後一列總計。"""
    last, begin = report.days[-1].day, contract_begin(profile)
    records = [r for day, rows in paper_records.first_by_day(data['records'], begin).items() if day <= last for r in rows if not r.get('walk')]
    done = town_counts(profile, records)
    plan = required(profile, data)
    rows = []
    for number, town in enumerate([*plan, *(t for t in done if t not in plan)], 1):
        car, walk, note = plan.get(town, (0, 0, ''))
        count = done.get(town, 0)
        rows.append((number, short_town(town), car, walk, count, count - car if count > car else '', note))
    rows.append(('總計', '', *(sum(r[i] or 0 for r in rows) for i in (2, 3, 4)), '', ''))
    return rows


def write_bridge_list(path: str | Path, profile: dict, report: MonthReport) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = f'{report.month}月'
    line = Side(style='thin')
    sheet.append([f'附件一、橋梁定期檢測{report.month}月份報表'])
    sheet.merge_cells('A1:F1')
    sheet.append([])
    sheet.append(LIST_COLUMNS)
    for row in bridge_rows(profile, report):
        sheet.append(row)
    for cells in sheet.iter_rows(min_row=1):
        for cell in cells:
            cell.font = Font(name='標楷體', size=16 if cell.row == 1 else 12, bold=cell.row == 1)
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            if cell.row >= 3:
                cell.border = Border(left=line, right=line, top=line, bottom=line)
    for letter, width in zip('ABCDEF', (7, 13, 10, 32, 24, 16)):
        sheet.column_dimensions[letter].width = width
    sheet.print_title_rows = '3:3'
    sheet.page_setup.paperSize, sheet.page_setup.orientation = 9, 'portrait'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path


def _text(paragraph, text, size=12, bold=False, align=None):
    run = paragraph.add_run(text)
    run.font.size, run.font.bold, run.font.name = Pt(size), bold, 'Times New Roman'
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '標楷體')
    paragraph.paragraph_format.space_after = Pt(4)
    if align is not None:
        paragraph.alignment = align
    return paragraph


def progress_paragraphs(profile: dict, data: dict, report: MonthReport) -> list[str]:
    start, days = parse_day(profile['start_date']), duration_of(profile)
    last = next((d for d in reversed(report.days) if d.value['work']), report.days[-1])
    texts = []
    if start:
        text = f'檢測作業已於{start.year - 1911}年{start.month}月{start.day}日開始，應檢測車行橋梁計{bridge_total(profile, data)}座，人行橋梁計{walk_total(profile, data)}座'
        if days:
            end = start + timedelta(days=days - 1)
            text += f'，契約規定應於工期{days}日曆天內({end.year - 1911}年{end.month}月{end.day}日前)完成'
        texts.append(text + '。')
    counts = '、'.join(f'{town}{n}座' for town, n in town_counts(profile, report.records).items())
    done = f'本月外業檢測{counts}，共完成{report.done}座橋梁' if counts else '本月無外業檢測'
    texts.append(f'{done}，累計完成{report.total_done}座橋梁。預定進度{percent(last.value["plan"], profile["decimals"])}，'
                 f'實際進度{percent(last.value["actual"], profile["decimals"])}。')
    day = last.day
    texts.append(f'橋梁檢測數量如下表說明(截至{day.year - 1911}年{day.month}月{day.day}日)：')
    return texts


def write_progress_report(path: str | Path, profile: dict, data: dict, report: MonthReport) -> Path:
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2)
    section.top_margin = section.bottom_margin = Cm(2)
    center = WD_ALIGN_PARAGRAPH.CENTER
    month = f'{report.year - 1911}年{report.month}月份月報'
    _text(section.header.paragraphs[0], f'{profile["title"]}　{month}　附件、定期檢測進度報告', 9)
    _text(document.add_paragraph(), profile['title'], 16, True, center)
    _text(document.add_paragraph(), month, 14, True, center)
    _text(document.add_paragraph(), '附件、定期檢測進度報告', 14, True, center)
    _text(document.add_paragraph(), '一、檢測進度報告：', 14, True)
    for text in progress_paragraphs(profile, data, report):
        _text(document.add_paragraph(), text).paragraph_format.first_line_indent = Cm(0.85)
    rows = town_rows(profile, data, report)
    table = document.add_table(rows=1 + len(rows), cols=len(TOWN_COLUMNS))
    table.style, table.alignment, table.autofit = 'Table Grid', 1, False
    titles = ('行政區', '', '應檢測車行橋梁數量(座)', '應檢測人行橋梁數量(座)', '累積完成數量(座)', '差異數量(座)', '異動簡述')
    for index, values in enumerate([titles, *rows]):
        for column, (value, width) in enumerate(zip(values, (1.2, 2, 2.9, 2.9, 2.5, 2, 3.5))):
            cell = table.cell(index, column)
            cell.width = Cm(width)
            _text(cell.paragraphs[0], str(value), 11, index in (0, len(rows)), center).paragraph_format.space_after = Pt(0)
    for index in (0, len(rows)):
        table.cell(index, 0).merge(table.cell(index, 1))
        for extra in table.cell(index, 0).paragraphs[1:]:
            extra._element.getparent().remove(extra._element)
    header = table.rows[0]._tr.get_or_add_trPr()
    header.append(header.makeelement(qn('w:tblHeader'), {}))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


REPORT_COLUMNS = ('項次', '橋梁編號', '橋梁名稱', '行政區', '道路等級', '橋梁總長', '橋孔數', '結構型式', '檢測日期', 'U≧3構件', '預計維修時程')
OPINION_COLUMNS = ('項次', '橋梁編號', '橋梁名稱', '檢測員意見', '行政區')


def _slash(day: date) -> str:
    return f'{day.year}/{day.month}/{day.day}'


def _next_year(day: date) -> date:
    """一年後的前一天（2026/9/22 → 2027/9/21）。"""
    try:
        return day.replace(year=day.year + 1) - timedelta(days=1)
    except ValueError:                                     # 2/29
        return date(day.year + 1, 2, 28)


def rail_unknown(profile: dict, report: MonthReport, details: dict) -> list[str]:
    return monthly_rail.unknown(_ordered(profile, report, details))


def _ordered(profile: dict, report: MonthReport, details: dict) -> list[tuple[dict, dict]]:
    """依橋梁編號排列（1-019、2-006、16-009）；沒有編號的排最後。"""
    def key(pair):
        numbers = [int(n) for n in re.findall(r'\d+', pair[1].get('code', ''))]
        return not numbers, numbers, pair[0].get('inspect_date', '')
    return sorted(((r, details.get(str(r.get('key')), {})) for r in report.records), key=key)


def report_rows(profile: dict, report: MonthReport, details: dict) -> list[tuple]:
    rows = []
    for number, (record, detail) in enumerate(_ordered(profile, report, details), 1):
        day = date.fromisoformat(record['inspect_date'][:10])
        count = detail.get('serious')
        rows.append((f'{number}.', detail.get('code', ''), record.get('name', ''), town_of(profile, record), detail.get('grade', ''),
                     detail.get('length', ''), detail.get('spans', ''), detail.get('structure', ''), _slash(day),
                     '' if count is None else count or '-', _slash(_next_year(day))))
    return rows


def opinion_rows(profile: dict, report: MonthReport, details: dict) -> list[tuple]:
    return [(number, detail.get('code', ''), record.get('name', ''), detail.get('opinion') or '', town_of(profile, record))
            for number, (record, detail) in enumerate(_ordered(profile, report, details), 1)]


def _table(document, titles, rows, widths, size, left=()):
    table = document.add_table(rows=1 + len(rows), cols=len(titles))
    table.style, table.alignment, table.autofit = 'Table Grid', 1, False
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)
    for row, values in zip(table.rows, [titles, *rows]):
        for column, (cell, value, width) in enumerate(zip(row.cells, values, widths)):
            cell.width = Cm(width)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            align = None if column in left and values is not titles else WD_ALIGN_PARAGRAPH.CENTER
            _text(cell.paragraphs[0], str(value), size, False, align).paragraph_format.space_after = Pt(0)
        row._tr.get_or_add_trPr().append(row._tr.makeelement(qn('w:cantSplit'), {}))
    head = table.rows[0]._tr.get_or_add_trPr()
    head.append(head.makeelement(qn('w:tblHeader'), {}))


def write_month_report(path: str | Path, profile: dict, data: dict, report: MonthReport, details: dict) -> Path:
    """臺中「○月檢測報表」。"""
    document = Document()
    section = document.sections[0]
    section.orientation, section.page_width, section.page_height = WD_ORIENT.LANDSCAPE, Cm(29.7), Cm(21)
    section.left_margin = section.right_margin = Cm(1)
    section.top_margin = section.bottom_margin = Cm(2)
    _text(document.add_paragraph(), f'{government_name(profile["county"])}建設局橋梁檢測{report.year - 1911}年度{report.month}月報表', 16, False,
          WD_ALIGN_PARAGRAPH.CENTER)
    total, note = bridge_total(profile, data), profile['report_note']
    _text(document.add_paragraph(), f'本年度預計完成橋梁檢測數：{total}座' + (f'({note})' if note else ''))
    done = f'{report.total_done / total * 100:.2f}'.rstrip('0').rstrip('.') if total else '—'
    _text(document.add_paragraph(), f'本年度累計完成橋梁檢測數：{report.total_done}座　　累計進度：{done}%')
    _table(document, REPORT_COLUMNS, report_rows(profile, report, details), (1.4, 2.2, 4.6, 2, 2.4, 2.2, 1.8, 3.2, 2.6, 2.2, 3), 11)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


def write_opinions(path: str | Path, profile: dict, report: MonthReport, details: dict) -> Path:
    """臺中「附錄一」：本月檢測橋梁的檢測員意見。"""
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(1.5)
    section.top_margin = section.bottom_margin = Cm(1.8)
    _text(document.add_paragraph(), '附錄一', 16, False, WD_ALIGN_PARAGRAPH.CENTER)
    _table(document, OPINION_COLUMNS, opinion_rows(profile, report, details), (1.2, 2.3, 3.2, 9.3, 2), 11, left=(3,))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


@dataclass(frozen=True)
class Attachment:
    title: str
    file: str                                              # 檔名（前面加上「115年9月」）
    columns: tuple
    widths: tuple                                          # 畫面欄寬
    rows: object                                           # (profile, data, report, details) → 各列
    write: object                                          # (path, profile, data, report, details)
    note: str
    needs_details: bool = False
    optional: bool = False                                 # 沒有符合的橋時不產出


ATTACHMENTS = {
    '雲林': (Attachment('附件、定期檢測進度報告', '附件、定期檢測進度報告.docx', TOWN_COLUMNS, (56, 80, 90, 90, 90, 70, 240),
                      lambda p, d, r, _x: town_rows(p, d, r), lambda path, p, d, r, _x: write_progress_report(path, p, d, r),
                      '依檢測紀錄產生，應檢數與異動簡述在「合約設定」修改'),),
    '苗栗': (Attachment('附件一、橋梁定期檢測報表', '附件一、橋梁定期檢測報表.xlsx', LIST_COLUMNS, (56, 90, 90, 200, 160, 80),
                      lambda p, _d, r, _x: bridge_rows(p, r), lambda path, p, _d, r, _x: write_bridge_list(path, p, r), '依檢測紀錄產生'),),
    '臺中': (Attachment('檢測報表', '檢測報表.docx', REPORT_COLUMNS, (50, 80, 150, 70, 80, 70, 60, 120, 90, 70, 100),
                      lambda p, _d, r, x: report_rows(p, r, x), write_month_report,
                      '橋梁資料取自這台電腦掃描過的檔案，空白的橋請先掃描本期或用「資料下載」下載', True),
           Attachment('附錄一、檢測員意見', '附錄一、檢測員意見.docx', OPINION_COLUMNS, (50, 80, 150, 520, 80),
                      lambda p, _d, r, x: opinion_rows(p, r, x), lambda path, p, _d, r, x: write_opinions(path, p, r, x),
                      '檢測員意見取自這台電腦的本期掃描，空白的橋請先掃描本期或用「資料下載」下載', True),
           Attachment('護欄高度不足', '橋梁護欄高度不足1.1公尺者.docx', ('序號', '橋梁名稱', '道路等級', '護欄高度', '人行道', '現況照片'),
                      (56, 190, 100, 90, 120, 200), lambda p, _d, r, x: monthly_rail.rail_rows(_ordered(p, r, x)),
                      lambda path, p, _d, r, x: monthly_rail.write_rail(path, _ordered(p, r, x), p['contractor'], _text),
                      '設有人行道、且護欄低於 1.1 公尺的車行橋；沒有符合的橋時不產出', True, True)),
}
