"""從本機 Excel 總表或 Google 試算表讀取橋梁目錄（load_list_bridges）。

（由 scheduler.py 拆出。）
"""
from pathlib import Path
from openpyxl import load_workbook
from .errors import FILE_ERRORS
from .bridge_list import DONE_HEAD, INSPECT_DATE_HEAD, key as header_key
from .scheduler import (
    SKIP_SHEETS,
    _cell_rgb,
    _cell_strike,
    _clean_date_val,
    _clean_id,
    _clean_spans,
    _find_special_idx,
    _is_strike_val,
    classify_bridge_status,
    display_township,
    find_exempt_reason,
)


def load_list_bridges(local_path=None, google_client=None):
    """從本機 Excel 總表或 Google 試算表讀取全部工作表的橋梁目錄。

    回傳 {'sheets': [sheet_name, ...],
          'bridges': [{'sheet': str, 'name': str, 'inventory_id': str, 'done': bool, 'row': int}, ...]}
    """
    if google_client is not None:
        raw = google_client.list_bridges()
        sheets, bridges = [], []
        if isinstance(raw, dict) and 'sheets' in raw and 'bridges' in raw:
            sheets = list(raw.get('sheets') or [])
            items = raw.get('bridges') or []
        elif isinstance(raw, dict):
            # 容錯：Code.gs list_bridges 可能回傳 {'sheets': [{'name': ..., 'bridges': [...]}]}
            items = []
            for entry in raw.get('sheets') or []:
                if isinstance(entry, dict):
                    sname = str(entry.get('name') or entry.get('sheet') or '').strip()
                    if sname:
                        sheets.append(sname)
                    for b in entry.get('bridges') or []:
                        items.append({**b, 'sheet': b.get('sheet') or sname})
        else:
            items = list(raw or [])

        has_spans_key = any(isinstance(b, dict) and 'spans' in b for b in items)
        has_done_kind = any(isinstance(b, dict) and 'done_kind' in b for b in items)
        spans_by_row, spans_by_id, spans_by_name = {}, {}, {}
        status_by_row, status_by_id, status_by_name = {}, {}, {}
        if (not has_spans_key or not has_done_kind) and items and hasattr(google_client, 'export_all'):
            # 既部署之舊版 Code.gs 尚未回傳 spans 或 done_kind 時，自動以 export_all 補齊跨數與同事手填／免檢判讀
            try:
                exported = google_client.export_all()
                spans_keys = {header_key('跨數'), header_key('總橋孔數'), header_key('橋孔數')}
                id_k = header_key('二代系統ID')
                name_k = header_key('橋梁名稱')
                serial_k = header_key('序號')
                done_k = header_key(DONE_HEAD)
                inspect_k = header_key(INSPECT_DATE_HEAD)
                inspect_alt_k = header_key('檢測完成日期')
                height_k = header_key('本期梁下/橋下淨高(m)')
                n1_k = header_key('新增劣化(U=1)')
                n2_k = header_key('新增劣化(U=2)')
                n3_k = header_key('新增劣化(U≧3)')
                path_k = header_key('下橋路徑(ABCD)')
                for sh in (exported.get('sheets') or []) if isinstance(exported, dict) else []:
                    sname = str(sh.get('name') or '').strip()
                    hdrs = [header_key(h) for h in (sh.get('headers') or [])]
                    col_map = {h: i for i, h in enumerate(hdrs) if h}
                    si = next((i for i, h in enumerate(hdrs) if h in spans_keys), None)
                    ii = col_map.get(id_k)
                    ni = col_map.get(name_k)
                    seri = col_map.get(serial_k)
                    di = col_map.get(done_k)
                    ins_i = col_map.get(inspect_k) if inspect_k in col_map else col_map.get(inspect_alt_k)
                    hi = col_map.get(height_k)
                    n_idxs = [c for c in (col_map.get(n1_k), col_map.get(n2_k), col_map.get(n3_k)) if c is not None]
                    spi = _find_special_idx(col_map)
                    pi = col_map.get(path_k)
                    sh_fills = sh.get('fills') or []
                    sh_strikes = sh.get('strikes') or []
                    for offset, rvals in enumerate(sh.get('rows') or [], start=2):
                        def _v(idx):
                            return rvals[idx] if idx is not None and idx < len(rvals) else ''
                        r_zero = offset - 2
                        fills_r = sh_fills[r_zero] if r_zero < len(sh_fills) else []
                        strikes_r = sh_strikes[r_zero] if r_zero < len(sh_strikes) else []
                        name_bg_v = fills_r[ni] if ni is not None and ni < len(fills_r) else ''
                        name_strike_v = _is_strike_val(strikes_r[ni]) if ni is not None and ni < len(strikes_r) else False
                        bid = _clean_id(_v(ii)) if ii is not None else ''
                        bn = str(_v(ni) or '').strip() if ni is not None else ''
                        if si is not None:
                            sv = _clean_spans(_v(si))
                            if sv:
                                spans_by_row[(sname, offset)] = sv
                                if bid:
                                    spans_by_id[(sname, bid)] = sv
                                if bn:
                                    spans_by_name[(sname, bn)] = sv
                        if not has_done_kind and (bn or bid):
                            st = classify_bridge_status(
                                done_val=_v(di),
                                name_bg=name_bg_v,
                                height_now=_v(hi),
                                new_defects=[_v(c) for c in n_idxs],
                                special_note=_v(spi),
                                name=bn,
                                serial=_v(seri),
                                name_strike=name_strike_v,
                            )
                            st['access_path'] = str(_v(pi) or '').strip()
                            st['special_note'] = str(_v(spi) or '').strip()
                            st['name_strike'] = name_strike_v
                            st['done_date'] = _clean_date_val(_v(di))
                            st['inspect_date'] = _clean_date_val(_v(ins_i)) if ins_i is not None else ''
                            status_by_row[(sname, offset)] = st
                            if bid:
                                status_by_id[(sname, bid)] = st
                            if bn:
                                status_by_name[(sname, bn)] = st
            except FILE_ERRORS:
                pass

        for b in items:
            sheet = str(b.get('sheet') or '').strip()
            name = str(b.get('name') or b.get('橋梁名稱') or '').strip()
            if not name:
                continue
            if sheet and sheet not in sheets:
                sheets.append(sheet)
            inv_id = _clean_id(b.get('inventory_id') or b.get('id') or b.get('二代系統ID'))
            row_no = int(b.get('row') or 0)
            spans_val = _clean_spans(b.get('spans') or b.get('跨數') or b.get('總橋孔數'))
            if not spans_val:
                spans_val = (
                    spans_by_row.get((sheet, row_no))
                    or (spans_by_id.get((sheet, inv_id)) if inv_id else '')
                    or ('' if inv_id else spans_by_name.get((sheet, name)))   # 有 ID 不拿同名橋的跨數
                    or ''
                )
            raw_done = b.get('done') if b.get('done') not in (None, '') else str(b.get(DONE_HEAD) or '').strip()
            access_path = str(b.get('access_path') or '').strip()
            special_note = str(b.get('special_note') or '').strip()
            name_strike = _is_strike_val(b.get('name_strike'))
            done_date = _clean_date_val(b.get('done_date') or (raw_done if str(raw_done).strip().lower() != 'manual' else ''))
            inspect_date = _clean_date_val(b.get('inspect_date') or b.get(INSPECT_DATE_HEAD) or '')
            if 'done_kind' in b:
                done_kind = str(b.get('done_kind') or '').strip()
                done_reason = str(b.get('done_reason') or '').strip()
                exempt = bool(b.get('exempt') or done_kind == 'exempt')
                exempt_reason = str(b.get('exempt_reason') or '').strip()
                if not exempt:
                    local_ex = find_exempt_reason(
                        special_note, name, b.get('serial') or b.get('序號') or '',
                        name_strike=name_strike,
                    )
                    if local_ex:
                        exempt = True
                        exempt_reason = local_ex
                        done_kind = 'exempt'
                done_flag = (not exempt) and (done_kind in ('program', 'manual') or bool(raw_done))
            else:
                extra_st = (
                    status_by_row.get((sheet, row_no))
                    or (status_by_id.get((sheet, inv_id)) if inv_id else None)
                    or (None if inv_id else status_by_name.get((sheet, name)))
                )
                if extra_st is not None:
                    done_flag = bool(extra_st['done'] or (raw_done and not extra_st['exempt']))
                    done_kind = extra_st['done_kind'] or ('program' if raw_done and not extra_st['exempt'] else '')
                    done_reason = extra_st['done_reason'] or ('系統填寫完成' if done_kind == 'program' else '')
                    exempt = bool(extra_st['exempt'])
                    exempt_reason = extra_st['exempt_reason']
                    access_path = access_path or extra_st.get('access_path', '')
                    special_note = special_note or extra_st.get('special_note', '')
                    name_strike = name_strike or bool(extra_st.get('name_strike'))
                    done_date = done_date or extra_st.get('done_date', '')
                    inspect_date = inspect_date or extra_st.get('inspect_date', '')
                else:
                    st = classify_bridge_status(
                        done_val=raw_done,
                        special_note=special_note,
                        name=name,
                        serial=b.get('serial') or '',
                        name_strike=name_strike,
                    )
                    done_flag = st['done']
                    done_kind = st['done_kind']
                    done_reason = st['done_reason']
                    exempt = st['exempt']
                    exempt_reason = st['exempt_reason']
            bridges.append({
                'sheet': sheet,
                'township': display_township(sheet),
                'serial': str(b.get('serial') or b.get('序號') or '').strip(),
                'name': name,
                'code': str(b.get('code') or '').strip(),
                'spans': spans_val,
                'inventory_id': inv_id,
                'done': done_flag,
                'done_kind': done_kind,
                'done_reason': done_reason,
                'done_program': done_kind == 'program',
                'done_manual': done_kind == 'manual',
                'done_date': done_date,
                'inspect_date': inspect_date,
                'exempt': exempt,
                'exempt_reason': exempt_reason,
                'special_note': special_note,
                'name_strike': name_strike,
                'name_bg': b.get('name_bg') if 'name_bg' in b else None,      # None：舊版 Code.gs 沒有回傳
                'access_path': access_path,
                'access_aux': str(b.get('access_aux') or '').strip(),
                'crossover': str(b.get('crossover') or '').strip(),
                'new2': str(b.get('new2') or '').strip(),
                'height_now': str(b.get('height_now') or '').strip(),
                'guard': str(b.get('guard') or '').strip(),
                'waste': str(b.get('waste') or '').strip(),
                'salt': str(b.get('salt') or '').strip(),
                'photos': str(b.get('photos') or '').strip(),
                'row_values': dict(b.get('row_values') or {}) if isinstance(b.get('row_values'), dict) else {},
                'has_completeness': bool(b.get('has_completeness') or ('new2' in b) or ('height_now' in b)),
                'row': row_no,
            })
        return {'sheets': sheets, 'bridges': bridges}

    if not local_path:
        return {'sheets': [], 'bridges': []}

    path = Path(local_path)
    if not path.is_file():
        return {'sheets': [], 'bridges': []}

    wb = load_workbook(path, read_only=True, data_only=True)
    sheets, bridges = [], []
    try:
        name_k = header_key('橋梁名稱')
        id_k = header_key('二代系統ID')
        code_k = header_key('橋梁編號')
        serial_k = header_key('序號')
        done_k = header_key(DONE_HEAD)
        inspect_k = header_key(INSPECT_DATE_HEAD)
        inspect_alt_k = header_key('檢測完成日期')
        spans_k = header_key('跨數')
        spans_alt_k = header_key('總橋孔數')
        height_k = header_key('本期梁下/橋下淨高(m)')
        n1_k = header_key('新增劣化(U=1)')
        n2_k = header_key('新增劣化(U=2)')
        n3_k = header_key('新增劣化(U≧3)')
        path_k = header_key('下橋路徑(ABCD)')
        aux_k = header_key('輔助設備(A/B)')
        cross_k = header_key('跨越物體')
        guard_k = header_key('護欄高度不足(是/否)')
        waste_k = header_key('橋下堆積物(是/否)')
        salt_k = header_key('疑似鹽害橋梁(是/否)')
        photos_k = header_key('六張基本照片拍攝(是/否)')
        for ws in wb.worksheets:
            if ws.title.strip() in SKIP_SHEETS:
                continue
            rows = list(ws.iter_rows(values_only=False))
            if not rows:
                continue
            header_idx, col_map = None, {}
            for ridx, row in enumerate(rows[:5]):
                mapped = {
                    header_key(getattr(c, 'value', None)): i
                    for i, c in enumerate(row)
                    if getattr(c, 'value', None) not in (None, '')
                }
                if name_k in mapped:
                    header_idx, col_map = ridx, mapped
                    break
            if header_idx is None:
                continue
            ni = col_map[name_k]
            ii = col_map.get(id_k)
            ci = col_map.get(code_k)
            seri = col_map.get(serial_k)
            di = col_map.get(done_k)
            ins_i = col_map.get(inspect_k) if inspect_k in col_map else col_map.get(inspect_alt_k)
            si = col_map.get(spans_k) if spans_k in col_map else col_map.get(spans_alt_k)
            hi = col_map.get(height_k)
            n_idxs = [c for c in (col_map.get(n1_k), col_map.get(n2_k), col_map.get(n3_k)) if c is not None]
            spi = _find_special_idx(col_map)
            pi = col_map.get(path_k)
            aux_i = col_map.get(aux_k)
            cross_i = col_map.get(cross_k)
            n2_i = col_map.get(n2_k)
            guard_i = col_map.get(guard_k)
            waste_i = col_map.get(waste_k)
            salt_i = col_map.get(salt_k)
            photos_i = col_map.get(photos_k)
            sheet_entries = []
            for offset, row in enumerate(rows[header_idx + 1:], header_idx + 2):
                def _val(idx):
                    return getattr(row[idx], 'value', None) if idx is not None and idx < len(row) else None
                name_cell = row[ni] if ni < len(row) else None
                bname = str(getattr(name_cell, 'value', None) or '').strip()
                if not bname or bname in ('橋梁名稱', '合計', '總計'):
                    continue
                bid = _clean_id(_val(ii))
                bcode = str(_val(ci) or '').strip()
                spans_val = _clean_spans(_val(si))
                raw_done_v = _val(di)
                name_strike = _cell_strike(name_cell)
                special_txt = str(_val(spi) or '').strip()
                st = classify_bridge_status(
                    done_val=raw_done_v,
                    name_bg=_cell_rgb(name_cell),
                    height_now=_val(hi),
                    new_defects=[_val(c) for c in n_idxs],
                    special_note=special_txt,
                    name=bname,
                    serial=_val(seri),
                    name_strike=name_strike,
                )
                raw_serial = _val(seri)
                serial_txt = str(int(raw_serial)) if isinstance(raw_serial, float) and raw_serial.is_integer() else str(raw_serial or '').strip()
                row_values = {}
                if st['done']:
                    for hk, cidx in col_map.items():
                        rv = _val(cidx)
                        if rv not in (None, ''):
                            s_rv = str(rv).strip()
                            if s_rv:
                                row_values[hk] = s_rv[:60]
                sheet_entries.append({
                    'sheet': ws.title,
                    'township': display_township(ws.title),
                    'serial': serial_txt,
                    'name': bname,
                    'code': bcode,
                    'spans': spans_val,
                    'inventory_id': bid,
                    'done': st['done'],
                    'done_kind': st['done_kind'],
                    'done_reason': st['done_reason'],
                    'done_program': st['done_kind'] == 'program',
                    'done_manual': st['done_kind'] == 'manual',
                    'done_date': _clean_date_val(raw_done_v),
                    'inspect_date': _clean_date_val(_val(ins_i)) if ins_i is not None else '',
                    'exempt': st['exempt'],
                    'exempt_reason': st['exempt_reason'],
                    'special_note': special_txt,
                    'name_strike': name_strike,
                    'name_bg': _cell_rgb(name_cell) or None,             # 條件式格式的顏色讀不到，改用規則判斷
                    'access_path': str(_val(pi) or '').strip(),
                    'access_aux': str(_val(aux_i) or '').strip(),
                    'crossover': str(_val(cross_i) or '').strip(),
                    'new2': str(_val(n2_i) or '').strip(),
                    'height_now': str(_val(hi) or '').strip(),
                    'guard': str(_val(guard_i) or '').strip(),
                    'waste': str(_val(waste_i) or '').strip(),
                    'salt': str(_val(salt_i) or '').strip(),
                    'photos': str(_val(photos_i) or '').strip(),
                    'row_values': row_values,
                    'has_completeness': True,
                    'row': offset,
                })
            if sheet_entries:
                sheets.append(ws.title)
                bridges.extend(sheet_entries)
    finally:
        wb.close()
    return {'sheets': sheets, 'bridges': bridges}
