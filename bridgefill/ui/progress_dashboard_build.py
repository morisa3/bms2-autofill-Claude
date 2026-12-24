"""工作進度儀表板的版面建構（各區塊）。

（由 progress_dashboard.py 的 ProgressDashboardWidget._build_ui 拆出：連續段落搬成方法，原位置改為呼叫，行為不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QProgressBar, QPushButton, QRadioButton, QSizePolicy, QSplitter, QStackedWidget, QTableWidget, QToolButton,
    QVBoxLayout, QWidget,
)
from .auto_refresh_mixin import CHOICES
from . import theme
from .progress_ui import InlineProgressBanner


class ProgressDashboardBuildMixin:
    def _build_ui_top_bar(self, page, root):
        # ── 1. 頂部：寫入總表設定條（按鈕精簡化＋整合建立新總表＋規則說明彈窗） ──
        source_box = QGroupBox('寫入總表設定（本機 Excel ／ Google 試算表）')
        s_lay = QVBoxLayout(source_box)
        s_lay.setContentsMargins(10, 6, 10, 6)
        s_lay.setSpacing(5)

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
        self.google_pick.setToolTip('切換要寫入的 Google 試算表（在「同步設定」新增多組）')
        self.google_pick.activated.connect(lambda _i: self.owner.use_google_profile(self.google_pick.currentText()))

        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        self._target_prefix = QLabel('目前目標：')
        target_row.addWidget(self._target_prefix)
        target_row.addWidget(self.list_label, 1)
        target_row.addWidget(self.google_pick)
        s_lay.addLayout(target_row)

        # 精簡動作按鈕列（批次同步、歸類、導入等低頻工具收在「總表工具」選單）
        btn_host = QWidget()
        btn_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        btn_flow = theme.FlowLayout(btn_host, hspacing=6, vspacing=5)

        self.btn_scan_dates = QPushButton('🔍 更新最新檢測進度')
        self.btn_scan_dates.setToolTip(
            '於 BMS2 定期檢測進階查詢增量掃描最新已檢測橋梁，\n'
            '自動更新排程快取並批次寫入總表最後一欄「系統檢測完成日期」'
        )
        theme.primary(self.btn_scan_dates)
        self.btn_scan_dates.clicked.connect(
            lambda: self.owner.scan_site_inspect_dates(full_rescan=self.chk_full_rescan.isChecked())
        )

        self.chk_full_rescan = QCheckBox('重新掃描')
        self.chk_full_rescan.setToolTip('預設採增量掃描（從上次最後掃描日～今日）；勾選此項則由今年 01-01 重新完整掃描')

        self.btn_calc_progress = QPushButton('📊 檢測進度計算')
        self.btn_calc_progress.setToolTip('依目前總表與既有掃描快取即時重算工作進度溫度計（不查詢網站）')
        self.btn_calc_progress.clicked.connect(lambda: self.owner.refresh_cloud_progress(force=True))

        self.chk_auto_refresh = QCheckBox('自動更新，每')
        self.chk_auto_refresh.setToolTip(
            '每隔一段時間自動做一次「檢測進度計算」，歷史紀錄的填寫完成狀態也一起更新\n'
            '只讀取目前的 Google 試算表，不查詢 BMS2 網站、不寫入；掃描或回填進行中會等結束再更新\n'
            '（不勾選時，每次開啟程式仍會把已設定的各份試算表讀一次）'
        )
        self.auto_minutes = QComboBox()
        for minutes in CHOICES:
            self.auto_minutes.addItem(f'{minutes} 分鐘', minutes)

        self.btn_open_target = QPushButton('開啟試算表')
        self.btn_open_target.setToolTip('本機模式：用 Excel 開啟總表；Google 模式：用瀏覽器開啟雲端試算表')
        self.btn_open_target.clicked.connect(self.owner.open_bridge_list_target)

        self.btn_choose_local = QPushButton('選擇本機 Excel…')
        self.btn_choose_local.clicked.connect(self.owner.pick_list_file)

        self.btn_cloud_cfg = QPushButton('同步設定')
        self.btn_cloud_cfg.setToolTip('設定 Google 試算表連線網址、金鑰與多組專案總表')
        self.btn_cloud_cfg.clicked.connect(self.owner.google_settings_dialog)

        self.btn_cloud_export = QPushButton('輸出Excel檔…')
        self.btn_cloud_export.setToolTip('從 Google 試算表讀取最新資料，套用標準版型產出不跑版 .xlsx')
        self.btn_cloud_export.clicked.connect(self.owner.export_cloud_xlsx)

        self.new_list_workflow_btn = QPushButton('📋 建立新橋梁總表作業…')
        self.new_list_workflow_btn.setToolTip(
            '換年度或新專案建立總表、導入前期欄位匹配與批次建檔用（開啟獨立導引視窗）'
        )
        self.new_list_workflow_btn.clicked.connect(self.owner.open_new_list_workflow_dialog)
        theme.rule(self.new_list_workflow_btn)

        self.btn_list_tools = QPushButton('總表工具')
        self.btn_list_tools.setToolTip('批次同步、依總表歸類檔案、本機 Excel 導入 Google 試算表、建立新總表的各步驟')
        self.list_tools_menu = QMenu(self.btn_list_tools)      # 內容由主視窗 fill_list_tools 填入
        self.btn_list_tools.setMenu(self.list_tools_menu)

        self.btn_rules_help = QPushButton('？規則與顏色說明')
        self.btn_rules_help.setToolTip('檢視總表黃／綠／橘底色意義、動態末欄「系統檢測完成日期」與增量快取規則')
        self.btn_rules_help.clicked.connect(self.show_rules_help_dialog)

        for w in (
            self.btn_scan_dates, self.chk_full_rescan, self.btn_calc_progress, self.chk_auto_refresh, self.auto_minutes,
            self.btn_open_target, self.btn_choose_local, self.btn_cloud_cfg,
            self.btn_cloud_export, self.new_list_workflow_btn, self.btn_list_tools, self.btn_rules_help,
        ):
            w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_flow.addWidget(w)

        s_lay.addWidget(btn_host)

        self.list_status = QLabel('')
        self.list_status.setWordWrap(True)
        s_lay.addWidget(self.list_status)

        self.cloud_stats_banner = InlineProgressBanner(source_box, compact=True)
        s_lay.addWidget(self.cloud_stats_banner)

        # 掃描結果／錯誤常駐提示橫幅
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

    def _build_ui_batch_panel(self, root):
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

    def _build_ui_scope_bar(self, page, root):
        # ── 2.5 統計範圍切換條（總體統計 ⇄ 月份統計＋鄉鎮單月明細） ──
        self.scope_bar = QFrame()
        self.scope_bar.setObjectName('BasicBar')
        sc_lay = QHBoxLayout(self.scope_bar)
        sc_lay.setContentsMargins(12, 6, 12, 6)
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

    def _build_ui_kpi_cards(self, root):
        # ── 3. 四張主管級 KPI 溫度計卡片 ──
        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(10)
        kpi_grid.setVerticalSpacing(8)
        self._kpi_cards: list[QFrame] = []

        c1, self.kpi_insp_title, self.kpi_insp_big, self.kpi_insp_sub, self.kpi_insp_foot, self.kpi_insp_thermo = self._make_kpi_card(
            '外業檢測完成（網站上傳）', with_thermo=True
        )
        c2, self.kpi_fill_title, self.kpi_fill_big, self.kpi_fill_sub, self.kpi_fill_foot, self.kpi_fill_thermo = self._make_kpi_card(
            '系統填寫完成（總表登錄）', with_thermo=True
        )
        c3, self.kpi_gap_title, self.kpi_gap_big, self.kpi_gap_sub, self.kpi_gap_foot, _ = self._make_kpi_card(
            '檢測與填寫落差（已檢未填）', with_thermo=False
        )
        c4 = self._make_eta_card()
        for idx, card in enumerate((c1, c2, c3, c4)):
            self._kpi_cards.append(card)
            kpi_grid.addWidget(card, 0, idx)
        kpi_grid.setColumnStretch(0, 10)
        kpi_grid.setColumnStretch(1, 10)
        kpi_grid.setColumnStretch(2, 9)
        kpi_grid.setColumnStretch(3, 14)
        root.addLayout(kpi_grid)

    def _build_ui_center_switch(self, page, root):
        # ── 4. 中央主視圖切換條（免捲動即可在畫面正中央切換 進度總覽 ／ 已檢測未填寫 ／ 尚未檢測清單，並可收合） ──
        self.center_nav_bar = QFrame()
        self.center_nav_bar.setObjectName('BasicBar')
        nav_lay = QHBoxLayout(self.center_nav_bar)
        nav_lay.setContentsMargins(10, 6, 10, 6)
        nav_lay.setSpacing(8)

        self._center_nav_prefix = QLabel('📌 檢視視圖：')
        self.btn_view_overview = QPushButton('📊 各鄉鎮進度與週產能')
        self.btn_view_filled = QPushButton('✅ 已填寫橋梁清單（0 座）')
        self.btn_view_backlog = QPushButton('📝 已檢測未填寫清單（0 座）')
        self.btn_view_uninspected = QPushButton('🚧 尚未檢測橋梁清單（0 座）')
        self._center_view_group = QButtonGroup(page)
        self._center_view_group.setExclusive(True)
        for btn, key in (
            (self.btn_view_overview, 'overview'),
            (self.btn_view_filled, 'filled'),
            (self.btn_view_backlog, 'backlog'),
            (self.btn_view_uninspected, 'uninspected'),
        ):
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._center_view_group.addButton(btn)
            btn.clicked.connect(lambda _chk=False, k=key: self.set_center_view(k, expand=True))
        self.btn_view_overview.setChecked(True)
        # 向下相容舊屬性名稱
        self.backlog_toggle = self.btn_view_backlog

        self.center_collapse_btn = QToolButton()
        self.center_collapse_btn.setText('收合資料區')
        self.center_collapse_btn.setCheckable(True)
        self.center_collapse_btn.setChecked(True)
        self.center_collapse_btn.setArrowType(Qt.ArrowType.DownArrow)
        self.center_collapse_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.center_collapse_btn.setAutoRaise(True)
        self.center_collapse_btn.setToolTip('收合／展開中央明細區塊')
        self.center_collapse_btn.toggled.connect(self._on_center_expand_toggled)

        nav_lay.addWidget(self._center_nav_prefix)
        nav_lay.addWidget(self.btn_view_overview)
        nav_lay.addWidget(self.btn_view_filled)
        nav_lay.addWidget(self.btn_view_backlog)
        nav_lay.addWidget(self.btn_view_uninspected)
        nav_lay.addStretch()
        nav_lay.addWidget(self.center_collapse_btn)
        root.addWidget(self.center_nav_bar)

    def _build_ui_overview_view(self, root):
        # ── 5. 中央資料區（QStackedWidget：切換時立即在正中央展示，不必往下找） ──
        self.center_stack = QStackedWidget()
        self.center_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        root.addWidget(self.center_stack)

        # [視圖 0] 雙欄進度總覽（左：各鄉鎮市溫度計 63%｜右：週／月橋孔產能 37%）
        overview_page = QWidget()
        ov_lay = QVBoxLayout(overview_page)
        ov_lay.setContentsMargins(0, 0, 0, 0)
        ov_lay.setSpacing(0)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # 左欄：各鄉鎮市進度表
        self.town_box = QGroupBox('各鄉鎮市工作進度溫度計（外業檢測 vs 系統填寫）')
        self.town_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        tb_lay = QVBoxLayout(self.town_box)
        tb_lay.setContentsMargins(10, 8, 10, 8)
        tb_lay.setSpacing(4)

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
        self.town_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.town_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
        tb_lay.addWidget(self.town_table)

        self.town_empty_lbl = QLabel('點擊上方「📊 檢測進度計算」或「🔍 更新最新檢測進度」，即可繪製總體與各鄉鎮市溫度計進度表。')
        self.town_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.town_empty_lbl.setWordWrap(True)
        tb_lay.addWidget(self.town_empty_lbl)
        tb_lay.addStretch(1)
        self.town_table.hide()
        split.addWidget(self.town_box)

        # 右欄：週／月橋梁檢測進度（超過 6 週自動分頁切換）
        self.week_box = QGroupBox('週橋梁檢測進度（橋孔統計）')
        self.week_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        wb_lay = QVBoxLayout(self.week_box)
        wb_lay.setContentsMargins(10, 8, 10, 8)
        wb_lay.setSpacing(6)

        self.forecast_banner = QLabel('尚未取得網站檢測日期（請先按「🔍 更新最新檢測進度」）')
        self.forecast_banner.setWordWrap(True)
        self.forecast_banner.setTextFormat(Qt.TextFormat.RichText)
        wb_lay.addWidget(self.forecast_banner)

        # 超過 6 週時的精簡分頁切換列（平時隱藏）
        self.week_pager_bar = QFrame()
        wp_lay = QHBoxLayout(self.week_pager_bar)
        wp_lay.setContentsMargins(4, 2, 4, 2)
        wp_lay.setSpacing(6)
        self.btn_week_prev = QPushButton('◀ 較新 6 週')
        self.btn_week_prev.setFixedHeight(24)
        self.btn_week_prev.clicked.connect(lambda: self._step_week_page(-1))
        self.week_page_lbl = QLabel('')
        self.week_page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_week_next = QPushButton('較舊 6 週 ▶')
        self.btn_week_next.setFixedHeight(24)
        self.btn_week_next.clicked.connect(lambda: self._step_week_page(1))
        self.btn_week_show_all = QPushButton('全部')
        self.btn_week_show_all.setCheckable(True)
        self.btn_week_show_all.setFixedHeight(24)
        self.btn_week_show_all.setToolTip('切換顯示全部週次或每頁 6 週精簡檢視')
        self.btn_week_show_all.toggled.connect(self._on_week_show_all_toggled)
        wp_lay.addWidget(self.btn_week_prev)
        wp_lay.addWidget(self.week_page_lbl, 1)
        wp_lay.addWidget(self.btn_week_next)
        wp_lay.addWidget(self.btn_week_show_all)
        self.week_pager_bar.hide()
        wb_lay.addWidget(self.week_pager_bar)

        self.week_table = QTableWidget(0, 5)
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.week_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.week_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.week_table.setAlternatingRowColors(True)
        self.week_table.verticalHeader().setVisible(False)
        self.week_table.verticalHeader().setDefaultSectionSize(28)
        self.week_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.week_table.cellClicked.connect(self._on_week_table_clicked)
        wh = self.week_table.horizontalHeader()
        wh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        wh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.week_table.setColumnWidth(0, 134)
        self.week_table.setColumnWidth(2, 46)
        self.week_table.setColumnWidth(3, 54)
        self.week_table.setColumnWidth(4, 54)
        wb_lay.addWidget(self.week_table)

        self.week_empty_lbl = QLabel('執行一次「更新最新檢測進度」後，將自動按 ISO 週次彙整每週橋孔數並推估完工日。')
        self.week_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.week_empty_lbl.setWordWrap(True)
        wb_lay.addWidget(self.week_empty_lbl)
        wb_lay.addStretch(1)
        self.week_table.hide()
        split.addWidget(self.week_box)

        split.setStretchFactor(0, 63)
        split.setStretchFactor(1, 37)
        split.setSizes([840, 480])
        self._overview_split = split
        ov_lay.addWidget(split)
        self.center_stack.addWidget(overview_page)

    def _build_ui_backlog_view(self):
        # [視圖 1] 已檢測未填寫清單（含鄉鎮市快速切換膠囊）
        self.backlog_panel = QGroupBox('📝 已檢測未填寫待辦積壓清單（依鄉鎮市快速篩選）')
        bp_lay = QVBoxLayout(self.backlog_panel)
        bp_lay.setContentsMargins(10, 8, 10, 8)
        bp_lay.setSpacing(6)

        bp_head = QHBoxLayout()
        bp_head.setSpacing(8)
        self.backlog_summary_lbl = QLabel('目前無待填寫積壓橋梁。')
        self.backlog_summary_lbl.setWordWrap(True)
        bp_head.addWidget(self.backlog_summary_lbl, 1)
        bp_lay.addLayout(bp_head)

        self.backlog_town_host = QWidget()
        self.backlog_town_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.backlog_town_flow = theme.FlowLayout(self.backlog_town_host, hspacing=6, vspacing=5)
        bp_lay.addWidget(self.backlog_town_host)

        self.backlog_table = QTableWidget(0, 7)
        self.backlog_table.setHorizontalHeaderLabels(['序號', '鄉鎮市', '橋梁名稱', '二代系統ID', '橋孔', '網站檢測日', '已等待天數'])
        self.backlog_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.backlog_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.backlog_table.setAlternatingRowColors(True)
        self.backlog_table.verticalHeader().setVisible(False)
        self.backlog_table.verticalHeader().setDefaultSectionSize(27)
        self.backlog_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bh = self.backlog_table.horizontalHeader()
        bh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        bh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        bh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        bh.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.backlog_table.setColumnWidth(0, 56)
        self.backlog_table.setColumnWidth(3, 96)
        self.backlog_table.setColumnWidth(4, 58)
        self.backlog_table.setColumnWidth(5, 102)
        self.backlog_table.setColumnWidth(6, 88)
        bp_lay.addWidget(self.backlog_table)
        bp_lay.addStretch(1)
        self.center_stack.addWidget(self.backlog_panel)

    def _build_ui_uninspected_view(self):
        # [視圖 2] 尚未檢測橋梁清單（含鄉鎮市快速切換膠囊＋A/B 裝備與缺 ID 篩選）
        self.uninsp_panel = QGroupBox('🚧 尚未檢測橋梁清單（依鄉鎮市快速篩選與派工檢視）')
        up_lay = QVBoxLayout(self.uninsp_panel)
        up_lay.setContentsMargins(10, 8, 10, 8)
        up_lay.setSpacing(6)

        up_head = QHBoxLayout()
        up_head.setSpacing(10)
        self.uninsp_summary_lbl = QLabel('目前無尚未檢測橋梁。')
        self.uninsp_summary_lbl.setWordWrap(True)
        self.chk_uninsp_ab = QCheckBox('只看 A/B 特殊裝備')
        self.chk_uninsp_ab.setToolTip('只顯示需要空拍機（A 級）或橋檢車／特殊裝備（B 級）的未檢橋梁')
        self.chk_uninsp_ab.toggled.connect(self._render_uninspected_table_only)
        self.chk_uninsp_noid = QCheckBox('只看缺 ID')
        self.chk_uninsp_noid.setToolTip('只顯示總表尚未補齊「二代系統ID」的未檢橋梁')
        self.chk_uninsp_noid.toggled.connect(self._render_uninspected_table_only)
        up_head.addWidget(self.uninsp_summary_lbl, 1)
        up_head.addWidget(self.chk_uninsp_ab)
        up_head.addWidget(self.chk_uninsp_noid)
        up_lay.addLayout(up_head)

        self.uninsp_town_host = QWidget()
        self.uninsp_town_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.uninsp_town_flow = theme.FlowLayout(self.uninsp_town_host, hspacing=6, vspacing=5)
        up_lay.addWidget(self.uninsp_town_host)

        self.uninsp_table = QTableWidget(0, 7)
        self.uninsp_table.setHorizontalHeaderLabels(['序號', '鄉鎮市', '橋梁名稱', '二代系統ID', '橋孔', '下橋路徑／裝備', '狀態提醒'])
        self.uninsp_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.uninsp_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.uninsp_table.setAlternatingRowColors(True)
        self.uninsp_table.verticalHeader().setVisible(False)
        self.uninsp_table.verticalHeader().setDefaultSectionSize(27)
        self.uninsp_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        uh = self.uninsp_table.horizontalHeader()
        uh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        uh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        uh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        uh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        uh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        uh.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        uh.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.uninsp_table.setColumnWidth(0, 56)
        self.uninsp_table.setColumnWidth(3, 96)
        self.uninsp_table.setColumnWidth(4, 58)
        self.uninsp_table.setColumnWidth(6, 118)
        up_lay.addWidget(self.uninsp_table)
        up_lay.addStretch(1)
        self.center_stack.addWidget(self.uninsp_panel)

    def _build_ui_filled_view(self, root):
        # [視圖 3] 已填寫橋梁清單（含鄉鎮市膠囊＋表單完整性快篩＋游標懸停檢核明細）
        self.filled_panel = QGroupBox('✅ 已填寫橋梁清單與表單完整性檢核（游標移至狀態欄顯示逐項明細）')
        fp_lay = QVBoxLayout(self.filled_panel)
        fp_lay.setContentsMargins(10, 8, 10, 8)
        fp_lay.setSpacing(6)

        fp_head = QHBoxLayout()
        fp_head.setSpacing(8)
        self.filled_summary_lbl = QLabel('目前尚無已填寫橋梁。')
        self.filled_summary_lbl.setWordWrap(True)
        fp_head.addWidget(self.filled_summary_lbl, 1)
        fp_lay.addLayout(fp_head)

        self.filled_town_host = QWidget()
        self.filled_town_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.filled_town_flow = theme.FlowLayout(self.filled_town_host, hspacing=6, vspacing=5)
        fp_lay.addWidget(self.filled_town_host)

        self.filled_issue_host = QWidget()
        self.filled_issue_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.filled_issue_flow = theme.FlowLayout(self.filled_issue_host, hspacing=6, vspacing=4)
        fp_lay.addWidget(self.filled_issue_host)

        self.filled_table = QTableWidget(0, 8)
        self.filled_table.setHorizontalHeaderLabels([
            '序號', '鄉鎮市', '橋梁名稱', '二代系統ID', '橋孔', '來源', '表單完整性（游標看明細）', '淨高／備註',
        ])
        self.filled_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.filled_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.filled_table.setAlternatingRowColors(True)
        self.filled_table.verticalHeader().setVisible(False)
        self.filled_table.verticalHeader().setDefaultSectionSize(27)
        self.filled_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        fh = self.filled_table.horizontalHeader()
        fh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        fh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        fh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        fh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        fh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        fh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        fh.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        fh.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.filled_table.setColumnWidth(0, 52)
        self.filled_table.setColumnWidth(3, 92)
        self.filled_table.setColumnWidth(4, 54)
        self.filled_table.setColumnWidth(5, 56)
        self.filled_table.setColumnWidth(7, 110)
        fp_lay.addWidget(self.filled_table)
        fp_lay.addStretch(1)
        self.center_stack.addWidget(self.filled_panel)

        self._sync_stack_size_policies(0)

        root.addStretch()
