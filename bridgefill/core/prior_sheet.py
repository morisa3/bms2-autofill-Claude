"""v5.0 現場檢測前期資料排版與輸出引擎（純核心模組，不依賴 Qt）。

提供兩種現場比對排版模式（皆不輸出檢測人員與開始／結束照片）：
1. 不分跨（mode='flat'）：
   - 一、上構部分（含 1.1 特殊橋構件，若有）
   - 二、下構部分
2. 分跨（mode='span'）：
   - 單跨橋梁：同上下構區分（一、上構部分 → 二、下構部分）
   - 多跨橋梁：橋頭側 → 橋尾側 → 整體構件（無法歸類）→ 第 1 跨 → 第 2 跨 …
     每個區段內皆按單跨上下構順序排列。

支援輸出優化排版 Word（.docx，標楷體、零孤立標題、自動重複表頭、嚴重度色標）與選用 Excel（.xlsx）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

from . import bridge_list as bl
from .config import ALIASES
from .deru import deru_records
from .local_files import APP_DIR

PRIOR_DOC_DIR = APP_DIR / '前期資料'

# ---------------------------------------------------------------- 構件排序與分類規則

# 1. 上構部分（一般構件）
UPPER_COMMON_ORDER = (
    '引道路堤',
    '引道路堤護欄',
    '橋護欄',
    '引道道路堤保護措施',
    '河道',
    '護床工',
    '伸縮縫',
    '橋梁排水設施',
    '其他',
)

# 1.1 特殊橋構件（若有，放到上構部分中）
UPPER_SPECIAL_ORDER = (
    '鋼纜錨碇裝置(橋塔端)',
    '鋼纜錨碇裝置(主梁端)',
    '鋼纜(吊索)-斜張鋼纜',
    '鋼纜保護套管-斜張鋼纜',
    '立柱',
    '拱肋',
    '斜撐',
    '橫桿',
)

# 2. 下構部分
LOWER_ORDER = (
    '橋台基礎',
    '橋墩基礎',
    '橋台',
    '翼牆／擋土牆',
    '支承／支承墊／阻尼裝置',
    '防落設施',
    '墩柱與帽梁',
    '橋墩／橋基保護設施',
    '主梁',
    '橫隔梁',
    '橋面板',
    '端牆',
    '中隔板',
    '頂板',
    '底板',
)

# 多跨橋無法歸類之整體構件（依使用者指定）
OVERALL_COMPONENTS = frozenset({'河道', '護床工', '橋梁排水設施', '橋護欄', '其他'})

# 顯示名稱美化（網站內部叫「引道道路堤保護措施」，表單顯示「引道路堤保護措施」）
DISPLAY_NAMES = {
    '引道道路堤保護措施': '引道路堤保護措施',
    '墩柱與帽梁': '墩柱與帽梁',
}

_UPPER_COMMON_IDX = {name: idx for idx, name in enumerate(UPPER_COMMON_ORDER)}
_UPPER_SPECIAL_IDX = {name: idx for idx, name in enumerate(UPPER_SPECIAL_ORDER)}
_LOWER_IDX = {name: idx for idx, name in enumerate(LOWER_ORDER)}


def canonical_component(name: str) -> str:
    """將構件名稱正規化為系統標準鍵名。"""
    raw = re.sub(r'\s+', '', str(name or '')).replace('/', '／').replace('（', '(').replace('）', ')')
    if raw in ALIASES:
        return ALIASES[raw]
    extra = {
        '引道路堤保護措施': '引道道路堤保護措施',
        '橋面版': '橋面板',
        '拱肋(拱圈)': '拱肋',
        '拱圈': '拱肋',
        '橋墩墩體／帽梁': '墩柱與帽梁',
        '橋墩／帽梁': '墩柱與帽梁',
        '橋墩或橋基保護設施': '橋墩／橋基保護設施',
        '翼牆或擋土牆': '翼牆／擋土牆',
        '支承或支承墊或阻尼裝置': '支承／支承墊／阻尼裝置',
        '鋼纜錨碇裝置': '鋼纜錨碇裝置(橋塔端)',
        '斜張鋼纜': '鋼纜(吊索)-斜張鋼纜',
    }
    return extra.get(raw, raw)


def display_component(name: str) -> str:
    canon = canonical_component(name)
    return DISPLAY_NAMES.get(canon, canon)


def structure_group(component: str) -> tuple[str, int]:
    """回傳 (結構分組鍵, 組內排序權重)。
    分組鍵：'upper'（1.上構部分）、'upper_special'（1.1 特殊橋構件，隸屬上構）、'lower'（2.下構部分）。"""
    canon = canonical_component(component)
    if canon in _UPPER_COMMON_IDX:
        return 'upper', _UPPER_COMMON_IDX[canon]
    if canon in _UPPER_SPECIAL_IDX:
        return 'upper_special', _UPPER_SPECIAL_IDX[canon]
    if canon in _LOWER_IDX:
        return 'lower', _LOWER_IDX[canon]
    # 未知／延伸構件：若含特殊橋關鍵字歸入特殊橋，否則歸入下構尾端（絕不遺漏）
    if any(k in canon for k in ('鋼纜', '斜張', '拱', '吊索', '拉索', '橋塔', '立柱', '斜撐', '橫桿')):
        return 'upper_special', 900
    return 'lower', 900


# ---------------------------------------------------------------- 跨別／橋頭尾歸類

def _parse_int(value) -> int:
    m = re.search(r'\d+', str(value or ''))
    return int(m.group(0)) if m else 0


def _split_deru(deru_text: str, status: str = '') -> tuple[str, str, str, str]:
    """將 '2 3 2 2' 或 '1 _ _ _' 拆成 (D, E, R, U) 顯示字串。"""
    recs = deru_records(deru_text)
    if recs:
        d, e, r, u = recs[0]
        clean = lambda v: '' if v in ('', '_', '-') else str(v)
        return clean(d), clean(e), clean(r), clean(u)
    if status == '良好':
        return '1', '', '', ''
    if status == '無法檢測':
        return '', '0', '', ''
    return '', '', '', ''


def _natural_sort_key(text: str) -> tuple:
    parts = re.split(r'(\d+)', str(text or ''))
    return tuple(int(p) if p.isdigit() else p for p in parts)


def classify_row_zone(component: str, columns: dict) -> tuple[str, int]:
    """多跨橋構件列歸類：回傳 (zone_key, sort_order)。
    zone_key：'head'（橋頭側）、'tail'（橋尾側）、'overall'（整體構件）、'span_N'（第 N 跨）。"""
    canon = canonical_component(component)
    if canon in OVERALL_COMPONENTS:
        return 'overall', 2

    vals = [str(v or '').strip() for v in (columns or {}).values() if str(v or '').strip()]
    joined = ' '.join(vals)

    # 1. 明確橋頭／橋尾字樣
    if '橋頭' in joined:
        return 'head', 0
    if '橋尾' in joined:
        return 'tail', 1

    # 2. 橋台(A) + 純數字編號（如伸縮縫、支承、防落設施：位置='橋台(A)', 編號='001'/'002'）
    has_abutment_hint = any('橋台' in v or '(A)' in v.upper() for v in vals)
    has_pier_hint = any('橋墩' in v or '(P)' in v.upper() for v in vals)

    for v in vals:
        uv = v.upper().strip()
        m_a = re.fullmatch(r'A0*(\d+)(?:[-_].*)?', uv)
        if m_a:
            num = int(m_a.group(1))
            return ('head', 0) if num == 1 else ('tail', 1)

    for v in vals:
        uv = v.upper().strip()
        m_s = re.match(r'^S0*(\d+)(?:$|[^0-9])', uv)
        if m_s:
            n = int(m_s.group(1))
            return f'span_{n}', 100 + n
        m_p = re.match(r'^P0*(\d+)(?:$|[^0-9])', uv)
        if m_p:
            n = int(m_p.group(1))
            return f'span_{n}', 100 + n

    # 3. 橋台(A) 或 橋墩(P) 搭配純數字編號（001 / 002）
    if has_abutment_hint:
        for v in vals:
            if re.fullmatch(r'0*\d+', v):
                num = int(v)
                return ('head', 0) if num == 1 else ('tail', 1)
        return 'head', 0

    if has_pier_hint:
        for v in vals:
            if re.fullmatch(r'0*\d+', v):
                num = int(v)
                return f'span_{num}', 100 + num

    # 4. 主梁／橫隔梁代碼如 1G1, 2G3, 3D1-1
    for v in vals:
        uv = v.upper().strip()
        m_gd = re.match(r'^(\d+)[GD]\d+', uv)
        if m_gd:
            n = int(m_gd.group(1))
            return f'span_{n}', 100 + n

    # 5. 無法明確歸屬者歸入整體構件，不遺失
    return 'overall', 2


def detect_multi_span(scan: dict, basic: dict | None = None) -> tuple[bool, int]:
    """判斷是否為多跨橋梁，並回傳 (is_multi_span, span_count)。"""
    header = scan.get('header') or {}
    basic = basic or {}
    span_count = _parse_int(header.get('總橋孔數')) or _parse_int(basic.get('spans'))
    max_span = 0
    has_pier = False
    for row in scan.get('rows') or []:
        comp = canonical_component(row.get('component', ''))
        if comp in ('橋墩基礎', '墩柱與帽梁', '橋墩／橋基保護設施'):
            has_pier = True
        zone, _ = classify_row_zone(comp, row.get('columns') or {})
        if zone.startswith('span_'):
            max_span = max(max_span, int(zone.split('_')[1]))
    count = max(span_count, max_span, 1 if (scan.get('rows') or span_count) else 0)
    is_multi = count >= 2 or has_pier or max_span >= 2
    return is_multi, count


def check_mode_compatibility(is_multi_span: bool, mode: str) -> tuple[bool, str]:
    """防呆檢查：不分跨模式支援單跨與多跨橋梁；分跨模式僅限多跨橋梁（禁止單跨輸出分跨）。
    回傳 (allowed, reason)。"""
    mode = 'span' if mode == 'span' else 'flat'
    if mode == 'span' and not is_multi_span:
        return False, '單跨橋梁僅適用「建立前期資料(不分跨)」，不可選擇分跨'
    return True, ''


# ---------------------------------------------------------------- 資料結構與排程引擎

@dataclass
class SheetEntry:
    columns: dict
    d: str
    e: str
    r: str
    u: str
    deterioration: str = ''
    method: str = ''
    amount: str = ''
    unit: str = ''
    remark: str = ''
    is_defect: bool = False
    status: str = ''


@dataclass
class ComponentBlock:
    component: str             # 標準鍵名
    display_name: str          # 顯示名稱
    id_columns: list[str]      # 位置／編號／護欄材質等識別欄表頭
    entries: list[SheetEntry] = field(default_factory=list)


@dataclass
class GroupSection:
    key: str                   # 'upper' | 'upper_special' | 'lower'
    title: str                 # 例：'一、上構部分' / '1.1 特殊橋構件' / '二、下構部分'
    blocks: list[ComponentBlock] = field(default_factory=list)


@dataclass
class ZoneSection:
    key: str                   # 'single' | 'head' | 'tail' | 'overall' | 'span_1' ...
    title: str                 # '' (單跨/不分跨) 或 '橋頭側' / '橋尾側' / '整體構件（無法歸類）' / '第 1 跨'
    groups: list[GroupSection] = field(default_factory=list)


@dataclass
class PriorSheetPlan:
    bridge_name: str
    prior_date: str
    mode: str                  # 'flat' | 'span'
    is_multi_span: bool
    span_count: int
    header: dict
    zones: list[ZoneSection] = field(default_factory=list)
    total_defects: int = 0
    total_rows: int = 0


def _clean_match_id(value) -> str:
    txt = str(value or '').strip()
    if re.fullmatch(r'\d+\.0+', txt):
        txt = txt.split('.', 1)[0]
    return txt


def load_access_lookup_from_excel(xlsx_path: str | Path) -> dict:
    """從前期／現行橋梁總表 Excel（.xlsx）自動讀取每座橋的「下橋路徑(ABCD)」與「輔助設備(A/B)」。

    回傳 {'by_id': {id: (path, aux)}, 'by_code': {code: (path, aux)}, 'by_name': {name: (path, aux)},
          'total_rows': int, 'with_access': int, 'source': str}。"""
    p = Path(xlsx_path)
    wb = load_workbook(p, read_only=True, data_only=True)
    by_id: dict[str, tuple[str, str]] = {}
    by_code: dict[str, tuple[str, str]] = {}
    by_name: dict[str, tuple[str, str]] = {}
    total_rows = 0
    with_access = 0
    skip_sheets = {'範本', '說明', '總計', '統計', '摘要', '下拉選單', '參數'}

    id_k = bl.key('二代系統ID')
    code_k = bl.key('橋梁編號')
    name_k = bl.key('橋梁名稱')
    path_keys = {bl.key('下橋路徑(ABCD)'), bl.key('下橋路徑')}
    aux_keys = {bl.key('輔助設備(A/B)'), bl.key('輔助設備')}

    try:
        for ws in wb.worksheets:
            if ws.title.strip() in skip_sheets:
                continue
            rows = list(ws.iter_rows(values_only=True))
            if not rows:
                continue
            header_idx, col_map = None, {}
            for ridx, row in enumerate(rows[:5]):
                mapped = {bl.key(c): i for i, c in enumerate(row) if c not in (None, '')}
                if name_k in mapped or id_k in mapped:
                    header_idx, col_map = ridx, mapped
                    break
            if header_idx is None:
                continue
            ii = col_map.get(id_k)
            ci = col_map.get(code_k)
            ni = col_map.get(name_k)
            pi = next((col_map[k] for k in path_keys if k in col_map), None)
            if pi is None:
                pi = next((idx for hk, idx in col_map.items() if hk.startswith('下橋路徑')), None)
            ai = next((col_map[k] for k in aux_keys if k in col_map), None)
            if ai is None:
                ai = next((idx for hk, idx in col_map.items() if hk.startswith('輔助設備')), None)
            if pi is None and ai is None:
                continue

            for row in rows[header_idx + 1:]:
                bname = str(row[ni] or '').strip() if ni is not None and ni < len(row) else ''
                bid = _clean_match_id(row[ii]) if ii is not None and ii < len(row) else ''
                bcode = str(row[ci] or '').strip() if ci is not None and ci < len(row) else ''
                if not bname and not bid and not bcode:
                    continue
                if bname in ('橋梁名稱', '合計', '總計'):
                    continue
                total_rows += 1
                apath = str(row[pi] or '').strip() if pi is not None and pi < len(row) else ''
                aaux = str(row[ai] or '').strip() if ai is not None and ai < len(row) else ''
                if not apath and not aaux:
                    continue
                with_access += 1
                pair = (apath, aaux)
                if bid:
                    by_id[bid] = pair
                if bcode:
                    by_code[bcode] = pair
                if bname:
                    by_name[bname] = pair
    finally:
        wb.close()

    return {
        'by_id': by_id,
        'by_code': by_code,
        'by_name': by_name,
        'total_rows': total_rows,
        'with_access': with_access,
        'source': p.name,
    }


def load_access_lookup_from_google(google_client) -> dict:
    """從 Google 試算表讀取每座橋的「下橋路徑(ABCD)」與「輔助設備(A/B)」供前期資料匹配。"""
    raw = google_client.list_bridges()
    items = raw.get('bridges') or [] if isinstance(raw, dict) else []
    by_id: dict[str, tuple[str, str]] = {}
    by_code: dict[str, tuple[str, str]] = {}
    by_name: dict[str, tuple[str, str]] = {}
    total_rows = 0
    with_access = 0
    for b in items:
        if not isinstance(b, dict):
            continue
        bname = str(b.get('name') or '').strip()
        bid = _clean_match_id(b.get('id') or b.get('inventory_id'))
        bcode = str(b.get('code') or '').strip()
        if not bname and not bid and not bcode:
            continue
        total_rows += 1
        apath = str(b.get('access_path') or '').strip()
        aaux = str(b.get('access_aux') or '').strip()
        if not apath and not aaux:
            continue
        with_access += 1
        pair = (apath, aaux)
        if bid:
            by_id[bid] = pair
        if bcode:
            by_code[bcode] = pair
        if bname:
            by_name[bname] = pair
    return {
        'by_id': by_id,
        'by_code': by_code,
        'by_name': by_name,
        'total_rows': total_rows,
        'with_access': with_access,
        'source': 'Google 試算表',
    }


def lookup_access_for_scan(access_lookup: dict | None, scan: dict, basic: dict | None = None) -> tuple[str, str]:
    """依優先序（二代系統ID → 橋梁編號 → 橋梁名稱）從前期總表匹配該橋的下橋路徑與輔助設備。"""
    if not access_lookup:
        return '', ''
    header = scan.get('header') or {}
    basic = basic or {}
    inv_id = next(
        (_clean_match_id((r.get('keys') or {}).get('inventory_id'))
         for r in (scan.get('rows') or []) if (r.get('keys') or {}).get('inventory_id')),
        '',
    )
    code = str(header.get('橋梁編號') or '').strip()
    name = str(header.get('橋梁名稱') or basic.get('bridge_name') or '').strip()

    if inv_id and inv_id in (access_lookup.get('by_id') or {}):
        return access_lookup['by_id'][inv_id]
    if code and code in (access_lookup.get('by_code') or {}):
        return access_lookup['by_code'][code]
    if name and name in (access_lookup.get('by_name') or {}):
        return access_lookup['by_name'][name]
    return '', ''


def _merge_header(scan: dict, basic: dict | None = None, access_path: str = '', access_aux: str = '') -> dict:
    """整合前期掃描 header 與基本資料（嚴格排除檢測人員與開始／結束照片）。"""
    h = dict(scan.get('header') or {})
    b = dict(basic or {})

    def pick(*keys, fallback=''):
        for k in keys:
            val = str(h.get(k) or '').strip()
            if val:
                return val
        return str(fallback or '').strip()

    width_min = str(b.get('width_min') or '').strip()
    width_max = str(b.get('width_max') or '').strip()
    width_fallback = ''
    if width_min and width_max and width_min != width_max:
        width_fallback = f'{width_min}~{width_max}M'
    elif width_min or width_max:
        w = width_min or width_max
        width_fallback = w if w.upper().endswith('M') else f'{w}M'

    length_raw = str(b.get('total_length') or '').strip()
    length_fallback = (length_raw if length_raw.upper().endswith('M') else f'{length_raw}M') if length_raw else ''

    # 所在地拆分輔助（例：'雲林縣 斗六市'）
    place = str(h.get('所在地') or '').strip()
    county_guess, town_guess = '', ''
    if place:
        m = re.match(r'^(.+?[縣市])\s*(.*)$', place)
        if m:
            county_guess, town_guess = m.group(1), m.group(2).strip()

    return {
        '橋梁名稱': pick('橋梁名稱', fallback=b.get('bridge_name', '')),
        '橋梁編號': pick('橋梁編號'),
        '管理機關': pick('管理機關', '負責機關'),
        '轄下機關': pick('轄下機關'),
        '竣工年月': pick('竣工年月'),
        '所在縣市': pick('所在縣市', fallback=b.get('county', '') or county_guess),
        '所在鄉區': pick('所在鄉區', '所在區鄉', fallback=town_guess),
        '參考地標': pick('參考地標', '所在地標'),
        '道路等級': pick('道路等級', fallback=b.get('road_lv', '')),
        '路線': pick('路線', fallback=b.get('route', '')),
        '里程樁號': pick('里程樁號', '里程標號'),
        '橋梁總長': pick('橋梁總長', fallback=length_fallback),
        '橋梁淨寬': pick('橋梁淨寬', fallback=width_fallback),
        '總橋孔數': pick('總橋孔數', fallback=b.get('spans', '')),
        '結構型式': pick('結構型式'),
        '檢測日期': pick('檢測日期'),
        '檢測單位': pick('檢測單位'),
        '單位主管': pick('單位主管'),
        '檢測員意見': pick('檢測員意見'),
        '近端定義': pick('近端定義'),
        '是否疑似鹽害橋梁': pick('是否疑似鹽害橋梁'),
        '有無沖刷現象': pick('有無沖刷現象'),
        '沖刷位置/備註': pick('沖刷位置/備註', '沖刷位置／備註'),
        '橋下有無堆放雜物': pick('橋下有無堆放雜物'),
        '下橋路徑': str(access_path or '').strip() or pick('下橋路徑', '下橋路徑(ABCD)'),
        '輔助設備': str(access_aux or '').strip() or pick('輔助設備', '輔助設備(A/B)'),
    }


def _select_id_columns(component: str, rows_data: list[dict]) -> list[str]:
    """決定每個構件表左側識別欄位（1～3 欄，比照 BMS2 定期檢測表並保持簡潔）。"""
    all_keys: list[str] = []
    for r in rows_data:
        for k in (r.get('columns') or {}).keys():
            if k not in all_keys:
                all_keys.append(k)
    if not all_keys:
        return ['位置']

    canon = canonical_component(component)
    # 依構件挑選關鍵識別欄（避免把無關欄位如護欄高度、回填料質撐爆表格寬度）
    priority_patterns = [
        '位置', '河川名稱', '護欄材質', '保護設施型式', '排水孔數量', '設施類別', '類別',
        '拱肋', '上/下層', '上下層', '編號',
    ]
    picked = [k for k in all_keys if any(p in k for p in priority_patterns)]
    if not picked:
        picked = all_keys[:2]
    # 最多保留 3 欄（例：立柱 位置＋拱肋＋編號；多數為 1～2 欄）
    if canon == '立柱':
        return picked[:3]
    return picked[:2]


def _short_col_header(col_name: str) -> str:
    """縮短過長的 BMS2 欄名（例：'引道路堤位置' → '位置'、'設施類別' → '類別'）。"""
    c = str(col_name or '').strip()
    if c.endswith('位置') and len(c) > 2:
        return '位置'
    if c.endswith('編號') and len(c) > 2:
        return '編號'
    if '設施類別' in c:
        return '類別'
    if '拱肋' in c:
        return '拱肋'
    return c


def _row_to_entries(row: dict, defects_only: bool = False) -> list[SheetEntry]:
    cols = dict(row.get('columns') or {})
    defects = [d for d in (row.get('defects') or []) if d.get('status') == '缺失' or (d.get('fields') or {}).get('deterioration') or d.get('deterioration')]
    entries: list[SheetEntry] = []
    if defects:
        for d in defects:
            f = d.get('fields') or {}
            dv, ev, rv, uv = _split_deru(d.get('deru') or row.get('deru') or '', '缺失')
            entries.append(SheetEntry(
                columns=cols,
                d=dv, e=ev, r=rv, u=uv,
                deterioration=str(f.get('deterioration') or d.get('deterioration') or '').strip(),
                method=str(f.get('method') or '').strip(),
                amount=str(f.get('amount') or '').strip(),
                unit=str(f.get('unit') or '').strip(),
                remark=str(f.get('remark') or '').strip(),
                is_defect=True,
                status='缺失',
            ))
    elif not defects_only:
        dv, ev, rv, uv = _split_deru(row.get('deru') or '', row.get('status') or '')
        entries.append(SheetEntry(
            columns=cols,
            d=dv, e=ev, r=rv, u=uv,
            is_defect=False,
            status=str(row.get('status') or ''),
        ))
    return entries


def _build_zone_groups(rows_in_zone: list[dict], defects_only: bool) -> list[GroupSection]:
    """將同一區段內的構件列依 1.上構部分（含 1.1 特殊橋）→ 2.下構部分 排列。"""
    by_comp: dict[str, list[dict]] = {}
    for r in rows_in_zone:
        canon = canonical_component(r.get('component', ''))
        by_comp.setdefault(canon, []).append(r)

    grouped_blocks: dict[str, list[tuple[int, ComponentBlock]]] = {
        'upper': [],
        'upper_special': [],
        'lower': [],
    }
    for comp, comp_rows in by_comp.items():
        # 同構件內先依位置／編號自然排序
        id_cols = _select_id_columns(comp, comp_rows)
        comp_rows_sorted = sorted(
            comp_rows,
            key=lambda r: tuple(_natural_sort_key((r.get('columns') or {}).get(c, '')) for c in id_cols),
        )
        entries: list[SheetEntry] = []
        for r in comp_rows_sorted:
            entries.extend(_row_to_entries(r, defects_only=defects_only))
        if not entries:
            continue
        grp_key, order_idx = structure_group(comp)
        grouped_blocks[grp_key].append((order_idx, ComponentBlock(
            component=comp,
            display_name=display_component(comp),
            id_columns=id_cols,
            entries=entries,
        )))

    sections: list[GroupSection] = []
    upper_blocks = [b for _, b in sorted(grouped_blocks['upper'], key=lambda x: (x[0], x[1].display_name))]
    special_blocks = [b for _, b in sorted(grouped_blocks['upper_special'], key=lambda x: (x[0], x[1].display_name))]
    lower_blocks = [b for _, b in sorted(grouped_blocks['lower'], key=lambda x: (x[0], x[1].display_name))]

    if upper_blocks:
        sections.append(GroupSection('upper', '一、上構部分', upper_blocks))
    if special_blocks:
        # 特殊橋構件隸屬上構：若一般上構存在則標「1.1 特殊橋構件」，若無一般上構仍標「一、上構部分（特殊橋構件）」
        title = '1.1 特殊橋構件（上構）' if upper_blocks else '一、上構部分（特殊橋構件）'
        sections.append(GroupSection('upper_special', title, special_blocks))
    if lower_blocks:
        sections.append(GroupSection('lower', '二、下構部分', lower_blocks))
    return sections


def _zone_title(zone_key: str) -> str:
    if zone_key == 'head':
        return '橋頭側'
    if zone_key == 'tail':
        return '橋尾側'
    if zone_key == 'overall':
        return '整體構件（無法歸類）'
    if zone_key.startswith('span_'):
        n = zone_key.split('_')[1]
        return f'第 {n} 跨'
    return ''


def build_prior_plan(scan: dict, basic: dict | None = None, mode: str = 'flat', defects_only: bool = False,
                     access_path: str = '', access_aux: str = '') -> PriorSheetPlan:
    """將前期掃描 JSON 轉換為優化後的排版結構（PriorSheetPlan）。"""
    mode = 'span' if mode == 'span' else 'flat'
    header = _merge_header(scan, basic, access_path=access_path, access_aux=access_aux)
    is_multi, span_count = detect_multi_span(scan, basic)
    raw_rows = list(scan.get('rows') or [])

    zones: list[ZoneSection] = []
    if mode == 'span' and is_multi:
        bucket: dict[str, tuple[int, list[dict]]] = {}
        for r in raw_rows:
            zkey, zord = classify_row_zone(r.get('component', ''), r.get('columns') or {})
            if zkey not in bucket:
                bucket[zkey] = (zord, [])
            bucket[zkey][1].append(r)
        for zkey, (_, zrows) in sorted(bucket.items(), key=lambda kv: kv[1][0]):
            groups = _build_zone_groups(zrows, defects_only=defects_only)
            if groups:
                zones.append(ZoneSection(key=zkey, title=_zone_title(zkey), groups=groups))
    else:
        groups = _build_zone_groups(raw_rows, defects_only=defects_only)
        if groups:
            zones.append(ZoneSection(key='single', title='', groups=groups))

    total_defects = sum(1 for z in zones for g in z.groups for b in g.blocks for e in b.entries if e.is_defect)
    total_rows = sum(len(b.entries) for z in zones for g in z.groups for b in g.blocks)
    return PriorSheetPlan(
        bridge_name=header.get('橋梁名稱') or '未命名橋梁',
        prior_date=header.get('檢測日期') or '',
        mode=mode,
        is_multi_span=is_multi,
        span_count=span_count,
        header=header,
        zones=zones,
        total_defects=total_defects,
        total_rows=total_rows,
    )


# ---------------------------------------------------------------- Word (.docx) 優化輸出（純黑白、標題加粗）

_FONT_NAME = '標楷體'
_BORDER_HEX = '000000'
_BLACK = RGBColor(0x00, 0x00, 0x00)


def _set_cell_margins(cell, top=35, bottom=35, left=65, right=65):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = tcPr.find(qn('w:tcMar'))
    if tcMar is None:
        tcMar = OxmlElement('w:tcMar')
        tcPr.append(tcMar)
    for side, val in (('top', top), ('bottom', bottom), ('left', left), ('right', right)):
        node = tcMar.find(qn(f'w:{side}'))
        if node is None:
            node = OxmlElement(f'w:{side}')
            tcMar.append(node)
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')


def _set_table_borders(table, color=_BORDER_HEX, sz='4', outer_sz='8'):
    tblPr = table._tbl.tblPr
    borders = tblPr.find(qn('w:tblBorders'))
    if borders is not None:
        tblPr.remove(borders)
    borders = OxmlElement('w:tblBorders')
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        el = OxmlElement(f'w:{edge}')
        el.set(qn('w:val'), 'single')
        el.set(qn('w:sz'), outer_sz if edge in ('top', 'left', 'bottom', 'right') else sz)
        el.set(qn('w:space'), '0')
        el.set(qn('w:color'), color)
        borders.append(el)
    tblPr.append(borders)


def _set_table_fixed_layout(table, widths_cm: list[float]):
    tblPr = table._tbl.tblPr
    layout = tblPr.find(qn('w:tblLayout'))
    if layout is None:
        layout = OxmlElement('w:tblLayout')
        tblPr.append(layout)
    layout.set(qn('w:type'), 'fixed')
    total_twips = sum(round(w * 567) for w in widths_cm)
    tblW = tblPr.find(qn('w:tblW'))
    if tblW is None:
        tblW = OxmlElement('w:tblW')
        tblPr.append(tblW)
    tblW.set(qn('w:w'), str(total_twips))
    tblW.set(qn('w:type'), 'dxa')


def _set_row_cant_split(row):
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn('w:cantSplit')) is None:
        trPr.append(OxmlElement('w:cantSplit'))


def _set_row_header(row):
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn('w:tblHeader')) is None:
        trPr.append(OxmlElement('w:tblHeader'))


def _set_run_font(run, size_pt: float = 9.0, bold: bool = False, color: RGBColor | None = None):
    run.font.name = _FONT_NAME
    run.font.size = Pt(size_pt)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn('w:rFonts'))
    if rFonts is None:
        rFonts = OxmlElement('w:rFonts')
        rPr.insert(0, rFonts)
    for attr in ('ascii', 'hAnsi', 'eastAsia', 'cs'):
        rFonts.set(qn(f'w:{attr}'), _FONT_NAME)


def _write_cell(cell, text: str, size_pt: float = 8.5, bold: bool = False,
                align=WD_ALIGN_PARAGRAPH.LEFT, keep_next: bool = False):
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    _set_cell_margins(cell)
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.08
    if keep_next:
        p.paragraph_format.keep_with_next = True
    run = p.add_run(str(text or ''))
    _set_run_font(run, size_pt=size_pt, bold=bold, color=_BLACK)
    return p


def _add_page_field(paragraph, field_name: str, size_pt: float = 8.0):
    r1 = paragraph.add_run()
    _set_run_font(r1, size_pt=size_pt, color=_BLACK)
    fld1 = OxmlElement('w:fldChar')
    fld1.set(qn('w:fldCharType'), 'begin')
    r1._r.append(fld1)

    r2 = paragraph.add_run()
    _set_run_font(r2, size_pt=size_pt, color=_BLACK)
    instr = OxmlElement('w:instrText')
    instr.set(qn('xml:space'), 'preserve')
    instr.text = f' {field_name} '
    r2._r.append(instr)

    r3 = paragraph.add_run()
    _set_run_font(r3, size_pt=size_pt, color=_BLACK)
    fld2 = OxmlElement('w:fldChar')
    fld2.set(qn('w:fldCharType'), 'end')
    r3._r.append(fld2)


def _add_zone_heading(doc: Document, text: str):
    """分跨主區段標題（純黑白外框＋加粗，不填底色）。"""
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_fixed_layout(tbl, [18.6])
    _set_table_borders(tbl, color=_BORDER_HEX, sz='6', outer_sz='10')
    cell = tbl.cell(0, 0)
    cell.width = Cm(18.6)
    _set_row_cant_split(tbl.rows[0])
    p = _write_cell(cell, text, size_pt=11.0, bold=True, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True)
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(2)
    sp.paragraph_format.line_spacing = Pt(2)
    sp.paragraph_format.keep_with_next = True


def _add_group_heading(doc: Document, text: str):
    """上下構小標題（純黑加粗、不斷頁，不填底色）。"""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    _set_run_font(r, size_pt=10.0, bold=True, color=_BLACK)


def _add_header_table(doc: Document, plan: PriorSheetPlan):
    """精簡優化版橋梁基本資訊表（純黑白、標題加粗；不輸出檢測人員與開始／結束照片）。"""
    h = plan.header
    # 8 欄合計 18.6 cm（含最下方「下橋路徑」與「輔助設備」列）
    widths = [2.3, 2.35, 2.2, 2.45, 2.1, 2.55, 2.1, 2.55]
    tbl = doc.add_table(rows=11, cols=8)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_fixed_layout(tbl, widths)
    _set_table_borders(tbl, color=_BORDER_HEX, sz='4', outer_sz='10')

    def put(r, c1, c2, text, is_label=False, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT):
        cell = tbl.cell(r, c1)
        if c2 > c1:
            cell = cell.merge(tbl.cell(r, c2))
        cell.width = Cm(sum(widths[c1:c2 + 1]))
        _write_cell(
            cell, text, size_pt=8.5,
            bold=(is_label or bold),
            align=WD_ALIGN_PARAGRAPH.CENTER if is_label else align,
        )

    for row in tbl.rows:
        _set_row_cant_split(row)

    # Row 0: 橋梁名稱 | 橋梁編號
    put(0, 0, 0, '橋梁名稱', is_label=True)
    put(0, 1, 5, h['橋梁名稱'], bold=True)
    put(0, 6, 6, '橋梁編號', is_label=True)
    put(0, 7, 7, h['橋梁編號'])

    # Row 1: 管理機關 | 轄下機關 | 竣工年月
    put(1, 0, 0, '管理機關', is_label=True)
    put(1, 1, 2, h['管理機關'])
    put(1, 3, 3, '轄下機關', is_label=True)
    put(1, 4, 5, h['轄下機關'])
    put(1, 6, 6, '竣工年月', is_label=True)
    put(1, 7, 7, h['竣工年月'])

    # Row 2: 所在縣市 | 所在鄉區 | 參考地標
    put(2, 0, 0, '所在縣市', is_label=True)
    put(2, 1, 1, h['所在縣市'])
    put(2, 2, 2, '所在鄉區', is_label=True)
    put(2, 3, 3, h['所在鄉區'])
    put(2, 4, 4, '參考地標', is_label=True)
    put(2, 5, 7, h['參考地標'])

    # Row 3: 道路等級 | 路線 | 里程樁號
    put(3, 0, 0, '道路等級', is_label=True)
    put(3, 1, 1, h['道路等級'])
    put(3, 2, 2, '路線', is_label=True)
    put(3, 3, 3, h['路線'])
    put(3, 4, 4, '里程樁號', is_label=True)
    put(3, 5, 7, h['里程樁號'])

    # Row 4: 橋梁總長 | 橋梁淨寬 | 總橋孔數 | 結構型式
    put(4, 0, 0, '橋梁總長', is_label=True)
    put(4, 1, 1, h['橋梁總長'])
    put(4, 2, 2, '橋梁淨寬', is_label=True)
    put(4, 3, 3, h['橋梁淨寬'])
    put(4, 4, 4, '總橋孔數', is_label=True)
    put(4, 5, 5, h['總橋孔數'] or (str(plan.span_count) if plan.span_count else ''))
    put(4, 6, 6, '結構型式', is_label=True)
    put(4, 7, 7, h['結構型式'])

    # Row 5: 檢測日期 | 檢測單位 | 單位主管（不輸出檢測人員）
    put(5, 0, 0, '檢測日期', is_label=True)
    put(5, 1, 1, h['檢測日期'])
    put(5, 2, 2, '檢測單位', is_label=True)
    put(5, 3, 5, h['檢測單位'])
    put(5, 6, 6, '單位主管', is_label=True)
    put(5, 7, 7, h['單位主管'])

    # Row 6: 檢測員意見
    put(6, 0, 0, '檢測員意見', is_label=True)
    put(6, 1, 7, h['檢測員意見'])

    # Row 7: 近端定義
    put(7, 0, 0, '近端定義', is_label=True)
    put(7, 1, 7, h['近端定義'])

    # Row 8: 是否疑似鹽害橋梁 | 有無沖刷現象 | 沖刷位置/備註
    put(8, 0, 0, '是否疑似鹽害', is_label=True)
    put(8, 1, 1, h['是否疑似鹽害橋梁'])
    put(8, 2, 2, '有無沖刷現象', is_label=True)
    put(8, 3, 3, h['有無沖刷現象'])
    put(8, 4, 4, '沖刷位置/備註', is_label=True)
    put(8, 5, 7, h['沖刷位置/備註'])

    # Row 9: 橋下有無堆放雜物
    put(9, 0, 0, '橋下堆放雜物', is_label=True)
    put(9, 1, 7, h['橋下有無堆放雜物'])

    # Row 10: 下橋路徑 | 輔助設備（放在基本資料下方，供現場檢測人員攜帶參考）
    put(10, 0, 0, '下橋路徑', is_label=True)
    put(10, 1, 4, h['下橋路徑'])
    put(10, 5, 5, '輔助設備', is_label=True)
    put(10, 6, 7, h['輔助設備'])


def _component_col_widths(id_count: int, include_check_col: bool) -> list[float]:
    """回傳總寬度精準為 18.6 cm 的各欄寬度。"""
    check_w = 1.35 if include_check_col else 0.0
    if id_count == 1:
        base = [1.75, 0.52, 0.52, 0.52, 0.52, 3.15, 4.05, 1.02, 1.25, 5.30]
    elif id_count == 2:
        base = [1.45, 1.30, 0.50, 0.50, 0.50, 0.50, 2.95, 3.80, 1.00, 1.22, 4.88]
    else:
        base = [1.10, 1.15, 1.35, 0.48, 0.48, 0.48, 0.48, 2.75, 3.55, 0.95, 1.18, 4.65]
    if include_check_col:
        # 從維修工法與備註均勻騰出核對欄寬度
        base[-4] = round(base[-4] - 0.55, 2)
        base[-1] = round(base[-1] - 0.80, 2)
        base.append(check_w)
    return base


def _add_component_table(doc: Document, block: ComponentBlock, include_check_col: bool = False):
    id_cols = block.id_columns or ['位置']
    id_count = len(id_cols)
    widths = _component_col_widths(id_count, include_check_col)
    headers = [_short_col_header(c) for c in id_cols] + ['D', 'E', 'R', 'U', '劣化類型', '維修工法', '數量', '單位', '備註']
    if include_check_col:
        headers.append('現場核對')

    total_cols = len(headers)
    tbl = doc.add_table(rows=2 + len(block.entries), cols=total_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    _set_table_fixed_layout(tbl, widths)
    _set_table_borders(tbl, color=_BORDER_HEX, sz='4', outer_sz='8')

    # Row 0: 檢測項目 | 構件名稱（含缺失數摘要）
    _set_row_cant_split(tbl.rows[0])
    _set_row_header(tbl.rows[0])
    defect_cnt = sum(1 for e in block.entries if e.is_defect)
    badge = f'（缺失 {defect_cnt} 筆）' if defect_cnt else '（無缺失）'

    label_span = min(2, id_count)
    c_lbl = tbl.cell(0, 0)
    if label_span > 1:
        c_lbl = c_lbl.merge(tbl.cell(0, label_span - 1))
    c_lbl.width = Cm(sum(widths[:label_span]))
    _write_cell(c_lbl, '檢測項目', size_pt=8.8, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)

    c_name = tbl.cell(0, label_span).merge(tbl.cell(0, total_cols - 1))
    c_name.width = Cm(sum(widths[label_span:]))
    _write_cell(c_name, f'{block.display_name}  {badge}', size_pt=9.2, bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True)

    # Row 1: 欄位表頭（跨頁自動重複、加粗無底色）
    _set_row_cant_split(tbl.rows[1])
    _set_row_header(tbl.rows[1])
    for idx, htxt in enumerate(headers):
        cell = tbl.cell(1, idx)
        cell.width = Cm(widths[idx])
        _write_cell(cell, htxt, size_pt=8.4, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)

    # Data rows（純黑文字、無底色）
    for r_idx, entry in enumerate(block.entries, start=2):
        row_obj = tbl.rows[r_idx]
        _set_row_cant_split(row_obj)
        row_vals = [str(entry.columns.get(c) or '').strip() for c in id_cols] + [
            entry.d, entry.e, entry.r, entry.u,
            entry.deterioration, entry.method, entry.amount, entry.unit, entry.remark,
        ]
        if include_check_col:
            row_vals.append('□ 維持\n□ 異動' if entry.is_defect else '□ 正常')

        for c_idx, val in enumerate(row_vals):
            cell = tbl.cell(r_idx, c_idx)
            cell.width = Cm(widths[c_idx])
            is_deru_col = id_count <= c_idx < id_count + 4
            is_num_col = c_idx in (id_count + 6, id_count + 7)
            is_id_col = c_idx < id_count
            is_check = include_check_col and c_idx == total_cols - 1

            align = WD_ALIGN_PARAGRAPH.CENTER if (is_deru_col or is_num_col or is_id_col or is_check) else WD_ALIGN_PARAGRAPH.LEFT
            _write_cell(cell, val, size_pt=8.2 if not is_check else 7.5, bold=False, align=align)

    # 表格下方留微距避免跟下張表黏合
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)
    sp.paragraph_format.line_spacing = Pt(2)


def _render_plan_into_doc(doc: Document, plan: PriorSheetPlan, include_check_col: bool = False):
    mode_tag = '分跨' if plan.mode == 'span' else '不分跨'
    span_tag = f'多跨・{plan.span_count} 跨' if plan.is_multi_span else '單跨'

    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(2)
    title_p.paragraph_format.keep_with_next = True
    r_title = title_p.add_run(f'橋梁定期檢測前期資料表（{mode_tag}）')
    _set_run_font(r_title, size_pt=14, bold=True, color=_BLACK)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_p.paragraph_format.space_before = Pt(0)
    sub_p.paragraph_format.space_after = Pt(5)
    sub_p.paragraph_format.keep_with_next = True
    sub_txt = f'{plan.bridge_name}｜前期檢測日期：{plan.prior_date or "未記錄"}｜{span_tag}｜缺失共 {plan.total_defects} 筆'
    r_sub = sub_p.add_run(sub_txt)
    _set_run_font(r_sub, size_pt=8.8, bold=False, color=_BLACK)

    _add_header_table(doc, plan)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(5)
    sp.paragraph_format.line_spacing = Pt(3)

    if not plan.zones:
        empty_p = doc.add_paragraph()
        r = empty_p.add_run('（前期無符合條件之構件／劣化資料）')
        _set_run_font(r, size_pt=9.5, color=_BLACK)
        return

    for zone in plan.zones:
        if zone.title:
            _add_zone_heading(doc, f'■  {zone.title}')
        for grp in zone.groups:
            _add_group_heading(doc, grp.title)
            for block in grp.blocks:
                _add_component_table(doc, block, include_check_col=include_check_col)


def export_prior_docx(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path,
                      include_check_col: bool = False) -> Path:
    """輸出優化版前期資料 Word 檔（.docx），支援單座或多座合併（每座自動換頁）。"""
    plan_list = [plans] if isinstance(plans, PriorSheetPlan) else list(plans)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    # 全文件基礎字型
    normal_style = doc.styles['Normal']
    normal_style.font.name = _FONT_NAME
    normal_style.font.size = Pt(9)
    normal_style.element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), _FONT_NAME)

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.2)
    section.bottom_margin = Cm(1.2)
    section.left_margin = Cm(1.2)
    section.right_margin = Cm(1.2)
    section.header_distance = Cm(0.6)
    section.footer_distance = Cm(0.6)

    # 頁首與頁尾（頁碼）
    hdr = section.header.paragraphs[0]
    hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if len(plan_list) == 1:
        p0 = plan_list[0]
        mode_tag = '分跨' if p0.mode == 'span' else '不分跨'
        hdr_text = f'{p0.bridge_name}｜前期檢測資料（{p0.prior_date or "未記錄"}・{mode_tag}）'
    else:
        mode_tag = '分跨' if plan_list[0].mode == 'span' else '不分跨'
        hdr_text = f'橋梁定期檢測前期資料彙整（共 {len(plan_list)} 座・{mode_tag}）'
    _set_run_font(hdr.add_run(hdr_text), size_pt=8.0, color=_BLACK)

    ftr = section.footer.paragraphs[0]
    ftr.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(ftr.add_run('第 '), size_pt=8.0, color=_BLACK)
    _add_page_field(ftr, 'PAGE', size_pt=8.0)
    _set_run_font(ftr.add_run(' 頁 ／ 共 '), size_pt=8.0, color=_BLACK)
    _add_page_field(ftr, 'NUMPAGES', size_pt=8.0)
    _set_run_font(ftr.add_run(' 頁'), size_pt=8.0, color=_BLACK)

    for idx, plan in enumerate(plan_list):
        if idx > 0:
            doc.add_page_break()
        _render_plan_into_doc(doc, plan, include_check_col=include_check_col)

    doc.save(str(out))
    return out


# ---------------------------------------------------------------- Excel (.xlsx) 選用輸出

def _safe_sheet_name(name: str, used: set[str]) -> str:
    clean = re.sub(r'[\\/*?:\[\]]', '_', str(name or '橋梁')).strip()[:28] or '橋梁'
    cand = clean
    i = 2
    while cand in used:
        cand = f'{clean[:25]}_{i}'
        i += 1
    used.add(cand)
    return cand


def export_prior_xlsx(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path,
                      include_check_col: bool = False) -> Path:
    """輸出優化版前期資料 Excel 檔（.xlsx），與 Word 採用完全一致的上下構／分跨排序。"""
    plan_list = [plans] if isinstance(plans, PriorSheetPlan) else list(plans)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    wb.remove(wb.active)
    used_names: set[str] = set()

    thin = Side(border_style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    f_title = Font(name=_FONT_NAME, size=13, bold=True, color='000000')
    f_zone = Font(name=_FONT_NAME, size=11, bold=True, color='000000')
    f_grp = Font(name=_FONT_NAME, size=10, bold=True, color='000000')
    f_lbl = Font(name=_FONT_NAME, size=9.5, bold=True, color='000000')
    f_head = Font(name=_FONT_NAME, size=9.5, bold=True, color='000000')
    f_body = Font(name=_FONT_NAME, size=9.5, color='000000')

    align_c = Alignment(horizontal='center', vertical='center', wrap_text=True)
    align_l = Alignment(horizontal='left', vertical='center', wrap_text=True)

    for plan in plan_list:
        ws = wb.create_sheet(_safe_sheet_name(plan.bridge_name, used_names))
        total_cols = 12 if include_check_col else 11
        mode_tag = '分跨' if plan.mode == 'span' else '不分跨'

        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
        c1 = ws.cell(1, 1, f'橋梁定期檢測前期資料表（{mode_tag}）— {plan.bridge_name}')
        c1.font = f_title
        c1.alignment = align_c
        ws.row_dimensions[1].height = 24

        h = plan.header
        info_rows = [
            [('橋梁名稱', h['橋梁名稱'], 4), ('橋梁編號', h['橋梁編號'], 3), ('檢測日期', h['檢測日期'], 2)],
            [('管理機關', h['管理機關'], 3), ('轄下機關', h['轄下機關'], 3), ('竣工年月', h['竣工年月'], 2)],
            [('所在縣市', h['所在縣市'], 2), ('所在鄉區', h['所在鄉區'], 2), ('參考地標', h['參考地標'], 4)],
            [('道路等級', h['道路等級'], 2), ('路線', h['路線'], 2), ('里程樁號', h['里程樁號'], 4)],
            [('橋梁總長', h['橋梁總長'], 2), ('橋梁淨寬', h['橋梁淨寬'], 2), ('總橋孔數', h['總橋孔數'] or str(plan.span_count or ''), 1), ('結構型式', h['結構型式'], 2)],
            [('檢測單位', h['檢測單位'], 5), ('單位主管', h['單位主管'], 4)],
            [('檢測員意見', h['檢測員意見'], total_cols - 1)],
            [('近端定義', h['近端定義'], 3), ('疑似鹽害', h['是否疑似鹽害橋梁'], 2), ('有無沖刷', h['有無沖刷現象'], 1), ('橋下雜物', h['橋下有無堆放雜物'], 1)],
            [('下橋路徑', h['下橋路徑'], 6), ('輔助設備', h['輔助設備'], total_cols - 8)],
        ]
        r = 2
        for pairs in info_rows:
            col = 1
            for idx_p, (lbl, val, span) in enumerate(pairs):
                c_l = ws.cell(r, col, lbl)
                c_l.font = f_lbl
                c_l.alignment = align_c
                c_l.border = border
                val_start = col + 1
                val_end = total_cols if idx_p == len(pairs) - 1 else min(total_cols, val_start + span - 1)
                if val_end > val_start:
                    ws.merge_cells(start_row=r, start_column=val_start, end_row=r, end_column=val_end)
                c_v = ws.cell(r, val_start, val)
                c_v.font = f_body
                c_v.alignment = align_l
                for cc in range(val_start, val_end + 1):
                    ws.cell(r, cc).border = border
                col = val_end + 1
            if pairs[0][0] == '檢測員意見':
                ws.row_dimensions[r].height = 36
            elif pairs[0][0] == '下橋路徑':
                lines = max(len(str(h['下橋路徑'] or '').splitlines()), len(str(h['輔助設備'] or '').splitlines()), 1)
                ws.row_dimensions[r].height = max(24, lines * 15)
            else:
                ws.row_dimensions[r].height = 20
            r += 1

        r += 1
        col_headers = ['構件', '位置／編號', 'D', 'E', 'R', 'U', '劣化類型', '維修工法', '數量', '單位', '備註']
        if include_check_col:
            col_headers.append('現場核對')

        for zone in plan.zones:
            if zone.title:
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=total_cols)
                cz = ws.cell(r, 1, f'■ {zone.title}')
                cz.font = f_zone
                cz.alignment = align_l
                for cc in range(1, total_cols + 1):
                    ws.cell(r, cc).border = border
                ws.row_dimensions[r].height = 22
                r += 1
            for grp in zone.groups:
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=total_cols)
                cg = ws.cell(r, 1, grp.title)
                cg.font = f_grp
                cg.alignment = align_l
                ws.row_dimensions[r].height = 20
                r += 1

                for idx_h, htxt in enumerate(col_headers, start=1):
                    ch = ws.cell(r, idx_h, htxt)
                    ch.font = f_head
                    ch.alignment = align_c
                    ch.border = border
                ws.row_dimensions[r].height = 20
                r += 1

                for block in grp.blocks:
                    for entry in block.entries:
                        loc_txt = '｜'.join(str(entry.columns.get(c) or '').strip() for c in block.id_columns if str(entry.columns.get(c) or '').strip())
                        vals = [
                            block.display_name, loc_txt,
                            entry.d, entry.e, entry.r, entry.u,
                            entry.deterioration, entry.method, entry.amount, entry.unit, entry.remark,
                        ]
                        if include_check_col:
                            vals.append('')
                        for idx_v, val in enumerate(vals, start=1):
                            cell = ws.cell(r, idx_v, val)
                            cell.border = border
                            cell.alignment = align_c if idx_v in (2, 3, 4, 5, 6, 9, 10, 12) else align_l
                            cell.font = f_body
                        ws.row_dimensions[r].height = 26 if entry.is_defect else 19
                        r += 1

        col_widths = [18, 16, 5, 5, 5, 5, 24, 30, 8, 9, 36, 12]
        for idx_w, w_val in enumerate(col_widths[:total_cols], start=1):
            ws.column_dimensions[get_column_letter(idx_w)].width = w_val
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    wb.save(str(out))
    return out
