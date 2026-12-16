"""前期資料排版計畫：跨距指標整理與各構件區塊／群組／分區的組合（build_prior_plan）。

（由 prior_sheet.py 拆出；舊的 from .prior_sheet import … 寫法照常可用。）
"""
from __future__ import annotations

import re
from .errors import PARSE_ERRORS
from .prior_sheet import (  # noqa: F401（原模組的共用函式與常數）
    ComponentBlock,
    GroupSection,
    PriorSheetPlan,
    SheetEntry,
    ZoneSection,
    _LOWER_END_IDX,
    _LOWER_IDX,
    _LOWER_SPAN_IDX,
    _UPPER_COMMON_IDX,
    _UPPER_END_IDX,
    _UPPER_OVERALL_IDX,
    _UPPER_SPAN_IDX,
    _UPPER_SPECIAL_IDX,
    _asp_row_sort_key,
    _is_leak_only_entry,
    _merge_header,
    _parse_int,
    _row_to_entries,
    _select_id_columns,
    canonical_component,
    classify_row_zone,
    detect_multi_span,
    display_component,
    structure_group,
)


def _fmt_meter(raw, decimals=False) -> str:
    """數值改成公尺寫法（12 → 12m、12.10 → 12.1m）；decimals=True 時至少一位小數（12 → 12.0m）。不是數字的原樣加 m。"""
    txt = str(raw or '').strip()
    if not txt:
        return ''
    txt = re.sub(r'[mM公尺]+$', '', txt).strip()
    if not txt:
        return ''
    try:
        from decimal import Decimal
        value = Decimal(txt)
    except PARSE_ERRORS:
        return f'{txt}m'
    text = format(value.normalize(), 'f')
    if decimals and '.' not in text:
        text += '.0'
    return f'{text}m'


def _distribution_lengths(value) -> list:
    """跨距分配 → 各跨長度：「1@12.1M+1@12M」→ [12.1, 12]；「4@20+1@10」→ [20, 20, 20, 20, 10]。
    基本資料檔裡可能是原始字串，也可能是已展開的清單。"""
    if isinstance(value, (list, tuple)):
        return list(value)
    if not str(value or '').strip():
        return []
    from ..site.pages import parse_distribution
    try:
        return parse_distribution(str(value))
    except ValueError:
        return []


def _width_text(low, high) -> str:
    lo, hi = _fmt_meter(low), _fmt_meter(high)
    if lo and hi and lo != hi:
        return f'{lo}~{hi}'
    return lo or hi


def _extract_span_metrics(basic: dict | None, header: dict | None) -> dict[int, dict[str, str]]:
    """每一跨的長度、淨寬、全寬（前期資料分跨標題用）：
    - 長度：基本資料「跨距分配」依 n@L 展開（S1、S2…），沒有時用橋孔資料表的跨距；
    - 淨寬：優先取橋孔資料表各孔淨寬，沒有時用基本資料的最小／最大淨寬（兩者不同寫 5m~5.1m），再退回表頭橋梁淨寬；
    - 全寬：構件／擴建資料 → 橋孔資料表的各孔全寬。"""
    b = basic or {}
    h = header or {}
    table: dict[int, dict[str, str]] = {}
    for struct in (b.get('structures') or []):
        if not isinstance(struct, dict):
            continue
        for idx, sp in enumerate(struct.get('spans') or [], start=1):
            if not isinstance(sp, dict):
                continue
            s_num = _parse_int(sp.get('code')) or idx
            row = table.setdefault(s_num, {})
            for key_name in ('length', 'net_width', 'full_width'):
                if sp.get(key_name) and not row.get(key_name):
                    row[key_name] = _fmt_meter(sp.get(key_name))
    raw_lengths = [str(v) for v in _distribution_lengths(b.get('distribution'))]
    decimals = any('.' in re.sub(r'\.0+$', '', v) for v in raw_lengths)      # 有任一跨帶小數：全部寫一位小數（12 → 12.0m）
    lengths = [_fmt_meter(v, decimals) for v in raw_lengths]
    fallback_net = _width_text(b.get('width_min'), b.get('width_max')) or _fmt_meter(h.get('橋梁淨寬'))
    total_spans = max(len(lengths), max(table.keys(), default=0),
                      _parse_int(h.get('總橋孔數')) or _parse_int(b.get('spans')))
    out: dict[int, dict[str, str]] = {}
    for n in range(1, total_spans + 1):
        row = table.get(n, {})
        length = lengths[n - 1] if n <= len(lengths) else row.get('length', '')
        net = row.get('net_width') or fallback_net
        full = row.get('full_width', '')
        if length or net or full:
            out[n] = {'length': length, 'net_width': net, 'full_width': full}
    return out


def _norm_meter_key(text: str) -> str:
    """正規化公尺數值字串以便比對淨寬與全寬是否相同（例：'5.0m' 與 '5m' 視為相同）。"""
    raw = re.sub(r'[mM公尺\s]+', '', str(text or '')).strip()
    if not raw:
        return ''
    try:
        val = float(raw)
        return f'{val:g}'
    except ValueError:
        return raw.lower()


def _format_span_metrics_text(span_num: int, span_metrics: dict[int, dict[str, str]] | None) -> str:
    info = (span_metrics or {}).get(span_num) or {}
    parts = []
    if info.get('length'):
        parts.append(f"長度 {info['length']}")
    net_w = info.get('net_width', '')
    full_w = info.get('full_width', '')
    if net_w and full_w and _norm_meter_key(net_w) == _norm_meter_key(full_w):
        # 淨寬與全寬相同時只輸出一個即可
        parts.append(f"全寬 {full_w}")
    else:
        if net_w:
            parts.append(f"淨寬 {net_w}")
        if full_w:
            parts.append(f"全寬 {full_w}")
    return '｜'.join(parts)


def _build_blocks_for_rows(rows: list[dict], order_map: dict[str, int], defects_only: bool,
                           joint_mode: str = 'all') -> list[ComponentBlock]:
    """將一組構件列依 order_map 組成並嚴格排序 ComponentBlock 清單（維持既有構件表格版型）。
    joint_mode:
      - 'all': 伸縮縫全部保留
      - 'upper': 伸縮縫僅保留「非漏水／滲水」劣化（或無法檢測 E=0／良好列）
      - 'lower_leak': 伸縮縫僅保留「漏水／滲水」劣化（無則不輸出）"""
    by_comp: dict[str, list[dict]] = {}
    for r in rows:
        canon = canonical_component(r.get('component', ''))
        by_comp.setdefault(canon, []).append(r)

    sortable: list[tuple[int, str, ComponentBlock]] = []
    for comp, comp_rows in by_comp.items():
        id_cols = _select_id_columns(comp, comp_rows)
        comp_rows_sorted = sorted(
            comp_rows,
            key=lambda r: _asp_row_sort_key(r, id_cols),
        )
        entries: list[SheetEntry] = []
        for r in comp_rows_sorted:
            row_entries = _row_to_entries(r, defects_only=defects_only)
            if comp == '伸縮縫' and joint_mode == 'upper':
                # 若此列全是漏水／滲水缺失，就完全歸下構不放上構；否則保留非漏水缺失或無法檢測／良好列
                row_entries = [e for e in row_entries if not _is_leak_only_entry(e)]
            elif comp == '伸縮縫' and joint_mode == 'lower_leak':
                row_entries = [e for e in row_entries if _is_leak_only_entry(e)]
            entries.extend(row_entries)
        if not entries:
            continue
        disp = display_component(comp)
        idx = order_map.get(comp, 900)
        sortable.append((idx, disp, ComponentBlock(
            component=comp,
            display_name=disp,
            id_columns=id_cols,
            entries=entries,
        )))

    return [b for _, _, b in sorted(sortable, key=lambda x: (x[0], x[1]))]


def _build_flat_groups(raw_rows: list[dict], defects_only: bool) -> list[GroupSection]:
    """單跨／不分跨排版：一、上構部分（含 1.1 特殊橋構件）→ 二、下構部分（伸縮縫漏水歸下構）。"""
    upper_rows, special_rows, lower_rows, joint_rows = [], [], [], []
    for r in raw_rows:
        canon = canonical_component(r.get('component', ''))
        if canon == '伸縮縫':
            joint_rows.append(r)
            continue
        grp_key, _ = structure_group(canon)
        if grp_key == 'upper':
            upper_rows.append(r)
        elif grp_key == 'upper_special':
            special_rows.append(r)
        else:
            lower_rows.append(r)

    upper_blocks = _build_blocks_for_rows(upper_rows + joint_rows, _UPPER_COMMON_IDX, defects_only, joint_mode='upper')
    special_blocks = _build_blocks_for_rows(special_rows, _UPPER_SPECIAL_IDX, defects_only, joint_mode='all')
    lower_blocks = _build_blocks_for_rows(lower_rows + joint_rows, _LOWER_IDX, defects_only, joint_mode='lower_leak')

    sections: list[GroupSection] = []
    if upper_blocks:
        sections.append(GroupSection('upper', '一、上構部分', upper_blocks))
    if special_blocks:
        title = '1.1 特殊橋構件（上構）' if upper_blocks else '一、上構部分（特殊橋構件）'
        sections.append(GroupSection('upper_special', title, special_blocks))
    if lower_blocks:
        sections.append(GroupSection('lower', '二、下構部分', lower_blocks))
    return sections


def _build_multi_span_zones(raw_rows: list[dict], defects_only: bool,
                            span_metrics: dict[int, dict[str, str]] | None = None) -> list[ZoneSection]:
    """多跨分跨（現場動線上下構排序）：
    一、上構部分：橋頭側 → 橋尾側 → 整體構件 → 第 1 跨～第 n 跨（上構伸縮縫合併同類，與吊索／拱橋等特殊橋構件依跨置於上構）
    二、下構部分：橋頭側 → 第 1 跨～第 n 跨（含僅漏水／滲水之伸縮縫，旁註長度／淨寬／全寬）→ 橋尾側。"""
    upper_by_zone: dict[str, list[dict]] = {}
    upper_span_joints: list[dict] = []
    upper_span_special: dict[int, list[dict]] = {}
    lower_by_zone: dict[str, list[dict]] = {}
    span_nums: set[int] = set()

    for r in raw_rows:
        canon = canonical_component(r.get('component', ''))
        zkey, _ = classify_row_zone(canon, r.get('columns') or {})
        if zkey.startswith('span_'):
            span_nums.add(int(zkey.split('_')[1]))
        if canon == '伸縮縫':
            if zkey in ('head', 'tail'):
                # 橋頭／橋尾（A1／A2）伸縮縫與各跨相同：漏水／滲水歸下構，其餘留上構
                upper_by_zone.setdefault(zkey, []).append(r)
                lower_by_zone.setdefault(zkey, []).append(r)
            elif zkey.startswith('span_'):
                # 跨別伸縮縫：非漏水／滲水與 E=0 合併列於「第1跨～第n跨（上構）」；僅漏水／滲水放各跨下構
                upper_span_joints.append(r)
                lower_by_zone.setdefault(zkey, []).append(r)
            else:
                upper_by_zone.setdefault(zkey, []).append(r)
                lower_by_zone.setdefault(zkey, []).append(r)
            continue
        grp_key, _ = structure_group(canon)
        if grp_key == 'upper_special' and zkey.startswith('span_'):
            s_num = int(zkey.split('_')[1])
            upper_span_special.setdefault(s_num, []).append(r)
        elif grp_key in ('upper', 'upper_special'):
            upper_by_zone.setdefault(zkey, []).append(r)
        else:
            lower_by_zone.setdefault(zkey, []).append(r)

    ordered_spans = sorted(span_nums)
    overall_order = {
        **_UPPER_OVERALL_IDX,
        **{name: 100 + idx for name, idx in _UPPER_SPECIAL_IDX.items()},
    }

    # ── 一、上構部分 ──
    upper_groups: list[GroupSection] = []
    if upper_by_zone.get('head'):
        blks = _build_blocks_for_rows(upper_by_zone['head'], _UPPER_END_IDX, defects_only, joint_mode='upper')
        if blks:
            upper_groups.append(GroupSection('upper_head', '橋頭側（上構）', blks))
    if upper_by_zone.get('tail'):
        blks = _build_blocks_for_rows(upper_by_zone['tail'], _UPPER_END_IDX, defects_only, joint_mode='upper')
        if blks:
            upper_groups.append(GroupSection('upper_tail', '橋尾側（上構）', blks))
    if upper_by_zone.get('overall'):
        blks = _build_blocks_for_rows(upper_by_zone['overall'], overall_order, defects_only, joint_mode='upper')
        if blks:
            upper_groups.append(GroupSection('upper_overall', '整體構件', blks))
    if upper_span_joints:
        blks = _build_blocks_for_rows(upper_span_joints, _UPPER_SPAN_IDX, defects_only, joint_mode='upper')
        if blks:
            span_range = f'第 1 跨 ～ 第 {ordered_spans[-1]} 跨' if len(ordered_spans) >= 2 else (
                f'第 {ordered_spans[0]} 跨' if ordered_spans else '各跨'
            )
            upper_groups.append(GroupSection('upper_spans_joint', f'{span_range}（上構）', blks))
    for n in ordered_spans:
        if not upper_span_special.get(n):
            continue
        blks = _build_blocks_for_rows(upper_span_special[n], _UPPER_SPECIAL_IDX, defects_only, joint_mode='all')
        if blks:
            m_txt = _format_span_metrics_text(n, span_metrics)
            title = f'第 {n} 跨（上構）' + (f'（{m_txt}）' if m_txt else '')
            upper_groups.append(GroupSection(f'upper_span_{n}', title, blks))

    # ── 二、下構部分 ──
    lower_groups: list[GroupSection] = []
    if lower_by_zone.get('head'):
        blks = _build_blocks_for_rows(lower_by_zone['head'], _LOWER_END_IDX, defects_only, joint_mode='lower_leak')
        if blks:
            lower_groups.append(GroupSection('lower_head', '橋頭側（下構）', blks))
    for n in ordered_spans:
        skey = f'span_{n}'
        if not lower_by_zone.get(skey):
            continue
        blks = _build_blocks_for_rows(lower_by_zone[skey], _LOWER_SPAN_IDX, defects_only, joint_mode='lower_leak')
        if blks:
            m_txt = _format_span_metrics_text(n, span_metrics)
            title = f'第 {n} 跨' + (f'（{m_txt}）' if m_txt else '')
            lower_groups.append(GroupSection(f'lower_span_{n}', title, blks))
    if lower_by_zone.get('tail'):
        blks = _build_blocks_for_rows(lower_by_zone['tail'], _LOWER_END_IDX, defects_only, joint_mode='lower_leak')
        if blks:
            lower_groups.append(GroupSection('lower_tail', '橋尾側（下構）', blks))
    if lower_by_zone.get('overall'):
        blks = _build_blocks_for_rows(lower_by_zone['overall'], _LOWER_IDX, defects_only, joint_mode='lower_leak')
        if blks:
            lower_groups.append(GroupSection('lower_overall', '其他下構構件', blks))

    zones: list[ZoneSection] = []
    if upper_groups:
        zones.append(ZoneSection(key='upper_all', title='一、上構部分', groups=upper_groups))
    if lower_groups:
        zones.append(ZoneSection(key='lower_all', title='二、下構部分', groups=lower_groups))
    return zones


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
    span_metrics = _extract_span_metrics(basic, header)
    raw_rows = list(scan.get('rows') or [])

    zones: list[ZoneSection] = []
    if mode == 'span' and is_multi:
        zones = _build_multi_span_zones(raw_rows, defects_only=defects_only, span_metrics=span_metrics)
    else:
        groups = _build_flat_groups(raw_rows, defects_only=defects_only)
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

