"""工作進度共用介面（主視窗頂部滑軌的「工作進度」頁）。

1. 頂部工具列：選總表（Google 試算表／本機 Excel）與掃描、計算、總表工具，放不下自動換行；右側是新橋待建置。
2. 左欄：全案進度（全案累計／單月明細）、預估完成、各鄉鎮（點鄉鎮，右邊只看那個鄉鎮；「明細表」看完整數字）。
3. 右邊大卡：現在要處理的橋（待填寫，預設）、已填寫、尚未檢測、週產能，每列「開啟」直接到填報作業；表格填滿高度。
4. 底部「紀錄」：平時收成一行（顯示最新一則），掃描中或出錯時自動展開。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

from . import theme
from .feedback import mark
from .progress_dashboard_build import ProgressDashboardBuildMixin
from .progress_dashboard_style import _DashboardStyleMixin
from .progress_dashboard_render import _DashboardRenderMixin
from .progress_widgets import GAP_ROLE, ITEM_ROLE, WEEK_PAGE_SIZE, ElidedLabel
from ..core.progress_tracker import DashboardMetrics


class ProgressDashboardWidget(ProgressDashboardBuildMixin, _DashboardStyleMixin, _DashboardRenderMixin, QWidget):
    """主視窗第三段滑軌共用介面：「工作進度」。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self._last_metrics: DashboardMetrics | None = None
        self._last_source_label: str = ''
        self._last_updated_at: str = ''
        self._stats_mode: str = 'overall'       # 'overall' | 'monthly'
        self._selected_month: str = ''          # 'YYYY-MM'
        self._center_view: str = 'backlog'      # 'backlog'（預設，待辦優先）| 'filled' | 'uninspected' | 'week' | 'overview'
        self._week_page: int = 0
        self._week_show_all: bool = False
        self._sheet_filter: str = ''            # 目前選的鄉鎮，三個清單共用；'' = 全部
        self._filled_issue_filter: str = ''     # '' | 'incomplete' | 'complete' | 'path' | 'defect' | 'height' | 'custom' | 'flags'
        self._shown: dict[str, list[dict]] = {}  # 各清單目前列出的橋（標題與數字由此計算）
        self._totals: dict[str, int] = {}
        self._segments: list[QFrame] = []
        self._log_auto_opened = False             # 掃描或出錯自動展開的紀錄：成功結束後自動收回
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
        self.log_toggle.setText('紀錄')
        self.log_toggle.setCheckable(True)
        self.log_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setAutoRaise(True)
        self.log_toggle.setToolTip('收合／展開掃描過程與錯誤訊息（平時收成一行；掃描中或出錯時自動展開）')
        self.log_clear_btn = QPushButton('清空紀錄')
        self.log_clear_btn.setFixedHeight(22)
        self.log_clear_btn.clicked.connect(self._clear_log)
        self.log_latest = ElidedLabel('')
        log_head.addWidget(self.log_toggle)
        log_head.addWidget(self.log_latest, 1)
        log_head.addWidget(self.log_clear_btn)
        self.log_output = QPlainTextEdit(readOnly=True)
        self.log_output.setFont(QFont('Consolas', 9))
        self.log_output.setPlaceholderText('執行「更新最新檢測進度」或「檢測進度計算」時，每頁掃描進度與錯誤訊息將即時記錄於此…')
        log_lay.addLayout(log_head)
        log_lay.addWidget(self.log_output, 1)

        self.v_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.v_splitter.addWidget(self.scroll)
        self.v_splitter.addWidget(log_box)
        self.v_splitter.setStretchFactor(0, 9)
        self.v_splitter.setStretchFactor(1, 1)
        self._log_box = log_box
        outer.addWidget(self.v_splitter, 1)

        self.log_toggle.toggled.connect(self._show_log)
        self._show_log(False)

        page = QWidget()
        self.scroll.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 6, 10, 8)
        root.setSpacing(6)

        self._build_ui_top_bar(page, root)
        self._build_ui_batch_panel(root)
        self._build_side_cards(page)
        self._build_work_card(page)
        self._build_town_page()
        self._build_backlog_page()
        self._build_uninspected_page()
        self._build_filled_page()
        self._build_week_page()
        columns = QHBoxLayout()
        columns.setSpacing(12)
        columns.addWidget(self.side)
        columns.addWidget(self.work_card, 1)
        root.addLayout(columns, 1)
        self._fit_columns()
        self.set_center_view('backlog')                     # 打開先看待填寫的橋

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_columns()

    def _fit_columns(self):
        """左欄 300～400；右邊放不下標題與切換鈕時改成上下兩排。"""
        side = max(300, min(400, self.width() * 27 // 100))
        self.side.setFixedWidth(side)
        down = self.width() - side < 960
        self.work_head.setDirection(QBoxLayout.Direction.TopToBottom if down else QBoxLayout.Direction.LeftToRight)

    # ── 開啟清單中的橋 ──
    def _open_row(self, table, row):
        cell = table.item(row, 0)
        if cell is not None:
            self._open_bridge(cell.data(ITEM_ROLE))

    def _open_bridge(self, item):
        """本期掃描過的直接開啟紀錄；還沒掃描的把 ID 填入搜尋欄，由使用者按「開始掃描」。"""
        number, name = str(item.get('inventory_id') or ''), str(item.get('name') or '')
        sessions, book = self.owner.history_sessions()
        year = str(self.owner.this_year())
        same = [s for s in sessions if str(s.get('date') or '')[:4] >= year
                and (str(s.get('inventory_id') or '') == number if number and s.get('inventory_id') else s.get('bridge') == name)]
        if same:
            self.owner.open_scanned_bridge(max(same, key=lambda s: (s.get('book') == book, str(s.get('date') or ''))))
            return
        self.owner.bridge_name.setText(number or name)
        self.owner.set_workspace_mode(0)
        theme.show_toast(self.owner, f'「{name}」本期還沒掃描：已填入搜尋欄，按「開始掃描」讀取網站', kind='info')

    # ── 底部紀錄：平時一行，掃描中或出錯時自動展開 ──
    def _show_log(self, visible: bool):
        self.log_output.setVisible(visible)
        self.log_clear_btn.setVisible(visible)
        self.log_latest.setVisible(not visible)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
        self._log_box.setMaximumHeight(16777215 if visible else self.log_toggle.sizeHint().height() + 8)
        if visible:
            self.v_splitter.setSizes([700, 140])
        else:
            self._log_auto_opened = False

    def _clear_log(self):
        self.log_output.clear()
        self.log_latest.setText('')

    def open_log(self):
        """掃描開始或出錯：展開紀錄。"""
        if not self.log_toggle.isChecked():
            self.log_toggle.setChecked(True)
            self._log_auto_opened = True

    def close_auto_log(self):
        """順利結束：收回自動展開的紀錄（使用者自己展開的不動）。"""
        if self._log_auto_opened:
            self.log_toggle.setChecked(False)

    # ── 右邊大卡的切換 ──
    def current_center_view(self) -> str:
        return self._center_view

    def set_center_view(self, view: str):
        """切換右邊大卡的內容：backlog 待填寫、filled 已填寫、uninspected 尚未檢測、week 週產能、overview 各鄉鎮明細表。"""
        pages = {'overview': 0, 'backlog': 1, 'uninspected': 2, 'filled': 3, 'week': 4}
        self._center_view = view if view in pages else 'backlog'
        self.center_stack.setCurrentIndex(pages[self._center_view])
        self.view_buttons[self._center_view].setChecked(True)
        self._sync_head()

    def set_sheet_filter(self, sheet: str):
        """只看一個鄉鎮（空字串＝全部）；三個清單與左邊的鄉鎮選取一起更新。"""
        self._sheet_filter = str(sheet or '')
        for row in self.town_rows():
            row.setChecked(row.sheet == self._sheet_filter)
        if self._last_metrics is not None:
            self._render_lists()

    def town_rows(self):
        return [self.town_list.itemAt(i).widget() for i in range(self.town_list.count() - 1)]

    def _on_town_row(self, sheet):
        """點左邊的鄉鎮：右邊只看它；再點一次恢復全部。"""
        self.set_sheet_filter('' if sheet == self._sheet_filter else sheet)
        if self._center_view in ('week', 'overview'):
            self.set_center_view('backlog')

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

        self.month_combo.setVisible(self._stats_mode == 'monthly')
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
        self.month_combo.setVisible(self._stats_mode == 'monthly')

    def _on_town_table_clicked(self, row: int, col: int):
        """點「落差」：切到已檢測未填寫清單，只看該鄉鎮（合計列看全部）。"""
        item = self.town_table.item(row, col)
        sheet = item.data(GAP_ROLE) if item is not None else None
        if sheet is not None:
            self.set_sheet_filter(sheet)
            self.set_center_view('backlog')

    def show_incomplete(self):
        """「表單缺項」標籤：已填寫清單只看有缺漏的橋。"""
        self.set_filled_issue_filter('incomplete')
        self.set_center_view('filled')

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
        if kind in ('ok', 'error'):
            mark(self.btn_scan_dates, 'done' if kind == 'ok' else 'failed')
        if kind == 'ok':
            self.close_auto_log()
        else:
            self.open_log()

    def clear_scan_feedback(self):
        self._feedback_kind = ''
        self.scan_feedback_label.setText('')
        self.scan_feedback_frame.hide()

    def append_log(self, line: str):
        if hasattr(self, 'log_output') and self.log_output is not None:
            self.log_output.appendPlainText(str(line))
            self.log_latest.setText('最新：' + str(line).strip().split('\n')[0])
            sb = self.log_output.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

