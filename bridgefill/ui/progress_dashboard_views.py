"""工作進度儀表板：總體統計與月份統計兩個主視圖的繪製。

（由 progress_dashboard_render.py 拆出；_DashboardRenderMixin 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QTableWidgetItem, QWidget
from ..core.progress_tracker import DashboardMetrics
from . import theme
from .progress_widgets import THERMO_HEAT_COLORS, WEEK_PAGE_SIZE, ThermometerBarWidget, _SpanBarCell   # noqa: F401（相容舊匯入）


class _DashboardViewsMixin:
    def _render_overall_view(self, metrics: DashboardMetrics):
        dark = theme.is_dark()
        denom = metrics.active_total or metrics.total
        insp_pct = min(100.0, (metrics.inspected_bridges / denom * 100.0) if denom else 0.0)
        fill_pct = min(100.0, (metrics.filled_bridges / denom * 100.0) if denom else 0.0)
        span_pct = min(100.0, (metrics.inspected_spans / metrics.total_spans * 100.0) if metrics.total_spans else 0.0)

        m_cnt = len(metrics.available_months)
        self.scope_hint_lbl.setText(
            f'目前檢視：全案總體統計（共涵蓋 {m_cnt} 個檢測月份）' if m_cnt else '目前檢視：全案總體統計'
        )
        self.btn_view_overview.setText('📊 各鄉鎮進度與週產能')

        # Card 1
        self.kpi_insp_title.setText('外業檢測完成（網站上傳）')
        self.kpi_insp_big.setText(f'{insp_pct:.1f}%')
        self.kpi_insp_thermo.set_pct(insp_pct, f'外業檢測：{metrics.inspected_bridges} / {denom} 座（{insp_pct:.1f}%）')
        self.kpi_insp_sub.setText(
            f'已完成 {metrics.inspected_bridges} / {denom} 座｜{metrics.inspected_spans} / {metrics.total_spans} 孔（{span_pct:.1f}%）'
        )
        if metrics.first_inspect_date:
            self.kpi_insp_foot.setText(f'檢測期間：{metrics.first_inspect_date} ～ {metrics.last_inspect_date}')
        else:
            self.kpi_insp_foot.setText('尚未掃描網站檢測日期（目前以已填寫橋梁推算）')

        # Card 2
        self.kpi_fill_title.setText('系統填寫完成（總表登錄）')
        self.kpi_fill_big.setText(f'{fill_pct:.1f}%')
        self.kpi_fill_thermo.set_pct(fill_pct, f'系統填寫：{metrics.filled_bridges} / {denom} 座（{fill_pct:.1f}%）')
        sub_split = f'程式 {metrics.filled_program}＋手動填寫 {metrics.filled_manual}' if metrics.filled_manual else f'程式 {metrics.filled_program}'
        self.kpi_fill_sub.setText(f'已完成 {metrics.filled_bridges} / {denom} 座（{sub_split}）')
        self.kpi_fill_foot.setText(f'下橋路徑 {metrics.with_path} 座｜免檢／異動 {metrics.exempt} 座')

        # Card 3
        self.kpi_gap_title.setText('檢測與填寫落差（已檢未填）')
        gap = metrics.backlog_bridges
        self.kpi_gap_big.setText(f'{gap} 座')
        gap_color = ('#4ade80' if dark else '#15803d') if gap == 0 else (
            ('#f87171' if dark else '#dc2626') if gap >= 15 else ('#fb923c' if dark else '#c2410c')
        )
        self.kpi_gap_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{gap_color};')
        self.kpi_gap_sub.setText(
            '外業檢測與系統填寫完全同步，無待填積壓！' if gap == 0
            else f'已有 {gap} 座完成外業檢測上傳，尚待系統核對填寫'
        )
        max_wait = metrics.backlog_list[0]['days_waiting'] if metrics.backlog_list else 0
        foot3_parts = []
        if gap > 0:
            foot3_parts.append(f'最久等待 {max_wait} 天')
        foot3_parts.append(f'A/B 裝備待檢 {metrics.ab_remaining_count} 座')
        if metrics.missing_id_count > 0:
            foot3_parts.append(f'缺 ID {metrics.missing_id_count} 座')
        self.kpi_gap_foot.setText('｜'.join(foot3_parts))

        # Card 4
        self._render_eta_card(metrics)

        # 左表：各鄉鎮市雙軌溫度計表（精準貼合內容高度）
        self.town_box.setTitle('各鄉鎮市工作進度溫度計（外業檢測 vs 系統填寫）')
        self.town_table.setRowCount(0)
        self.town_table.setColumnCount(8)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '外業檢測溫度計', '檢測(座/孔)',
            '系統填寫溫度計', '填寫(座)', '落差', '免檢', '路徑',
        ])
        th = self.town_table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        self.town_table.setColumnWidth(1, 158)
        self.town_table.setColumnWidth(3, 158)
        self.town_table.setColumnWidth(5, 50)
        self.town_table.setColumnWidth(6, 42)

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
            warn_fg = QColor('#fb923c' if dark else '#c2410c')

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

                w_insp = QWidget()
                l_insp = QHBoxLayout(w_insp)
                l_insp.setContentsMargins(6, 2, 4, 2)
                bar_insp = ThermometerBarWidget(sp_insp, hero=False, show_pct=True, parent=w_insp)
                bar_insp.setToolTip(f'{s.get("sheet")} 外業檢測：{s_insp}/{s_denom} 座（{s_isp}/{s_tsp} 孔，{sp_insp:.1f}%）')
                l_insp.addWidget(bar_insp)
                l_insp.addStretch()
                self.town_table.setCellWidget(r_i, 1, w_insp)

                w_fill = QWidget()
                l_fill = QHBoxLayout(w_fill)
                l_fill.setContentsMargins(6, 2, 4, 2)
                bar_fill = ThermometerBarWidget(sp_fill, hero=False, show_pct=True, parent=w_fill)
                bar_fill.setToolTip(f'{s.get("sheet")} 系統填寫：{s_fill}/{s_denom} 座（程式 {s_prog}＋手動填寫 {s_man}，{sp_fill:.1f}%）')
                l_fill.addWidget(bar_fill)
                l_fill.addStretch()
                self.town_table.setCellWidget(r_i, 3, w_fill)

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
                        it.setFont(bold_font)
                        it.setForeground(warn_fg)
                    self.town_table.setItem(r_i, c_i, it)

            self._fit_table_height(self.town_table, len(rows_data), row_h=28, max_h=380)
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # 右表：週橋梁檢測進度（橋孔統計＋超過 6 週分頁切換）
        self.week_box.setTitle('週橋梁檢測進度（橋孔統計）')
        self.forecast_banner.setText(self._build_overall_forecast_html(metrics))
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setColumnWidth(0, 134)
        self.week_table.setColumnWidth(2, 46)
        self.week_table.setColumnWidth(3, 54)
        self.week_table.setColumnWidth(4, 54)
        self._render_weekly_table(metrics)

        self._render_backlog_section(metrics.backlog_list or [])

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

        self.scope_hint_lbl.setText(f'目前檢視：{mlabel} 單月統計（有進度鄉鎮 {active_towns} / {len(m_sheets)}）')
        self.btn_view_overview.setText(f'📊 {mlabel} 各鄉鎮完成數與月份總覽')

        # Card 1
        self.kpi_insp_title.setText(f'{mlabel} 外業檢測完成')
        self.kpi_insp_big.setText(f'{m_insp} 座')
        self.kpi_insp_thermo.set_pct(
            cum_insp_pct,
            f'截至 {mlabel} 底累計外業：{cum_insp_total}/{denom} 座（{cum_insp_pct:.1f}%）',
        )
        share_pct = (m_insp / denom * 100.0) if denom else 0.0
        self.kpi_insp_sub.setText(f'單月 {m_insp} 座（{m_isp} 孔，佔全案 {share_pct:.1f}%）')
        self.kpi_insp_foot.setText(
            f'單月出勤 {m_wd} 天（{m_rate:.1f} 孔/工作天）｜截至月底累計 {cum_insp_total}/{denom} 座'
        )

        # Card 2
        self.kpi_fill_title.setText(f'{mlabel} 系統填寫完成')
        self.kpi_fill_big.setText(f'{m_fill} 座')
        self.kpi_fill_thermo.set_pct(
            cum_fill_pct,
            f'截至 {mlabel} 底累計填寫：{cum_fill_total}/{denom} 座（{cum_fill_pct:.1f}%）',
        )
        split_txt = f'程式 {m_prog}＋手動填寫 {m_man}' if m_man else f'程式 {m_prog}'
        self.kpi_fill_sub.setText(f'單月 {m_fill} 座（{split_txt}｜{m_fsp} 孔）')
        self.kpi_fill_foot.setText(f'截至 {mlabel} 底累計填寫 {cum_fill_total}/{denom} 座（{cum_fill_pct:.1f}%）')

        # Card 3
        self.kpi_gap_title.setText(f'{mlabel} 已檢未填落差')
        self.kpi_gap_big.setText(f'{m_gap} 座')
        gap_color = ('#4ade80' if dark else '#15803d') if m_gap == 0 else (
            ('#f87171' if dark else '#dc2626') if m_gap >= 10 else ('#fb923c' if dark else '#c2410c')
        )
        self.kpi_gap_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{gap_color};')
        self.kpi_gap_sub.setText(
            f'{mlabel} 外業檢測橋梁已全數完成系統填寫！' if m_gap == 0
            else f'{mlabel} 外業檢測中尚有 {m_gap} 座待系統填寫'
        )
        self.kpi_gap_foot.setText(f'全案累計未填 {metrics.backlog_bridges} 座｜A/B 裝備待檢 {metrics.ab_remaining_count} 座')

        # Card 4
        self._render_eta_card(metrics, monthly_label=mlabel)

        # 左表：各鄉鎮市單月完成統計
        self.town_box.setTitle(f'各鄉鎮市【{mlabel}】完成數量統計（含截至月底累計進度）')
        self.town_table.setRowCount(0)
        self.town_table.setColumnCount(7)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '截至月底累計溫度計', '當月外業(座/孔)',
            '當月填寫(座)', '當月未填', '截至月底累計', '全案需檢',
        ])
        th = self.town_table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        th.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.town_table.setColumnWidth(1, 158)
        self.town_table.setColumnWidth(4, 70)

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
            warn_fg = QColor('#fb923c' if dark else '#c2410c')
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

                w_cum = QWidget()
                l_cum = QHBoxLayout(w_cum)
                l_cum.setContentsMargins(6, 2, 4, 2)
                bar_cum = ThermometerBarWidget(s_cpct, hero=False, show_pct=True, parent=w_cum)
                bar_cum.setToolTip(
                    f'{s.get("sheet")} 截至 {mlabel} 底累計：{s_ci}/{s_denom} 座（{s_cisp}/{s_tsp} 孔，{s_cpct:.1f}%）'
                )
                l_cum.addWidget(bar_cum)
                l_cum.addStretch()
                self.town_table.setCellWidget(r_i, 1, w_cum)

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
                        it.setFont(bold_font)
                        it.setForeground(warn_fg)
                    self.town_table.setItem(r_i, c_i, it)

            self._fit_table_height(self.town_table, len(rows_data), row_h=28, max_h=380)
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # 右表：各月份檢測進度總覽（點選月份列快速切換）
        self.week_box.setTitle('各月份檢測進度總覽（點選月份可快速切換）')
        self.week_pager_bar.hide()
        self.forecast_banner.setText(
            f'<b>📅 {mlabel}</b>：外業 <b>{m_insp} 座（{m_isp} 孔）</b>｜填寫 <b>{m_fill} 座</b>'
            f'｜出勤 <b>{m_wd} 天</b>（{m_rate:.1f} 孔/天）｜截至月底累計 <b>{cum_pct:.1f}%</b>'
        )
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

            self._fit_table_height(self.week_table, len(monthly_rows), row_h=28, max_h=380)
        else:
            self.week_table.hide()
            self.week_empty_lbl.show()

        self._render_backlog_section(list(entry.get('backlog_list') or []), scope_label=mlabel)

