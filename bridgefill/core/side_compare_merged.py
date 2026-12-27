"""並排檢核 B「合併差異表」：每個缺失一列，直接寫出改了什麼（原值 → 新值）。只供畫面檢視，匯出仍用左右雙表。"""
from __future__ import annotations

from .side_compare import AlignedCompareRow, SideCompareModel
from .side_compare_html import LEGEND_COLORS, _esc, photo_href, visible_sections

FIELDS = (('deterioration', '劣化類型'), ('method', '工法'), ('amount', '數量'), ('unit', '單位'), ('remark', '備註'))
# 結果文字與顏色（沿用圖例的五種色塊）
RESULTS = {'added': ('新增', 'cell'), 'changed': ('變動', 'cell'), 'repaired': ('已維修', 'ok'), 'gone': ('已消失', 'ok'),
           'removed': ('前期獨有', 'old')}
KINDS = {'defect': '缺失', 'good': '良好', 'unable': '無法檢測', 'uninspected': '未檢測'}


def _deru(row) -> str:
    return f'{row.d or "_"}{row.e or "_"}{row.r or "_"}{row.u or "_"}'


def result_of(ar: AlignedCompareRow) -> tuple[str, str]:
    """（結果文字, 圖例色塊名稱）；沒有變動時色塊名稱為空白。"""
    for row in (ar.right, ar.left):
        if row is not None and row.diff_status in RESULTS:
            return RESULTS[row.diff_status]
    if ar.left is None:
        return '新增', 'cell'
    if ar.right is None:
        return '前期獨有', 'old'
    return ('狀態變動', 'cell') if ar.has_diff else ('相同', '')


def changes_of(ar: AlignedCompareRow) -> list[tuple[str, str, str]]:
    """這一列要顯示的項目：（名稱, 前期值, 本期值）。兩期都有時只列不同的欄位；只有一期時列出那一期的內容。"""
    left, right = ar.left, ar.right
    if left is None or right is None or right.diff_status == 'added':
        row = right or left
        found = [(name, getattr(row, key)) for key, name in FIELDS if getattr(row, key)]
        return [(name, '' if row is right else value, value if row is right else '') for name, value in found]
    result = [(name, getattr(left, key), getattr(right, key)) for key, name in FIELDS
              if key in left.diff_fields | right.diff_fields]
    if left.row_kind != right.row_kind:
        result.insert(0, ('狀態', KINDS.get(left.row_kind, ''), KINDS.get(right.row_kind, '')))
    return result


def render_merged_html(model: SideCompareModel, *, only_diff=False, show_good_unable=True, highlight_diff=True,
                       search='', dark=False) -> str:
    c = (dict(bg='#11161d', surface='#18202b', text='#e6edf5', muted='#94a3b8', border='#334155', head='#222d3d',
              comp='#1e2f47', comp_fg='#93c5fd', link='#7dd3fc') if dark else
         dict(bg='#f4f6f9', surface='#ffffff', text='#1e293b', muted='#5b6b80', border='#cbd5e1', head='#eef2f6',
              comp='#e2ecf7', comp_fg='#0f2c4c', link='#005fb8'))
    cell = f'border:1px solid {c["border"]}; background:{c["surface"]};'

    def paint(text, kind):
        if not (kind and highlight_diff):
            return text
        bg, fg = LEGEND_COLORS[kind][1 if dark else 0]
        return f'<span style="background:{bg}; color:{fg}; font-weight:bold;">&nbsp;{text}&nbsp;</span>'

    def change(name, old, new, single):
        label = f'<span style="color:{c["muted"]};">{name}：</span>'
        if single:
            return label + _esc(new or old)
        return (f'{label}<span style="color:{c["muted"]}; text-decoration:line-through;">{_esc(old) or "（空白）"}</span>'
                f' → {paint(_esc(new) or "（空白）", "cell")}')

    def deru(ar):
        if ar.left is None or ar.right is None:
            return _deru(ar.right or ar.left)
        before, after = _deru(ar.left), _deru(ar.right)
        if before == after:
            return after
        step = ar.right.u_delta
        return (f'<span style="color:{c["muted"]};">{before}</span> → '
                + paint(after + (' ▲' if step > 0 else ' ▼' if step < 0 else ''), 'up' if step > 0 else 'down' if step < 0 else 'cell'))

    def content(ar):
        single = ar.left is None or ar.right is None
        lines = [change(*item, single) for item in changes_of(ar)]
        row = ar.right or ar.left
        if not single and not any(name == '備註' for name, *_ in changes_of(ar)) and row.remark:
            lines.append(f'<span style="color:{c["muted"]};">備註：{_esc(row.remark)}</span>')      # 沒改的備註也列出，才知道是哪一筆
        if single:                                        # 新增／已維修：資料接成一行，備註另起一行
            notes = [x for x, item in zip(lines, changes_of(ar)) if item[0] == '備註']
            rest = [x for x in lines if x not in notes]
            lines = ['　'.join(rest)] * bool(rest) + notes
        return '<br>'.join(lines) or f'<span style="color:{c["muted"]};">{KINDS.get(row.row_kind, "—")}</span>'

    def photos(ar, name):
        links = [f'<a href="{_esc(photo_href(side, ar.left, ar.right, name))}" style="color:{c["link"]}; '
                 f'text-decoration:none;">[{text}照片]</a>'
                 for side, row, text in (('prior', ar.left, '前期'), ('current', ar.right, '本期')) if row is not None and row.damage_url]
        return '<br>'.join(links) or f'<span style="color:{c["muted"]};">—</span>'

    blocks = []
    for idx, sec, rows in visible_sections(model, only_diff, show_good_unable, search):
        if only_diff:
            rows = [ar for ar in rows if ar.has_diff]
        badge, kind = sec.badge_text()
        head = ''.join(f'<th width="{w}" style="border:1px solid {c["border"]}; background:{c["head"]}; text-align:{a};">{t}</th>'
                       for t, w, a in (('位置', '11%', 'center'), ('結果', '9%', 'center'), ('DERU', '15%', 'center'),
                                       ('改變了什麼（原值 → 新值）', '55%', 'left'), ('照片', '10%', 'center')))
        lines = [f'<a name="comp-{idx}"></a><table width="100%" cellspacing="0" cellpadding="5">'
                 f'<tr><th colspan="5" align="left" style="border:1px solid {c["border"]}; background:{c["comp"]}; '
                 f'color:{c["comp_fg"]}; font-size:10pt;">{_esc(sec.display_name)}'
                 f'　<span style="font-size:8.5pt; font-weight:normal;">{_esc(badge)}</span></th></tr><tr>{head}</tr>']
        for ar in rows:
            text, color = result_of(ar)
            where = f'<b>{_esc(ar.position)}</b>' if ar.is_defect else _esc(ar.position)
            shown = paint(text, color) if color else f'<span style="color:{c["muted"]};">{text}</span>'
            lines.append(f'<tr><td align="center" style="{cell}">{where}</td><td align="center" style="{cell}">{shown}</td>'
                         f'<td align="center" style="{cell}">{deru(ar)}</td><td style="{cell}">{content(ar)}</td>'
                         f'<td align="center" style="{cell}">{photos(ar, sec.display_name)}</td></tr>')
        if not rows:
            lines.append(f'<tr><td colspan="5" align="center" style="{cell} color:{c["muted"]};">（無符合條件資料）</td></tr>')
        blocks.append(''.join(lines) + '</table><br>')
    if not blocks:
        blocks.append(f'<div style="text-align:center; padding:28px; color:{c["muted"]}; font-size:10.5pt;">沒有符合目前篩選條件的構件資料。</div>')
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>body {{ margin:8px; background:{c["bg"]}; color:{c["text"]}; '
            f'font-family:"Microsoft JhengHei","Noto Sans TC",sans-serif; font-size:9.3pt; }} td, th {{ vertical-align:middle; }}</style></head>'
            f'<body><p><b>前期 {_esc(model.prior_date)} → 本期 {_esc(model.current_date)}</b></p>{"".join(blocks)}</body></html>')
