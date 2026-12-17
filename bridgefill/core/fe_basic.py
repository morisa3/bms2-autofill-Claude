"""網站「橋梁基本資料 → 輸出Word檔案」：讀 zip 內的五種資料表與挑選最新日期的六張基本照片。

zip 內的 .doc 實際上是 HTML 表格（主表、擴建、構件、橋墩、橋孔；有多筆擴建時後三種各有數份），
這裡只取表格內容與欄寬，不執行也不載入檔案中的任何連結。
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import html as lxml_html

KINDS = (('main', '(主表)', '基本資料'), ('extended', '(擴建資料表)', '擴建資料'), ('member', '(構件資料表)', '構件資料'),
         ('pier', '(橋墩資料表)', '橋墩資料'), ('span', '(橋孔資料表)', '橋孔資料'))
KIND_NAMES = {key: name for key, _mark, name in KINDS}
MAX_FILES, MAX_BYTES = 200, 60 * 1024 * 1024


@dataclass
class SiteCell:
    row: int
    col: int
    rowspan: int
    colspan: int
    text: str
    head: bool = False


@dataclass
class SiteTable:
    cells: list
    rows: int
    widths: list                      # 各欄相對寬度

    def title(self):
        return self.cells[0].text if self.cells else ''


@dataclass
class SiteSheet:
    kind: str
    name: str                         # 來源檔名
    tables: list = field(default_factory=list)


def word_export_url(inventory_id) -> str:
    return f'https://bms2.iot.gov.tw/bms3/basic/inventory/word/{int(inventory_id)}/'


def site_bridge_code(source: str) -> str:
    """基本資料頁的「橋梁編號」欄。"""
    found = lxml_html.fromstring(source or '<html></html>').xpath('//input[@name="bridge_id"]/@value')
    return found[0].strip() if found else ''


def _width(td):
    """儲存格寬度（pt）：style 比 width 屬性可靠（網站主表的 width 屬性會超過整張表）。"""
    m = re.search(r'(?<![-\w])width:\s*([\d.]+)\s*(pt|cm|mm|px)', td.get('style') or '')
    if m:
        return float(m[1]) * {'pt': 1, 'cm': 28.35, 'mm': 2.835, 'px': 0.75}[m[2]]
    m = re.fullmatch(r'([\d.]+)(?:px)?', (td.get('width') or '').strip())
    return float(m[1]) * 0.75 if m else 0.0


def _cell_text(td):
    for br in td.iter('br'):
        br.tail = '\n' + (br.tail or '')
    blocks = td.xpath('.//p') or [td]
    lines = []
    for block in blocks:
        for line in (block.text_content() or '').replace('\xa0', ' ').split('\n\n'):
            line = re.sub(r'\s+', ' ', line).strip()
            if line:
                lines.append(line)
    return '\n'.join(lines)


def _is_head(td):
    m = re.search(r'background(?:-color)?:\s*#([0-9a-fA-F]{6})', td.get('style') or '')
    return bool(m) and m[1].lower() != 'ffffff'


def _span(td, name):
    try:
        return min(max(int(td.get(name) or 1), 1), 100)
    except ValueError:
        return 1


def parse_table(node) -> SiteTable | None:
    taken, cells, widths = set(), [], []
    trs = node.xpath('./tr|./tbody/tr|./thead/tr')
    for y, tr in enumerate(trs):
        x = 0
        for td in tr.xpath('./td|./th'):
            while (y, x) in taken:
                x += 1
            cs, rs = _span(td, 'colspan'), min(_span(td, 'rowspan'), len(trs) - y)
            taken.update((y + j, x + i) for j in range(rs) for i in range(cs))
            cells.append(SiteCell(y, x, rs, cs, _cell_text(td), _is_head(td)))
            widths.append(_width(td))
            x += cs
    cols = max((c.col + c.colspan for c in cells), default=0)
    if not cols:
        return None
    solved = [0.0] * cols
    blank_rows = {y for y in range(len(trs)) if not any(c.text for c in cells if c.row <= y < c.row + c.rowspan)}
    # 有內容的單欄格優先，其次是網站放在最後一列只用來定欄寬的空白列，最後才由跨欄格推算；
    # 主表第二區的空白列寬度合計遠超過整張表（網站範本的錯誤），這種空白列不採用
    limit = _width(node) * 1.25
    bad = {y for y in blank_rows if limit and sum(w for c, w in zip(cells, widths) if c.row == y) > limit}
    order = [i for i in sorted(range(len(cells)), key=lambda i: (cells[i].colspan, cells[i].row in blank_rows))
             if cells[i].row not in bad]
    for i in order:
        c, w = cells[i], widths[i]
        unknown = [k for k in range(c.col, c.col + c.colspan) if not solved[k]]
        if w and unknown:
            rest = max(w - sum(solved[c.col:c.col + c.colspan]), 6.0 * len(unknown))
            for k in unknown:
                solved[k] = rest / len(unknown)
    known = [w for w in solved if w]
    fill = sum(known) / len(known) if known else 1.0
    solved = [w or fill for w in solved]
    keep = [y for y in range(len(trs)) if y not in blank_rows]     # 整列空白只是定欄寬用，不輸出
    new_row = {y: n for n, y in enumerate(keep)}
    out = []
    for c in cells:
        inside = [y for y in range(c.row, c.row + c.rowspan) if y in new_row]
        if inside:
            out.append(SiteCell(new_row[inside[0]], c.col, len(inside), c.colspan, c.text, c.head))
    return SiteTable(out, len(keep), solved) if keep else None


def parse_site_doc(source: str, name: str = '') -> SiteSheet | None:
    """一個 .doc（HTML）→ 資料表；不是橋梁基本資料的檔案回傳 None。照片表不取（照片另外從照片簿下載）。"""
    if not re.search(r'<(?:html|table)\b', source or '', re.I):
        return None
    doc = lxml_html.fromstring(source)
    title = re.sub(r'\s+', '', ' '.join(t.text_content() for t in doc.xpath('(//table)[1]')))[:60].replace('（', '(').replace('）', ')')
    kind = next((key for key, mark, _n in KINDS if mark in title), '')
    if not kind:
        return None
    tables = [parse_table(t) for t in doc.xpath('//table') if not t.xpath('.//img') and not t.xpath('ancestor::table')]
    return SiteSheet(kind, name, [t for t in tables if t is not None])


def _zip_name(info):
    if info.flag_bits & 0x800:
        return info.filename
    raw = info.filename.encode('cp437', 'replace')
    for code in ('utf-8', 'cp950'):
        try:
            return raw.decode(code)
        except UnicodeDecodeError:
            continue
    return info.filename


def extract_word_zip(path: str | Path, dest: str | Path) -> list[Path]:
    """把網站 zip 內的 .doc 存到 dest（只取檔名、不沿用壓縮檔內的路徑；限制檔數與大小）。回傳存好的檔案。"""
    dest = Path(dest)
    saved, total = [], 0
    with zipfile.ZipFile(path) as pack:
        infos = [i for i in pack.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
            raise ValueError('網站輸出的壓縮檔過大，未解開')
        for info in infos:
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', re.split(r'[\\/]', _zip_name(info))[-1]).strip(' .')
            if not name.lower().endswith(('.doc', '.html', '.htm')):
                continue
            with pack.open(info) as stream:
                data = stream.read(MAX_BYTES + 1)
            total += len(data)
            if total > MAX_BYTES:
                raise ValueError('網站輸出的壓縮檔過大，未解開')
            dest.mkdir(parents=True, exist_ok=True)
            (dest / name).write_bytes(data)
            saved.append(dest / name)
    if not saved:
        raise ValueError('網站輸出的壓縮檔內沒有基本資料檔')
    return saved


def load_sheets(folder: str | Path) -> list[SiteSheet]:
    """brigdeFEdata 內的網站原始檔 → 依主表、擴建、構件、橋墩、橋孔排好的資料表。"""
    order = [key for key, *_ in KINDS]
    natural = lambda s: [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]
    sheets = []
    for path in sorted(Path(folder).glob('*.doc'), key=lambda p: natural(p.name)):
        sheet = parse_site_doc(path.read_bytes().decode('utf-8', 'replace'), path.name)
        if sheet is not None:
            sheets.append(sheet)
    return sorted(sheets, key=lambda s: order.index(s.kind))


def main_values(sheets) -> dict:
    """主表第一張表的「標題 → 值」（橋梁名稱、橋梁編號、二代系統ID…）。"""
    values = {}
    main = next((s for s in sheets if s.kind == 'main'), None)
    for table in (main.tables if main else []):
        for row in range(table.rows):
            line = sorted((c for c in table.cells if c.row == row), key=lambda c: c.col)
            for a, b in zip(line, line[1:]):
                if a.head and not b.head:
                    values.setdefault(re.sub(r'\s+', '', a.text), b.text)
    return values


# ---------------------------------------------------------------- 六張基本照片

SLOTS = ('橋頭', '橋尾', '上游', '下游', '左側', '右側')


def photo_slot(title: str) -> str:
    """標題 → 方位（橋頭近端／橋尾遠端／往外上游／橋左側照…）；認不出來回傳空字串。"""
    text = re.sub(r'\s+', '', str(title or ''))
    for slot in SLOTS:
        if slot in text or (slot in ('左側', '右側') and slot[0] in text):
            return slot
    return ''


def is_leak_photo(title: str) -> bool:
    return '漏電' in str(title or '')


def latest_six(photos: list[dict]) -> list[dict]:
    """照片簿照片 → 最新日期那一組的基本照片（最多六張，依照片簿順序）；漏電檢測照片不取。"""
    usable = [p for p in photos if p.get('image_url') and p.get('date') and not is_leak_photo(p.get('title'))]
    if not usable:
        return []
    newest = max(p['date'] for p in usable)
    group, seen = [], set()
    for p in usable:
        if p['date'] != newest:
            continue
        key = re.sub(r'\s+', '', p.get('title') or '')
        if key not in seen:                      # 同一天同標題重複上傳：只取一張
            seen.add(key)
            group.append(p)
    rank = {s: i for i, s in enumerate(SLOTS)}
    group.sort(key=lambda p: rank.get(photo_slot(p.get('title')), len(SLOTS)))
    return group[:6]
