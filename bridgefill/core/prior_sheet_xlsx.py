"""前期資料 Excel 輸出（export_prior_xlsx）。

（由 prior_sheet_docx.py 拆出；舊的 from .prior_sheet_docx import … 寫法照常可用。）
"""
from __future__ import annotations

from pathlib import Path
from .prior_sheet import PriorSheetPlan
from .prior_sheet_docx import (  # noqa: F401（原模組的共用函式與常數）
    _FONT_NAME,
)


def export_prior_xlsx(plans: PriorSheetPlan | list[PriorSheetPlan], path: str | Path,
                      include_check_col: bool = False) -> Path:
    """輸出純黑白標題加粗版前期資料 Excel（.xlsx），多座橋各占一個工作表（方便平板篩選與離線彙整）。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    plan_list = [plans] if isinstance(plans, PriorSheetPlan) else list(plans)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style='thin', color='000000')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    f_title = Font(name=_FONT_NAME, size=13, bold=True, color='000000')
    f_head = Font(name=_FONT_NAME, size=9.5, bold=True, color='000000')
    f_body = Font(name=_FONT_NAME, size=9, bold=False, color='000000')
    f_sub = Font(name=_FONT_NAME, size=10.5, bold=True, color='000000')
    used_names: set[str] = set()

    for idx, plan in enumerate(plan_list, 1):
        raw_name = ''.join('_' if c in '\\/*?:[]' else c for c in (plan.bridge_name or f'橋梁{idx}'))[:28] or f'橋梁{idx}'
        sname = raw_name
        n = 2
        while sname in used_names:
            sname = f'{raw_name[:25]}_{n}'
            n += 1
        used_names.add(sname)
        ws = wb.create_sheet(title=sname)
        ws.views.sheetView[0].showGridLines = True

        mode_tag = '分跨' if plan.mode == 'span' else '不分跨'
        span_tag = f'多跨・{plan.span_count} 跨' if plan.is_multi_span else '單跨'
        max_cols = 9 if include_check_col else 8

        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_cols)
        c1 = ws.cell(1, 1, f'橋梁定期檢測前期資料表（{mode_tag}）— {plan.bridge_name}（前期日期：{plan.prior_date or "未記錄"}｜{span_tag}｜缺失 {plan.total_defects} 筆）')
        c1.font = f_title
        c1.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.row_dimensions[1].height = 24

        row_i = 2
        h = plan.header
        meta_rows = [
            ('橋梁名稱', h.get('橋梁名稱', ''), '二代系統ID', h.get('二代系統ID', ''), '橋梁編號', h.get('橋梁編號', '')),
            ('所在位置', f"{h.get('所在縣市', '')}{h.get('所在鄉區', '')}", '總長／淨寬', f"{h.get('橋梁總長', '')}／{h.get('橋梁淨寬', '')}", '路線／等級', f"{h.get('路線', '')}（{h.get('道路等級', '')}）"),
            ('下橋路徑', h.get('下橋路徑', '') or '—', '輔助設備', h.get('輔助設備', '') or '—', '單位主管', h.get('單位主管', '')),
        ]
        for k1, v1, k2, v2, k3, v3 in meta_rows:
            vals = [k1, v1, k2, v2, k3, v3]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(row_i, ci, val)
                cell.font = f_head if ci in (1, 3, 5) else f_body
                cell.border = border
                cell.alignment = Alignment(horizontal='center' if ci in (1, 3, 5) else 'left', vertical='center', wrap_text=True)
            row_i += 1
        row_i += 1

        headers = ['區段', '分類', '構件', '位置／編號', 'D E R U', '劣化項目', '備註／損壞說明', '維修']
        if include_check_col:
            headers.append('現場核對')
        for ci, title in enumerate(headers, 1):
            cell = ws.cell(row_i, ci, title)
            cell.font = f_head
            cell.border = border
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        ws.row_dimensions[row_i].height = 20
        row_i += 1

        for zone in plan.zones:
            ztitle = zone.title or '全橋'
            for grp in zone.groups:
                for block in grp.blocks:
                    for entry in block.entries:
                        id_str = ' / '.join(
                            f'{c}:{entry.columns.get(c, "")}' for c in block.id_columns if entry.columns.get(c)
                        )
                        deru_str = ' '.join(v or '_' for v in (entry.d, entry.e, entry.r, entry.u))
                        rep_str = entry.repair_status or ('未修／□' if entry.is_defect else '')
                        row_vals = [ztitle, grp.title, block.display_name, id_str or '—', deru_str, entry.deterioration or '—', entry.remark or '', rep_str]
                        if include_check_col:
                            row_vals.append('□維持 □異動')
                        for ci, val in enumerate(row_vals, 1):
                            cell = ws.cell(row_i, ci, val)
                            cell.font = f_body
                            cell.border = border
                            cell.alignment = Alignment(horizontal='center' if ci in (5, 8, 9) else 'left', vertical='center', wrap_text=True)
                        row_i += 1

        widths = [12, 16, 16, 18, 12, 22, 40, 11, 14]
        for ci, w in enumerate(widths[:max_cols], 1):
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.freeze_panes = 'A6'

    wb.save(str(out))
    return out

