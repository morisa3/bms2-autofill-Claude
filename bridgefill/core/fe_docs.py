"""資料下載：把基本資料、六張基本照片、檢測資料、缺失照片依指定順序合併成 Word／Excel（PDF 由 Word 轉出）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Cm, Pt

from .errors import IMAGE_ERRORS
from .fe_basic import KIND_NAMES
from .prior_sheet import PriorSheetPlan, photo_entries
from .prior_sheet_docx import (_FONT_NAME, _apply_grid_widths, _fit_photo_size_cm, _new_document, _photo_stream,
                               _render_photo_pages, _render_plan_into_doc, _set_row_cant_split, _set_table_borders,
                               _set_table_fixed_layout, _write_cell)

PAGE_CM = 18.6
HEAD_FILL = 'E7E6E6'

# 輸出項目（鍵 → 名稱）。橋梁基本資料分成主表與構件明細兩項，照片才能排在中間（與現行成果範例相同順序）
ITEMS_NEW = (('basic', '橋梁基本資料（主表）'), ('basic_photo', '六張基本照片'), ('member', '擴建、構件、橋墩、橋孔資料'),
             ('inspect', '最新檢測資料'), ('defect_photo', '缺失照片'))
ITEMS_PRIOR = (('inspect', '前期檢測資料'), ('defect_photo', '前期缺失照片'))
MEMBER_KINDS = ('extended', 'member', 'pier', 'span')


@dataclass
class BridgeBundle:
    """一座橋下載好的內容。"""
    label: str                                   # 「橋梁編號 橋梁名稱 檢測日期」
    name: str
    sheets: list = field(default_factory=list)   # [SiteSheet]
    photos: list = field(default_factory=list)   # 基本照片 [{title, date, note, file}]
    plan: PriorSheetPlan | None = None
    photo_u: set = field(default_factory=set)
    photo_files: dict = field(default_factory=dict)
    photo_plan: PriorSheetPlan | None = None     # 照片用的計畫（檢測資料「僅列有缺失」時仍可附良好／無法檢測的照片）
    check_col: bool = False                      # 檢測資料附「現場核對」手寫欄

    def has(self, item: str) -> bool:
        if item == 'basic':
            return any(s.kind == 'main' for s in self.sheets)
        if item == 'member':
            return any(s.kind in MEMBER_KINDS for s in self.sheets)
        if item == 'basic_photo':
            return any(Path(p.get('file') or '').is_file() for p in self.photos)
        if item == 'inspect':
            return self.plan is not None
        return self.plan is not None and bool(photo_entries(self.plan, self.photo_u))


# ---------------------------------------------------------------- Word

def _table_xml(table) -> str:
    """網站表格 → w:tbl：欄寬等比例放大到頁寬，保留跨欄、跨列與標題底色。"""
    total = sum(table.widths)
    cols = [max(round(w / total * PAGE_CM * 567), 1) for w in table.widths]
    font = f'<w:rFonts w:ascii="{_FONT_NAME}" w:hAnsi="{_FONT_NAME}" w:eastAsia="{_FONT_NAME}" w:cs="{_FONT_NAME}"/>'
    edges = ''.join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                    for s in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
    out = [f'<w:tbl {nsdecls("w")}><w:tblPr><w:tblW w:w="{sum(cols)}" w:type="dxa"/><w:jc w:val="center"/>'
           f'<w:tblBorders>{edges}</w:tblBorders><w:tblLayout w:type="fixed"/>'
           '<w:tblCellMar><w:left w:w="50" w:type="dxa"/><w:right w:w="50" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>',
           ''.join(f'<w:gridCol w:w="{w}"/>' for w in cols), '</w:tblGrid>']
    place = {}
    for c in table.cells:
        for y in range(c.row, c.row + c.rowspan):
            place[(y, c.col)] = (c, y == c.row)
    for y in range(table.rows):
        out.append('<w:tr><w:trPr><w:cantSplit/></w:trPr>')
        x = 0
        while x < len(cols):
            cell, first = place.get((y, x), (None, True))
            span = min(cell.colspan, len(cols) - x) if cell else 1
            title = cell is not None and y == 0 and cell.colspan >= len(cols) and cell.col == 0
            props = f'<w:tcW w:w="{sum(cols[x:x + span])}" w:type="dxa"/>'
            if span > 1:
                props += f'<w:gridSpan w:val="{span}"/>'
            if cell is not None and cell.rowspan > 1:
                props += '<w:vMerge w:val="restart"/>' if first else '<w:vMerge/>'
            if cell is not None and cell.head:
                props += f'<w:shd w:val="clear" w:color="auto" w:fill="{HEAD_FILL}"/>'
            props += '<w:vAlign w:val="center"/>'
            big = title and '資料表(' in cell.text
            size, bold = (26, '<w:b/>') if big else (18, '<w:b/>' if title else '')
            keep = '<w:keepNext/>' if y == 0 and table.rows > 1 else ''     # 表頭不單獨留在頁尾
            align = 'center' if cell is not None and (cell.head or big) else 'left'
            lines = (cell.text.split('\n') if cell is not None and first and cell.text else [''])
            paras = ''.join(
                f'<w:p><w:pPr>{keep}<w:spacing w:before="20" w:after="20"/><w:jc w:val="{align}"/></w:pPr>'
                f'<w:r><w:rPr>{font}{bold}<w:sz w:val="{size}"/></w:rPr>'
                f'<w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>' for line in lines)
            out.append(f'<w:tc><w:tcPr>{props}</w:tcPr>{paras}</w:tc>')
            x += span
        out.append('</w:tr>')
    out.append('</w:tbl>')
    return ''.join(out)


def _gap(doc, size=3):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(size)
    return p


def _add_site_sheets(doc, sheets):
    for sheet in sheets:
        for table in sheet.tables:
            para = _gap(doc)
            para._p.addprevious(parse_xml(_table_xml(table)))


def _add_basic_photos(doc, photos):
    """基本照片：照片在左、標題／日期／說明在右，一頁四張。"""
    widths = [10.2, 2.4, 6.0]
    for n, photo in enumerate(photos):
        table = doc.add_table(rows=3, cols=3)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        _set_table_borders(table)
        _set_table_fixed_layout(table, widths)
        for row, (label, value) in enumerate((('照片標題', photo.get('title')), ('拍照日期', photo.get('date')),
                                              ('照片說明', photo.get('note')))):
            _write_cell(table.cell(row, 1), label, size_pt=9, align=WD_ALIGN_PARAGRAPH.CENTER)
            _write_cell(table.cell(row, 2), value or '', size_pt=9)
            _set_row_cant_split(table.rows[row])
            table.rows[row].height = Cm(2.0)
        box = table.cell(0, 0).merge(table.cell(2, 0))
        para = box.paragraphs[0]
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        try:
            stream, w, h = _photo_stream(Path(photo['file']))
            cw, ch = _fit_photo_size_cm(w, h, widths[0], max_h_cm=5.9, pad_cm=0.3)
            para.add_run().add_picture(stream, width=Cm(cw), **({'height': Cm(ch)} if ch else {}))
        except IMAGE_ERRORS:
            _write_cell(box, '（照片無法開啟）', size_pt=9)
        _apply_grid_widths(table, widths)
        for row in table.rows[:2]:                        # 三列不拆頁
            for tc in row._tr.tc_lst:                     # 含合併格的延續格，否則 Word 仍會拆頁
                for p in tc.p_lst:
                    p.get_or_add_pPr().get_or_add_keepNext()
        _gap(doc, 6)


def _render_item(doc, bundle: BridgeBundle, item: str, include_mark: bool):
    if item == 'basic':
        _add_site_sheets(doc, [s for s in bundle.sheets if s.kind == 'main'])
    elif item == 'member':
        kinds = [s for s in bundle.sheets if s.kind in MEMBER_KINDS]
        for n, sheet in enumerate(kinds):
            if n:
                doc.add_page_break()
            _add_site_sheets(doc, [sheet])
    elif item == 'basic_photo':
        _add_basic_photos(doc, [p for p in bundle.photos if Path(p.get('file') or '').is_file()])
    elif item == 'inspect':
        _render_plan_into_doc(doc, bundle.plan, include_check_col=bundle.check_col)
    else:
        _render_photo_pages(doc, bundle.photo_plan or bundle.plan, bundle.photo_u, bundle.photo_files, include_mark, page_break=False)


def write_docx(bundles, items, path, include_mark: bool = True) -> Path | None:
    """依 items 順序輸出 Word；每個項目、每座橋都從新頁開始。沒有任何內容時不產生檔案，回傳 None。"""
    parts = [(b, i) for b in bundles for i in items if b.has(i)]
    if not parts:
        return None
    labels = {b.label for b, _i in parts}
    doc = _new_document(next(iter(labels)) if len(labels) == 1 else f'橋梁資料彙整（共 {len(labels)} 座）')
    for n, (bundle, item) in enumerate(parts):
        if n:
            doc.add_page_break()
        _render_item(doc, bundle, item, include_mark)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


# ---------------------------------------------------------------- Excel

def _site_sheet_xlsx(ws, sheet):
    """同一工作表放多張欄數不同的表：先求共同欄線，再以合併儲存格還原，版面與網站一致。"""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center, left = (Alignment(horizontal=h, vertical='center', wrap_text=True) for h in ('center', 'left'))
    fill = PatternFill('solid', fgColor=HEAD_FILL)
    edges_of = []
    for table in sheet.tables:
        total, pos, edges = sum(table.widths), 0.0, [0.0]
        for w in table.widths:
            pos += w / total * 100
            edges.append(round(pos, 3))
        edges_of.append(edges)
    grid = [0.0]
    for e in sorted({e for edges in edges_of for e in edges}):
        if e - grid[-1] >= 1.2:                                    # 差距很小的欄線視為同一條
            grid.append(e)
    near = lambda e: min(range(len(grid)), key=lambda i: abs(grid[i] - e))
    for i in range(1, len(grid)):
        ws.column_dimensions[get_column_letter(i)].width = max((grid[i] - grid[i - 1]) * 1.15, 1.5)
    units = lambda text: sum(2.1 if ord(ch) > 255 else 1.1 for ch in text)
    top, lines_of = 1, {}                                          # 合併儲存格不會自動調整列高：依文字長度估列數
    for table, edges in zip(sheet.tables, edges_of):
        for c in table.cells:
            a, b = near(edges[c.col]) + 1, near(edges[min(c.col + c.colspan, len(edges) - 1)])
            b = max(a, b)
            y1, y2 = top + c.row, top + c.row + c.rowspan - 1
            cell = ws.cell(y1, a)
            if cell.value or type(cell).__name__ == 'MergedCell':   # 太窄而重疊的欄：併入左邊那格，不遺失文字
                anchor = next((ws.cell(r.min_row, r.min_col) for r in ws.merged_cells.ranges
                               if cell.coordinate in r), cell)
                if c.text:
                    anchor.value = f'{anchor.value or ""} {c.text}'.strip()
                continue
            title = c.row == 0 and c.col == 0 and c.colspan >= len(table.widths)
            for y in range(y1, y2 + 1):
                for x in range(a, b + 1):
                    ws.cell(y, x).border = border
            if c.rowspan == 1:
                room = max((grid[b] - grid[a - 1]) * 1.15, 1.5)
                need = sum(max(1, -int(-units(line) // room)) for line in c.text.split('\n'))
                lines_of[y1] = max(lines_of.get(y1, 1), need)
            cell.value = c.text
            cell.data_type = 's'                                    # 一律當文字，避免「=」開頭被當成公式
            cell.font = Font(name=_FONT_NAME, size=13 if title and '資料表(' in c.text else 9, bold=title)
            cell.alignment = center if c.head or title else left
            if c.head:
                cell.fill = fill
            if b > a or y2 > y1:
                ws.merge_cells(start_row=y1, start_column=a, end_row=y2, end_column=b)
        top += table.rows + 1
    for y, count in lines_of.items():
        ws.row_dimensions[y].height = 4 + 13 * count if y > 1 else 22
    ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 9, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _put_picture(ws, anchor, path, max_w, max_h):
    from openpyxl.drawing.image import Image as XlImage
    stream, w, h = _photo_stream(Path(path), max_px=900)
    if not isinstance(stream, BytesIO):
        raise ValueError('照片無法開啟')
    picture = XlImage(stream)
    scale = min(max_w / w, max_h / h)
    picture.width, picture.height = round(w * scale), round(h * scale)
    ws.add_image(picture, anchor)


def _photo_rows_xlsx(ws, heads, rows, text_widths):
    """照片清單：前幾欄文字、後面每張照片一欄。rows：[(文字…], [照片檔…])]"""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for i, (head, width) in enumerate(zip(heads, text_widths), 1):
        cell = ws.cell(1, i, head)
        cell.font, cell.alignment, cell.border = Font(name=_FONT_NAME, size=10, bold=True), wrap, border
        cell.fill = PatternFill('solid', fgColor=HEAD_FILL)
        ws.column_dimensions[get_column_letter(i)].width = width
    for y, (texts, files) in enumerate(rows, 2):
        for x, value in enumerate(texts, 1):
            cell = ws.cell(y, x, str(value or ''))
            cell.data_type = 's'
            cell.font, cell.alignment, cell.border = Font(name=_FONT_NAME, size=9), wrap, border
        ws.row_dimensions[y].height = 150
        for n, path in enumerate(files):
            letter = get_column_letter(len(texts) + 1 + n)
            ws.column_dimensions[letter].width = 38
            try:
                _put_picture(ws, f'{letter}{y}', path, 255, 178)
            except IMAGE_ERRORS:
                ws.cell(y, len(texts) + 1 + n, '（照片無法開啟）')
    ws.freeze_panes = 'A2'


def write_xlsx(bundles, items, path, include_mark: bool = True) -> Path | None:
    from openpyxl import Workbook
    from .prior_sheet_xlsx import add_prior_sheet, sheet_name
    parts = [(b, i) for b in bundles for i in items if b.has(i)]
    if not parts:
        return None
    many = len({b.label for b, _i in parts}) > 1
    wb, used = Workbook(), set()
    wb.remove(wb.active)
    for bundle, item in parts:
        def name(text):
            return sheet_name(f'{bundle.name[:14]}-{text}' if many else text, used)
        if item in ('basic', 'member'):
            for sheet in bundle.sheets:
                if (sheet.kind == 'main') == (item == 'basic'):
                    _site_sheet_xlsx(wb.create_sheet(name(KIND_NAMES[sheet.kind])), sheet)
        elif item == 'basic_photo':
            _photo_rows_xlsx(wb.create_sheet(name('基本照片')), ('照片標題', '拍照日期', '照片說明'),
                             [((p.get('title'), p.get('date'), p.get('note')), [p['file']]) for p in bundle.photos
                              if Path(p.get('file') or '').is_file()], (18, 13, 24))
        elif item == 'inspect':
            add_prior_sheet(wb, bundle.plan, used, bundle.check_col,
                            sheet=f'{bundle.name[:14]}-檢測資料' if many else '檢測資料')
        else:
            rows = []
            for title, block, e in photo_entries(bundle.photo_plan or bundle.plan, bundle.photo_u):
                files = [bundle.photo_files[u] for u in e.photos if u in bundle.photo_files
                         and Path(bundle.photo_files[u]).is_file() and (include_mark or '_mark.' not in u.lower())]
                where = ' / '.join(str(e.columns.get(c)) for c in block.id_columns if e.columns.get(c))
                rows.append(((title, block.display_name, where, ' '.join((e.d, e.e, e.r, e.u)), e.deterioration or ('' if e.is_defect else e.status), e.remark), files))
            _photo_rows_xlsx(wb.create_sheet(name('缺失照片')), ('區段', '構件', '位置／編號', 'D E R U', '劣化類型', '備註'),
                             rows, (16, 16, 14, 10, 20, 30))
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out


# ---------------------------------------------------------------- 輸出檔案安排

MERGE_MODES = (('bridge', '每座橋合併成一份'), ('item', '每個項目各自一份'), ('all', '全部橋合併成一份'))


def plan_files(bundles, items, merge: str, stamp: str, names: dict) -> list[tuple[str, list, list]]:
    """[(檔名（不含副檔名）, 橋, 項目)]；只列出有內容的檔案，同名時加編號。"""
    jobs = []
    if merge == 'all':
        jobs = [(f'{stamp}-資料彙整-{len(bundles)}座', list(bundles), list(items))]
    elif merge == 'item':
        jobs = [(f'{b.label}-{names.get(i, i)}', [b], [i]) for b in bundles for i in items]
    else:
        jobs = [(b.label, [b], list(items)) for b in bundles]
    out, used = [], set()
    for stem, some, wanted in jobs:
        if not any(b.has(i) for b in some for i in wanted):
            continue
        name, n = stem, 2
        while name in used:
            name, n = f'{stem}({n})', n + 1
        used.add(name)
        out.append((name, some, wanted))
    return out


def export_files(bundles, items, merge, formats, out_dir, stamp, names, include_mark=True) -> tuple[list[Path], str]:
    """依合併方式與格式（docx／pdf／xlsx）輸出，回傳 (產生的檔案, PDF 轉檔失敗說明)。PDF 批次轉檔，共用同一個 Word。"""
    import tempfile

    from .prior_sheet_docx import PdfConvertError
    from .prior_sheet_pdf import convert_many_docx_to_pdf
    out_dir = Path(out_dir)
    created, pairs = [], []
    with tempfile.TemporaryDirectory(prefix='fe-') as temp:
        for n, (stem, some, wanted) in enumerate(plan_files(bundles, items, merge, stamp, names)):
            if 'docx' in formats or 'pdf' in formats:
                target = out_dir / f'{stem}.docx' if 'docx' in formats else Path(temp) / f'{n:03d}.docx'
                made = write_docx(some, wanted, target, include_mark)
                if made and 'docx' in formats:
                    created.append(made)
                if made and 'pdf' in formats:
                    pairs.append((made, out_dir / f'{stem}.pdf'))
            if 'xlsx' in formats:
                made = write_xlsx(some, wanted, out_dir / f'{stem}.xlsx', include_mark)
                if made:
                    created.append(made)
        problem = ''
        if pairs:
            try:
                created.extend(convert_many_docx_to_pdf(pairs))
            except PdfConvertError as error:             # Word／Excel 已經輸出，不因為 PDF 失敗而作廢
                created.extend(error.created)
                problem = str(error)
    return created, problem
