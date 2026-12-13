"""工作進度溫度計：各區塊繪製（預估完工、週進度、已填／未填清單、總體與月份檢視）。

（由 progress_dashboard.py 拆出；ProgressDashboardWidget 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QPushButton, QTableWidgetItem, QWidget
from ..core.progress_tracker import DashboardMetrics
from . import theme
from .progress_widgets import THERMO_HEAT_COLORS, WEEK_PAGE_SIZE, ThermometerBarWidget, _SpanBarCell   # noqa: F401（相容舊匯入）


class _DashboardRenderMixin:
    # ── Card 4 預估完工渲染 ──
    def _render_eta_card(self, metrics: DashboardMetrics, *, monthly_label: str = ''):
        fc = metrics.forecast or {}
        work_date = str(fc.get('estimated_finish_date_workday') or '')
        cal_date = str(fc.get('estimated_finish_date') or '')
        est_workdays = fc.get('estimated_workdays')
        work_span = fc.get('workday_calendar_days')
        est_days = fc.get('estimated_days')
        est_wks = fc.get('estimated_weeks')
        hol_skipped = int(fc.get('workday_holidays_skipped') or 0)
        r_work = float(fc.get('recent_workday_rate') or 0.0)
        o_work = float(fc.get('overall_workday_rate') or 0.0)
        o_wk = float(fc.get('overall_spans_per_week') or 0.0)
        lw = int(fc.get('latest_week_spans') or 0)
        act_w = int(fc.get('active_weeks') or 0)
        work_d = int(fc.get('work_days') or 0)
        daily_rate = r_work or o_work

        self.kpi_eta_title.setText('全案預估完成時間' if monthly_label else '預估檢測完成時間')
        if metrics.remaining_spans <= 0 and metrics.active_total > 0:
            self.kpi_eta_remain_badge.setText('已全數完成')
            self.kpi_eta_work_date.setText('已完工')
            self.kpi_eta_work_meta.setText('全案外業檢測橋孔已 100% 完成')
            self.kpi_eta_cal_date.setText('已完工')
            self.kpi_eta_cal_meta.setText(f'全期累計 {act_w} 有效週・{work_d} 出勤天')
            self.kpi_eta_foot.setText('恭喜！所有需檢橋梁皆已完成外業檢測')
            return

        self.kpi_eta_remain_badge.setText(f'剩 {metrics.remaining_spans} 孔 / {metrics.remaining_bridges} 座')
        if cal_date or work_date:
            self.kpi_eta_work_date.setText(work_date or '—')
            if work_date and est_workdays is not None:
                span_txt = f'跨 {work_span} 天' if work_span is not None else ''
                hol_txt = f'含扣國定假 {hol_skipped} 天' if hol_skipped > 0 else '期間無平日國定假'
                detail = '・'.join(p for p in (span_txt, hol_txt) if p)
                self.kpi_eta_work_meta.setText(f'需 {est_workdays} 工作日（{detail}）')
            else:
                self.kpi_eta_work_meta.setText('尚無工作天速率資料')

            self.kpi_eta_cal_date.setText(cal_date or '—')
            if cal_date and est_days is not None:
                wk_txt = f' / {est_wks:.1f} 週' if est_wks is not None else ''
                self.kpi_eta_cal_meta.setText(f'需 {est_days} 天{wk_txt}（{daily_rate:.1f} 孔/出勤日・最新週 {lw} 孔）')
            else:
                self.kpi_eta_cal_meta.setText('尚無出勤速率資料')

            self.kpi_eta_foot.setText(
                f'近 4 有效週均速 {daily_rate:.1f} 孔/出勤日｜全期 {act_w} 週 {work_d} 出勤天（週均 {o_wk:.1f} 孔/週）'
            )
        else:
            self.kpi_eta_work_date.setText('待掃描')
            self.kpi_eta_work_meta.setText('扣週六日與台灣國定假日推估')
            self.kpi_eta_cal_date.setText('待掃描')
            self.kpi_eta_cal_meta.setText('每日連續推估（按「更新最新檢測進度」產生）')
            self.kpi_eta_foot.setText('尚無有效週檢測紀錄')

    def _build_overall_forecast_html(self, metrics: DashboardMetrics) -> str:
        fc = metrics.forecast or {}
        if metrics.remaining_spans <= 0 and metrics.active_total > 0:
            return '<b>🎉 全案外業檢測橋孔已全部完成！</b>'
        work_date = str(fc.get('estimated_finish_date_workday') or '')
        cal_date = str(fc.get('estimated_finish_date') or '')
        if not cal_date and not work_date:
            return str(fc.get('status_text') or '尚未取得網站檢測日期（請先按「🔍 更新最新檢測進度」）')
        rate = float(fc.get('recent_workday_rate') or fc.get('overall_workday_rate') or 0.0)
        act_w = int(fc.get('active_weeks') or 0)
        work_d = int(fc.get('work_days') or 0)
        return (
            f'<b>均速 {rate:.1f} 孔／出勤日</b>（全期 {act_w} 有效週 {work_d} 出勤天）｜'
            f'工作日版 <b>{work_date}</b>・日曆天版 <b>{cal_date}</b>'
        )

    # ── 右表：週橋孔進度（超過 6 週自動分頁） ──
    def _render_weekly_table(self, metrics: DashboardMetrics):
        weekly_all = list(reversed(metrics.weekly_spans or []))   # 最新週排最上
        total_weeks = len(weekly_all)
        if not weekly_all:
            self.week_pager_bar.hide()
            self.week_table.setRowCount(0)
            self.week_table.hide()
            self.week_empty_lbl.show()
            return

        self.week_empty_lbl.hide()
        self.week_table.show()
        max_sp = max((int(w.get('spans', 0)) for w in weekly_all), default=1) or 1

        if total_weeks > WEEK_PAGE_SIZE:
            pages = (total_weeks + WEEK_PAGE_SIZE - 1) // WEEK_PAGE_SIZE
            self._week_page = max(0, min(pages - 1, self._week_page))
            self.week_pager_bar.show()
            if self._week_show_all:
                visible = weekly_all
                self.week_page_lbl.setText(f'全部 {total_weeks} 週')
                self.btn_week_prev.setEnabled(False)
                self.btn_week_next.setEnabled(False)
            else:
                start = self._week_page * WEEK_PAGE_SIZE
                visible = weekly_all[start:start + WEEK_PAGE_SIZE]
                w_first = str(visible[0].get('week_label', '')).split('-', 1)[-1]
                w_last = str(visible[-1].get('week_label', '')).split('-', 1)[-1]
                self.week_page_lbl.setText(f'第 {self._week_page + 1} / {pages} 頁（{w_first} ～ {w_last}・共 {total_weeks} 週）')
                self.btn_week_prev.setEnabled(self._week_page > 0)
                self.btn_week_next.setEnabled(self._week_page < pages - 1)
        else:
            self.week_pager_bar.hide()
            self._week_page = 0
            visible = weekly_all

        self.week_table.setRowCount(0)
        self.week_table.setRowCount(len(visible))
        for r_i, w in enumerate(visible):
            short_wk = str(w.get('week_label', '')).split('-', 1)[-1]
            lbl = f"{short_wk} ({w.get('date_range', '')})"
            it_w = QTableWidgetItem(lbl)
            it_w.setToolTip(f"{w.get('week_label', '')} ({w.get('date_range', '')})")
            self.week_table.setItem(r_i, 0, it_w)

            self.week_table.setCellWidget(r_i, 1, _SpanBarCell(int(w.get('spans', 0)), max_sp, self.week_table))

            for c_i, txt in (
                (2, f"{w.get('bridges', 0)}"),
                (3, f"{w.get('cumulative_spans', 0)}"),
                (4, f"{w.get('cumulative_pct', 0.0):.1f}%"),
            ):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.week_table.setItem(r_i, c_i, it)

        self._fit_table_height(self.week_table, len(visible), row_h=28, max_h=380)
        self._sync_overview_height()

    # ── 視圖 1：已檢測未填寫清單（含鄉鎮篩選） ──
    def _render_backlog_section(self, blist: list[dict], *, scope_label: str = ''):
        dark = theme.is_dark()
        sheet_order = [str(s.get('sheet') or '') for s in (self._last_metrics.by_sheet if self._last_metrics else [])]
        scope_tag = f'{scope_label}：' if scope_label else ''
        self.btn_view_backlog.setText(f'📝 已檢測未填寫清單（{scope_tag}{len(blist)} 座）')

        self._backlog_sheet_filter, self._backlog_filter_btns = self._rebuild_town_pills(
            self.backlog_town_flow,
            blist,
            sheet_order,
            self._backlog_sheet_filter,
            self.set_backlog_sheet_filter,
        )
        filtered = [
            item for item in blist
            if not self._backlog_sheet_filter or str(item.get('sheet') or '未分類') == self._backlog_sheet_filter
        ]

        if filtered:
            tot_spans = sum(int(i.get('spans') or 0) for i in filtered)
            max_wait = max(int(i.get('days_waiting') or 0) for i in filtered)
            area_txt = f'【{self._backlog_sheet_filter}】' if self._backlog_sheet_filter else '全部鄉鎮'
            self.backlog_summary_lbl.setText(
                f'{scope_label + " " if scope_label else ""}{area_txt}共 {len(filtered)} 座（{tot_spans} 孔）已外業檢測上傳但尚未系統填寫｜最久等待 {max_wait} 天'
            )
            self.backlog_table.setRowCount(len(filtered))
            self.backlog_table.show()
            for r_i, item in enumerate(filtered):
                serial_txt = str(item.get('serial') or (r_i + 1))
                for c_i, txt in (
                    (0, serial_txt),
                    (1, str(item.get('sheet') or '')),
                    (2, str(item.get('name') or '')),
                    (3, str(item.get('inventory_id') or '—')),
                    (4, f"{item.get('spans', 0)} 孔"),
                    (5, str(item.get('inspect_date') or '')),
                    (6, f"{item.get('days_waiting', 0)} 天"),
                ):
                    it = QTableWidgetItem(txt)
                    if c_i in (0, 3, 4, 5, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c_i == 6 and int(item.get('days_waiting', 0)) >= 7:
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        it.setForeground(QColor('#f87171' if dark else '#dc2626'))
                    self.backlog_table.setItem(r_i, c_i, it)
            self._fit_table_height(self.backlog_table, len(filtered), row_h=27, max_h=400)
        else:
            msg = f'{scope_label}目前沒有已檢測但未填寫的積壓橋梁。' if scope_label else '目前沒有已檢測但未填寫的積壓橋梁。'
            self.backlog_summary_lbl.setText(msg)
            self.backlog_table.setRowCount(0)
            self.backlog_table.hide()

    # ── 視圖 2：尚未檢測橋梁清單（含鄉鎮篩選＋A/B 裝備與缺 ID 篩選） ──
    def _render_uninspected_table_only(self, *_args):
        if self._last_metrics is not None:
            self._render_uninspected_section(self._last_metrics)

    def _render_uninspected_section(self, metrics: DashboardMetrics):
        dark = theme.is_dark()
        ulist = list(metrics.uninspected_list or [])
        sheet_order = [str(s.get('sheet') or '') for s in (metrics.by_sheet or [])]
        self.btn_view_uninspected.setText(f'🚧 尚未檢測橋梁清單（{len(ulist)} 座）')

        self._uninsp_sheet_filter, self._uninsp_filter_btns = self._rebuild_town_pills(
            self.uninsp_town_flow,
            ulist,
            sheet_order,
            self._uninsp_sheet_filter,
            self.set_uninspected_sheet_filter,
        )
        only_ab = self.chk_uninsp_ab.isChecked()
        only_noid = self.chk_uninsp_noid.isChecked()
        filtered = []
        for item in ulist:
            if self._uninsp_sheet_filter and str(item.get('sheet') or '未分類') != self._uninsp_sheet_filter:
                continue
            if only_ab and not item.get('is_ab'):
                continue
            if only_noid and not item.get('missing_id'):
                continue
            filtered.append(item)

        if filtered:
            tot_spans = sum(int(i.get('spans') or 0) for i in filtered)
            ab_cnt = sum(1 for i in filtered if i.get('is_ab'))
            noid_cnt = sum(1 for i in filtered if i.get('missing_id'))
            area_txt = f'【{self._uninsp_sheet_filter}】' if self._uninsp_sheet_filter else '全部鄉鎮'
            extra = []
            if ab_cnt:
                extra.append(f'A/B 特殊裝備 {ab_cnt} 座')
            if noid_cnt:
                extra.append(f'缺 ID {noid_cnt} 座')
            extra_txt = ('｜' + '、'.join(extra)) if extra else ''
            self.uninsp_summary_lbl.setText(
                f'{area_txt}尚未外業檢測共 {len(filtered)} 座（剩餘 {tot_spans} 孔）{extra_txt}'
            )
            self.uninsp_table.setRowCount(len(filtered))
            self.uninsp_table.show()
            amber_fg = QColor('#fbbf24' if dark else '#b45309')
            red_fg = QColor('#f87171' if dark else '#dc2626')
            muted_fg = QColor(theme.tokens()['text_muted'])

            for r_i, item in enumerate(filtered):
                serial_txt = str(item.get('serial') or (r_i + 1))
                apath = str(item.get('access_path') or '—')
                tags = []
                if item.get('is_ab'):
                    tags.append('A/B 裝備')
                if item.get('missing_id'):
                    tags.append('缺 ID')
                note_txt = '／'.join(tags) if tags else '一般待檢'

                for c_i, txt in (
                    (0, serial_txt),
                    (1, str(item.get('sheet') or '')),
                    (2, str(item.get('name') or '')),
                    (3, str(item.get('inventory_id') or '（缺 ID）')),
                    (4, f"{item.get('spans', 0)} 孔"),
                    (5, apath),
                    (6, note_txt),
                ):
                    it = QTableWidgetItem(txt)
                    if c_i in (0, 3, 4, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c_i == 3 and item.get('missing_id'):
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        it.setForeground(red_fg)
                    elif c_i == 6 and tags:
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        it.setForeground(red_fg if item.get('missing_id') else amber_fg)
                    elif c_i == 6:
                        it.setForeground(muted_fg)
                    self.uninsp_table.setItem(r_i, c_i, it)
            self._fit_table_height(self.uninsp_table, len(filtered), row_h=27, max_h=400)
        else:
            if not ulist:
                self.uninsp_summary_lbl.setText('🎉 全案需檢橋梁皆已完成外業檢測！')
            else:
                self.uninsp_summary_lbl.setText('目前篩選條件下沒有符合的未檢測橋梁。')
            self.uninsp_table.setRowCount(0)
            self.uninsp_table.hide()

    # ── 視圖 3：已填寫橋梁清單（表單完整性檢核＋鄉鎮市膠囊＋缺漏類型快篩） ──
    def set_filled_sheet_filter(self, sheet: str):
        self._filled_sheet_filter = str(sheet or '')
        if self._last_metrics is not None:
            self._render_filled_section(self._last_metrics)

    def set_filled_issue_filter(self, code: str):
        self._filled_issue_filter = str(code or '')
        if self._last_metrics is not None:
            self._render_filled_section(self._last_metrics)

    @staticmethod
    def _matches_filled_issue(item: dict, code: str) -> bool:
        if not code:
            return True
        if code == 'complete':
            return bool(item.get('complete'))
        if code == 'incomplete':
            return not bool(item.get('complete'))
        codes = set(item.get('issue_codes') or ())
        if code == 'path':
            return bool(codes & {'path', 'aux'})
        return code in codes

    def _render_filled_section(self, metrics: DashboardMetrics):
        dark = theme.is_dark()
        flist = list(metrics.filled_list or [])
        sheet_order = [str(s.get('sheet') or '') for s in (metrics.by_sheet or [])]
        inc_total = sum(1 for item in flist if not item.get('complete'))
        if inc_total > 0:
            self.btn_view_filled.setText(f'✅ 已填寫橋梁清單（{len(flist)} 座｜缺 {inc_total}）')
        else:
            self.btn_view_filled.setText(f'✅ 已填寫橋梁清單（{len(flist)} 座）')

        # 鄉鎮市膠囊按鈕（每鄉鎮同步顯示缺漏座數）
        while self.filled_town_flow.count():
            it = self.filled_town_flow.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        t_tot: dict[str, int] = {}
        t_inc: dict[str, int] = {}
        for item in flist:
            sh = str(item.get('sheet') or '未分類')
            t_tot[sh] = t_tot.get(sh, 0) + 1
            if not item.get('complete'):
                t_inc[sh] = t_inc.get(sh, 0) + 1
        ordered_sheets = [s for s in sheet_order if t_tot.get(s, 0) > 0]
        for s in t_tot:
            if s not in ordered_sheets:
                ordered_sheets.append(s)
        if self._filled_sheet_filter and self._filled_sheet_filter not in t_tot:
            self._filled_sheet_filter = ''
        self._filled_filter_btns = []
        town_specs = [('', f'全部（{len(flist)}）')]
        for sh in ordered_sheets:
            inc = t_inc.get(sh, 0)
            lbl = f'{sh}（{t_tot[sh]}｜缺{inc}）' if inc else f'{sh}（{t_tot[sh]}✓）'
            town_specs.append((sh, lbl))
        for sk, lbl in town_specs:
            btn = QPushButton(lbl)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(self._pill_style(sk == self._filled_sheet_filter))
            btn.clicked.connect(lambda _=False, s=sk: self.set_filled_sheet_filter(s))
            self.filled_town_flow.addWidget(btn)
            self._filled_filter_btns.append(btn)

        # 依目前鄉鎮統計各類缺漏數量，建立第二排完整性快篩膠囊
        by_town = [
            item for item in flist
            if not self._filled_sheet_filter or str(item.get('sheet') or '未分類') == self._filled_sheet_filter
        ]
        c_comp = sum(1 for i in by_town if i.get('complete'))
        c_inc = len(by_town) - c_comp
        c_path = sum(1 for i in by_town if set(i.get('issue_codes') or ()) & {'path', 'aux'})
        c_def = sum(1 for i in by_town if 'defect' in (i.get('issue_codes') or ()))
        c_hgt = sum(1 for i in by_town if 'height' in (i.get('issue_codes') or ()))
        c_cus = sum(1 for i in by_town if 'custom' in (i.get('issue_codes') or ()))
        c_flg = sum(1 for i in by_town if 'flags' in (i.get('issue_codes') or ()))

        while self.filled_issue_flow.count():
            it = self.filled_issue_flow.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._filled_issue_btns = []
        issue_specs = [
            ('', f'全部（{len(by_town)}）'),
            ('incomplete', f'⚠ 有缺漏（{c_inc}）'),
            ('complete', f'✓ 資料完整（{c_comp}）'),
            ('path', f'缺路徑/設備（{c_path}）'),
            ('defect', f'缺本期劣化（{c_def}）'),
            ('height', f'缺本期淨高（{c_hgt}）'),
            ('custom', f'缺自訂資料（{c_cus}）'),
            ('flags', f'缺基本檢核（{c_flg}）'),
        ]
        for code, lbl in issue_specs:
            btn = QPushButton(lbl)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(self._pill_style(code == self._filled_issue_filter))
            btn.clicked.connect(lambda _=False, c=code: self.set_filled_issue_filter(c))
            self.filled_issue_flow.addWidget(btn)
            self._filled_issue_btns.append(btn)

        filtered = [item for item in by_town if self._matches_filled_issue(item, self._filled_issue_filter)]
        area_txt = f'【{self._filled_sheet_filter}】' if self._filled_sheet_filter else '全部鄉鎮'
        legacy_note = '' if metrics.completeness_available else '｜ℹ 雲端請更新 Code.gs v6.6.0 以啟用完整欄位檢核'
        self.filled_summary_lbl.setText(
            f'{area_txt}已填寫 {len(by_town)} 座（✓ 資料完整 {c_comp} 座｜⚠ 有缺漏 {c_inc} 座）｜目前顯示 {len(filtered)} 座{legacy_note}'
        )

        if filtered:
            self.filled_table.setRowCount(len(filtered))
            self.filled_table.show()
            green_fg = QColor('#4ade80' if dark else '#15803d')
            amber_fg = QColor('#fbbf24' if dark else '#b45309')
            red_fg = QColor('#f87171' if dark else '#dc2626')
            muted_fg = QColor(theme.tokens()['text_muted'])

            for r_i, item in enumerate(filtered):
                serial_txt = str(item.get('serial') or (r_i + 1))
                src_txt = '程式' if item.get('done_kind') == 'program' else '手動填寫'
                tip = str(item.get('tooltip') or '')
                if item.get('non_water'):
                    h_note = '非跨水免檢'
                elif item.get('height_now'):
                    h_note = str(item.get('height_now'))[:14]
                else:
                    h_note = '缺淨高'
                if item.get('photos_no'):
                    h_note = f'{h_note}｜照片:否'

                for c_i, txt in (
                    (0, serial_txt),
                    (1, str(item.get('sheet') or '')),
                    (2, str(item.get('name') or '')),
                    (3, str(item.get('inventory_id') or '（缺 ID）')),
                    (4, f"{item.get('spans', 0)} 孔"),
                    (5, src_txt),
                    (6, str(item.get('summary') or '')),
                    (7, h_note),
                ):
                    it = QTableWidgetItem(txt)
                    it.setToolTip(tip)
                    if c_i in (0, 3, 4, 5, 7):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c_i == 6:
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        if item.get('complete'):
                            it.setForeground(green_fg)
                        else:
                            it.setForeground(amber_fg)
                    elif c_i == 3 and not item.get('inventory_id'):
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        it.setForeground(red_fg)
                    elif c_i == 7:
                        if item.get('non_water'):
                            it.setForeground(muted_fg)
                        elif '缺淨高' in h_note or '照片:否' in h_note:
                            it.setForeground(amber_fg)
                    self.filled_table.setItem(r_i, c_i, it)
            self._fit_table_height(self.filled_table, len(filtered), row_h=27, max_h=400)
        else:
            self.filled_table.setRowCount(0)
            self.filled_table.hide()
        self._sync_stack_size_policies(self.center_stack.currentIndex())

    # ── 主渲染入口 ──
    def render_metrics(self, metrics: DashboardMetrics | None, *, source_label: str = '', updated_at: str = ''):
        self._last_metrics = metrics
        self._last_source_label = source_label
        self._last_updated_at = updated_at
        self._populate_month_combo(metrics)

        if metrics is None or metrics.total <= 0:
            self.scope_hint_lbl.setText('目前檢視：尚未載入統計資料')
            self.kpi_insp_title.setText('外業檢測完成（網站上傳）')
            self.kpi_insp_big.setText('—')
            self.kpi_insp_thermo.set_pct(0.0)
            self.kpi_insp_sub.setText('尚未計算（按「檢測進度計算」或「更新最新檢測進度」）')
            self.kpi_insp_foot.setText('')
            self.kpi_fill_title.setText('系統填寫完成（總表登錄）')
            self.kpi_fill_big.setText('—')
            self.kpi_fill_thermo.set_pct(0.0)
            self.kpi_fill_sub.setText('尚未計算')
            self.kpi_fill_foot.setText('')
            self.kpi_gap_title.setText('檢測與填寫落差（已檢未填）')
            self.kpi_gap_big.setText('—')
            self.kpi_gap_sub.setText('已外業檢測上傳但尚未完成系統填寫')
            self.kpi_gap_foot.setText('')
            self.kpi_eta_title.setText('預估檢測完成時間')
            self.kpi_eta_remain_badge.setText('待計算')
            self.kpi_eta_work_date.setText('—')
            self.kpi_eta_work_meta.setText('尚無檢測速率資料')
            self.kpi_eta_cal_date.setText('—')
            self.kpi_eta_cal_meta.setText('尚無週橋孔統計')
            self.kpi_eta_foot.setText('')
            self.scan_meta_badge.setText('尚無排程快取')
            self.town_table.setRowCount(0)
            self.town_table.hide()
            self.town_empty_lbl.show()
            self.week_pager_bar.hide()
            self.week_table.setRowCount(0)
            self.week_table.hide()
            self.week_empty_lbl.show()
            self.forecast_banner.setText('尚未取得網站檢測日期（請先按「🔍 更新最新檢測進度」）')
            self.btn_view_filled.setText('✅ 已填寫橋梁清單（0 座）')
            self.btn_view_backlog.setText('📝 已檢測未填寫清單（0 座）')
            self.btn_view_uninspected.setText('🚧 尚未檢測橋梁清單（0 座）')
            self.filled_table.setRowCount(0)
            self.filled_table.hide()
            self.backlog_table.setRowCount(0)
            self.backlog_table.hide()
            self.uninsp_table.setRowCount(0)
            self.uninsp_table.hide()
            return

        meta_parts = []
        if source_label:
            meta_parts.append(source_label)
        if metrics.first_inspect_date:
            meta_parts.append(f'開工日 {metrics.first_inspect_date}')
        if metrics.last_scan_date:
            meta_parts.append(f'上次掃描 {metrics.last_scan_date}')
        if updated_at:
            meta_parts.append(f'更新 {updated_at}')
        self.scan_meta_badge.setText('｜'.join(meta_parts) if meta_parts else '已計算總表統計')

        if self._stats_mode == 'monthly' and self._selected_month in metrics.by_month:
            self._render_monthly_view(metrics, self._selected_month)
        else:
            self._render_overall_view(metrics)
        self._render_uninspected_section(metrics)
        self._render_filled_section(metrics)
        self._sync_stack_size_policies(self.center_stack.currentIndex())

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

