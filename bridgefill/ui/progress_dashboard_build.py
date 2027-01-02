"""工作進度儀表板的版面建構（各區塊）。

（由 progress_dashboard.py 的 ProgressDashboardWidget._build_ui 拆出：連續段落搬成方法，原位置改為呼叫，行為不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QMenu, QProgressBar,
    QPushButton, QRadioButton, QSizePolicy, QStackedWidget, QTableWidget, QVBoxLayout, QWidget,
)
from .auto_refresh_mixin import CHOICES
from . import theme
from .new_bridges import NewBridgeBar
from .progress_ui import InlineProgressBanner
from .progress_widgets import BarTable, ElidedLabel, GapDelegate, NoticeLabel, OpenDelegate, SmoothBar, TownScroll

TOOLS_STYLE = ('QPushButton{background:#fff3d6; border:2px solid #e08a00; border-radius:6px; color:#7a4100; font-weight:bold;'
               ' padding:4px 20px 4px 10px;} QPushButton:hover{background:#ffe7b3;}')


class ProgressDashboardBuildMixin:
    def _build_ui_top_bar(self, page, root):
        # ── 1. 頂部工具列：總表來源與動作按鈕同一排，放不下自動換行 ──
        source_box = QFrame()
        source_box.setObjectName('ToolbarCard')
        s_lay = QVBoxLayout(source_box)
        s_lay.setContentsMargins(12, 8, 12, 8)
        s_lay.setSpacing(6)

        self.list_mode_google = QRadioButton('Google 試算表')
        self.list_mode_google.setToolTip('寫入 Google 試算表（多人共用不鎖檔）')
        self.list_mode_local = QRadioButton('本機 Excel')
        self.list_mode_local.setToolTip('寫入本機 Excel 檔（.xlsx）')
        self.list_mode_group = QButtonGroup(page)
        self.list_mode_group.addButton(self.list_mode_local)
        self.list_mode_group.addButton(self.list_mode_google)
        self.list_mode_local.setChecked(True)
        self.list_mode_local.toggled.connect(self.owner.list_mode_changed)

        self.list_label = ElidedLabel('尚未選擇總表檔')
        self.list_label.setFixedWidth(240)                  # 路徑較長時省略，完整內容看滑鼠提示
        self.google_pick = QComboBox()
        self.google_pick.setMinimumWidth(180)
        self.google_pick.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.google_pick.setToolTip('切換要寫入的 Google 試算表（在「同步設定」新增多組）')
        self.google_pick.activated.connect(lambda _i: self.owner.use_google_profile(self.google_pick.currentText()))

        self.btn_scan_dates = QPushButton('更新最新檢測進度')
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

        self.btn_calc_progress = QPushButton('檢測進度計算')
        self.btn_calc_progress.setToolTip('依目前總表與既有掃描快取即時重算工作進度（不查詢網站）')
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

        self.btn_list_tools = QPushButton('🛠 總表工具')
        self.btn_list_tools.setToolTip('建立新年度總表，以及目前總表的新橋建置、校正、同步與歸類')
        self.btn_list_tools.setStyleSheet(TOOLS_STYLE)
        self.list_tools_menu = theme.round_menu(QMenu(self.btn_list_tools))      # 內容由主視窗 fill_list_tools 填入
        self.btn_list_tools.setMenu(self.list_tools_menu)

        self.btn_rules_help = QPushButton('？規則與顏色說明')
        self.btn_rules_help.setToolTip('檢視總表黃／綠／橘底色意義、動態末欄「系統檢測完成日期」與增量快取規則')
        self.btn_rules_help.clicked.connect(self.show_rules_help_dialog)

        self.new_bridge_bar = NewBridgeBar(self.owner)      # 總表新增、還沒建置基本資料的橋（平時隱藏）

        btn_host = QWidget()
        btn_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        btn_flow = theme.FlowLayout(btn_host, hspacing=6, vspacing=6)
        for w in (
            self._segment(self.list_mode_google, self.list_mode_local), self.google_pick, self.list_label,
            self.btn_choose_local, self.btn_scan_dates, self.chk_full_rescan, self.btn_calc_progress,
            self.chk_auto_refresh, self.auto_minutes, self.btn_open_target, self.btn_cloud_cfg, self.btn_list_tools,
            self.btn_cloud_export, self.btn_rules_help,
        ):
            if w is not self.google_pick:
                w.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_flow.addWidget(w)
        first = QHBoxLayout()
        first.setSpacing(10)
        first.addWidget(btn_host, 1)
        first.addWidget(self.new_bridge_bar, 0, Qt.AlignmentFlag.AlignTop)
        s_lay.addLayout(first)

        self.list_status = NoticeLabel()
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

    def _segment(self, *buttons):
        """兩段式切換（外觀像分段按鈕，仍是單選鈕）；樣式在 apply_theme。"""
        box = QFrame()
        box.setObjectName('Segment')
        lay = QHBoxLayout(box)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        for button in buttons:
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            lay.addWidget(button)
        box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._segments.append(box)
        return box

    def _build_scope_controls(self, page, row):
        # ── 統計範圍（全案累計 ⇄ 單月明細） ──
        self.scope_overall_rb = QRadioButton('全案累計')
        self.scope_monthly_rb = QRadioButton('單月明細')
        self.scope_monthly_rb.setToolTip('單月的外業與填寫完成數，以及各鄉鎮當月明細')
        self.scope_group = QButtonGroup(page)
        self.scope_group.addButton(self.scope_overall_rb)
        self.scope_group.addButton(self.scope_monthly_rb)
        self.scope_overall_rb.setChecked(True)

        self.month_combo = QComboBox()
        self.month_combo.setMinimumWidth(170)
        self.month_combo.setEnabled(False)
        self.month_combo.setToolTip('選擇要檢視的檢測月份（自動依各鄉鎮統計該月外業檢測與系統填寫完成數量）')
        self.month_combo.addItem('尚無月份資料', '')
        self.month_combo.hide()                      # 選「單月明細」才顯示
        row.addWidget(self._segment(self.scope_overall_rb, self.scope_monthly_rb))

        self.scope_overall_rb.toggled.connect(self._on_scope_toggled)
        self.month_combo.activated.connect(self._on_month_selected)

    @staticmethod
    def _card(title=''):
        card = QFrame()
        card.setObjectName('ToolbarCard')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(7)
        head = QHBoxLayout()
        head.setSpacing(6)
        label = QLabel(title)
        head.addWidget(label)
        head.addStretch(1)
        lay.addLayout(head)
        return card, lay, head, label

    def _build_side_cards(self, page):
        # ── 3. 左欄三張卡：全案進度、預估完成、各鄉鎮 ──
        self.side = QWidget()
        side = QVBoxLayout(self.side)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(10)

        card, lay, head, self.progress_title = self._card('全案進度')
        self._build_scope_controls(page, head)
        lay.addWidget(self.month_combo)
        self.kpi_insp_big, self.kpi_insp_sub, self.kpi_insp_bar = self._big_number(lay, 'blue')
        self.kpi_fill_big, self.kpi_fill_sub, self.kpi_fill_bar = self._big_number(lay, 'green')
        self.kpi_foot, self.scan_meta_badge = QLabel(''), QLabel('')
        for label in (self.kpi_foot, self.scan_meta_badge):
            label.setWordWrap(True)
            lay.addWidget(label)
        side.addWidget(card)

        card, lay, head, self.kpi_eta_title = self._card('預估完成')
        self.btn_eta_help = QPushButton('？說明')
        self.btn_eta_help.setFixedHeight(22)
        self.btn_eta_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eta_help.setToolTip('檢視「工作日版（扣例假與國定假）」與「日曆天版（每日工作）」計算方式說明')
        self.btn_eta_help.clicked.connect(self.show_eta_help_dialog)
        head.addWidget(self.btn_eta_help)
        self.kpi_eta_work_meta, self.kpi_eta_cal_meta = QLabel('工作日'), QLabel('日曆天')
        self.kpi_eta_work_date, self.kpi_eta_cal_date = QLabel('—'), QLabel('—')
        for meta, day in ((self.kpi_eta_work_meta, self.kpi_eta_work_date), (self.kpi_eta_cal_meta, self.kpi_eta_cal_date)):
            row = QHBoxLayout()
            row.addWidget(meta, 1)
            row.addWidget(day)
            lay.addLayout(row)
        self.kpi_eta_foot = QLabel('')
        self.kpi_eta_foot.setWordWrap(True)
        lay.addWidget(self.kpi_eta_foot)
        side.addWidget(card)

        card, lay, head, self.towns_title = self._card('各鄉鎮')
        lay.setContentsMargins(9, 12, 9, 9)
        head.setContentsMargins(7, 0, 7, 0)
        self.btn_view_overview = QPushButton('明細表')
        self.btn_view_overview.setFixedHeight(22)
        self.btn_view_overview.setToolTip('在右邊顯示各鄉鎮的完整數字（橋孔、程式／手動填寫、落差、免檢、路徑）')
        head.addWidget(self.btn_view_overview)
        self.town_host = QWidget()
        self.town_host.setObjectName('TownHost')
        self.town_list = QVBoxLayout(self.town_host)
        self.town_list.setContentsMargins(0, 0, 0, 0)
        self.town_list.setSpacing(2)
        self.town_list.addStretch(1)
        self.town_scroll = TownScroll()
        self.town_scroll.setWidget(self.town_host)
        lay.addWidget(self.town_scroll, 1)
        side.addWidget(card, 1)

    @staticmethod
    def _big_number(lay, tone):
        """大百分比、右邊座數，下面一條進度。"""
        big, sub, bar = QLabel('—'), ElidedLabel('尚未計算'), SmoothBar(0.0, tone=tone)
        sub.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        sub.setContentsMargins(0, 0, 0, 8)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(big)
        row.addWidget(sub, 1)
        lay.addLayout(row)
        lay.addWidget(bar)
        return big, sub, bar

    def _build_work_card(self, page):
        # ── 4. 右邊大卡：標題寫明要處理什麼，右上切換鄉鎮與清單，表格填滿高度 ──
        self.work_card = QFrame()
        self.work_card.setObjectName('ToolbarCard')
        lay = QVBoxLayout(self.work_card)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        title_box = QWidget()
        title_lay = QHBoxLayout(title_box)
        title_lay.setContentsMargins(0, 0, 0, 0)
        title_lay.setSpacing(10)
        self.view_title = QLabel('')
        self.view_tag = QLabel('')
        self.view_tag.hide()
        self.kpi_missing_btn = QPushButton('')          # 已填寫但表單有缺項：點了只看有缺漏的橋
        self.kpi_missing_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.kpi_missing_btn.setToolTip('已填寫的橋中，表單仍有缺漏的座數；點一下只看有缺漏的橋')
        self.kpi_missing_btn.clicked.connect(self.show_incomplete)
        self.kpi_missing_btn.hide()
        for widget in (self.view_title, self.view_tag, self.kpi_missing_btn):
            title_lay.addWidget(widget)
        title_lay.addStretch(1)

        pick_box = QWidget()
        pick_lay = QHBoxLayout(pick_box)
        pick_lay.setContentsMargins(0, 0, 0, 0)
        pick_lay.setSpacing(8)
        self.town_pick = QComboBox()
        self.town_pick.setMinimumWidth(130)
        self.town_pick.setToolTip('只看一個鄉鎮（也可以點左邊的鄉鎮）')
        self.town_pick.activated.connect(lambda _i: self.set_sheet_filter(self.town_pick.currentData()))
        pick_lay.addWidget(self.town_pick)
        self.btn_view_backlog, self.btn_view_filled = QPushButton('待填寫 0'), QPushButton('已填寫 0')
        self.btn_view_uninspected, self.btn_view_week = QPushButton('尚未檢測 0'), QPushButton('週產能')
        self.view_segment = self._segment(self.btn_view_backlog, self.btn_view_filled, self.btn_view_uninspected, self.btn_view_week)
        pick_lay.addWidget(self.view_segment)
        self.view_buttons = {'backlog': self.btn_view_backlog, 'filled': self.btn_view_filled,
                             'uninspected': self.btn_view_uninspected, 'week': self.btn_view_week,
                             'overview': self.btn_view_overview}
        self._center_view_group = QButtonGroup(page)
        self._center_view_group.setExclusive(True)
        for view, button in self.view_buttons.items():
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._center_view_group.addButton(button)
            button.clicked.connect(lambda _chk=False, v=view: self.set_center_view(v))

        self.work_head = QBoxLayout(QBoxLayout.Direction.LeftToRight)       # 視窗窄時改成上下兩排
        self.work_head.setSpacing(8)
        self.work_head.addWidget(title_box, 1)
        self.work_head.addWidget(pick_box, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(self.work_head)
        self.center_stack = QStackedWidget()
        lay.addWidget(self.center_stack, 1)

    def _page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.center_stack.addWidget(page)
        return lay

    @staticmethod
    def _hint(text=''):
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        return label

    def _build_town_page(self):
        # [視圖 0] 各鄉鎮明細表
        lay = self._page()
        self.town_table = BarTable(0, 8)
        self.town_table.setHorizontalHeaderLabels([
            '鄉鎮市', '外業檢測進度', '檢測(座/孔)',
            '系統填寫進度', '填寫(座)', '落差', '免檢', '路徑',
        ])
        self.town_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.town_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.town_table.setAlternatingRowColors(True)
        self.town_table.verticalHeader().setVisible(False)
        self.town_table.verticalHeader().setDefaultSectionSize(32)
        self.town_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.town_table.setItemDelegate(GapDelegate(self.town_table))
        self.town_table.cellClicked.connect(self._on_town_table_clicked)
        lay.addWidget(self.town_table, 1)
        self.town_empty_lbl = self._hint('點擊上方「檢測進度計算」或「更新最新檢測進度」，即可列出各鄉鎮市進度。')
        lay.addWidget(self.town_empty_lbl)
        self.town_table.hide()

    def _build_week_page(self):
        # [視圖 4] 週／月橋梁檢測進度（超過 6 週自動分頁切換）
        lay = self._page()
        self.week_pager_bar = QFrame()
        wp_lay = QHBoxLayout(self.week_pager_bar)
        wp_lay.setContentsMargins(4, 2, 4, 2)
        wp_lay.setSpacing(6)
        self.btn_week_prev = QPushButton('◀ 較新 6 週')
        self.btn_week_prev.clicked.connect(lambda: self._step_week_page(-1))
        self.week_page_lbl = QLabel('')
        self.week_page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_week_next = QPushButton('較舊 6 週 ▶')
        self.btn_week_next.clicked.connect(lambda: self._step_week_page(1))
        self.btn_week_show_all = QPushButton('全部')
        self.btn_week_show_all.setCheckable(True)
        self.btn_week_show_all.setToolTip('切換顯示全部週次或每頁 6 週精簡檢視')
        self.btn_week_show_all.toggled.connect(self._on_week_show_all_toggled)
        wp_lay.addWidget(self.btn_week_prev)
        wp_lay.addWidget(self.week_page_lbl, 1)
        wp_lay.addWidget(self.btn_week_next)
        wp_lay.addWidget(self.btn_week_show_all)
        self.week_pager_bar.hide()
        lay.addWidget(self.week_pager_bar)

        self.week_table = QTableWidget(0, 5)
        self.week_table.setHorizontalHeaderLabels(['週次（區間）', '本週橋孔產能', '座數', '累計孔', '累計%'])
        self.week_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.week_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.week_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.week_table.setAlternatingRowColors(True)
        self.week_table.verticalHeader().setVisible(False)
        self.week_table.verticalHeader().setDefaultSectionSize(34)
        self.week_table.cellClicked.connect(self._on_week_table_clicked)
        wh = self.week_table.horizontalHeader()
        wh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        wh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        wh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.week_table.setColumnWidth(0, 170)
        self.week_table.setColumnWidth(2, 70)
        self.week_table.setColumnWidth(3, 80)
        self.week_table.setColumnWidth(4, 80)
        lay.addWidget(self.week_table, 1)
        self.week_empty_lbl = self._hint('執行一次「更新最新檢測進度」後，將自動按 ISO 週次彙整每週橋孔數並推估完工日。')
        lay.addWidget(self.week_empty_lbl)
        self.week_table.hide()

    def _list_table(self, headers, widths):
        """橋梁清單：第一欄橋名、最後一欄「開啟」；widths 沒給寬度的欄平分剩餘空間。"""
        table = QTableWidget(0, len(headers) + 1)
        table.setHorizontalHeaderLabels([*headers, ''])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setShowGrid(False)
        table.setMouseTracking(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(34)
        head = table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        last = len(headers)
        for col in range(last + 1):
            width = 78 if col == last else widths.get(col)
            head.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed if width else QHeaderView.ResizeMode.Stretch)
            if width:
                table.setColumnWidth(col, width)
        table.setItemDelegateForColumn(last, OpenDelegate(table))
        table.cellClicked.connect(lambda row, col: self._open_row(table, row) if col == last else None)
        table.cellActivated.connect(lambda row, col: self._open_row(table, row) if col != last else None)     # Enter 或連點兩下
        return table

    def _build_backlog_page(self):
        # [視圖 1] 已檢測、還沒填寫（等最久的在前）
        lay = self._page()
        self.backlog_table = self._list_table(['橋梁名稱', '鄉鎮', 'ID', '跨數', '檢測完成', '等待'],
                                              {2: 96, 3: 62, 4: 112, 5: 92})
        lay.addWidget(self.backlog_table, 1)
        self.backlog_note = self._hint()
        lay.addWidget(self.backlog_note)

    def _build_uninspected_page(self):
        # [視圖 2] 尚未檢測（可只看 A/B 裝備、缺 ID）
        lay = self._page()
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.chk_uninsp_ab = QCheckBox('只看 A/B 特殊裝備')
        self.chk_uninsp_ab.setToolTip('只顯示需要空拍機（A 級）或橋檢車／特殊裝備（B 級）的未檢橋梁')
        self.chk_uninsp_noid = QCheckBox('只看缺 ID')
        self.chk_uninsp_noid.setToolTip('只顯示總表尚未補齊「二代系統ID」的未檢橋梁')
        for box in (self.chk_uninsp_ab, self.chk_uninsp_noid):
            box.toggled.connect(self._render_uninspected_table_only)
            tools.addWidget(box)
        tools.addStretch(1)
        lay.addLayout(tools)
        self.uninsp_table = self._list_table(['橋梁名稱', '鄉鎮', 'ID', '跨數', '下橋路徑／裝備', '狀態'], {2: 96, 3: 62})
        lay.addWidget(self.uninsp_table, 1)
        self.uninsp_note = self._hint()
        lay.addWidget(self.uninsp_note)

    def _build_filled_page(self):
        # [視圖 3] 已填寫與表單完整性（游標移到任一欄看逐項明細）
        lay = self._page()
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.issue_pick = QComboBox()
        self.issue_pick.setMinimumWidth(170)
        self.issue_pick.setToolTip('依表單缺漏的項目篩選')
        self.issue_pick.activated.connect(lambda _i: self.set_filled_issue_filter(self.issue_pick.currentData()))
        self.filled_note = ElidedLabel('')
        tools.addWidget(self.issue_pick)
        tools.addWidget(self.filled_note, 1)
        lay.addLayout(tools)
        self.filled_table = self._list_table(['橋梁名稱', '鄉鎮', 'ID', '跨數', '檢測完成', '填寫完成', '表單完整性', '淨高／備註'],
                                             {2: 84, 3: 56, 4: 100, 5: 100, 7: 116})
        lay.addWidget(self.filled_table, 1)
