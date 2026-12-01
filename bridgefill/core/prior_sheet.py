"""v5.0 現場檢測前期資料排版與輸出引擎（純核心模組，不依賴 Qt）。

提供兩種現場比對排版模式（皆不輸出檢測人員與開始／結束照片）：
1. 不分跨（mode='flat'）：
   - 一、上構部分（含 1.1 特殊橋構件，若有）
   - 二、下構部分
2. 分跨（mode='span'）：
   - 單跨橋梁：同上下構區分（一、上構部分 → 二、下構部分）
   - 多跨橋梁：橋頭側 → 橋尾側 → 整體構件（無法歸類）→ 第 1 跨 → 第 2 跨 …
     每個區段內皆按單跨上下構順序排列。

輸出由 prior_sheet_docx 產生 Word（.docx，標楷體、零孤立標題、自動重複表頭）或 PDF（由 Word 檔轉出）；不另外輸出 Excel。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from openpyxl import load_workbook

from . import bridge_list as bl
from .config import ALIASES
from .deru import deru_records
from .local_files import PRIOR_SHEETS_DIR

PRIOR_DOC_DIR = PRIOR_SHEETS_DIR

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
    '鋼纜錨定裝置(吊材)',
    '鋼纜(吊索)-斜張鋼纜',
    '鋼纜保護套管-斜張鋼纜',
    '鋼纜(吊索)-吊材',
    '鋼纜保護套管-吊材',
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
    repair_status: str = ''    # 現場比對用：「已維修」或「未修／□」或空白（無缺失）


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


def _display_sheet_township(sheet_name: str) -> str:
    raw = str(sheet_name or '').strip()
    cleaned = re.sub(r'^\s*(?:[\(（]\s*\d+\s*[\)）]|\d+\s*[.．、\-_－\s]+)\s*', '', raw).strip()
    return cleaned or raw


def load_access_lookup_from_excel(xlsx_path: str | Path) -> dict:
    """從前期／現行橋梁總表 Excel（.xlsx）自動讀取每座橋的「下橋路徑(ABCD)」「輔助設備(A/B)」與基本資料後援
    （二代系統ID、鄉鎮、道路等級、路線、橋長、最大淨寬、跨數）。"""
    p = Path(xlsx_path)
    wb = load_workbook(p, read_only=True, data_only=True)
    by_id: dict[str, tuple[str, str]] = {}
    by_code: dict[str, tuple[str, str]] = {}
    by_name: dict[str, tuple[str, str]] = {}
    meta_by_id: dict[str, dict] = {}
    meta_by_code: dict[str, dict] = {}
    meta_by_name: dict[str, dict] = {}
    total_rows = 0
    with_access = 0
    skip_sheets = {'範本', '說明', '總計', '統計', '摘要', '下拉選單', '參數'}

    id_k = bl.key('二代系統ID')
    code_k = bl.key('橋梁編號')
    name_k = bl.key('橋梁名稱')
    grade_k = bl.key('道路等級')
    route_k = bl.key('路線')
    spans_k = bl.key('跨數')
    spans_alt_k = bl.key('總橋孔數')
    len_k = bl.key('橋長')
    len_alt_k = bl.key('橋梁總長')
    wid_k = bl.key('最大淨寬')
    wid_alt_k = bl.key('橋梁淨寬')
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
            gi = col_map.get(grade_k)
            ri = col_map.get(route_k)
            si = col_map.get(spans_k) if spans_k in col_map else col_map.get(spans_alt_k)
            li = col_map.get(len_k) if len_k in col_map else col_map.get(len_alt_k)
            wi = col_map.get(wid_k) if wid_k in col_map else col_map.get(wid_alt_k)
            pi = next((col_map[k] for k in path_keys if k in col_map), None)
            if pi is None:
                pi = next((idx for hk, idx in col_map.items() if hk.startswith('下橋路徑')), None)
            ai = next((col_map[k] for k in aux_keys if k in col_map), None)
            if ai is None:
                ai = next((idx for hk, idx in col_map.items() if hk.startswith('輔助設備')), None)
            town_txt = _display_sheet_township(ws.title)

            for row in rows[header_idx + 1:]:
                def _v(idx):
                    return str(row[idx] or '').strip() if idx is not None and idx < len(row) else ''
                bname = _v(ni)
                bid = _clean_match_id(row[ii]) if ii is not None and ii < len(row) else ''
                bcode = _v(ci)
                if not bname and not bid and not bcode:
                    continue
                if bname in ('橋梁名稱', '合計', '總計'):
                    continue
                total_rows += 1
                meta = {
                    'inventory_id': bid,
                    'code': bcode,
                    'township': town_txt,
                    'road_lv': _v(gi),
                    'route': _v(ri),
                    'spans': _v(si),
                    'total_length': _v(li),
                    'width_max': _v(wi),
                }
                if bid:
                    meta_by_id[bid] = meta
                if bcode:
                    meta_by_code[bcode] = meta
                if bname:
                    meta_by_name[bname] = meta

                apath = _v(pi)
                aaux = _v(ai)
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
        'meta_by_id': meta_by_id,
        'meta_by_code': meta_by_code,
        'meta_by_name': meta_by_name,
        'total_rows': total_rows,
        'with_access': with_access,
        'source': p.name,
    }


def load_access_lookup_from_google(google_client) -> dict:
    """從 Google 試算表讀取每座橋的「下橋路徑(ABCD)」「輔助設備(A/B)」與基本資料後援（鄉鎮、跨數、二代系統ID、道路等級、橋長、淨寬）。"""
    raw = google_client.list_bridges()
    items = raw.get('bridges') or [] if isinstance(raw, dict) else []
    by_id: dict[str, tuple[str, str]] = {}
    by_code: dict[str, tuple[str, str]] = {}
    by_name: dict[str, tuple[str, str]] = {}
    meta_by_id: dict[str, dict] = {}
    meta_by_code: dict[str, dict] = {}
    meta_by_name: dict[str, dict] = {}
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
        meta = {
            'inventory_id': bid,
            'code': bcode,
            'township': _display_sheet_township(b.get('sheet') or ''),
            'spans': str(b.get('spans') or '').strip(),
        }
        if bid:
            meta_by_id[bid] = meta
        if bcode:
            meta_by_code[bcode] = meta
        if bname:
            meta_by_name[bname] = meta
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
    # 若 client 支援 export_all，順帶補齊道路等級、路線、橋長、最大淨寬（即使試算表隱藏該欄仍可完整讀取）
    if hasattr(google_client, 'export_all') and total_rows > 0:
        try:
            exported = google_client.export_all()
            id_k, code_k, name_k = bl.key('二代系統ID'), bl.key('橋梁編號'), bl.key('橋梁名稱')
            grade_k, route_k = bl.key('道路等級'), bl.key('路線')
            len_k, wid_k, spans_k = bl.key('橋長'), bl.key('最大淨寬'), bl.key('跨數')
            for sh in (exported.get('sheets') or []) if isinstance(exported, dict) else []:
                sname = _display_sheet_township(sh.get('name') or '')
                col_map = {bl.key(h): i for i, h in enumerate(sh.get('headers') or []) if h}
                ii, ci, ni = col_map.get(id_k), col_map.get(code_k), col_map.get(name_k)
                gi, ri = col_map.get(grade_k), col_map.get(route_k)
                li, wi, si = col_map.get(len_k), col_map.get(wid_k), col_map.get(spans_k)
                for rvals in sh.get('rows') or []:
                    def _gv(idx):
                        return str(rvals[idx] or '').strip() if idx is not None and idx < len(rvals) else ''
                    bid = _clean_match_id(rvals[ii]) if ii is not None and ii < len(rvals) else ''
                    bcode = _gv(ci)
                    bname = _gv(ni)
                    if not (bid or bcode or bname):
                        continue
                    extra = {
                        'inventory_id': bid, 'code': bcode, 'township': sname,
                        'road_lv': _gv(gi), 'route': _gv(ri),
                        'total_length': _gv(li), 'width_max': _gv(wi), 'spans': _gv(si),
                    }
                    for store, key in ((meta_by_id, bid), (meta_by_code, bcode), (meta_by_name, bname)):
                        if key:
                            cur = dict(store.get(key) or {})
                            for k, v in extra.items():
                                if v and not cur.get(k):
                                    cur[k] = v
                            store[key] = cur
        except Exception:
            pass
    return {
        'by_id': by_id,
        'by_code': by_code,
        'by_name': by_name,
        'meta_by_id': meta_by_id,
        'meta_by_code': meta_by_code,
        'meta_by_name': meta_by_name,
        'total_rows': total_rows,
        'with_access': with_access,
        'source': 'Google 試算表',
    }


def lookup_meta_for_scan(access_lookup: dict | None, scan: dict, basic: dict | None = None) -> dict:
    """依優先序（二代系統ID → 橋梁編號 → 橋梁名稱）從總表查找該橋基本資料後援。"""
    if not access_lookup:
        return {}
    header = (scan or {}).get('header') or {}
    basic = basic or {}
    inv_id = next(
        (_clean_match_id((r.get('keys') or {}).get('inventory_id'))
         for r in ((scan or {}).get('rows') or []) if (r.get('keys') or {}).get('inventory_id')),
        '',
    )
    code = str(header.get('橋梁編號') or '').strip()
    name = str(header.get('橋梁名稱') or basic.get('bridge_name') or '').strip()
    if inv_id and inv_id in (access_lookup.get('meta_by_id') or {}):
        return dict(access_lookup['meta_by_id'][inv_id])
    if code and code in (access_lookup.get('meta_by_code') or {}):
        return dict(access_lookup['meta_by_code'][code])
    if name and name in (access_lookup.get('meta_by_name') or {}):
        return dict(access_lookup['meta_by_name'][name])
    return {}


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


def _merge_header(scan: dict, basic: dict | None = None, access_path: str = '', access_aux: str = '',
                  list_meta: dict | None = None, fallback_township: str = '', inventory_id: str = '') -> dict:
    """整合前期掃描 header、基本資料與總表後援（嚴格排除檢測人員與開始／結束照片）。"""
    h = dict(scan.get('header') or {})
    b = dict(basic or {})
    m_meta = dict(list_meta or {})

    def pick(*keys, fallback=''):
        for k in keys:
            val = str(h.get(k) or '').strip()
            if val:
                return val
        return str(fallback or '').strip()

    width_min = str(b.get('width_min') or '').strip()
    width_max = str(b.get('width_max') or m_meta.get('width_max') or '').strip()
    width_fallback = ''
    if width_min and width_max and width_min != width_max:
        width_fallback = f'{width_min}~{width_max}M'
    elif width_min or width_max:
        w = width_min or width_max
        width_fallback = w if w.upper().endswith('M') else f'{w}M'

    length_raw = str(b.get('total_length') or m_meta.get('total_length') or '').strip()
    length_fallback = (length_raw if length_raw.upper().endswith('M') else f'{length_raw}M') if length_raw else ''

    # 所在地拆分輔助（例：'雲林縣 斗六市'）
    place = str(h.get('所在地') or '').strip()
    county_guess, town_guess = '', ''
    if place:
        m = re.match(r'^(.+?[縣市])\s*(.*)$', place)
        if m:
            county_guess, town_guess = m.group(1), m.group(2).strip()
    town_fallback = town_guess or str(m_meta.get('township') or '').strip() or str(fallback_township or '').strip()
    if not town_fallback and h.get('總表鄉鎮'):
        town_fallback = _display_sheet_township(h.get('總表鄉鎮'))

    row_inv = next(
        (_clean_match_id((r.get('keys') or {}).get('inventory_id'))
         for r in (scan.get('rows') or []) if (r.get('keys') or {}).get('inventory_id')),
        '',
    )
    inv_final = _clean_match_id(inventory_id) or row_inv or _clean_match_id(m_meta.get('inventory_id')) or _clean_match_id(h.get('二代系統ID'))

    return {
        '橋梁名稱': pick('橋梁名稱', fallback=b.get('bridge_name', '')),
        '二代系統ID': inv_final,
        '橋梁編號': pick('橋梁編號', fallback=m_meta.get('code', '')),
        '管理機關': pick('管理機關', '負責機關'),
        '轄下機關': pick('轄下機關'),
        '竣工年月': pick('竣工年月'),
        '所在縣市': pick('所在縣市', fallback=b.get('county', '') or county_guess),
        '所在鄉區': pick('所在鄉區', '所在區鄉', fallback=town_fallback),
        '參考地標': pick('參考地標', '所在地標'),
        '道路等級': pick('道路等級', fallback=b.get('road_lv', '') or m_meta.get('road_lv', '')),
        '路線': pick('路線', fallback=b.get('route', '') or m_meta.get('route', '')),
        '里程樁號': pick('里程樁號', '里程標號'),
        '橋梁總長': pick('橋梁總長', fallback=length_fallback),
        '橋梁淨寬': pick('橋梁淨寬', fallback=width_fallback),
        '總橋孔數': pick('總橋孔數', fallback=b.get('spans', '') or m_meta.get('spans', '')),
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
    """決定每個構件表左側識別欄位（1～3 欄，比照 BMS2 定期檢測表並保持簡潔）。
    針對擴建橋（位置欄含「主」以外如左側／右側，或前 2 欄出現重複組合）：
    保留第 1 欄「位置」，第 2 欄自動優先選用更具辨識度的「橋台編號／編號／橋孔編號」取代重複的「橋台位置」。"""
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
    if canon == '立柱':
        return picked[:3]

    # 擴建橋智慧判讀：位置含非「主」（如左側／右側）或前 2 欄無法唯一區分各列時，第 2 欄優先顯示「橋台編號／編號」
    pos_vals = {str((r.get('columns') or {}).get('位置') or '').strip() for r in rows_data} - {''}
    has_expansion = any(v != '主' for v in pos_vals)
    base_two = picked[:2]
    row_tuples = [tuple(str((r.get('columns') or {}).get(c) or '').strip() for c in base_two) for r in rows_data]
    has_ambiguous = len(row_tuples) > len(set(row_tuples))
    if (has_expansion or has_ambiguous) and '位置' in all_keys:
        second_prefs = ('橋台編號', '編號', '橋面板編號', '所屬橋台編號', '橋孔編號')
        best_second = next(
            (k for pref in second_prefs for k in all_keys if k != '位置' and k == pref),
            None,
        )
        if best_second is None:
            best_second = next((k for k in all_keys if k != '位置' and '編號' in k), None)
        if best_second and best_second not in base_two:
            # 確保該編號欄確實有值才取代（例如橋面板擴建若編號全空則退回橋孔編號）
            if any(str((r.get('columns') or {}).get(best_second) or '').strip() for r in rows_data):
                return ['位置', best_second]
    return base_two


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
    row_rep_raw = str(row.get('repair_status') or row.get('維修狀態') or '').strip()
    entries: list[SheetEntry] = []
    if defects:
        for d in defects:
            f = d.get('fields') or {}
            dv, ev, rv, uv = _split_deru(d.get('deru') or row.get('deru') or '', '缺失')
            d_rep = bool(d.get('repaired') or row.get('repaired')) or ('已維修' in row_rep_raw)
            rep_label = '已維修' if d_rep else '未修／□'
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
                repair_status=rep_label,
            ))
    elif not defects_only:
        dv, ev, rv, uv = _split_deru(row.get('deru') or '', row.get('status') or '')
        entries.append(SheetEntry(
            columns=cols,
            d=dv, e=ev, r=rv, u=uv,
            is_defect=False,
            status=str(row.get('status') or ''),
            repair_status='',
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
                     access_path: str = '', access_aux: str = '', list_meta: dict | None = None,
                     fallback_township: str = '', inventory_id: str = '') -> PriorSheetPlan:
    """將前期掃描 JSON 轉換為優化後的排版結構（PriorSheetPlan）。"""
    mode = 'span' if mode == 'span' else 'flat'
    header = _merge_header(
        scan, basic, access_path=access_path, access_aux=access_aux,
        list_meta=list_meta, fallback_township=fallback_township, inventory_id=inventory_id,
    )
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


# Word／PDF／Excel 輸出在 prior_sheet_docx（放最後避免循環匯入；保留舊的匯入位置）
from .prior_sheet_docx import (
    PdfConvertError, convert_many_docx_to_pdf, export_prior_docx, export_prior_pdf, export_prior_pdfs, export_prior_xlsx,
)
