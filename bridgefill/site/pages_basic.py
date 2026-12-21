"""基本資料、跨距／版／梁、淨高、數量核對與維修紀錄頁面解析。

（由 pages.py 拆出。）
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal
from .pages import (
    BASIC_FIELDS,
    bridge_label,
    ComponentRow,
    DEFECT,
    GOOD,
    UNABLE,
    _FIELD_SKIP,
    grid,
    header_key,
    number,
    parse_distribution,
    text,
    tree,
)


@dataclass
class BasicData:
    values: dict           # 欄位 id → 值
    spans: list            # 依跨距分配展開的各孔長度
    problems: list = field(default_factory=list)


def parse_basic_data(source):
    doc = tree(source)
    values = {}
    for name in BASIC_FIELDS:
        node = next(iter(doc.xpath(f'//input[@id="{name}"]')), None)
        if node is not None:
            values[name] = (node.get('value') or '').strip()
    # 是否為跨水橋：可修改時為下拉選單 #river_cross，已有河道資料時為隱藏欄位
    # 橋梁清單核對用：路線（下拉選定或自行輸入）、道路等級、跨越物體、總橋孔數、所在縣市
    route = doc.xpath('//select[@name="route"]//option[@selected]')
    route_text = doc.xpath('//input[@name="route_text"]/@value')
    values['route'] = (text(route[0]) if route and text(route[0]) else (route_text[0].strip() if route_text else ''))
    for name in ('road_lv', 'crossover', 'spans'):
        found = doc.xpath(f'//input[@name="{name}"]/@value')
        if found:
            values[name] = found[0].strip()
    county = doc.xpath('//select[@name="county"]//option[@selected]')
    if county:
        values['county'] = text(county[0])
    choice = doc.xpath('//select[@id="river_cross" or @name="river_cross"]//option[@selected]')
    hidden = doc.xpath('//input[@name="river_cross" or @id="river_cross"]/@value')
    if choice or hidden:
        values['river_cross'] = text(choice[0]) if choice else hidden[0].strip()
    spans, problems = [], []
    if values.get('distribution'):
        try:
            spans = parse_distribution(values['distribution'])
        except ValueError as error:
            problems.append(str(error))
    fields = basic_page_fields(doc)
    if fields:
        values['site_fields'] = fields             # 基本資料頁全部欄位（標籤 → 顯示值），供 CAD 等外部腳本使用
        values['cad'] = cad_summary(fields, values)
    return BasicData(values, spans, problems)


def basic_page_fields(doc):
    """基本資料頁每個「標題格 → 內容格」的顯示值（唯讀解析，不含按鈕與異動申請 up_* 欄）：
    下拉選單取選定項目文字、輸入框取值（多個以空白連接，例：竣工年月 89 4）、純文字格取文字（例：主梁型式、腐蝕等級）。"""
    found = {}
    # 網站載入後才用 JavaScript 選定的值（轄下機關、所在區鄉、結構型式、附掛管線…）：setNameValue('town','鹿谷')、setCheckbox("structure[]",'梁式橋')
    scripted = {}
    for script in doc.xpath('//script/text()'):
        for name, value in re.findall(r"""set(?:NameValue|Checkbox)\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]*)['"]""", script):
            if value.strip():
                scripted.setdefault(name, []).append(value.strip())
    for th in doc.xpath('//th'):
        label = re.sub(r'[\s*＊]+', '', text(th))
        td = th.getnext()
        if not label or td is None or td.tag != 'td' or label in _FIELD_SKIP or label in found:
            continue
        names = [n for n in td.xpath('.//input/@name | .//select/@name | .//textarea/@name') if n]
        if names and all(n.startswith('up_') for n in names):
            continue                                   # 異動申請欄（空白的重複欄位）
        parts = []
        for el in td.xpath('.//select | .//input | .//textarea'):
            kind = (el.get('type') or '').lower()
            if el.tag == 'select':
                chosen = el.xpath('.//option[@selected]')
                if chosen and text(chosen[0]):
                    parts.append(text(chosen[0]))
            elif el.tag == 'textarea':
                if (el.text or '').strip():
                    parts.append(el.text.strip())
            elif kind in ('button', 'submit', 'image', 'file') or (el.get('name') or '').endswith('_type'):
                continue
            elif kind in ('checkbox', 'radio'):
                if el.get('checked') is not None and (el.get('value') or '').strip():
                    parts.append(el.get('value').strip())
            elif (el.get('value') or '').strip():
                parts.append(el.get('value').strip())
        has_controls = bool(td.xpath('.//select | .//input[not(@type="hidden")] | .//textarea'))
        if not parts:
            parts = [v for n in names for v in scripted.get(n, [])]
        parts = list(dict.fromkeys(parts))
        if label == '竣工年月' and len(parts) == 2:
            value = f'{parts[0]}年{parts[1]}月'
        elif label.endswith('里程') and len(parts) == 2:
            value = f'{parts[0]}K+{parts[1]}M'
        elif parts:
            value = ' '.join(parts)
        else:
            value = '' if has_controls else text(td)       # 有選單／勾選框但沒選：空白（不把全部選項當值）
        value = re.sub(r'\s+', ' ', value).strip()
        if value:
            found[label] = value
    for label, value in list(found.items()):          # 箱涵的基本資料頁：箱涵名稱 → 也記成橋梁名稱（CAD、核對沿用）
        found.setdefault(bridge_label(label), value)
    if scripted.get('structure[]') and not found.get('結構型式'):     # 結構型式在巢狀勾選表內，直接取網站選定值
        found['結構型式'] = '、'.join(dict.fromkeys(scripted['structure[]']))
    return found


def cad_summary(fields, values=None):
    """CAD 腳本用的橋梁摘要（欄名比照維修案清單：系統ID、鄉鎮、橋梁名稱、橋梁總長、淨寬、跨距分配、主梁型式、
    竣工／橋齡、路線、腐蝕等級(碳鋼／鋅)、跨越物體、管理機關、轄下機關、橋頭／橋尾 GPS、參考地標）。網站沒有的欄位留空。"""
    values = values or {}
    get = lambda *keys: next((fields[k] for k in keys if fields.get(k)), '')  # noqa: E731
    built = get('竣工年月')
    year = re.match(r'^\s*(\d{2,3})', built)
    from datetime import date
    age = str(date.today().year - 1911 - int(year[1])) if year else ''
    w_min, w_max = values.get('width_min', ''), values.get('width_max', '')
    width = w_min if not w_max or w_max == w_min else f'{w_min}~{w_max}'
    return {
        '系統ID': get('系統ID'), '橋梁名稱': get('橋梁名稱'), '橋梁編號': get('橋梁編號'),
        '所在縣市': get('所在縣市'), '鄉鎮': get('所在區鄉'),
        '橋梁總長(M)': values.get('total_length', '') or get('橋梁總長'),
        '淨寬(M)': width, '跨距分配': values.get('distribution', '') or get('跨距分配'),
        '總橋孔數': get('總橋孔數'), '結構型式': get('結構型式'), '主梁材質': get('主梁材質'), '主梁型式': get('主梁型式'),
        '竣工年月': built, '竣工年': year[1] if year else (built or ''), '橋齡': age,
        '竣工/橋齡': f'{year[1]}/{age}' if year else (built or ''),
        '路線': values.get('route', '') or get('路線'), '道路等級': get('道路等級'),
        '腐蝕等級(碳鋼)': get('腐蝕等級(碳鋼)'), '腐蝕等級(鋅)': get('腐蝕等級(鋅)'),
        '跨越物體': get('跨越物體'), '管理機關': get('管理機關'), '轄下機關': get('轄下機關'),
        '橋頭GPS經度': get('橋頭GPS經度'), '橋頭GPS緯度': get('橋頭GPS緯度'),
        '橋尾GPS經度': get('橋尾GPS經度'), '橋尾GPS緯度': get('橋尾GPS緯度'),
        '參考地標': get('參考地標'),
    }


@dataclass
class Span:
    code: str
    structure: str
    lanes: str
    length: Decimal | None
    full_width: Decimal | None
    girder_url: str
    span_id: str
    slab_url: str = ''        # 「橋面板(n)」按鈕（橋面板厚度）；箱涵為「頂板(n)」
    net_width: Decimal | None = None   # 淨寬(M)（網站橋孔表有提供時一併擷取）
    bottom_url: str = ''      # 箱涵「底板(n)」按鈕（底板厚度）


def parse_spans(source):
    """橋孔資料表：依表頭找「橋孔編號、跨距(M)、淨寬(M)、全寬(M)」，主梁明細連結取自同列「主梁(n)」按鈕。"""
    doc = tree(source)
    for table in doc.xpath('//table'):
        rows, cells = grid(table)
        for y in range(len(rows)):
            heads = [header_key(text(c)) if c is not None else '' for c in cells[y]]
            if '橋孔編號' in heads and any(h.startswith('跨距') for h in heads):
                col = {h: i for i, h in enumerate(heads)}
                length = next(i for i, h in enumerate(heads) if h.startswith('跨距'))
                width = next((i for i, h in enumerate(heads) if h.startswith('全寬')), None)
                net_w = next((i for i, h in enumerate(heads) if h.startswith('淨寬')), None)
                spans = []
                for row_cells, row in zip(cells[y + 1:], rows[y + 1:]):
                    code = text(row_cells[col['橋孔編號']])
                    if not code:
                        continue
                    girder = next(iter(row.xpath('.//a[starts-with(normalize-space(.),"主梁")]/@href')), '')
                    slab = next(iter(row.xpath('.//a[(starts-with(normalize-space(.),"橋面板") or '
                                               'starts-with(normalize-space(.),"頂板")) and '
                                               'not(contains(., "批次"))]/@href')), '')
                    bottom = next(iter(row.xpath('.//a[starts-with(normalize-space(.),"底板") and '
                                                 'not(contains(., "批次"))]/@href')), '')
                    spans.append(Span(code, text(row_cells[col['結構型式']]) if '結構型式' in col else '',
                                      text(row_cells[col['車道數']]) if '車道數' in col else '',
                                      number(text(row_cells[length])),
                                      number(text(row_cells[width])) if width is not None else None,
                                      girder, re.search(r'span_id,(\d+)', girder)[1] if 'span_id,' in girder else '',
                                      slab,
                                      number(text(row_cells[net_w])) if net_w is not None else None, bottom))
                return spans
    return []


def parse_slabs(source):
    """橋面板明細（橋孔資料表點「橋面板(n)」後）：table#main 的
    「橋面板編號、橋面板材質、橋面板厚度(公分)、保護層厚度(公分)」（箱涵「頂板(n)」「底板(n)」頁為頂板／底板厚度(公分)）→ [(橋面板編號, 厚度公分)]（厚度不是數字的略過）。"""
    doc = tree(source)
    table = next(iter(doc.xpath('//table[@id="main"]')), None)
    if table is None:
        return []
    rows, cells = grid(table)
    heads = [header_key(text(c)) for c in cells[0]] if cells else []
    col = next((i for i, h in enumerate(heads) if h.startswith(('橋面板厚度', '頂板厚度', '底板厚度'))), None)
    if col is None:
        return []
    code = next((i for i, h in enumerate(heads) if h in ('橋面板編號', '頂板編號', '底板編號')), None)
    found = []
    for row in cells[1:]:
        value = number(text(row[col])) if col < len(row) and row[col] is not None else None
        if value is not None and value > 0:
            found.append((text(row[code]) if code is not None and row[code] is not None else '', value))
    return found


def parse_girders(source):
    """主梁明細頁：table#main 的主梁編號（例：S1G1、S1G2）；根數即筆數。"""
    doc = tree(source)
    table = next(iter(doc.xpath('//table[@id="main"]')), None)
    if table is None:
        return []
    rows, cells = grid(table)
    heads = [header_key(text(c)) for c in cells[0]] if cells else []
    if '主梁編號' not in heads:
        return []
    col = heads.index('主梁編號')
    return [text(r[col]) for r in cells[1:] if r[col] is not None and text(r[col])]


def parse_clearance(comment):
    """檢測員意見中的淨高：單跨 `H=7.5m` 或無 `H=` 之 `橋下淨高:2.55m`，多跨 `P1=7.5m`。空白值（`P1=m`）回傳 None。"""
    found = {}
    for key, value in re.findall(r'(?<![A-Za-z0-9])(H|P\d+)\s*[=＝:：]\s*([\d.]*)\s*m', comment or '', flags=re.I):
        found[key.upper()] = number(value) if value else None
    if not found:
        m = re.search(
            r'淨高[ \t]*(?:[\(（][^\)）]*[\)）])?[ \t]*(?:[:：=＝][ \t]*(?:約[ \t]*)?|[約為][ \t]*|[ \t]+)(\d+(?:\.\d+)?)[ \t]*(?:m|公尺)?(?![A-Za-z0-9.])',
            comment or '', re.I,
        )
        if m:
            found['H'] = number(m[1])
    return found


@dataclass
class CountCheck:
    row: ComponentRow
    expected: int | None
    read: int
    ok: bool
    message: str


def check_count(row, defects):
    """比對「詳細資料(n)」與第一級實際讀到的筆數。D＝1／E＝0 的列，n＝1 是照片紀錄，不算缺失。"""
    ids = [d.method_id for d in defects if d.method_id]
    duplicate = sorted({i for i in ids if ids.count(i) > 1})
    if duplicate:
        return CountCheck(row, row.count, len(defects), False, f'讀到重複 ID：{"、".join(duplicate)}')
    if row.status in (GOOD, UNABLE) and not any(d.status == DEFECT for d in defects):
        return CountCheck(row, row.count, len(defects), True, f'{row.status}，無缺失')
    if row.count is None:
        return CountCheck(row, None, len(defects), False, '找不到詳細資料筆數')
    if len(defects) < row.count:
        return CountCheck(row, row.count, len(defects), False, f'網站 {row.count} 筆，只讀到 {len(defects)} 筆，請重掃')
    if len(defects) > row.count:
        return CountCheck(row, row.count, len(defects), False, f'網站 {row.count} 筆，讀到 {len(defects)} 筆')
    return CountCheck(row, row.count, len(defects), True, '')


@dataclass
class RepairRecord:
    inspect_date: str      # 觸發維修的檢測日期
    u: str
    component: str
    position: str
    number: str
    deterioration: str
    method: str
    amount: str
    unit: str
    start: str
    finish: str

    @property
    def year(self):
        """維修年度（民國）：完工日期，沒有用開工、檢測日期。"""
        for value in (self.finish, self.start, self.inspect_date):
            found = re.match(r'(\d{4})', value or '')
            if found:
                return int(found[1]) - 1911
        return None


def parse_repairs(source):
    """維修紀錄搜尋結果（/repair/repair_damage/result/inventory_id,N/）：依表頭讀出各筆維修。只讀取，不點檢視／修改／刪除。"""
    doc = tree(source)
    for table in doc.xpath('//table'):
        rows, cells = grid(table)
        for y in range(len(rows)):
            heads = [header_key(text(c)) if c is not None else '' for c in cells[y]]
            if '構件名稱' in heads and '維修工法' in heads:
                col = {h: i for i, h in enumerate(heads)}
                found = []
                for row_cells in cells[y + 1:]:
                    value = lambda name: (text(row_cells[col[name]]) if name in col and col[name] < len(row_cells)  # noqa: E731
                                          and row_cells[col[name]] is not None else '')
                    if not value('構件名稱'):
                        continue
                    found.append(RepairRecord(value('檢測日期'), value('U'), value('構件名稱'), value('構件位置'),
                                              value('構件編號'), value('劣化類型'), value('維修工法'), value('維修數量'),
                                              value('單位'), value('開工日期'), value('完工日期')))
                return found
    return []
