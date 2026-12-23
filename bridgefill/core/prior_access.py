"""前期資料表：從前期總表（本機 Excel／Google 試算表）比對下橋路徑、輔助設備與橋梁基本欄位。

（由 prior_sheet.py 拆出；prior_sheet 仍可匯入這些函式。）
"""
from __future__ import annotations

from pathlib import Path
import re
from openpyxl import load_workbook
from .errors import FILE_ERRORS
from . import bridge_list as bl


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
        except FILE_ERRORS:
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
    if inv_id and inv_id in (access_lookup.get('meta_by_id') or {}):
        return '', ''                                  # 總表有這座橋自己的列、只是沒填路徑：不拿同名橋（例：改建前舊橋）的
    if name and name in (access_lookup.get('by_name') or {}):
        return access_lookup['by_name'][name]
    return '', ''
