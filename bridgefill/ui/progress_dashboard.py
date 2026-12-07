"""v6.0 工作進度溫度計共用介面（主視窗頂部第三個滑軌頁）。

整合原「⑥ 寫入總表設定」與全新「工作進度溫度計」主管級儀表板：
1. 頂部寫入總表設定條（本機 Excel ／ Google 試算表切換、開啟檢核、掃描網站檢測日期並寫入動態末欄、重新計算進度、開啟排程快取）。
2. 四張主管 KPI 儀表卡（外業檢測完成 10 格升溫溫度計、系統填寫完成 10 格升溫溫度計、已檢未填待辦落差、週橋孔產能與預估完工日）。
3. 雙欄分析區：
   - 左：各鄉鎮市雙軌進度表（外業檢測溫度計 vs 系統填寫溫度計、座數／橋孔、待填落差、免檢、下橋路徑、合計列）。
   - 右：週橋梁檢測進度表（以橋孔數統計＋累計進度＋近 4 週／本週／全期完工推估）。
4. 底部可展開「已檢測未填寫積壓待辦清單」、「詳細規則與顏色說明」與「建立新橋梁總表作業…」入口。
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSplitter, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..core.progress_tracker import DashboardMetrics
from . import theme
from .progress_ui import InlineProgressBanner


# 10 格升溫色階（紅 → 橘 → 黃 → 綠，依使用者參考圖設計「溫度升高」視覺）
THERMO_HEAT_COLORS = (
    '#ef4444', '#ef4444', '#ef4444',    # 1~3 格：低溫起跑（紅）
    '#f97316', '#f97316',               # 4~5 格：加溫推進（橘）
    '#facc15', '#facc15',               # 6~7 格：穩定衝刺（黃）
    '#22c55e', '#22c55e', '#16a34a',    # 8~10 格：接近／達成滿溫（綠）
)


class ThermometerBarWidget(QWidget):
    """10 格升溫色塊工作溫度計（🟥🟥🟥🟧🟧🟨🟨🟩🟩⬜ 90%），支援表格精巧版與 KPI 放大版。"""

    def __init__(self, pct: float = 0.0, *, hero: bool = False, show_pct: bool = True, parent=None):
        super().__init__(parent)
        self._pct = max(0.0, min(100.0, float(pct or 0.0)))
        self._hero = hero
        self._show_pct = show_pct
        self._block_size = 15 if hero else 9
        self._gap = 3 if hero else 2
        self._text_w = (50 if hero else 36) if show_pct else 0
        total_w = 10 * self._block_size + 9 * self._gap + (5 if show_pct else 0) + self._text_w + 4
        total_h = 24 if hero else 20
        self.setMinimumSize(total_w, total_h)
        self.setMaximumHeight(total_h + 2)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def pct(self) -> float:
        return self._pct

    def filled_blocks(self) -> int:
        if self._pct <= 0.0:
            return 0
        if self._pct >= 100.0:
            return 10
        return max(1, min(10, int(round(self._pct / 10.0))))

    def set_pct(self, pct: float, tooltip: str = ''):
        self._pct = max(0.0, min(100.0, float(pct or 0.0)))
        if tooltip:
            self.setToolTip(tooltip)
        self.update()

    def paintEvent(self, _event):
        dark = theme.is_dark()
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        filled = self.filled_blocks()
        bs = self._block_size
        gap = self._gap
        y0 = (self.height() - bs) / 2.0
        x = 2.0

        empty_bg = QColor('#1e293b' if dark else '#f1f5f9')
        empty_bd = QColor('#475569' if dark else '#94a3b8')
        fill_bd = QColor('#0f172a' if dark else '#334155')

        for i in range(10):
            rect = QRectF(x, y0, bs, bs)
            path = QPainterPath()
            path.addRoundedRect(rect, 2.5, 2.5)
            if i < filled:
                p.fillPath(path, QColor(THERMO_HEAT_COLORS[i]))
                p.setPen(QPen(fill_bd, 0.9))
            else:
                p.fillPath(path, empty_bg)
                p.setPen(QPen(empty_bd, 0.9))
            p.drawPath(path)
            x += bs + gap

        if self._show_pct:
            font = QFont(self.font())
            font.setPointSizeF(9.4 if self._hero else 8.4)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(t['text']))
            txt = f'{self._pct:.0f}%' if abs(self._pct - round(self._pct)) < 0.05 else f'{self._pct:.1f}%'
            text_rect = QRectF(x + 4, 0, self._text_w, self.height())
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        p.end()


class _SpanBarCell(QWidget):
    """週橋孔數橫向比例條儲存格（用於週橋梁檢測進度表）。"""

    def __init__(self, spans: int, max_spans: int, parent=None):
        super().__init__(parent)
        self._spans = max(0, int(spans))
        self._ratio = (self._spans / max_spans) if max_spans > 0 else 0.0
        self.setMinimumHeight(22)

    def paintEvent(self, _event):
        dark = theme.is_dark()
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pad_x, pad_y = 6.0, 4.0
        w = max(10.0, self.width() - pad_x * 2 - 46.0)
        h = max(10.0, self.height() - pad_y * 2)
        bg_rect = QRectF(pad_x, pad_y, w, h)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(bg_rect, 4.0, 4.0)
        p.fillPath(bg_path, QColor('#1e293b' if dark else '#e2e8f0'))

        if self._ratio > 0:
            fw = max(6.0, w * min(1.0, self._ratio))
            fg_path = QPainterPath()
            fg_path.addRoundedRect(QRectF(pad_x, pad_y, fw, h), 4.0, 4.0)
            p.fillPath(fg_path, QColor('#0ea5e9' if dark else '#0284c7'))

        font = QFont(self.font())
        font.setPointSizeF(8.6)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t['text']))
        p.drawText(
            QRectF(pad_x + w + 6, 0, 42, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f'{self._spans} 孔',
        )
        p.end()


class ProgressDashboardWidget(QWidget):
    """主視窗第三段滑軌共用介面：「工作進度溫度計」（含寫入總表設定＋全案／鄉鎮雙軌溫度計＋週橋孔進度與完工預估）。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self._last_metrics: DashboardMetrics | None = None
        self._last_source_label: str = ''
        self._last_updated_at: str = ''
        self._stats_mode: str = 'overall'       # 'overall' | 'monthly'
        self._selected_month: str = ''          # 'YYYY-MM'
        self._build_ui()
        self.apply_theme()

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        # 底部比照「填報作業」配置可拖拉、可收合之「紀錄」面板（即時顯示逐頁掃描與錯誤日誌）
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
        self.log_output.setPlaceholderText('執行「🔍 掃描網站檢測日期並更新總表」或「📊 檢測進度計算」時，每頁掃描進度與錯誤訊息將即時記錄於此…')
        log_lay.addLayout(log_head)
        log_lay.addWidget(self.log_output, 1)

        self.v_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.v_splitter.addWidget(self.scroll)
        self.v_splitter.addWidget(log_box)
        self.v_splitter.setStretchFactor(0, 8)
        self.v_splitter.setStretchFactor(1, 2)
        self.v_splitter.setSizes([720, 120])
        outer.addWidget(self.v_splitter, 1)

        def _toggle_log(visible: bool):
            self.log_output.setVisible(visible)
            self.log_clear_btn.setVisible(visible)
            self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.RightArrow)
            if visible:
                self.v_splitter.setSizes([700, 130])
            else:
                self.v_splitter.setSizes([820, 28])
        self.log_toggle.toggled.connect(_toggle_log)

        page = QWidget()
        self.scroll.setWidget(page)
        root = QVBoxLayout(page)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(10)

        # ── 1. 頂部：寫入總表設定與網站檢測進度掃描條 ──
        source_box = QGroupBox('寫入總表設定（本機 Excel 檔案 ／ Google 試算表）與網站檢測進度同步')
        s_lay = QVBoxLayout(source_box)
        s_lay.setContentsMargins(12, 10, 12, 8)
        s_lay.setSpacing(7)

        self.list_mode_local = QRadioButton('寫入本機 Excel 檔（.xlsx）')
        self.list_mode_google = QRadioButton('寫入 Google 試算表（多人共用不鎖檔）')
        self.list_mode_group = QButtonGroup(page)
        self.list_mode_group.addButton(self.list_mode_local)
        self.list_mode_group.addButton(self.list_mode_google)
        self.list_mode_local.setChecked(True)
        self.list_mode_local.toggled.connect(self.owner.list_mode_changed)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        mode_row.addWidget(self.list_mode_local)
        mode_row.addWidget(self.list_mode_google)
        mode_row.addStretch()
        self.scan_meta_badge = QLabel('尚無網站檢測日期快取')
        self.scan_meta_badge.setObjectName('Muted')
        self.scan_meta_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        mode_row.addWidget(self.scan_meta_badge)
        s_lay.addLayout(mode_row)

        self.list_label = QLabel('尚未選擇總表檔')
        self.list_label.setWordWrap(True)
        self.google_pick = QComboBox()
        self.google_pick.setMinimumWidth(220)
        self.google_pick.setToolTip('切換要寫入的 Google 試算表（在「設定 Google 試算表連線…」新增多組）')
        self.google_pick.activated.connect(lambda _i: self.owner.use_google_profile(self.google_pick.currentText()))

        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        self._target_prefix = QLabel('目前目標：')
        target_row.addWidget(self._target_prefix)
        target_row.addWidget(self.list_label, 1)
        target_row.addWidget(self.google_pick)
        s_lay.addLayout(target_row)

        # 動作按鈕列
        btn_host = QWidget()
        btn_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        btn_flow = theme.FlowLayout(btn_host, hspacing=6, vspacing=6)

        self.btn_scan_dates = QPushButton('🔍 掃描網站檢測日期並更新總表')
        self.btn_scan_dates.setToolTip(
            '於 BMS2 定期檢測進階查詢依日期區間增量掃描已檢測上傳橋梁，\n'
            '自動更新 user_data\\schedule\\ 排程快取並批次寫入總表最後一欄「系統檢測完成日期」'
        )
        theme.primary(self.btn_scan_dates)
        self.btn_scan_dates.clicked.connect(
            lambda: self.owner.scan_site_inspect_dates(full_rescan=self.chk_full_rescan.isChecked())
        )

        self.chk_full_rescan = QCheckBox('完整重掃今年')
        self.chk_full_rescan.setToolTip('預設採用增量掃描（從上次最後掃描日～今日）；勾選此項則改由今年 01-01 重新掃描並重算開工第一天')

        self.btn_calc_progress = QPushButton('📊 檢測進度計算')
        self.btn_calc_progress.setToolTip('依目前總表與 user_data\\schedule\\ 快取即時重算工作進度溫度計（不查詢網站）')
        self.btn_calc_progress.clicked.connect(lambda: self.owner.refresh_cloud_progress(force=True))

        self.btn_open_target = QPushButton('開啟總表（檢核）')
        self.btn_open_target.setToolTip('本機模式：用 Excel 開啟總表；Google 模式：用瀏覽器開啟雲端試算表')
        self.btn_open_target.clicked.connect(self.owner.open_bridge_list_target)

        self.btn_choose_local = QPushButton('選擇本機 Excel 總表…')
        self.btn_choose_local.clicked.connect(self.owner.pick_list_file)

        self.btn_cloud_cfg = QPushButton('設定 Google 試算表連線…')
        self.btn_cloud_cfg.clicked.connect(self.owner.google_settings_dialog)

        self.btn_cloud_export = QPushButton('匯出正式排版 Excel…')
        self.btn_cloud_export.setToolTip('從 Google 試算表讀取最新資料，套用 38 欄標準版型產出不跑版 .xlsx')
        self.btn_cloud_export.clicked.connect(self.owner.export_cloud_xlsx)

        self.btn_open_schedule_dir = QPushButton('📂 排程快取資料夾')
        self.btn_open_schedule_dir.setToolTip('開啟 user_data\\schedule\\（可遷移各總表的掃描進度與第一天紀錄，不上傳雲端）')
        self.btn_open_schedule_dir.clicked.connect(self.owner.open_schedule_dir)

        for w in (
            self.btn_scan_dates, self.chk_full_rescan, self.btn_calc_progress,
            self.btn_open_target, self.btn_choose_local, self.btn_cloud_cfg,
            self.btn_cloud_export, self.btn_open_schedule_dir,
        ):
            w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_flow.addWidget(w)

        s_lay.addWidget(btn_host)

        self.list_status = QLabel('')
        self.list_status.setWordWrap(True)
        s_lay.addWidget(self.list_status)

        self.cloud_stats_banner = InlineProgressBanner(source_box, compact=True)
        s_lay.addWidget(self.cloud_stats_banner)

        # 掃描結果／錯誤常駐提示橫幅（平時隱藏；錯誤時紅／橘底置頂顯示，不因關閉彈窗而消失）
        self.scan_feedback_frame = QFrame(source_box)
        sf_lay = QHBoxLayout(self.scan_feedback_frame)
        sf_lay.setContentsMargins(10, 6, 8, 6)
        sf_lay.setSpacing(8)
        self.scan_feedback_label = QLabel('')
        self.scan_feedback_label.setWordWrap(True)
        self.scan_feedback_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.scan_feedback_close = QPushButton('✕')
        self.scan_feedback_close.setFixedSize(22, 22)
        self.scan_feedback_close.setToolTip('隱藏此提示')
        self.scan_feedback_close.clicked.connect(self.clear_scan_feedback)
        sf_lay.addWidget(self.scan_feedback_label, 1)
        sf_lay.addWidget(self.scan_feedback_close, 0, Qt.AlignmentFlag.AlignTop)
        self.scan_feedback_frame.hide()
        self._feedback_kind = ''
        s_lay.addWidget(self.scan_feedback_frame)
        root.addWidget(source_box)

        # ── 2. 批次作業即時進度面板（平時隱藏） ──
        self.list_batch_frame = QFrame()
        bf_lay = QVBoxLayout(self.list_batch_frame)
        bf_lay.setContentsMargins(12, 9, 12, 9)
        bf_lay.setSpacing(5)
        bf_top = QHBoxLayout()
        bf_top.setSpacing(8)
        self.list_batch_title = QLabel('')
        self.list_batch_stop_btn = QPushButton('⏹ 停止')
        self.list_batch_stop_btn.setFixedHeight(26)
        theme.danger(self.list_batch_stop_btn)
        self.list_batch_stop_btn.clicked.connect(self.owner._on_list_batch_action_clicked)
        bf_top.addWidget(self.list_batch_title, 1)
        bf_top.addWidget(self.list_batch_stop_btn)
        self.list_batch_bar = QProgressBar()
        self.list_batch_bar.setRange(0, 100)
        self.list_batch_bar.setValue(0)
        self.list_batch_bar.setFixedHeight(18)
        self.list_batch_bar.setTextVisible(True)
        self.list_batch_bar.setFormat('%v / %m 座 (%p%)')
        self.list_batch_meta = QLabel('')
        self.list_batch_meta.setWordWrap(True)
        self.list_batch_detail = QLabel('')
        self.list_batch_detail.setWordWrap(True)
        bf_lay.addLayout(bf_top)
        bf_lay.addWidget(self.list_batch_bar)
        bf_lay.addWidget(self.list_batch_meta)
        bf_lay.addWidget(self.list_batch_detail)
        self.list_batch_frame.hide()
        root.addWidget(self.list_batch_frame)

        # ── 2.5 統計範圍切換條（總體統計 ⇄ 月份統計＋鄉鎮單月明細） ──
        self.scope_bar = QFrame()
        self.scope_bar.setObjectName('BasicBar')
        sc_lay = QHBoxLayout(self.scope_bar)
        sc_lay.setContentsMargins(12, 7, 12, 7)
        sc_lay.setSpacing(12)
        self._scope_prefix = QLabel('📅 統計範圍：')
        self.scope_overall_rb = QRadioButton('總體統計（全案累計）')
        self.scope_monthly_rb = QRadioButton('月份統計（單月＋各鄉鎮完成數）')
        self.scope_group = QButtonGroup(page)
        self.scope_group.addButton(self.scope_overall_rb)
        self.scope_group.addButton(self.scope_monthly_rb)
        self.scope_overall_rb.setChecked(True)

        self.month_combo = QComboBox()
        self.month_combo.setMinimumWidth(195)
        self.month_combo.setEnabled(False)
        self.month_combo.setToolTip('選擇要檢視的檢測月份（自動依各鄉鎮統計該月外業檢測與系統填寫完成數量）')
        self.month_combo.addItem('尚無月份資料', '')

        self.scope_hint_lbl = QLabel('目前檢視：全案總體統計')
        sc_lay.addWidget(self._scope_prefix)
        sc_lay.addWidget(self.scope_overall_rb)
        sc_lay.addWidget(self.scope_monthly_rb)
        sc_lay.addWidget(self.month_combo)
        sc_lay.addStretch()
        sc_lay.addWidget(self.scope_hint_lbl)
        root.addWidget(self.scope_bar)

        self.scope_overall_rb.toggled.connect(self._on_scope_toggled)
        self.month_combo.activated.connect(self._on_month_selected)

        # ── 3. 四張主管級 KPI 溫度計卡片 ──
        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(10)
        kpi_grid.setVerticalSpacing(8)
        self._kpi_cards: list[QFrame] = []

        # Card 1: 外業檢測完成
        c1, self.kpi_insp_title, self.kpi_insp_big, self.kpi_insp_sub, self.kpi_insp_foot, self.kpi_insp_thermo = self._make_kpi_card(
            '外業檢測完成（網站上傳）', with_thermo=True
        )
        # Card 2: 系統填寫完成
        c2, self.kpi_fill_title, self.kpi_fill_big, self.kpi_fill_sub, self.kpi_fill_foot, self.kpi_fill_thermo = self._make_kpi_card(
            '系統填寫完成（總表登錄）', with_thermo=True
        )
        # Card 3: 待填寫落差
        c3, self.kpi_gap_title, self.kpi_gap_big, self.kpi_gap_sub, self.kpi_gap_foot, _ = self._make_kpi_card(
            '檢測與填寫落差（已檢未填）', with_thermo=False
        )
        # Card 4: 預估檢測完成時間（拆分工作日版 vs 日曆天版）
        c4 = self._make_eta_card()
        for idx, card in enumerate((c1, c2, c3, c4)):
            self._kpi_cards.append(card)
            kpi_grid.addWidget(card, 0, idx)
        kpi_grid.setColumnStretch(0, 10)
        kpi_grid.setColumnStretch(1, 10)
        kpi_grid.setColumnStretch(2, 9)
        kpi_grid.setColumnStretch(3, 14)
        root.addLayout(kpi_grid)

        # ── 4. 主分析雙欄（左：各鄉鎮市雙軌溫度計表 63%｜右：週／月橋孔進度＋完工預估 37%） ──
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # 左欄：各鄉鎮市進度表
        self.town_box = QGroupBox('各鄉鎮市工作進度溫度計（外業檢測 vs 系統填寫）')
        tb_lay = QVBoxLayout(self.town_box)
        tb_lay.setContentsMargins(10, 10, 10, 10)
        tb_lay.setSpacing(6)

        self.town_table = QTableWidget(0, 8)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '外業檢測溫度計', '檢測(座/孔)',
            '系統填寫溫度計', '填寫(座)', '落差', '免檢', '路徑',
        ])
        self.town_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.town_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.town_table.setAlternatingRowColors(True)
        self.town_table.verticalHeader().setVisible(False)
        self.town_table.verticalHeader().setDefaultSectionSize(28)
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
        self.town_table.setMinimumHeight(210)
        self.town_table.setMaximumHeight(420)
        tb_lay.addWidget(self.town_table)

        self.town_empty_lbl = QLabel('點擊上方「📊 檢測進度計算」或「🔍 掃描網站檢測日期並更新總表」，即可繪製總體與各鄉鎮市溫度計進度表。')
        self.town_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.town_empty_lbl.setWordWrap(True)
        tb_lay.addWidget(self.town_empty_lbl)
        self.town_table.hide()
        split.addWidget(self.town_box)

        # 右欄：週／月橋梁檢測進度（橋孔）＋ 完工時間預估
        self.week_box = QGroupBox('週橋梁檢測進度（橋孔統計）與完工預估')
        wb_lay = QVBoxLayout(self.week_box)
        wb_lay.setContentsMargins(10, 10, 10, 10)
        wb_lay.setSpacing(6)

        self.forecast_banner = QLabel('尚未取得網站檢測日期（請先按「🔍 掃描網站檢測日期並更新總表」）')
        self.forecast_banner.setWordWrap(True)
        self.forecast_banner.setTextFormat(Qt.TextFormat.RichText)
        wb_lay.addWidget(self.forecast_banner)

        self.week_table = QTableWidget(0, 5)
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.week_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.week_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.week_table.setAlternatingRowColors(True)
        self.week_table.verticalHeader().setVisible(False)
        self.week_table.verticalHeader().setDefaultSectionSize(28)
        self.week_table.cellClicked.connect(self._on_week_table_clicked)
        wh = self.week_table.horizontalHeader()
        wh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        wh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.week_table.setColumnWidth(0, 118)
        self.week_table.setColumnWidth(2, 48)
        self.week_table.setColumnWidth(3, 56)
        self.week_table.setColumnWidth(4, 56)
        self.week_table.setMinimumHeight(180)
        self.week_table.setMaximumHeight(380)
        wb_lay.addWidget(self.week_table)

        self.week_empty_lbl = QLabel('執行一次「掃描網站檢測日期並更新總表」後，將自動按 ISO 週次彙整每週橋孔數並推估完工日。')
        self.week_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.week_empty_lbl.setWordWrap(True)
        wb_lay.addWidget(self.week_empty_lbl)
        self.week_table.hide()
        split.addWidget(self.week_box)

        split.setStretchFactor(0, 63)
        split.setStretchFactor(1, 37)
        root.addWidget(split)

        # ── 5. 主管待辦積壓清單（可展開：已外業檢測但尚未完成系統填寫） ──
        self.backlog_toggle = QToolButton()
        self.backlog_toggle.setText('▸ 已檢測未填寫待辦積壓清單（0 座）')
        self.backlog_toggle.setCheckable(True)
        root.addWidget(self.backlog_toggle)

        self.backlog_panel = QFrame()
        self.backlog_panel.setObjectName('BasicBar')
        bp_lay = QVBoxLayout(self.backlog_panel)
        bp_lay.setContentsMargins(10, 8, 10, 8)
        bp_lay.setSpacing(6)
        self.backlog_summary_lbl = QLabel('目前無待填寫積壓橋梁。')
        self.backlog_summary_lbl.setWordWrap(True)
        bp_lay.addWidget(self.backlog_summary_lbl)

        self.backlog_table = QTableWidget(0, 6)
        self.backlog_table.setHorizontalHeaderLabels(['鄉鎮市', '橋梁名稱', '二代系統ID', '橋孔', '網站檢測日', '已等待天數'])
        self.backlog_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.backlog_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.backlog_table.setAlternatingRowColors(True)
        self.backlog_table.verticalHeader().setVisible(False)
        self.backlog_table.verticalHeader().setDefaultSectionSize(26)
        bh = self.backlog_table.horizontalHeader()
        bh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        bh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        bh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.backlog_table.setColumnWidth(2, 92)
        self.backlog_table.setColumnWidth(3, 56)
        self.backlog_table.setColumnWidth(4, 102)
        self.backlog_table.setColumnWidth(5, 84)
        self.backlog_table.setMaximumHeight(240)
        bp_lay.addWidget(self.backlog_table)
        self.backlog_panel.hide()
        root.addWidget(self.backlog_panel)

        def _toggle_backlog(on):
            self.backlog_panel.setVisible(on)
            self._refresh_backlog_toggle_text()
        self.backlog_toggle.toggled.connect(_toggle_backlog)

        # ── 6. 詳細規則與顏色說明（結構化分區排版） ──
        self.help_toggle = QToolButton()
        self.help_toggle.setText('▸ 詳細規則與顏色說明')
        self.help_toggle.setCheckable(True)
        root.addWidget(self.help_toggle)

        self.help_detail = QFrame()
        self.help_detail.setObjectName('BasicBar')
        hd_lay = QVBoxLayout(self.help_detail)
        hd_lay.setContentsMargins(14, 12, 14, 12)
        hd_lay.setSpacing(10)

        sec1 = QLabel('<b>一、顏色意義對照</b>')
        hd_lay.addWidget(sec1)
        color_grid = QGridLayout()
        color_grid.setHorizontalSpacing(10)
        color_grid.setVerticalSpacing(6)
        for r_i, (badge_txt, bg_c, fg_c, bd_c, desc_txt) in enumerate((
            ('橋名 黃底', '#fff2cc', '#8a5a00', '#e6c25a',
             'Google 試算表：已完成或已填下橋路徑（條件式格式）；本機 Excel：已填寫下橋路徑'),
            ('橋名 綠底', '#d4edda', '#1b5e20', '#81c784',
             '本機 Excel：① 核對、② 回填、③ 填寫意見皆已完成並填入「系統填寫完成」日期（優先於黃底）'),
            ('儲存格 橘底', '#f8cbad', '#9a3412', '#f4a261',
             '總表原值與網站基本資料不同（系統保留原值並加上附註提醒，不直接覆寫，請人工核對）'),
        )):
            badge = QLabel(badge_txt)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedWidth(92)
            badge.setStyleSheet(
                f'background:{bg_c}; color:{fg_c}; border:1px solid {bd_c}; border-radius:4px; '
                f'font-weight:bold; font-size:8.6pt; padding:3px 6px;'
            )
            desc_l = QLabel(desc_txt)
            desc_l.setWordWrap(True)
            color_grid.addWidget(badge, r_i, 0, Qt.AlignmentFlag.AlignTop)
            color_grid.addWidget(desc_l, r_i, 1)
        color_grid.setColumnStretch(1, 1)
        hd_lay.addLayout(color_grid)

        sec2 = QLabel('<b>二、檢測完成日期（動態末欄）與增量排程快取</b>')
        hd_lay.addWidget(sec2)
        rules_lbl = QLabel(
            '• <b>系統檢測完成日期（末欄）</b>：與「系統填寫完成」區隔，記錄網站定期檢測列表之實際檢測日；首次寫入自動新增於各工作表最後一欄，不影響既有公式。<br>'
            '• <b>低負擔增量掃描</b>：每張總表的「第一天檢測日期」與「最後掃描日期」儲存在 <code>user_data\\schedule\\</code>（不上傳雲端，更換電腦可直接連同 <code>user_data\\keys\\</code> 複製遷移）；下次掃描自動僅查上次掃描日～今日。<br>'
            '• <b>Google 試算表單次批次寫入</b>：離線完成比對後，透過 Apps Script <code>batch_inspect_dates</code>（需 <code>Code.gs v6.0.0</code>）一次寫回全部匹配列並由 <code>LockService</code> 排隊鎖保護，不影響同事同時編輯。<br>'
            '• <b>前期保護與日常同步</b>：前期與維修格含「填報助手產生」識別附註，人工修改後不覆寫；日常單橋寫入總表整合在「<b>⑤ 下橋路徑／匯出</b>」區塊三。'
        )
        rules_lbl.setWordWrap(True)
        hd_lay.addWidget(rules_lbl)
        self.help_detail.hide()
        root.addWidget(self.help_detail)

        def _toggle_help(on):
            self.help_detail.setVisible(on)
            self.help_toggle.setText(('▾ ' if on else '▸ ') + '詳細規則與顏色說明')
        self.help_toggle.toggled.connect(_toggle_help)

        # ── 7. 年度初始化作業獨立彈窗入口 ──
        new_list_row = QHBoxLayout()
        new_list_row.setSpacing(10)
        self.new_list_workflow_btn = QPushButton('📋 建立新橋梁總表作業…')
        self.new_list_workflow_btn.setToolTip(
            '開啟「建立新橋梁總表作業」專屬導引視窗（步驟一：縣市自訂欄位／建立空白範本／導入前期資料；步驟二：檢核 ID、建立前期劣化、單筆資料修正）'
        )
        self.new_list_workflow_btn.clicked.connect(self.owner.open_new_list_workflow_dialog)
        theme.rule(self.new_list_workflow_btn)
        self.new_list_hint = QLabel('換年度或新專案建立總表、導入前期欄位匹配與批次建檔用（開啟獨立導引視窗）')
        self.new_list_hint.setWordWrap(True)
        new_list_row.addWidget(self.new_list_workflow_btn)
        new_list_row.addWidget(self.new_list_hint, 1)
        root.addLayout(new_list_row)
        root.addStretch()

    def _make_kpi_card(self, title: str, *, with_thermo: bool = False):
        card = QFrame()
        card.setObjectName('BasicBar')
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(5)

        t_lbl = QLabel(title)
        big_lbl = QLabel('—')
        thermo = ThermometerBarWidget(0.0, hero=True, show_pct=False, parent=card) if with_thermo else None
        sub_lbl = QLabel('尚未計算')
        sub_lbl.setWordWrap(True)
        foot_lbl = QLabel('')
        foot_lbl.setWordWrap(True)

        lay.addWidget(t_lbl)
        lay.addWidget(big_lbl)
        if thermo is not None:
            lay.addWidget(thermo)
        lay.addWidget(sub_lbl)
        lay.addWidget(foot_lbl)
        lay.addStretch()
        return card, t_lbl, big_lbl, sub_lbl, foot_lbl, thermo

    def _make_eta_card(self) -> QFrame:
        """Card 4：預估檢測完成時間（清晰拆分為「工作日版（扣例假與國定假）」與「日曆天版（每日）」雙欄卡片）。"""
        card = QFrame()
        card.setObjectName('BasicBar')
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.kpi_eta_title = QLabel('預估檢測完成時間')
        self.kpi_eta_remain_badge = QLabel('待計算')
        self.kpi_eta_remain_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        head.addWidget(self.kpi_eta_title, 1)
        head.addWidget(self.kpi_eta_remain_badge, 0)
        lay.addLayout(head)

        # 子卡 1：工作日版（扣除週六、週日與台灣國定假日）
        self.eta_work_box = QFrame(card)
        w_lay = QVBoxLayout(self.eta_work_box)
        w_lay.setContentsMargins(8, 5, 8, 5)
        w_lay.setSpacing(2)
        w_top = QHBoxLayout()
        w_top.setContentsMargins(0, 0, 0, 0)
        w_top.setSpacing(6)
        self.eta_work_tag = QLabel('工作日版（扣例假與國定假）')
        self.kpi_eta_work_date = QLabel('—')
        self.kpi_eta_work_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        w_top.addWidget(self.eta_work_tag, 1)
        w_top.addWidget(self.kpi_eta_work_date, 0)
        self.kpi_eta_work_meta = QLabel('尚無檢測速率資料')
        self.kpi_eta_work_meta.setWordWrap(True)
        w_lay.addLayout(w_top)
        w_lay.addWidget(self.kpi_eta_work_meta)
        lay.addWidget(self.eta_work_box)

        # 子卡 2：日曆天版（每日連續計算）
        self.eta_cal_box = QFrame(card)
        c_lay = QVBoxLayout(self.eta_cal_box)
        c_lay.setContentsMargins(8, 5, 8, 5)
        c_lay.setSpacing(2)
        c_top = QHBoxLayout()
        c_top.setContentsMargins(0, 0, 0, 0)
        c_top.setSpacing(6)
        self.eta_cal_tag = QLabel('日曆天版（每日工作不休假）')
        self.kpi_eta_cal_date = QLabel('—')
        self.kpi_eta_cal_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        c_top.addWidget(self.eta_cal_tag, 1)
        c_top.addWidget(self.kpi_eta_cal_date, 0)
        self.kpi_eta_cal_meta = QLabel('尚無週橋孔統計')
        self.kpi_eta_cal_meta.setWordWrap(True)
        c_lay.addLayout(c_top)
        c_lay.addWidget(self.kpi_eta_cal_meta)
        lay.addWidget(self.eta_cal_box)

        self.kpi_eta_foot = QLabel('')
        self.kpi_eta_foot.setWordWrap(True)
        lay.addWidget(self.kpi_eta_foot)
        lay.addStretch()

        # 相容舊屬性名稱（指向工作日版主日期與說明）
        self.kpi_eta_big = self.kpi_eta_work_date
        self.kpi_eta_sub = self.kpi_eta_work_meta
        return card

    def apply_theme(self):
        t = theme.tokens()
        dark = theme.is_dark()
        self.list_label.setStyleSheet(f'font-weight:bold; color:{t["accent"] if dark else "#0f2c4c"};')
        self.list_status.setStyleSheet(f'color:{t["text_muted"]}; font-size:9pt;')
        self._target_prefix.setStyleSheet(f'color:{t["header_fg"]};')
        self._scope_prefix.setStyleSheet(f'font-weight:bold; color:{t["header_fg"]}; font-size:9pt;')
        self.scope_hint_lbl.setStyleSheet(
            f'background:{t["surface_subtle"]}; color:{t["header_fg"]}; '
            f'border:1px solid {t["border"]}; border-radius:10px; padding:2px 9px; font-size:8.4pt;'
        )
        self.scan_meta_badge.setStyleSheet(
            f'background:{t["surface_subtle"]}; color:{t["header_fg"]}; '
            f'border:1px solid {t["border"]}; border-radius:10px; padding:2px 9px; font-size:8.4pt;'
        )
        self.list_batch_frame.setStyleSheet(
            f'QFrame{{background:{"#172554" if dark else "#eff6ff"}; '
            f'border:1px solid {"#3b82f6" if dark else "#93c5fd"}; border-radius:6px;}}'
        )
        self.list_batch_title.setStyleSheet(f'font-weight:bold; color:{"#bfdbfe" if dark else "#1e3a8a"}; font-size:9.6pt; border:none;')
        self.list_batch_meta.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; border:none;')
        self.list_batch_detail.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.6pt; border:none;')

        for title_lbl in (self.kpi_insp_title, self.kpi_fill_title, self.kpi_gap_title, self.kpi_eta_title):
            title_lbl.setStyleSheet(f'font-weight:bold; color:{t["header_fg"]}; font-size:9pt;')
        for sub_lbl in (self.kpi_insp_sub, self.kpi_fill_sub, self.kpi_gap_sub):
            sub_lbl.setStyleSheet(f'color:{t["text"]}; font-size:8.8pt;')
        for foot_lbl in (self.kpi_insp_foot, self.kpi_fill_foot, self.kpi_gap_foot, self.kpi_eta_foot):
            foot_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.1pt;')

        self.kpi_insp_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#38bdf8" if dark else "#0284c7"};')
        self.kpi_fill_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#4ade80" if dark else "#15803d"};')
        self.kpi_gap_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#fb923c" if dark else "#c2410c"};')

        # Card 4：工作日版 vs 日曆天版子卡樣式
        self.kpi_eta_remain_badge.setStyleSheet(
            f'background:{"#312e81" if dark else "#eef2ff"}; color:{"#c7d2fe" if dark else "#4338ca"}; '
            f'border:1px solid {"#4f46e5" if dark else "#c7d2fe"}; border-radius:9px; '
            f'padding:1px 7px; font-size:8pt; font-weight:bold;'
        )
        self.eta_work_box.setStyleSheet(
            f'QFrame{{background:{"#1e1b4b" if dark else "#f5f3ff"}; '
            f'border:1px solid {"#6d28d9" if dark else "#ddd6fe"}; border-radius:6px;}}'
        )
        self.eta_work_tag.setStyleSheet(
            f'font-weight:bold; font-size:8.2pt; color:{"#ddd6fe" if dark else "#5b21b6"}; border:none;'
        )
        self.kpi_eta_work_date.setStyleSheet(
            f'font-weight:bold; font-size:12pt; color:{"#c084fc" if dark else "#6d28d9"}; border:none;'
        )
        self.kpi_eta_work_meta.setStyleSheet(f'color:{t["text"]}; font-size:8.1pt; border:none;')

        self.eta_cal_box.setStyleSheet(
            f'QFrame{{background:{"#0c2a3e" if dark else "#f0f9ff"}; '
            f'border:1px solid {"#0284c7" if dark else "#bae6fd"}; border-radius:6px;}}'
        )
        self.eta_cal_tag.setStyleSheet(
            f'font-weight:bold; font-size:8.2pt; color:{"#bae6fd" if dark else "#0369a1"}; border:none;'
        )
        self.kpi_eta_cal_date.setStyleSheet(
            f'font-weight:bold; font-size:12pt; color:{"#38bdf8" if dark else "#0284c7"}; border:none;'
        )
        self.kpi_eta_cal_meta.setStyleSheet(f'color:{t["text"]}; font-size:8.1pt; border:none;')

        self.forecast_banner.setStyleSheet(
            f'background:{"#1e293b" if dark else "#f0f9ff"}; color:{t["text"]}; '
            f'border:1px solid {"#334155" if dark else "#bae6fd"}; border-radius:6px; padding:7px 10px; font-size:8.7pt;'
        )
        self.town_empty_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.8pt; padding:12px;')
        self.week_empty_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.8pt; padding:12px;')
        self.backlog_summary_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt;')
        self.new_list_hint.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.8pt;')
        toggle_ss = f'QToolButton{{font-weight:bold; color:{t["header_fg"]}; border:none; padding:4px 0;}}'
        self.backlog_toggle.setStyleSheet(toggle_ss)
        self.help_toggle.setStyleSheet(toggle_ss)
        if self._feedback_kind:
            self._style_feedback_bar(self._feedback_kind)

        if self._last_metrics is not None:
            self.render_metrics(
                self._last_metrics,
                source_label=self._last_source_label,
                updated_at=self._last_updated_at,
            )

    @staticmethod
    def _format_month_label(ym: str) -> str:
        s = str(ym or '').strip()
        if len(s) == 7 and s[4] == '-' and s[:4].isdigit() and s[5:7].isdigit():
            return f'{s[:4]}年{int(s[5:7]):02d}月'
        return s or '未選擇月份'

    def current_stats_scope(self) -> tuple[str, str]:
        """回傳目前統計模式 ('overall' | 'monthly', 'YYYY-MM')。"""
        return self._stats_mode, self._selected_month

    def set_stats_scope(self, mode: str, month: str = ''):
        """切換統計範圍（'overall' 總體統計 / 'monthly' 月份統計），並即時重新繪製。"""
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

    def _current_backlog_info(self) -> tuple[list[dict], str]:
        if self._last_metrics is None:
            return [], ''
        if self._stats_mode == 'monthly' and self._selected_month in self._last_metrics.by_month:
            entry = self._last_metrics.by_month[self._selected_month]
            return list(entry.get('backlog_list') or []), self._format_month_label(self._selected_month)
        return list(self._last_metrics.backlog_list or []), ''

    def _refresh_backlog_toggle_text(self):
        blist, scope_lbl = self._current_backlog_info()
        prefix = '▾ ' if self.backlog_toggle.isChecked() else '▸ '
        if scope_lbl:
            self.backlog_toggle.setText(f'{prefix}已檢測未填寫待辦積壓清單（{scope_lbl}：{len(blist)} 座）')
        else:
            self.backlog_toggle.setText(f'{prefix}已檢測未填寫待辦積壓清單（{len(blist)} 座）')

    def _style_feedback_bar(self, kind: str):
        dark = theme.is_dark()
        styles = {
            'error': ('#450a0a', '#f87171', '#fecaca') if dark else ('#fef2f2', '#ef4444', '#991b1b'),
            'warn': ('#451a03', '#f59e0b', '#fde68a') if dark else ('#fffbeb', '#f59e0b', '#92400e'),
            'ok': ('#052e16', '#22c55e', '#bbf7d0') if dark else ('#f0fdf4', '#22c55e', '#166534'),
        }
        bg, bd, fg = styles.get(kind, styles['warn'])
        self.scan_feedback_frame.setStyleSheet(
            f'QFrame{{background:{bg}; border:1px solid {bd}; border-radius:6px;}}'
        )
        self.scan_feedback_label.setStyleSheet(f'color:{fg}; font-size:8.8pt; border:none;')
        self.scan_feedback_close.setStyleSheet(
            f'QPushButton{{background:transparent; color:{fg}; border:none; font-weight:bold;}}'
        )

    def show_scan_feedback(self, message: str, *, kind: str = 'warn'):
        """於工作進度溫度計頂部顯示醒目常駐提示（kind: 'error' | 'warn' | 'ok'）。"""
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
        """同步追加一行時間戳記日誌至工作進度溫度計底部「紀錄」面板。"""
        if hasattr(self, 'log_output') and self.log_output is not None:
            self.log_output.appendPlainText(str(line))
            sb = self.log_output.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

    def _render_eta_card(self, metrics: DashboardMetrics, *, monthly_label: str = ''):
        """更新 Card 4（以同一實際出勤均速拆分「工作日版（扣例假與國定假）」與「日曆天版（每日工作不休假）」兩張乾淨子卡）。"""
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
            self.kpi_eta_cal_meta.setText('每日連續推估（按「掃描網站檢測日期」產生）')
            self.kpi_eta_foot.setText('尚無有效週檢測紀錄')

    def _build_overall_forecast_html(self, metrics: DashboardMetrics) -> str:
        fc = metrics.forecast or {}
        if metrics.remaining_spans <= 0 and metrics.active_total > 0:
            return '<b>🎉 全案外業檢測橋孔已全部完成！</b>'
        work_date = str(fc.get('estimated_finish_date_workday') or '')
        cal_date = str(fc.get('estimated_finish_date') or '')
        if not cal_date and not work_date:
            return str(fc.get('status_text') or '尚未取得網站檢測日期（請先按「🔍 掃描網站檢測日期並更新總表」）')

        hol_skipped = int(fc.get('workday_holidays_skipped') or 0)
        hol_note = f'，含扣國定假日 {hol_skipped} 天' if hol_skipped > 0 else ''
        est_wd = fc.get('estimated_workdays')
        work_span = fc.get('workday_calendar_days')
        est_d = fc.get('estimated_days')
        est_w = fc.get('estimated_weeks')
        r_work = float(fc.get('recent_workday_rate') or 0.0)
        o_work = float(fc.get('overall_workday_rate') or 0.0)
        daily_rate = r_work or o_work
        act_w = int(fc.get('active_weeks') or 0)
        work_d = int(fc.get('work_days') or 0)

        span_part = f'、跨 {work_span} 天' if work_span is not None else ''
        line1 = (
            f'<div><b>🗓 工作日版</b>（週休二日＋扣國定假）：<b>{work_date or "—"}</b>'
            f'（需 {est_wd} 工作日{span_part}{hol_note}｜均速 {daily_rate:.1f} 孔／出勤日）</div>'
        )
        line2 = (
            f'<div style="margin-top:3px;"><b>📆 日曆天版</b>（每日工作不休假）：<b>{cal_date or "—"}</b>'
            f'（需 {est_d} 天 / {est_w:.1f} 週｜同以 {daily_rate:.1f} 孔／日計算｜全期 {act_w} 有效週 {work_d} 出勤天）</div>'
        )
        return line1 + line2

    def _render_backlog_section(self, blist: list[dict], *, scope_label: str = ''):
        dark = theme.is_dark()
        self._refresh_backlog_toggle_text()
        if blist:
            scope_prefix = f'{scope_label}共有' if scope_label else '以下'
            self.backlog_summary_lbl.setText(
                f'{scope_prefix} {len(blist)} 座橋梁已於 BMS2 查到檢測紀錄，但總表尚未完成系統填寫（依等待天數由久到近排序，建議優先分派填報）：'
            )
            self.backlog_table.setRowCount(len(blist))
            self.backlog_table.show()
            for r_i, item in enumerate(blist):
                for c_i, txt in (
                    (0, str(item.get('sheet') or '')),
                    (1, str(item.get('name') or '')),
                    (2, str(item.get('inventory_id') or '—')),
                    (3, f"{item.get('spans', 0)} 孔"),
                    (4, str(item.get('inspect_date') or '')),
                    (5, f"{item.get('days_waiting', 0)} 天"),
                ):
                    it = QTableWidgetItem(txt)
                    if c_i in (2, 3, 4, 5):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c_i == 5 and int(item.get('days_waiting', 0)) >= 7:
                        f = QFont()
                        f.setBold(True)
                        it.setFont(f)
                        it.setForeground(QColor('#f87171' if dark else '#dc2626'))
                    self.backlog_table.setItem(r_i, c_i, it)
        else:
            if scope_label:
                self.backlog_summary_lbl.setText(f'{scope_label}沒有已檢測但未填寫的積壓橋梁。')
            else:
                self.backlog_summary_lbl.setText('目前沒有已檢測但未填寫的積壓橋梁。')
            self.backlog_table.setRowCount(0)
            self.backlog_table.hide()

    def render_metrics(self, metrics: DashboardMetrics | None, *, source_label: str = '', updated_at: str = ''):
        """將 DashboardMetrics 完整渲染至四張 KPI 卡、各鄉鎮雙軌溫度計表、週／月橋孔表與積壓清單。"""
        self._last_metrics = metrics
        self._last_source_label = source_label
        self._last_updated_at = updated_at
        self._populate_month_combo(metrics)

        if metrics is None or metrics.total <= 0:
            self.scope_hint_lbl.setText('目前檢視：尚未載入統計資料')
            self.kpi_insp_title.setText('外業檢測完成（網站上傳）')
            self.kpi_insp_big.setText('—')
            self.kpi_insp_thermo.set_pct(0.0)
            self.kpi_insp_sub.setText('尚未計算（按「檢測進度計算」或「掃描網站檢測日期」）')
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
            self.week_table.setRowCount(0)
            self.week_table.hide()
            self.week_empty_lbl.show()
            self.forecast_banner.setText('尚未取得網站檢測日期（請先按「🔍 掃描網站檢測日期並更新總表」）')
            self.backlog_table.setRowCount(0)
            self._refresh_backlog_toggle_text()
            return

        # Top badge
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

        # Card 1: 外業檢測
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

        # Card 2: 系統填寫
        self.kpi_fill_title.setText('系統填寫完成（總表登錄）')
        self.kpi_fill_big.setText(f'{fill_pct:.1f}%')
        self.kpi_fill_thermo.set_pct(fill_pct, f'系統填寫：{metrics.filled_bridges} / {denom} 座（{fill_pct:.1f}%）')
        sub_split = f'程式 {metrics.filled_program}＋同事 {metrics.filled_manual}' if metrics.filled_manual else f'程式 {metrics.filled_program}'
        self.kpi_fill_sub.setText(f'已完成 {metrics.filled_bridges} / {denom} 座（{sub_split}）')
        self.kpi_fill_foot.setText(f'下橋路徑 {metrics.with_path} 座｜免檢／異動 {metrics.exempt} 座')

        # Card 3: 待填寫落差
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

        # Card 4: 預估完工時間（拆分工作日版 / 日曆天版）
        self._render_eta_card(metrics)

        # ── 左表：各鄉鎮市雙軌溫度計表（含底部「合計」列） ──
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
                bar_fill.setToolTip(f'{s.get("sheet")} 系統填寫：{s_fill}/{s_denom} 座（程式 {s_prog}＋同事 {s_man}，{sp_fill:.1f}%）')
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

            ideal_h = min(420, max(160, 34 + len(rows_data) * 30 + 8))
            self.town_table.setMinimumHeight(ideal_h)
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # ── 右表：週橋梁檢測進度（橋孔統計） ──
        self.week_box.setTitle('週橋梁檢測進度（橋孔統計）與完工預估')
        self.forecast_banner.setText(self._build_overall_forecast_html(metrics))
        self.week_table.setRowCount(0)
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setColumnWidth(0, 134)
        self.week_table.setColumnWidth(2, 46)
        self.week_table.setColumnWidth(3, 54)
        self.week_table.setColumnWidth(4, 54)

        weekly = list(reversed(metrics.weekly_spans or []))
        if weekly:
            self.week_empty_lbl.hide()
            self.week_table.show()
            max_sp = max((int(w.get('spans', 0)) for w in weekly), default=1) or 1
            self.week_table.setRowCount(len(weekly))
            for r_i, w in enumerate(weekly):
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
            ideal_wh = min(380, max(150, 34 + len(weekly) * 28 + 8))
            self.week_table.setMinimumHeight(ideal_wh)
        else:
            self.week_table.hide()
            self.week_empty_lbl.show()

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

        # Card 1: 單月外業檢測完成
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

        # Card 2: 單月系統填寫完成
        self.kpi_fill_title.setText(f'{mlabel} 系統填寫完成')
        self.kpi_fill_big.setText(f'{m_fill} 座')
        self.kpi_fill_thermo.set_pct(
            cum_fill_pct,
            f'截至 {mlabel} 底累計填寫：{cum_fill_total}/{denom} 座（{cum_fill_pct:.1f}%）',
        )
        split_txt = f'程式 {m_prog}＋同事 {m_man}' if m_man else f'程式 {m_prog}'
        self.kpi_fill_sub.setText(f'單月 {m_fill} 座（{split_txt}｜{m_fsp} 孔）')
        self.kpi_fill_foot.setText(f'截至 {mlabel} 底累計填寫 {cum_fill_total}/{denom} 座（{cum_fill_pct:.1f}%）')

        # Card 3: 單月已檢未填落差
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

        # Card 4: 全案預估完工時間（保留雙版本工作日／日曆天對照）
        self._render_eta_card(metrics, monthly_label=mlabel)

        # ── 左表：各鄉鎮市單月完成統計（含截至月底累計溫度計＋合計列） ──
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

            ideal_h = min(420, max(160, 34 + len(rows_data) * 30 + 8))
            self.town_table.setMinimumHeight(ideal_h)
        else:
            self.town_table.hide()
            self.town_empty_lbl.show()

        # ── 右表：各月份檢測進度總覽（點選任一月份即切換） ──
        self.week_box.setTitle('各月份檢測進度總覽（點選月份可快速切換）')
        self.forecast_banner.setText(
            f'<div><b>📅 {mlabel} 單月摘要</b>：外業檢測 <b>{m_insp} 座（{m_isp} 孔）</b>｜系統填寫 <b>{m_fill} 座</b>'
            f'｜出勤 <b>{m_wd} 天</b>（平均 {m_rate:.1f} 孔／工作天）</div>'
            f'<div style="margin-top:3px;">截至 {mlabel} 底全案橋孔累計：<b>{cum_pct:.1f}%</b>（{cum_sp} / {metrics.total_spans} 孔）'
            f'｜點選下方任一月份列即可切換各鄉鎮單月明細</div>'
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

            ideal_wh = min(380, max(150, 34 + len(monthly_rows) * 28 + 8))
            self.week_table.setMinimumHeight(ideal_wh)
        else:
            self.week_table.hide()
            self.week_empty_lbl.show()

        self._render_backlog_section(list(entry.get('backlog_list') or []), scope_label=mlabel)
