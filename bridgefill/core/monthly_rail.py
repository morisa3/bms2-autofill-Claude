"""臺中月報「橋梁設置人行道護欄高度不足 1.1 公尺」：設有人行道、且護欄低於 1.1 公尺的車行橋與現況照片。"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm

from .list_fields import railing_height
from .opinion import detect_sidewalk

STANDARD = Decimal('1.1')
LOW_WORD = '高度不足'
MAX_PHOTOS = 2                                             # 每座橋最多放幾張
PHOTO_BOX = (8.8, 6.6)                                     # 照片最大寬、高（公分）
COLUMNS = ('序號', '橋梁名稱', '道路等級', '護欄高度', '現況照片')
WIDTHS = (1.2, 2.5, 2.3, 2.3, 9.3)
_HAS_WALK = re.compile(r'(?:(?<![無未沒])設有|(?<![無未沒設])有)\s*([(（]地面劃線[)）])?\s*人行道')
_NO_WALK = re.compile(r'(?:無|沒有|未設有?)\s*人行道')


def sidewalk_of(scan: dict, opinion: str) -> str:
    """有沒有人行道：'有'、'有(地面劃線)'、'無'；看不出來回傳空白。先看「緣石或人行道」，再看檢測員意見。"""
    if detect_sidewalk(current_scan=scan):
        return '有'
    found = _HAS_WALK.search(str(opinion or ''))
    if found:
        return '有(地面劃線)' if found[1] else '有'
    return '無' if _NO_WALK.search(str(opinion or '')) else ''


def _low_defects(scan: dict) -> list[dict]:
    return [d for row in scan.get('rows') or [] if '護欄' in str(row.get('component') or '')
            for d in row.get('defects') or [] if isinstance(d, dict) and LOW_WORD in str((d.get('fields') or {}).get('remark') or '')]


def rail_info(scan: dict, opinion: str) -> dict:
    """{low, height（cm 文字）, sidewalk, urls（護欄高度不足那幾筆的實拍照片）}。"""
    defects = _low_defects(scan)
    try:
        height = Decimal(railing_height(scan))
    except InvalidOperation:
        height = None
    urls = [str(u) for d in defects for u in d.get('photos') or [] if not re.search(r'_mark\.', str(u), re.I)]
    return {'low': height < STANDARD if height is not None else bool(defects),
            'height': f'{(height * 100).normalize():f}cm' if height is not None else '',
            'sidewalk': sidewalk_of(scan, opinion), 'urls': list(dict.fromkeys(urls))[:MAX_PHOTOS]}


def pick(ordered: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """要列入的橋：[(檢測紀錄, 橋梁資料)] 中設有人行道且護欄低於 1.1 公尺的。"""
    return [(r, d) for r, d in ordered if (d.get('rail') or {}).get('low') and d['rail']['sidewalk'].startswith('有')]


def unknown(ordered: list[tuple[dict, dict]]) -> list[str]:
    """護欄不足、但看不出有沒有人行道的橋。"""
    return [r.get('name', '') for r, d in ordered if (d.get('rail') or {}).get('low') and not d['rail']['sidewalk']]


def rail_rows(ordered) -> list[tuple]:
    rows = []
    for number, (record, detail) in enumerate(pick(ordered), 1):
        rail = detail['rail']
        have = sum(Path(p).is_file() for p in rail.get('files') or [])
        photos = f'{have} 張' if have else f'{len(rail["urls"])} 張，產出時下載' if rail['urls'] else '沒有照片，請在 Word 補上'
        rows.append((f'{number}.', record.get('name', ''), detail.get('grade', ''), rail['height'], rail['sidewalk'], photos))
    return rows


def write_rail(path: str | Path, ordered, contractor: str, put_text) -> Path:
    """每張照片一列，同一座橋的左側四欄上下合併；照片縮小後放入，不改原檔。put_text：月報附件共用的文字寫法。"""
    from .prior_sheet_docx import _photo_stream
    center = WD_ALIGN_PARAGRAPH.CENTER
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(1.7)
    section.top_margin = section.bottom_margin = Cm(2)
    put_text(section.footer.paragraphs[0], contractor, 9, False, WD_ALIGN_PARAGRAPH.RIGHT)
    put_text(document.add_paragraph(), '橋梁設置人行道(自行車道)護欄高度不足1.1公尺', 16, True, center)
    table = document.add_table(rows=1, cols=len(COLUMNS))
    table.style, table.alignment, table.autofit = 'Table Grid', 1, False
    for cell, title in zip(table.rows[0].cells, COLUMNS):
        put_text(cell.paragraphs[0], title, 12, False, center)
    head = table.rows[0]._tr.get_or_add_trPr()
    head.append(head.makeelement(qn('w:tblHeader'), {}))
    for number, (record, detail) in enumerate(pick(ordered), 1):
        rail, first = detail['rail'], len(table.rows)
        for photo in [p for p in rail.get('files') or [] if Path(p).is_file()] or [None]:
            row = table.add_row()
            row.height, row.height_rule = Cm(PHOTO_BOX[1] + 0.2), WD_ROW_HEIGHT_RULE.AT_LEAST
            row._tr.get_or_add_trPr().append(row._tr.makeelement(qn('w:cantSplit'), {}))
            holder = row.cells[4].paragraphs[0]
            holder.alignment = center
            source, width, height = _photo_stream(Path(photo)) if photo else (None, 0, 0)
            if width and height:
                scale = min(PHOTO_BOX[0] / width, PHOTO_BOX[1] / height)
                holder.add_run().add_picture(source, width=Cm(width * scale), height=Cm(height * scale))
        for column, text in enumerate((f'{number}.', record.get('name', ''), detail.get('grade', ''), rail['height'])):
            cell = table.cell(first, column)
            if len(table.rows) - 1 > first:
                cell = cell.merge(table.cell(len(table.rows) - 1, column))
                for extra in cell.paragraphs[1:]:
                    extra._element.getparent().remove(extra._element)
            put_text(cell.paragraphs[0], text, 12, False, center)
    for column, width in zip(table.columns, WIDTHS):
        column.width = Cm(width)
    for row in table.rows:
        for cell, width in zip(row.cells, WIDTHS):
            cell.width, cell.vertical_alignment = Cm(width), WD_ALIGN_VERTICAL.CENTER
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path
