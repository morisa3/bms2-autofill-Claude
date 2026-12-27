"""工作進度儀表板：總體統計與月份統計兩個主視圖的繪製。

（由 progress_dashboard_render.py 拆出；_DashboardRenderMixin 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QTableWidgetItem, QWidget
from ..core.progress_tracker import DashboardMetrics
from . import theme
from .progress_widgets import GAP_ROLE, SmoothBar, TownRow, _SpanBarCell


class _DashboardViewsMixin:
    def _render_towns(self, sheets: list[dict], month: str):
        """左邊的各鄉鎮：單月明細時座數是當月，兩條進度是截至月底的累計。"""
        for row in self.town_rows():
            self.town_list.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.towns_title.setText(f'各鄉鎮（{month}）' if month else '各鄉鎮')
        cum = 'cum_' if month else ''
        for s in sheets:
            total, name = int(s.get('active_total') or 0), str(s.get('sheet') or '')
            done, filled = int(s.get(cum + 'inspected') or 0), int(s.get(cum + 'filled') or 0)
            text = f'檢測 {s.get("inspected", 0)}／填寫 {s.get("filled", 0)}／共 {total}'
            tip = (f'{name}\n' + (f'截至 {month} 底累計檢測 {done} 座、填寫 {filled} 座\n' if month else '')
                   + f'檢測 {s.get("inspected_spans", 0)}／{s.get("total_spans", 0)} 孔｜已檢測還沒填寫 {s.get("backlog", 0)} 座'
                   + '\n點一下只看這個鄉鎮')
            row = TownRow(name, text, done / total * 100 if total else 0, filled / total * 100 if total else 0, tip)
            row.setChecked(name == self._sheet_filter)
            row.clicked.connect(lambda _on=False, n=name: self._on_town_row(n))
            self.town_list.insertWidget(self.town_list.count() - 1, row)

    def _town_columns(self, stretch, widths):
        """鄉鎮表欄寬：進度條欄吃掉剩餘寬度，固定欄用給定寬度，其餘依內容。"""
        head = self.town_table.horizontalHeader()
        self.town_table.bar_columns = stretch
        for col in range(self.town_table.columnCount()):
            fixed = col in stretch or col in widths
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed if fixed else QHeaderView.ResizeMode.ResizeToContents)
            if col in widths:
                self.town_table.setColumnWidth(col, widths[col])

    def _town_bar(self, row, col, pct, tone, tooltip):
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(6, 2, 8, 2)
        bar = SmoothBar(pct, tone=tone, show_pct=True, parent=host)
        bar.setToolTip(tooltip)
        lay.addWidget(bar)
        self.town_table.setCellWidget(row, col, host)

    def _render_overall_view(self, metrics: DashboardMetrics):
        dark = theme.is_dark()
        denom = metrics.active_total or metrics.total
        insp_pct = min(100.0, (metrics.inspected_bridges / denom * 100.0) if denom else 0.0)
        fill_pct = min(100.0, (metrics.filled_bridges / denom * 100.0) if denom else 0.0)
        span_pct = min(100.0, (metrics.inspected_spans / metrics.total_spans * 100.0) if metrics.total_spans else 0.0)

        self.kpi_insp_big.setText(f'{insp_pct:.1f}%')
        self.kpi_insp_bar.set_pct(insp_pct, f'外業檢測：{metrics.inspected_bridges} / {denom} 座（{insp_pct:.1f}%）')
        self.kpi_insp_sub.setText(f'外業檢測　{metrics.inspected_bridges} / {denom} 座')
        self.kpi_fill_big.setText(f'{fill_pct:.1f}%')
        self.kpi_fill_bar.set_pct(fill_pct, f'系統填寫：{metrics.filled_bridges} / {denom} 座（{fill_pct:.1f}%）')
        self.kpi_fill_sub.setText(f'系統填寫　{metrics.filled_bridges} / {denom} 座')
        period = (f'期間 {metrics.first_inspect_date[5:]}～{metrics.last_inspect_date[5:]}' if metrics.first_inspect_date
                  else '尚未掃描檢測日期')
        self.kpi_foot.setText(f'{metrics.inspected_spans}／{metrics.total_spans} 孔｜{period}｜路徑 {metrics.with_path}｜免檢 {metrics.exempt}'
                              + (f'｜缺 ID {metrics.missing_id_count} 座' if metrics.missing_id_count else ''))
        self.kpi_foot.setToolTip(f'橋孔 {span_pct:.1f}%｜程式填寫 {metrics.filled_program} 座、手動填寫 {metrics.filled_manual} 座'
                                 f'｜已填下橋路徑 {metrics.with_path} 座｜免檢或異動 {metrics.exempt} 座')
        self._render_eta_card(metrics)
        self._render_towns(metrics.by_sheet or [], '')

        # 各鄉鎮明細表
        self.town_table.setRowCount(0)
        self.town_table.setColumnCount(8)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '外業檢測進度', '檢測(座/孔)',
            '系統填寫進度', '填寫(座)', '落差', '免檢', '路徑',
        ])
        self._town_columns((1, 3), {5: 68, 6: 44, 7: 58})

        by_sheet = metrics.by_sheet or []
        if by_sheet:
            self.town_empty_lbl.hide()
            self.town_table.show()
            rows_data = list(by_sheet) + [{
                'sheet': '【全案合計】',
                'active_total': metrics.active_total,
                'total': metrics.total,
                'exempt': metrics.exempt,
                'inspected': metrics.inspected_bridges,
                'inspected_spans': metrics.inspected_spans,
                'total_spans': metrics.total_spans,
                'filled': metrics.filled_bridges,
                'filled_program': metrics.filled_program,
                'filled_manual': metrics.filled_manual,
                'backlog': metrics.backlog_bridges,
                'with_path': metrics.with_path,
                '_is_total': True,
            }]
            self.town_table.setRowCount(len(rows_data))
            bold_font = QFont()
            bold_font.setBold(True)
            total_bg = QColor('#1e293b' if dark else '#eef2ff')

            for r_i, s in enumerate(rows_data):
                is_tot = bool(s.get('_is_total'))
                s_denom = int(s.get('active_total') or s.get('total') or 0)
                s_insp = int(s.get('inspected', 0))
                s_isp = int(s.get('inspected_spans', 0))
                s_tsp = int(s.get('total_spans', 0))
                s_fill = int(s.get('filled', 0))
                s_prog = int(s.get('filled_program', 0))
                s_man = int(s.get('filled_manual', 0))
                s_gap = int(s.get('backlog', 0))
                s_ex = int(s.get('exempt', 0))
                s_path = int(s.get('with_path', 0))

                sp_insp = min(100.0, (s_insp / s_denom * 100.0) if s_denom else 0.0)
                sp_fill = min(100.0, (s_fill / s_denom * 100.0) if s_denom else 0.0)

                it_name = QTableWidgetItem(str(s.get('sheet') or ''))
                it_name.setFont(bold_font)
                if is_tot:
                    it_name.setBackground(total_bg)
                self.town_table.setItem(r_i, 0, it_name)

                self._town_bar(r_i, 1, sp_insp, 'blue',
                               f'{s.get("sheet")} 外業檢測：{s_insp}/{s_denom} 座（{s_isp}/{s_tsp} 孔，{sp_insp:.1f}%）')
                self._town_bar(r_i, 3, sp_fill, 'status',
                               f'{s.get("sheet")} 系統填寫：{s_fill}/{s_denom} 座（程式 {s_prog}＋手動填寫 {s_man}，{sp_fill:.1f}%）')

                fill_txt = f'{s_fill}/{s_denom}' + (f' ({s_prog}+{s_man})' if s_man else '')
                for c_i, txt in (
                    (2, f'{s_insp}/{s_denom} 座｜{s_isp}/{s_tsp} 孔'),
                    (4, fill_txt),
                    (5, f'{s_gap} 座' if s_gap else '0'),
                    (6, str(s_ex) if s_ex else '—'),
                    (7, f'{s_path} 座'),
                ):
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if is_tot:
                        it.setFont(bold_font)
                        it.setBackground(total_bg)
                    if c_i == 5 and s_gap > 0:
                        it.setData(GAP_ROLE, '' if is_tot else str(s.get('sheet') or ''))
                        it.setToolTip('點一下看待填寫的橋')
                    self.town_table.setItem(r_i, c_i, it)

            self.town_table.fit_bars()
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # 週橋梁檢測進度（超過 6 週分頁切換）
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setColumnWidth(0, 170)
        self.week_table.setColumnWidth(2, 70)
        self.week_table.setColumnWidth(3, 80)
        self.week_table.setColumnWidth(4, 80)
        self._render_weekly_table(metrics)

    def _render_monthly_view(self, metrics: DashboardMetrics, month_key: str):
        dark = theme.is_dark()
        t = theme.tokens()
        entry = metrics.by_month.get(month_key, {})
        mlabel = self._format_month_label(month_key)
        denom = metrics.active_total or metrics.total

        m_insp = int(entry.get('inspected', 0))
        m_isp = int(entry.get('inspected_spans', 0))
        m_fill = int(entry.get('filled', 0))
        m_prog = int(entry.get('filled_program', 0))
        m_man = int(entry.get('filled_manual', 0))
        m_fsp = int(entry.get('filled_spans', 0))
        m_gap = int(entry.get('backlog', 0))
        m_wd = int(entry.get('work_days', 0))
        m_rate = float(entry.get('spans_per_workday', 0.0))
        cum_sp = int(entry.get('cumulative_spans', 0))
        cum_pct = float(entry.get('cumulative_pct', 0.0))

        m_sheets = list(entry.get('by_sheet') or [])
        cum_insp_total = sum(int(s.get('cum_inspected', 0)) for s in m_sheets)
        cum_fill_total = sum(int(s.get('cum_filled', 0)) for s in m_sheets)
        cum_insp_pct = min(100.0, (cum_insp_total / denom * 100.0) if denom else 0.0)
        cum_fill_pct = min(100.0, (cum_fill_total / denom * 100.0) if denom else 0.0)
        active_towns = sum(1 for s in m_sheets if int(s.get('inspected', 0)) > 0 or int(s.get('filled', 0)) > 0)

        self.kpi_insp_big.setText(f'{m_insp} 座')
        self.kpi_insp_bar.set_pct(
            cum_insp_pct,
            f'截至 {mlabel} 底累計外業：{cum_insp_total}/{denom} 座（{cum_insp_pct:.1f}%）',
        )
        self.kpi_insp_sub.setText(f'當月檢測　{m_isp} 孔、{active_towns} 個鄉鎮')
        self.kpi_fill_big.setText(f'{m_fill} 座')
        self.kpi_fill_bar.set_pct(
            cum_fill_pct,
            f'截至 {mlabel} 底累計填寫：{cum_fill_total}/{denom} 座（{cum_fill_pct:.1f}%）',
        )
        self.kpi_fill_sub.setText(f'當月填寫　{m_fsp} 孔')
        self.kpi_foot.setText(f'出勤 {m_wd} 天（{m_rate:.1f} 孔/天）｜截至月底累計檢測 {cum_insp_total}、填寫 {cum_fill_total}／{denom} 座')
        self.kpi_foot.setToolTip(f'程式填寫 {m_prog} 座、手動填寫 {m_man} 座｜累計橋孔 {cum_pct:.1f}%｜進度條是截至月底的累計')
        self._render_eta_card(metrics)
        self._render_towns(m_sheets, mlabel)

        # 各鄉鎮單月明細表
        self.town_table.setRowCount(0)
        self.town_table.setColumnCount(7)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '截至月底累計進度', '當月外業(座/孔)',
            '當月填寫(座)', '當月未填', '截至月底累計', '全案需檢',
        ])
        self._town_columns((1,), {4: 74, 6: 100})

        if m_sheets:
            self.town_empty_lbl.hide()
            self.town_table.show()
            short_m = f'{int(month_key[5:7])}月' if len(month_key) == 7 and month_key[5:7].isdigit() else mlabel
            rows_data = list(m_sheets) + [{
                'sheet': f'【{short_m}合計】',
                'inspected': m_insp,
                'inspected_spans': m_isp,
                'filled': m_fill,
                'filled_program': m_prog,
                'filled_manual': m_man,
                'filled_spans': m_fsp,
                'backlog': m_gap,
                'cum_inspected': cum_insp_total,
                'cum_inspected_spans': cum_sp,
                'cum_filled': cum_fill_total,
                'active_total': denom,
                'total_spans': metrics.total_spans,
                '_is_total': True,
            }]
            self.town_table.setRowCount(len(rows_data))
            bold_font = QFont()
            bold_font.setBold(True)
            total_bg = QColor('#1e293b' if dark else '#eef2ff')
            accent_fg = QColor('#38bdf8' if dark else '#0369a1')
            muted_fg = QColor(t['text_muted'])

            for r_i, s in enumerate(rows_data):
                is_tot = bool(s.get('_is_total'))
                s_denom = int(s.get('active_total') or 0)
                s_tsp = int(s.get('total_spans') or 0)
                s_mi = int(s.get('inspected', 0))
                s_misp = int(s.get('inspected_spans', 0))
                s_mf = int(s.get('filled', 0))
                s_mp = int(s.get('filled_program', 0))
                s_mm = int(s.get('filled_manual', 0))
                s_mg = int(s.get('backlog', 0))
                s_ci = int(s.get('cum_inspected', 0))
                s_cisp = int(s.get('cum_inspected_spans', 0))
                s_cpct = min(100.0, (s_ci / s_denom * 100.0) if s_denom else 0.0)

                it_name = QTableWidgetItem(str(s.get('sheet') or ''))
                it_name.setFont(bold_font)
                if is_tot:
                    it_name.setBackground(total_bg)
                self.town_table.setItem(r_i, 0, it_name)

                self._town_bar(r_i, 1, s_cpct, 'blue',
                               f'{s.get("sheet")} 截至 {mlabel} 底累計：{s_ci}/{s_denom} 座（{s_cisp}/{s_tsp} 孔，{s_cpct:.1f}%）')

                insp_txt = f'{s_mi} 座｜{s_misp} 孔' if s_mi else '0'
                if s_mf:
                    fill_txt = f'{s_mf} 座 ({s_mp}+{s_mm})' if s_mm else f'{s_mf} 座'
                else:
                    fill_txt = '0'
                gap_txt = f'{s_mg} 座' if s_mg else '0'
                cum_txt = f'{s_ci}/{s_denom} 座'
                tot_txt = f'{s_denom} 座｜{s_tsp} 孔'

                for c_i, txt in (
                    (2, insp_txt),
                    (3, fill_txt),
                    (4, gap_txt),
                    (5, cum_txt),
                    (6, tot_txt),
                ):
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if is_tot:
                        it.setFont(bold_font)
                        it.setBackground(total_bg)
                    elif c_i == 2 and s_mi > 0:
                        it.setFont(bold_font)
                        it.setForeground(accent_fg)
                    elif c_i in (2, 3) and txt == '0':
                        it.setForeground(muted_fg)
                    if c_i == 4 and s_mg > 0:
                        it.setData(GAP_ROLE, '' if is_tot else str(s.get('sheet') or ''))
                        it.setToolTip('點一下看待填寫的橋')
                    self.town_table.setItem(r_i, c_i, it)

            self.town_table.fit_bars()
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # 各月份檢測進度（點月份列切換）
        self.week_pager_bar.hide()
        self.week_table.setRowCount(0)
        self.week_table.setHorizontalHeaderLabels(['月份', '單月橋孔產能', '外業座', '填寫座', '累計%'])
        self.week_table.setColumnWidth(0, 108)
        self.week_table.setColumnWidth(2, 50)
        self.week_table.setColumnWidth(3, 50)
        self.week_table.setColumnWidth(4, 56)

        monthly_rows = list(metrics.monthly_summary or [])
        if monthly_rows:
            self.week_empty_lbl.hide()
            self.week_table.show()
            max_sp = max((int(m.get('inspected_spans', 0)) for m in monthly_rows), default=1) or 1
            self.week_table.setRowCount(len(monthly_rows))
            bold_font = QFont()
            bold_font.setBold(True)
            sel_bg = QColor('#1e3a5f' if dark else '#dbeafe')

            for r_i, m in enumerate(monthly_rows):
                ym = str(m.get('month') or '')
                is_sel = (ym == month_key)
                it_m = QTableWidgetItem(self._format_month_label(ym))
                it_m.setData(Qt.ItemDataRole.UserRole, ym)
                it_m.setToolTip(f'點選切換檢視 {self._format_month_label(ym)} 各鄉鎮完成數量')
                if is_sel:
                    it_m.setFont(bold_font)
                    it_m.setBackground(sel_bg)
                self.week_table.setItem(r_i, 0, it_m)

                self.week_table.setCellWidget(
                    r_i, 1, _SpanBarCell(int(m.get('inspected_spans', 0)), max_sp, self.week_table)
                )

                for c_i, txt in (
                    (2, str(m.get('inspected', 0))),
                    (3, str(m.get('filled', 0))),
                    (4, f"{float(m.get('cumulative_pct', 0.0)):.1f}%"),
                ):
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if is_sel:
                        it.setFont(bold_font)
                        it.setBackground(sel_bg)
                    self.week_table.setItem(r_i, c_i, it)

        else:
            self.week_table.hide()
            self.week_empty_lbl.show()
