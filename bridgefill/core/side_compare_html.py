"""前後期並排檢核表 HTML 輸出（搜尋篩選、差異標示、淺色／深色主題）。

（由 side_compare.py 拆出。）
"""
from __future__ import annotations

import html
from urllib.parse import quote
from .side_compare import AlignedCompareRow, CompareRow, SideCompareModel


def _esc(text: str) -> str:
    return html.escape(str(text or ''))


def _row_matches_search(row: CompareRow | None, q: str) -> bool:
    if not q:
        return True
    if row is None:
        return False
    hay = ' '.join((row.position, row.deterioration, row.method, row.amount, row.unit, row.remark)).casefold()
    return q in hay


def _aligned_matches_search(ar: AlignedCompareRow, q: str) -> bool:
    if not q:
        return True
    return _row_matches_search(ar.left, q) or _row_matches_search(ar.right, q)


LEGEND = (('變', '新增／變動', 'cell'), ('▲', 'U 值上升', 'up'), ('▼', 'U 值下降', 'down'), ('✔', '已維修／已消失', 'ok'), ('前', '前期獨有', 'old'))
LEGEND_COLORS = {'cell': (('#fef08a', '#713f12'), ('#453110', '#fde68a')), 'up': (('#fecaca', '#991b1b'), ('#5c1f24', '#fecaca')),
                 'down': (('#dbeafe', '#1e40af'), ('#163554', '#bae6fd')), 'ok': (('#dcfce7', '#166534'), ('#173624', '#86efac')),
                 'old': (('#ffedd5', '#9a3412'), ('#432018', '#fdba74'))}


def legend_html(dark=False, note=''):
    """圖例：與表格相同底色的小色塊＋說明（畫面與匯出報表共用）。"""
    chips = []
    for mark, text, kind in LEGEND:
        bg, fg = LEGEND_COLORS[kind][1 if dark else 0]
        chips.append(f'<span style="background:{bg}; color:{fg}; font-weight:bold;">&nbsp;{mark}&nbsp;</span>&nbsp;{text}')
    return '圖例：' + '&nbsp;&nbsp;&nbsp;'.join(chips) + (f'&nbsp;&nbsp;&nbsp;（{note}）' if note else '')


def photo_href(side: str, prior_row: CompareRow | None, curr_row: CompareRow | None, section_name: str) -> str:
    p_url = prior_row.damage_url if prior_row else ''
    c_url = curr_row.damage_url if curr_row else ''
    ref = curr_row if side == 'current' else prior_row
    title = f'{section_name} {ref.position} {ref.remark[:24]}'.strip() if ref else section_name
    return (
        f'photo://{side}'
        f'?p={quote(p_url, safe="")}'
        f'&c={quote(c_url, safe="")}'
        f'&t={quote(title, safe="")}'
    )


def visible_sections(model: SideCompareModel, only_diff: bool, show_good_unable: bool, search: str):
    """依畫面上的勾選與搜尋字，逐一回傳（構件序號, 構件, 要顯示的列）；A、B 兩種檢視共用。"""
    q = str(search or '').strip().casefold()
    for idx, sec in enumerate(model.sections):
        if only_diff and not sec.has_diff:
            continue
        if not show_good_unable and not sec.has_any_defect and not sec.has_diff:
            continue
        visible_rows = [
            ar for ar in sec.aligned_rows
            if (show_good_unable or ar.is_defect or (ar.left and ar.left.row_kind == 'uninspected') or (ar.right and ar.right.row_kind == 'uninspected'))
        ]
        if q:
            comp_hit = q in sec.display_name.casefold()
            if not comp_hit:
                visible_rows = [ar for ar in visible_rows if _aligned_matches_search(ar, q)]
            if not comp_hit and not visible_rows:
                continue
        yield idx, sec, visible_rows


def render_side_compare_html(
    model: SideCompareModel,
    *,
    only_diff: bool = False,
    show_good_unable: bool = True,
    highlight_diff: bool = True,
    search: str = '',
    dark: bool = False,
    with_photo_links: bool = True,
) -> str:
    """產出前期（左）與本期（右）1 對 1 水平切齊的並排比對檢核 HTML。"""
    if dark:
        bg = '#11161d'
        surface = '#18202b'
        text = '#e6edf5'
        muted = '#94a3b8'
        border = '#334155'
        th_bg = '#222d3d'
        comp_bg = '#1e2f47'
        comp_fg = '#93c5fd'
        prior_hdr_bg = '#3b2b12'
        prior_hdr_fg = '#fbbf24'
        curr_hdr_bg = '#172c47'
        curr_hdr_fg = '#7dd3fc'
        added_bg = '#3f3412'
        repaired_bg = '#173624'
        removed_bg = '#432018'
        cell_diff_bg = '#453110'
        cell_diff_fg = '#fde68a'
        u_up_bg = '#5c1f24'
        u_up_fg = '#fecaca'
        u_dn_bg = '#163554'
        u_dn_fg = '#bae6fd'
        good_fg = '#94a3b8'
        placeholder_bg = '#141c26'
        placeholder_fg = '#7b8aa0'
        link_fg = '#7dd3fc'
    else:
        bg = '#f4f6f9'
        surface = '#ffffff'
        text = '#1e293b'
        muted = '#64748b'
        border = '#94a3b8'
        th_bg = '#eef2f6'
        comp_bg = '#e2ecf7'
        comp_fg = '#0f2c4c'
        prior_hdr_bg = '#fef3c7'
        prior_hdr_fg = '#92400e'
        curr_hdr_bg = '#e0f2fe'
        curr_hdr_fg = '#075985'
        added_bg = '#fff9c4'
        repaired_bg = '#dcfce7'
        removed_bg = '#ffedd5'
        cell_diff_bg = '#fef08a'
        cell_diff_fg = '#713f12'
        u_up_bg = '#fecaca'
        u_up_fg = '#991b1b'
        u_dn_bg = '#dbeafe'
        u_dn_fg = '#1e40af'
        good_fg = '#475569'
        placeholder_bg = '#f8fafc'
        placeholder_fg = '#64748b'
        link_fg = '#005fb8'

    cell_bd = f'border:1px solid {border};'
    gap_td = f'<td style="border:none; background:{bg}; padding:0;" width="1.6%"></td>'

    def _render_cells(
        r: CompareRow | None,
        other: CompareRow | None,
        side: str,
        section_name: str,
    ) -> str:
        if r is None:
            # 補空白佔位格（前期無缺失／本期無缺失），讓左右格子數量與高度完全一致
            pos_txt = other.position if other is not None else ''
            if side == 'prior':
                note = '前期無缺失'
            else:
                st = other.diff_status if other is not None else ''
                if st == 'repaired':
                    note = '本期無缺失（已維修）'
                elif st == 'gone':
                    note = '本期無缺失（已消失）'
                else:
                    note = '本期無缺失（疑似漏建）'
            return (
                f'<td style="{cell_bd} text-align:center; background:{placeholder_bg}; color:{placeholder_fg};">{_esc(pos_txt)}</td>'
                f'<td colspan="9" style="{cell_bd} text-align:center; background:{placeholder_bg}; color:{placeholder_fg}; font-style:italic;">'
                f'— {note} —</td>'
            )

        row_bg = ''
        tag = ''
        if highlight_diff:
            if r.diff_status == 'added':
                row_bg = f'background:{added_bg};'
                tag = '<b>[新增]</b> '
            elif r.diff_status == 'repaired':
                row_bg = f'background:{repaired_bg};'
                tag = '<b>[已維修]</b> '
            elif r.diff_status == 'gone':
                row_bg = f'background:{repaired_bg};'
                tag = '<b>[已消失]</b> '
            elif r.diff_status == 'removed':
                row_bg = f'background:{removed_bg};'
                tag = '<b>[前期獨有]</b> '
        base_fg = f'color:{good_fg};' if not r.is_defect else ''

        def _cell_style(field_name: str, align: str = 'left') -> str:
            st = [cell_bd, f'text-align:{align};']
            if highlight_diff and field_name in r.diff_fields and r.diff_status == 'changed':
                if field_name == 'u' and r.u_delta > 0:
                    st.append(f'background:{u_up_bg}; color:{u_up_fg}; font-weight:bold;')
                elif field_name == 'u' and r.u_delta < 0:
                    st.append(f'background:{u_dn_bg}; color:{u_dn_fg}; font-weight:bold;')
                else:
                    st.append(f'background:{cell_diff_bg}; color:{cell_diff_fg}; font-weight:bold;')
            elif row_bg:
                st.append(row_bg)
            else:
                st.append(f'background:{surface};')
            if base_fg and 'color:' not in ''.join(st):
                st.append(base_fg)
            return ' '.join(st)

        photo_html = ''
        if with_photo_links and r.damage_url:
            p_row = r if side == 'prior' else other
            c_row = r if side == 'current' else other
            href = photo_href(side, p_row, c_row, section_name)
            photo_html = f' <a href="{html.escape(href, quote=True)}" style="color:{link_fg}; text-decoration:none;">[照片]</a>'

        arrow = ''
        if highlight_diff and r.diff_status == 'changed' and 'u' in r.diff_fields and r.u_delta:
            arrow = '<br>▲' if r.u_delta > 0 else '<br>▼'
        pos_txt = f'<b>{_esc(r.position)}</b>' if r.is_defect else _esc(r.position)      # 良好／無法檢測列不加粗，缺失較醒目
        pos_bg = row_bg or f'background:{surface};'
        return (
            f'<td style="{cell_bd} text-align:center; {pos_bg} {base_fg}">{pos_txt}</td>'
            f'<td style="{_cell_style("d", "center")}">{_esc(r.d)}</td>'
            f'<td style="{_cell_style("e", "center")}">{_esc(r.e)}</td>'
            f'<td style="{_cell_style("r", "center")}">{_esc(r.r)}</td>'
            f'<td style="{_cell_style("u", "center")}">{_esc(r.u)}{arrow}</td>'
            f'<td style="{_cell_style("deterioration", "center")}">{_esc(r.deterioration)}</td>'
            f'<td style="{_cell_style("method", "left")}">{_esc(r.method)}</td>'
            f'<td style="{_cell_style("amount", "center")}">{_esc(r.amount)}</td>'
            f'<td style="{_cell_style("unit", "center")}">{_esc(r.unit)}</td>'
            f'<td style="{_cell_style("remark", "left")}">{tag}{_esc(r.remark)}{photo_html}</td>'
        )

    blocks: list[str] = []
    th_col_st = f'{cell_bd} background:{th_bg}; color:{text}; font-weight:bold; text-align:center; font-size:8.6pt;'
    th_lbl_st = f'{cell_bd} background:{comp_bg}; color:{comp_fg}; font-weight:bold; text-align:center;'
    th_name_st = f'{cell_bd} background:{comp_bg}; color:{comp_fg}; font-weight:bold; font-size:9.8pt; text-align:left; padding-left:8px;'

    for idx, sec, visible_rows in visible_sections(model, only_diff, show_good_unable, search):
        is_water = sec.component == '河道'
        pos_head = '河川名稱' if is_water else '位置'
        badge_txt, badge_kind = sec.badge_text()
        b_colors = {
            'same': ('#166534' if not dark else '#86efac', '#dcfce7' if not dark else '#173624'),
            'changed': ('#9a3412' if not dark else '#fdba74', '#ffedd5' if not dark else '#432018'),
            'added': ('#854d0e' if not dark else '#fde047', '#fef9c3' if not dark else '#3f3412'),
            'removed': ('#1e40af' if not dark else '#93c5fd', '#dbeafe' if not dark else '#172c47'),
        }[badge_kind]
        badge_html = (
            f' <span style="font-size:8.5pt; padding:1px 6px; border-radius:4px; '
            f'background:{b_colors[1]}; color:{b_colors[0]}; font-weight:normal;">{_esc(badge_txt)}</span>'
        )

        cols_hdr = (
            f'<th style="{th_col_st}" width="6.8%">{pos_head}</th>'
            f'<th style="{th_col_st}" width="1.9%">D</th><th style="{th_col_st}" width="1.9%">E</th>'
            f'<th style="{th_col_st}" width="1.9%">R</th><th style="{th_col_st}" width="1.9%">U</th>'
            f'<th style="{th_col_st}" width="6.9%">劣化類型</th>'
            f'<th style="{th_col_st}" width="9.3%">維修工法</th>'
            f'<th style="{th_col_st}" width="3.0%">數量</th>'
            f'<th style="{th_col_st}" width="3.4%">單位</th>'
            f'<th style="{th_col_st}" width="12.2%">備註</th>'
        )
        tbl = [
            f'<a name="comp-{idx}"></a>',
            '<table class="pair-tbl" width="100%" cellspacing="0" cellpadding="4">',
            f'<tr>'
            f'<th style="{th_lbl_st}">檢測項目</th>'
            f'<th style="{th_name_st}" colspan="9" align="left">{_esc(sec.display_name)}</th>'
            f'{gap_td}'
            f'<th style="{th_lbl_st}">檢測項目</th>'
            f'<th style="{th_name_st}" colspan="9" align="left">{_esc(sec.display_name)}{badge_html}</th>'
            f'</tr>',
            f'<tr>{cols_hdr}{gap_td}{cols_hdr}</tr>',
        ]
        if not visible_rows:
            empty_td = f'<td colspan="10" align="center" style="{cell_bd} background:{surface}; color:{muted}; padding:8px;">（無符合條件資料）</td>'
            tbl.append(f'<tr>{empty_td}{gap_td}{empty_td}</tr>')
        else:
            for ar in visible_rows:
                left_cells = _render_cells(ar.left, ar.right, 'prior', sec.display_name)
                right_cells = _render_cells(ar.right, ar.left, 'current', sec.display_name)
                tbl.append(f'<tr>{left_cells}{gap_td}{right_cells}</tr>')
        tbl.append('</table>')
        blocks.append('\n'.join(tbl))

    if not blocks:
        blocks.append(
            f'<div style="text-align:center; padding:28px; color:{muted}; font-size:10.5pt;">'
            f'沒有符合目前篩選條件的構件資料。</div>'
        )

    css = f"""
    body {{
        margin: 8px; background: {bg}; color: {text};
        font-family: "Microsoft JhengHei", "Noto Sans TC", sans-serif; font-size: 9pt;
    }}
    table.top-hdr {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; }}
    table.pair-tbl {{
        width: 100%; border-collapse: collapse;
        margin-bottom: 12px;
    }}
    table.pair-tbl th, table.pair-tbl td {{
        padding: 4px 5px; vertical-align: middle;
        word-break: break-all;
    }}
    .side-banner-prior {{
        background: {prior_hdr_bg}; color: {prior_hdr_fg}; font-weight: bold; font-size: 10pt;
        padding: 6px 10px; border: 1px solid {border}; text-align: center;
    }}
    .side-banner-curr {{
        background: {curr_hdr_bg}; color: {curr_hdr_fg}; font-weight: bold; font-size: 10pt;
        padding: 6px 10px; border: 1px solid {border}; text-align: center;
    }}
    @media print {{
        body {{ background: #ffffff; color: #000000; font-size: 8pt; }}
        table.pair-tbl {{ page-break-inside: avoid; }}
    }}
    """

    top_header = (
        f'<table class="top-hdr" width="100%" cellspacing="0" cellpadding="0"><tr>'
        f'<td width="49.2%"><div class="side-banner-prior">前期檢測紀錄（{_esc(model.prior_date)}）— 缺失 {model.stats.get("prior_defects", 0)} 筆</div></td>'
        f'<td width="1.6%"></td>'
        f'<td width="49.2%"><div class="side-banner-curr">本期填寫成果（{_esc(model.current_date)}）— 缺失 {model.stats.get("current_defects", 0)} 筆</div></td>'
        f'</tr></table>'
    )

    legend = '' if with_photo_links or not highlight_diff else f'<p>{legend_html(dark)}</p>'      # 匯出報表：圖例寫進檔案
    return (
        f'<!DOCTYPE html><html><head><meta charset="utf-8">'
        f'<title>{_esc(model.bridge)} 前後期並排比對檢核</title>'
        f'<style>{css}</style></head><body>'
        f'{legend}{top_header}'
        f'{"".join(blocks)}'
        f'</body></html>'
    )
