"""v6.5 工作進度溫度計共用介面（主視窗頂部第三個滑軌頁）。

整合「寫入總表設定」與主管級「工作進度溫度計」儀表板：
1. 頂部寫入總表設定條（本機 Excel ／ Google 試算表切換、更新最新檢測進度、重新掃描、檢測進度計算、開啟試算表、同步設定、輸出Excel檔、建立新橋梁總表作業、規則與顏色說明彈窗）。
2. 統計範圍切換條（總體統計 ⇄ 月份統計＋各鄉鎮單月完成數）。
3. 四張主管 KPI 儀表卡（外業檢測完成、系統填寫完成、檢測與填寫落差、預估檢測完成時間附工作日／日曆天說明彈窗）。
4. 中央主視圖切換區（免向下捲動即於畫面正中央直接切換檢視，並支援收合）：
   - 進度總覽：左欄各鄉鎮市工作進度溫度計＋右欄週／月橋梁檢測進度（依內容精準自動貼合高度、超過 6 週自動啟用 6 週分頁切換）。
   - 已檢測未填寫清單：可依鄉鎮市膠囊即時切換篩選。
   - 尚未檢測橋梁清單：可依鄉鎮市膠囊及 A/B 裝備／缺 ID 即時切換篩選。
5. 底部可拖拉、可收合「紀錄（掃描過程與錯誤提示）」面板。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter, QTableWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from .progress_dashboard_build import ProgressDashboardBuildMixin
from .progress_dashboard_style import _DashboardStyleMixin
from .progress_dashboard_render import _DashboardRenderMixin
from ..core.progress_tracker import DashboardMetrics


from .progress_widgets import THERMO_HEAT_COLORS, WEEK_PAGE_SIZE, ThermometerBarWidget, _SpanBarCell   # noqa: F401（相容舊匯入）


class ProgressDashboardWidget(ProgressDashboardBuildMixin, _DashboardStyleMixin, _DashboardRenderMixin, QWidget):
    """主視窗第三段滑軌共用介面：「工作進度溫度計」。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self._last_metrics: DashboardMetrics | None = None
        self._last_source_label: str = ''
        self._last_updated_at: str = ''
        self._stats_mode: str = 'overall'       # 'overall' | 'monthly'
        self._selected_month: str = ''          # 'YYYY-MM'
        self._center_view: str = 'overview'     # 'overview' | 'filled' | 'backlog' | 'uninspected'
        self._center_expanded: bool = True
        self._week_page: int = 0
        self._week_show_all: bool = False
        self._filled_sheet_filter: str = ''     # '' = 全部
        self._filled_issue_filter: str = ''     # '' | 'incomplete' | 'complete' | 'path' | 'defect' | 'height' | 'custom' | 'flags'
        self._backlog_sheet_filter: str = ''    # '' = 全部
        self._uninsp_sheet_filter: str = ''     # '' = 全部
        self._filled_filter_btns: list[QPushButton] = []
        self._filled_issue_btns: list[QPushButton] = []
        self._backlog_filter_btns: list[QPushButton] = []
        self._uninsp_filter_btns: list[QPushButton] = []
        self._build_ui()
        self.apply_theme()

    # ── UI 建構 ──
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        # 底部比照「填報作業」配置可拖拉、可收合之「紀錄」面板
        log_box = QWidget(self)
        log_lay = QVBoxLayout(log_box)
        log_lay.setContentsMargins(6, 2, 6, 4)
        log_lay.setSpacing(2)
        log_head = QHBoxLayout()
        log_head.setContentsMargins(0, 0, 0, 0)
        log_head.setSpacing(6)
        self.log_toggle = QToolButton()
        self.log_toggle.setText('紀錄（掃描過程與錯誤提示）')
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setAutoRaise(True)
        self.log_toggle.setToolTip('收合／展開下方掃描紀錄面板')
        self.log_clear_btn = QPushButton('清空紀錄')
        self.log_clear_btn.setFixedHeight(22)
        self.log_clear_btn.clicked.connect(lambda: self.log_output.clear())
        log_head.addWidget(self.log_toggle)
        log_head.addStretch()
        log_head.addWidget(self.log_clear_btn)
        self.log_output = QPlainTextEdit(readOnly=True)
        self.log_output.setFont(QFont('Consolas', 9))
        self.log_output.setPlaceholderText('執行「🔍 更新最新檢測進度」或「📊 檢測進度計算」時，每頁掃描進度與錯誤訊息將即時記錄於此…')
        log_lay.addLayout(log_head)
        log_lay.addWidget(self.log_output, 1)

        self.v_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.v_splitter.addWidget(self.scroll)
        self.v_splitter.addWidget(log_box)
        self.v_splitter.setStretchFactor(0, 9)
        self.v_splitter.setStretchFactor(1, 1)
        self.v_splitter.setSizes([770, 90])
        outer.addWidget(self.v_splitter, 1)

        def _toggle_log(visible: bool):
            self.log_output.setVisible(visible)
            self.log_clear_btn.setVisible(visible)
            self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
            self.v_splitter.setSizes([700, 125] if visible else [820, 28])
        self.log_toggle.toggled.connect(_toggle_log)

        page = QWidget()
        self.scroll.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 6, 10, 8)
        root.setSpacing(6)

        self._build_ui_top_bar(page, root)
        self._build_ui_batch_panel(root)
        self._build_ui_scope_bar(page, root)
        self._build_ui_kpi_cards(root)
        self._build_ui_center_switch(page, root)
        self._build_ui_overview_view(root)
        self._build_ui_backlog_view()
        self._build_ui_uninspected_view()
        self._build_ui_filled_view(root)

    # ── 中央視圖與收合控制 ──
    def current_center_view(self) -> str:
        return self._center_view

    def _sync_overview_height(self):
        """讓雙欄進度總覽依左右兩表實際內容精準貼合高度，不擠壓亦不留底部多餘空白。"""
        split = getattr(self, '_overview_split', None)
        if split is None:
            return
        self.town_box.adjustSize()
        self.week_box.adjustSize()
        th = self.town_box.sizeHint().height()
        wh = self.week_box.sizeHint().height()
        target = max(120, th, wh)
        split.setMinimumHeight(target)
        split.setMaximumHeight(target)

    def _sync_stack_size_policies(self, active_idx: int):
        """讓 QStackedWidget 只依目前顯示頁自動調整高度，避免受其他隱藏頁影響產生多餘留白。"""
        if active_idx == 0:
            self._sync_overview_height()
        for i in range(self.center_stack.count()):
            w = self.center_stack.widget(i)
            if w is None:
                continue
            if i == active_idx:
                w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            else:
                w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.center_stack.adjustSize()
        self.center_stack.updateGeometry()

    def set_center_view(self, view: str, *, expand: bool = True):
        """切換畫面正中央展示的統計／清單視圖（'overview' | 'filled' | 'backlog' | 'uninspected'），免捲動找資料。"""
        idx_map = {'overview': 0, 'backlog': 1, 'uninspected': 2, 'filled': 3}
        if view not in idx_map:
            view = 'overview'
        self._center_view = view
        idx = idx_map[view]
        self.center_stack.setCurrentIndex(idx)
        self._sync_stack_size_policies(idx)
        btn_map = {
            'overview': self.btn_view_overview,
            'filled': self.btn_view_filled,
            'backlog': self.btn_view_backlog,
            'uninspected': self.btn_view_uninspected,
        }
        target_btn = btn_map[view]
        if not target_btn.isChecked():
            target_btn.blockSignals(True)
            target_btn.setChecked(True)
            target_btn.blockSignals(False)
        if expand and not self._center_expanded:
            self.center_collapse_btn.setChecked(True)
        # 確保切換後捲動條停在最上方（直接看到中央資料）
        if self.scroll.verticalScrollBar() is not None:
            self.scroll.verticalScrollBar().setValue(0)

    def _on_center_expand_toggled(self, expanded: bool):
        self._center_expanded = bool(expanded)
        self.center_stack.setVisible(self._center_expanded)
        self.center_collapse_btn.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.center_collapse_btn.setText('收合資料區' if expanded else '展開資料區')

    # ── 表格自動貼合內容高度（消除底部多餘留白） ──
    @staticmethod
    def _fit_table_height(table: QTableWidget, row_count: int, *, row_h: int = 28, max_h: int = 380):
        header_h = max(28, table.horizontalHeader().sizeHint().height() or 28)
        rows = max(1, int(row_count))
        content_h = header_h + rows * row_h + 4
        target = min(max_h, content_h)
        table.setMinimumHeight(target)
        table.setMaximumHeight(target)

    # ── 週次 6 週分頁控制 ──
    def _step_week_page(self, delta: int):
        if self._last_metrics is None:
            return
        total = len(self._last_metrics.weekly_spans or [])
        pages = max(1, (total + WEEK_PAGE_SIZE - 1) // WEEK_PAGE_SIZE)
        self._week_page = max(0, min(pages - 1, self._week_page + delta))
        self._render_weekly_table(self._last_metrics)

    def _on_week_show_all_toggled(self, on: bool):
        self._week_show_all = bool(on)
        self.btn_week_show_all.setText('改每頁 6 週' if on else '全部')
        if self._last_metrics is not None and self._stats_mode == 'overall':
            self._render_weekly_table(self._last_metrics)

    # ── 統計範圍切換（總體 ⇄ 月份） ──
    @staticmethod
    def _format_month_label(ym: str) -> str:
        s = str(ym or '').strip()
        if len(s) == 7 and s[4] == '-' and s[:4].isdigit() and s[5:7].isdigit():
            return f'{s[:4]}年{int(s[5:7]):02d}月'
        return s or '未選擇月份'

    def current_stats_scope(self) -> tuple[str, str]:
        return self._stats_mode, self._selected_month

    def set_stats_scope(self, mode: str, month: str = ''):
        want_monthly = (mode == 'monthly')
        if want_monthly and self._last_metrics and self._last_metrics.available_months:
            self._stats_mode = 'monthly'
            if month and month in self._last_metrics.by_month:
                self._selected_month = month
            elif self._selected_month not in self._last_metrics.by_month:
                self._selected_month = self._last_metrics.available_months[0]
        elif want_monthly and not self._last_metrics:
            self._stats_mode = 'monthly'
            if month:
                self._selected_month = month
        else:
            self._stats_mode = 'overall'

        self.scope_overall_rb.blockSignals(True)
        self.scope_monthly_rb.blockSignals(True)
        self.scope_overall_rb.setChecked(self._stats_mode == 'overall')
        self.scope_monthly_rb.setChecked(self._stats_mode == 'monthly')
        self.scope_overall_rb.blockSignals(False)
        self.scope_monthly_rb.blockSignals(False)

        has_months = bool(self._last_metrics and self._last_metrics.available_months)
        self.month_combo.setEnabled(self._stats_mode == 'monthly' and has_months)
        if self._selected_month:
            idx = self.month_combo.findData(self._selected_month)
            if idx >= 0:
                self.month_combo.blockSignals(True)
                self.month_combo.setCurrentIndex(idx)
                self.month_combo.blockSignals(False)

        if self._last_metrics is not None:
            self.render_metrics(
                self._last_metrics,
                source_label=self._last_source_label,
                updated_at=self._last_updated_at,
            )

    def _on_scope_toggled(self, overall_checked: bool):
        if overall_checked:
            self.set_stats_scope('overall')
        else:
            ym = str(self.month_combo.currentData() or self._selected_month or '')
            self.set_stats_scope('monthly', ym)

    def _on_month_selected(self, _index: int):
        ym = str(self.month_combo.currentData() or '')
        if ym:
            self.set_stats_scope('monthly', ym)

    def _on_week_table_clicked(self, row: int, _col: int):
        if self._stats_mode != 'monthly':
            return
        it = self.week_table.item(row, 0)
        if it is None:
            return
        ym = str(it.data(Qt.ItemDataRole.UserRole) or '')
        if ym and ym != self._selected_month:
            self.set_stats_scope('monthly', ym)

    def _populate_month_combo(self, metrics: DashboardMetrics | None):
        months = list(metrics.available_months) if (metrics and metrics.available_months) else []
        self.month_combo.blockSignals(True)
        self.month_combo.clear()
        if not months:
            self.month_combo.addItem('尚無月份資料', '')
            self.month_combo.setEnabled(False)
            self._selected_month = ''
            if self._stats_mode == 'monthly':
                self._stats_mode = 'overall'
                self.scope_overall_rb.blockSignals(True)
                self.scope_monthly_rb.blockSignals(True)
                self.scope_overall_rb.setChecked(True)
                self.scope_overall_rb.blockSignals(False)
                self.scope_monthly_rb.blockSignals(False)
            self.scope_monthly_rb.setEnabled(False)
        else:
            self.scope_monthly_rb.setEnabled(True)
            for ym in months:
                entry = metrics.by_month.get(ym, {})
                lbl = (
                    f"{self._format_month_label(ym)}（外業 {entry.get('inspected', 0)} 座 / "
                    f"{entry.get('inspected_spans', 0)} 孔）"
                )
                self.month_combo.addItem(lbl, ym)
            if self._selected_month not in months:
                self._selected_month = months[0]
            idx = self.month_combo.findData(self._selected_month)
            if idx >= 0:
                self.month_combo.setCurrentIndex(idx)
            self.month_combo.setEnabled(self._stats_mode == 'monthly')
        self.month_combo.blockSignals(False)

    def set_backlog_sheet_filter(self, sheet: str):
        self._backlog_sheet_filter = str(sheet or '')
        if self._last_metrics is not None:
            blist, scope_lbl = self._current_backlog_info()
            self._render_backlog_section(blist, scope_label=scope_lbl)

    def set_uninspected_sheet_filter(self, sheet: str):
        self._uninsp_sheet_filter = str(sheet or '')
        if self._last_metrics is not None:
            self._render_uninspected_section(self._last_metrics)

    def _current_backlog_info(self) -> tuple[list[dict], str]:
        if self._last_metrics is None:
            return [], ''
        if self._stats_mode == 'monthly' and self._selected_month in self._last_metrics.by_month:
            entry = self._last_metrics.by_month[self._selected_month]
            return list(entry.get('backlog_list') or []), self._format_month_label(self._selected_month)
        return list(self._last_metrics.backlog_list or []), ''

    def show_scan_feedback(self, message: str, *, kind: str = 'warn'):
        text = str(message or '').strip()
        if not text:
            self.clear_scan_feedback()
            return
        self._feedback_kind = kind
        self._style_feedback_bar(kind)
        self.scan_feedback_label.setText(text)
        self.scan_feedback_frame.show()

    def clear_scan_feedback(self):
        self._feedback_kind = ''
        self.scan_feedback_label.setText('')
        self.scan_feedback_frame.hide()

    def append_log(self, line: str):
        if hasattr(self, 'log_output') and self.log_output is not None:
            self.log_output.appendPlainText(str(line))
            sb = self.log_output.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

