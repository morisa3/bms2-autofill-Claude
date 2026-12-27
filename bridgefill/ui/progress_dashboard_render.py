"""工作進度：各區塊繪製（預估完工、週進度、已填／未填清單、總體與月份檢視）。

（由 progress_dashboard.py 拆出；ProgressDashboardWidget 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QTableWidgetItem

from . import theme
from .progress_dashboard_views import _DashboardViewsMixin
from .progress_widgets import ITEM_ROLE, WEEK_PAGE_SIZE, _SpanBarCell
from ..core.progress_tracker import DashboardMetrics

WAIT_WARN, WAIT_BAD = 7, 20                      # 已等待天數：7 天以上提醒、超過 20 天標紅
INKS = {'red': ('#c42b1c', '#f87171'), 'amber': ('#a14a00', '#fbbf24'), 'green': ('#107c10', '#4ade80')}     # （日間, 夜間）
ISSUES = (('', '全部'), ('incomplete', '有缺漏'), ('complete', '資料完整'), ('path', '缺路徑/設備'), ('defect', '缺本期劣化'),
          ('height', '缺本期淨高'), ('custom', '缺自訂資料'), ('flags', '缺基本檢核'))


def ink(name):
    return INKS[name][theme.is_dark()]


class _DashboardRenderMixin(_DashboardViewsMixin):
    # ── 預估完成 ──
    def _render_eta_card(self, metrics: DashboardMetrics):
        fc = metrics.forecast or {}
        work_date = str(fc.get('estimated_finish_date_workday') or '')
        cal_date = str(fc.get('estimated_finish_date') or '')
        self.kpi_eta_work_meta.setText('工作日')
        self.kpi_eta_cal_meta.setText('日曆天')
        for label in (self.kpi_eta_work_meta, self.kpi_eta_cal_meta, self.kpi_eta_foot):
            label.setToolTip('')
        if metrics.remaining_spans <= 0 and metrics.active_total > 0:
            self.kpi_eta_work_date.setText('已完工')
            self.kpi_eta_cal_date.setText('已完工')
            self.kpi_eta_foot.setText('需檢測的橋都已完成外業檢測')
            return
        left = f'剩 {metrics.remaining_bridges} 座／{metrics.remaining_spans} 孔'
        if not (cal_date or work_date):
            self.kpi_eta_work_date.setText('待掃描')
            self.kpi_eta_cal_date.setText('待掃描')
            self.kpi_eta_foot.setText(f'{left}，按「更新最新檢測進度」後推估')
            return
        self.kpi_eta_work_date.setText(work_date or '—')
        self.kpi_eta_cal_date.setText(cal_date or '—')
        if work_date and fc.get('estimated_workdays') is not None:
            holidays = int(fc.get('workday_holidays_skipped') or 0)
            self.kpi_eta_work_meta.setText(f'工作日（需 {fc["estimated_workdays"]} 天）')
            self.kpi_eta_work_meta.setToolTip((f'跨 {fc["workday_calendar_days"]} 天・' if fc.get('workday_calendar_days') is not None else '')
                                              + (f'已扣國定假 {holidays} 天' if holidays else '期間沒有平日國定假'))
        if cal_date and fc.get('estimated_days') is not None:
            self.kpi_eta_cal_meta.setText(f'日曆天（需 {fc["estimated_days"]} 天）')
            if fc.get('estimated_weeks') is not None:
                self.kpi_eta_cal_meta.setToolTip(f'約 {fc["estimated_weeks"]:.1f} 週')
        rate = float(fc.get('recent_workday_rate') or 0.0) or float(fc.get('overall_workday_rate') or 0.0)
        ab = metrics.ab_remaining_count
        self.kpi_eta_foot.setText(f'近 4 週 {rate:.1f} 孔/日，{left}' + (f'（A/B 裝備 {ab} 座）' if ab else ''))
        self.kpi_eta_foot.setToolTip(
            f'全期週均 {float(fc.get("overall_spans_per_week") or 0):.1f} 孔（{int(fc.get("active_weeks") or 0)} 週、'
            f'{int(fc.get("work_days") or 0)} 出勤天）｜最新週 {int(fc.get("latest_week_spans") or 0)} 孔')

    # ── 週橋孔進度（超過 6 週自動分頁） ──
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

    # ── 三個橋梁清單 ──
    def _render_lists(self):
        m = self._last_metrics
        backlog, _scope = self._current_backlog_info()
        known = {str(s.get('sheet') or '') for s in m.by_sheet or []} | {
            self._sheet_of(i) for i in [*backlog, *(m.uninspected_list or []), *(m.filled_list or [])]}
        if self._sheet_filter not in known:                 # 換了總表：原本選的鄉鎮不存在
            self._sheet_filter = ''
        self._render_backlog_section(backlog)
        self._render_uninspected_section(m)
        self._render_filled_section(m)
        self._sync_head()

    @staticmethod
    def _sheet_of(item):
        return str(item.get('sheet') or '未分類')

    def _in_town(self, items):
        return [i for i in items if not self._sheet_filter or self._sheet_of(i) == self._sheet_filter]

    @staticmethod
    def _fill_list(table, items, cells_of):
        """cells_of(item) → 各欄（文字, 顏色或 None, 滑鼠提示）；有顏色的字加粗，橋名一律加粗。"""
        bold = QFont(table.font())
        bold.setBold(True)
        table.clearContents()
        table.setRowCount(len(items))
        for row, item in enumerate(items):
            cells = [*cells_of(item), ('開啟', None, '本期掃描過就直接開啟；還沒掃描會把 ID 填入搜尋欄')]
            for col, (text, color, tip) in enumerate(cells):
                cell = QTableWidgetItem(text)
                if color:
                    cell.setForeground(QColor(color))
                if color or col == 0:
                    cell.setFont(bold)
                if tip:
                    cell.setToolTip(tip)
                if col == 0:
                    cell.setData(ITEM_ROLE, item)
                table.setItem(row, col, cell)
        table.setVisible(bool(items))

    @staticmethod
    def _basic(item, tip=''):
        """每個清單共用的前四欄。"""
        number = str(item.get('inventory_id') or '')
        serial = f'總表序號 {item["serial"]}' if item.get('serial') else ''
        return [(str(item.get('name') or ''), None, tip or serial), (str(item.get('sheet') or ''), None, tip),
                (number or '缺 ID', None if number else ink('red'), tip), (str(item.get('spans') or 0), None, tip)]

    def _render_backlog_section(self, blist: list[dict]):
        rows = self._in_town(blist)
        self._shown['backlog'] = rows

        def cells(item):
            wait = int(item.get('days_waiting') or 0)
            return [*self._basic(item), (str(item.get('inspect_date') or ''), None, ''),
                    (f'{wait} 天', ink('red') if wait > WAIT_BAD else ink('amber') if wait >= WAIT_WARN else None, '')]
        self._fill_list(self.backlog_table, rows, cells)
        self.backlog_note.setText('' if rows else '沒有已檢測、還沒填寫的橋。')
        self.backlog_note.setVisible(not rows)

    def _render_uninspected_table_only(self, *_args):
        if self._last_metrics is not None:
            self._render_uninspected_section(self._last_metrics)
            self._sync_head()

    def _render_uninspected_section(self, metrics: DashboardMetrics):
        everything = list(metrics.uninspected_list or [])
        town = self._in_town(everything)
        rows = [i for i in town if (i.get('is_ab') or not self.chk_uninsp_ab.isChecked())
                and (i.get('missing_id') or not self.chk_uninsp_noid.isChecked())]
        self._shown['uninspected'], self._totals['uninspected'] = rows, len(town)

        def cells(item):
            tags = [text for text, on in (('A/B 裝備', item.get('is_ab')), ('缺 ID', item.get('missing_id')),
                                          ('已手填、系統尚無檢測', item.get('manual_hint'))) if on]
            tip = (f"總表已手填（{item['manual_hint']}），但網站尚無本期檢測紀錄（系統檢測完成日期空白），仍列為尚未檢測"
                   if item.get('manual_hint') else '')
            color = ink('red') if item.get('missing_id') else ink('amber') if tags else None
            path = str(item.get('access_path') or '—')
            return [*self._basic(item), (path, None, path), ('／'.join(tags) or '未檢測', color, tip)]
        self._fill_list(self.uninsp_table, rows, cells)
        self.uninsp_note.setText('' if rows else '目前篩選條件下沒有符合的橋。' if everything else '需檢測的橋都已完成外業檢測！')
        self.uninsp_note.setVisible(not rows)

    def set_filled_issue_filter(self, code: str):
        self._filled_issue_filter = str(code or '')
        if self._last_metrics is not None:
            self._render_filled_section(self._last_metrics)
            self._sync_head()

    @staticmethod
    def _matches_filled_issue(item: dict, code: str) -> bool:
        if code in ('complete', 'incomplete'):
            return bool(item.get('complete')) == (code == 'complete')
        codes = set(item.get('issue_codes') or ())
        return not code or (bool(codes & {'path', 'aux'}) if code == 'path' else code in codes)

    def _render_filled_section(self, metrics: DashboardMetrics):
        town = self._in_town(list(metrics.filled_list or []))
        count = {code: sum(self._matches_filled_issue(i, code) for i in town) for code, _label in ISSUES}
        self.issue_pick.clear()
        for code, label in ISSUES:
            self.issue_pick.addItem(f'{label}（{count[code]}）', code)
        self.issue_pick.setCurrentIndex(self.issue_pick.findData(self._filled_issue_filter))
        rows = [i for i in town if self._matches_filled_issue(i, self._filled_issue_filter)]
        self._shown['filled'], self._totals['filled'] = rows, len(town)
        self._totals['incomplete'] = count['incomplete'] if metrics.completeness_available else 0      # 雲端程式太舊時不知道缺項
        program = sum(i.get('done_kind') == 'program' for i in town)
        self.filled_note.setText(f'程式填寫 {program} 座｜手動填寫 {len(town) - program} 座｜目前列出 {len(rows)} 座'
                                 + ('' if metrics.completeness_available else '｜雲端請更新 Code.gs v6.6.0 以啟用完整欄位檢核'))

        def cells(item):
            tip = str(item.get('tooltip') or '')
            if item.get('non_water'):
                height, bad = '非跨水免檢', False
            else:
                height, bad = str(item.get('height_now') or '缺淨高')[:14], not item.get('height_now')
            if item.get('photos_no'):
                height, bad = f'{height}｜照片:否', True
            done = str(item.get('done_date') or '') or ('程式' if item.get('done_kind') == 'program' else '手動填寫')
            return [*self._basic(item, tip), (str(item.get('inspect_date') or '—'), None, tip), (done, None, tip),
                    (str(item.get('summary') or ''), ink('green' if item.get('complete') else 'amber'), tip),
                    (height, ink('amber') if bad else None, tip)]
        self._fill_list(self.filled_table, rows, cells)

    # ── 右邊大卡的標題、標籤、鄉鎮選單與數字 ──
    def _sync_head(self):
        view, m = self._center_view, self._last_metrics
        backlog, scope = self._current_backlog_info()
        rows = self._shown.get(view, [])
        lead = f'{scope} ' if scope else ''
        self.btn_view_backlog.setText(f'待填寫 {len(self._shown.get("backlog", []))}')
        self.btn_view_filled.setText(f'已填寫 {self._totals.get("filled", 0)}')
        self.btn_view_uninspected.setText(f'尚未檢測 {self._totals.get("uninspected", 0)}')
        self.btn_view_week.setText('各月產能' if scope else '週產能')
        self.view_title.setText({
            'backlog': f'現在要處理：{lead}已檢測、還沒填寫 {len(rows)} 座', 'filled': f'已填寫 {self._totals.get("filled", 0)} 座',
            'uninspected': f'尚未檢測 {len(rows)} 座', 'overview': f'{lead}各鄉鎮明細',
            'week': '各月份檢測進度（點月份可切換）' if scope else '週橋梁檢測進度（橋孔）'}[view])
        tag = ''
        if view == 'backlog' and rows:
            tag = f'最久等待 {max(int(i.get("days_waiting") or 0) for i in rows)} 天'
        elif view == 'uninspected' and any(i.get('is_ab') for i in rows):
            tag = f'A/B 裝備 {sum(bool(i.get("is_ab")) for i in rows)} 座'
        self.view_tag.setText(tag)
        self.view_tag.setVisible(bool(tag))
        missing = self._totals.get('incomplete', 0)
        self.kpi_missing_btn.setText(f'⚠ 表單缺項 {missing} 座')
        self.kpi_missing_btn.setVisible(view == 'filled' and missing > 0)
        source = {'backlog': backlog, 'uninspected': m.uninspected_list if m else [], 'filled': m.filled_list if m else []}.get(view)
        self.town_pick.setVisible(source is not None)
        if source is not None:
            count = {}
            for item in source or []:
                count[self._sheet_of(item)] = count.get(self._sheet_of(item), 0) + 1
            sheets = [str(s.get('sheet') or '') for s in (m.by_sheet if m else [])]
            self.town_pick.clear()
            self.town_pick.addItem('全部鄉鎮', '')
            for sheet in dict.fromkeys([*sheets, *count]):
                self.town_pick.addItem(f'{sheet}（{count.get(sheet, 0)}）', sheet)
            self.town_pick.setCurrentIndex(max(0, self.town_pick.findData(self._sheet_filter)))

    # ── 主渲染入口 ──
    def render_metrics(self, metrics: DashboardMetrics | None, *, source_label: str = '', updated_at: str = ''):
        self._last_metrics = metrics
        self._last_source_label = source_label
        self._last_updated_at = updated_at
        self._populate_month_combo(metrics)
        self.list_status.set_quiet(metrics is not None and metrics.total > 0)

        if metrics is None or metrics.total <= 0:
            for big, bar, sub in ((self.kpi_insp_big, self.kpi_insp_bar, self.kpi_insp_sub),
                                  (self.kpi_fill_big, self.kpi_fill_bar, self.kpi_fill_sub)):
                big.setText('—')
                bar.set_pct(0.0)
                sub.setText('尚未計算')
            self.kpi_foot.setText('按「檢測進度計算」或「更新最新檢測進度」')
            self.scan_meta_badge.setText('')
            self.kpi_eta_work_meta.setText('工作日')
            self.kpi_eta_cal_meta.setText('日曆天')
            self.kpi_eta_work_date.setText('—')
            self.kpi_eta_cal_date.setText('—')
            self.kpi_eta_foot.setText('')
            self._render_towns([], '')
            for table in (self.town_table, self.week_table, self.filled_table, self.backlog_table, self.uninsp_table):
                table.setRowCount(0)
                table.hide()
            self.town_empty_lbl.show()
            self.week_pager_bar.hide()
            self.week_empty_lbl.show()
            for note in (self.backlog_note, self.uninsp_note):
                note.setText('尚未計算。選好總表後按上方「檢測進度計算」。')
                note.show()
            self.issue_pick.clear()
            self.filled_note.setText('尚未計算。')
            self._shown, self._totals = {}, {}
            self._sync_head()
            return

        meta_parts = []
        if metrics.first_inspect_date:
            meta_parts.append(f'開工 {metrics.first_inspect_date}')
        if metrics.last_scan_date:
            meta_parts.append(f'上次掃描 {metrics.last_scan_date}')
        if updated_at:
            meta_parts.append(f'更新 {updated_at}')
        self.scan_meta_badge.setText('｜'.join(meta_parts))
        self.scan_meta_badge.setToolTip(source_label)

        if self._stats_mode == 'monthly' and self._selected_month in metrics.by_month:
            self._render_monthly_view(metrics, self._selected_month)
        else:
            self._render_overall_view(metrics)
        self._render_lists()

