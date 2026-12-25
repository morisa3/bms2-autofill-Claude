"""工作月報附件：苗栗逐橋清單（Excel）、雲林定期檢測進度報告（Word）。"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

from . import paper_records
from .monthly_calc import MonthReport, percent, required, town_counts, town_of
from .monthly_profile import contract_begin, parse_day, short_town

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
    records = [r for day, rows in paper_records.first_by_day(data['records'], begin).items() if day <= last for r in rows]
    done = town_counts(profile, records)
    plan = required(profile, data)
    rows = []
    for number, town in enumerate([*plan, *(t for t in done if t not in plan)], 1):
        car, walk, note = plan.get(town, (0, 0, ''))
        count = done.get(town, 0)
        rows.append((number, short_town(town), car, walk, count, count - car - walk if count > car + walk else '', note))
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
    rows = town_rows(profile, data, report)
    start, days = parse_day(profile['start_date']), int(profile['duration'] or 0)
    last = next((d for d in reversed(report.days) if d.value['work']), report.days[-1])
    texts = []
    if start:
        text = f'檢測作業已於{start.year - 1911}年{start.month}月{start.day}日開始，應檢測車行橋梁計{rows[-1][2]}座，人行橋梁計{rows[-1][3]}座'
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


ATTACHMENTS = {'雲林': ('附件、定期檢測進度報告.docx', lambda path, p, d, r: write_progress_report(path, p, d, r)),
               '苗栗': ('附件一、橋梁定期檢測報表.xlsx', lambda path, p, d, r: write_bridge_list(path, p, r))}
