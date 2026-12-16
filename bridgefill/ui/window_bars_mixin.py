"""主視窗上方工具列與「檢核」分頁的版面建構。

（由 window_layout_mixin.py 拆出；WindowLayoutMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QStackedWidget, QTableWidget, QToolButton, QVBoxLayout, QWidget,
)
from ..core.errors import FILE_ERRORS
from ..core import list_template
from ..core.bridge_photos import load_custom
from ..core.editing import RULES_NAME, load_rules_checked, rules_file
from ..core.local_files import APP_DIR, RULES_DIR, resolve_existing
from ..core.rule_add import migrate_auto_rules
from ..core.scheduler import WatchQueue
from . import theme
from .browser import SHORTCUTS
from .side_compare_dialog import ModeSliderSwitch
from .layout_widgets import (
    KindBadgeDelegate, SiteRail, _SteppedChoiceScrollArea, make_photo_options_button,  # noqa: F401
)
from .review_card import ReviewCard
from .ui_constants import (
    FILTERS, OLD_RULES, OVERALL_CARDS, OVERALL_LABELS, OVERALL_TIPS, SITE_MODES, TABLE_COLUMNS, VERSION,
)


class WindowBarsMixin:
    def _build_top_bar(self, supervisor_path):
        """上方工具列：橋名、開始掃描、總表選橋／排程、歷史紀錄、網站顯示、副螢幕、停止、其他功能與操作速查。"""
        # 上方：橋名 → 開始；網站選單（含精簡網頁）；常用捷徑與 ？操作速查
        bar = QHBoxLayout()
        self.bridge_name = QLineEdit()
        self.bridge_name.setPlaceholderText('🔍 橋名或二代系統ID，Enter 掃描')
        self.bridge_name.setToolTip('輸入橋名（例：產業一號橋）或二代系統ID（同名橋請用 ID 區分），按 Enter 或「▶ 開始掃描」')
        self.bridge_name.setMinimumWidth(220)
        self.bridge_name.setMaximumWidth(340)
        self.bridge_name.returnPressed.connect(lambda: self.run_by_name())
        self.start_button = QPushButton('▶ 開始掃描')
        self.start_button.clicked.connect(lambda: self.run_by_name())
        # 歷史紀錄：之前掃描過的橋，選了直接接續審查，不必重新掃描
        self.history_menu = QMenu(self)
        self.history_menu.aboutToShow.connect(self.fill_history)
        history = QToolButton()
        history.setText('歷史紀錄')
        history.setToolTip('之前掃描過的橋：選一筆直接接續審查與修改，不必重新掃描')
        history.setMenu(self.history_menu)
        history.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        schedule_btn = QPushButton('總表／排程掃描')
        schedule_btn.setToolTip('從橋梁總表勾選多座橋立即依序掃描（模式 A），或設定監看時段自動輪詢（模式 B）')
        schedule_btn.clicked.connect(self.schedule_dialog)
        self.app_title = QLabel('🌉 公路橋梁填報助手')
        self.app_title.setObjectName('AppTitle')
        bar.addWidget(self.app_title)
        bar.addSpacing(6)
        bar.addWidget(self.bridge_name)
        bar.addWidget(self.start_button)
        bar.addWidget(schedule_btn)
        bar.addWidget(history)
        self.buttons = {'history': history, 'schedule': schedule_btn}
        # 網站顯示：一個選單，整合本期／前期／並排與精簡網頁切換
        site = QToolButton()
        site.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.site_menu = QMenu(self)
        self.site_actions = {}
        group = QActionGroup(self)
        for key, text in SITE_MODES.items():
            action = self.site_menu.addAction(text)
            action.setCheckable(True)
            action.setActionGroup(group)
            action.triggered.connect(lambda _=False, k=key: self.set_site_mode(k))
            self.site_actions[key] = action
        self.site_menu.addSeparator()
        lite = self.site_menu.addAction('顯示完整網頁（目前為精簡網頁）')
        lite.setToolTip('目前為精簡網頁（隱藏標題列、選單、檢測人員照片、檢測路徑、3D／Word 按鈕）。'
                        '點選切換為網站原貌；只改畫面，不影響資料')
        lite.triggered.connect(self.toggle_lite)
        site.setMenu(self.site_menu)
        site.setToolTip('選擇要顯示的網站：本期、前期、並排，或切換精簡／完整網頁')
        hide = QPushButton('隱藏網站')
        hide.setObjectName('SiteToggle')
        hide.setToolTip('隱藏／顯示網站（顯示時恢復左邊選的本期、前期或兩者並排）')
        hide.clicked.connect(self.toggle_site)
        screens_btn = QPushButton('網站移至副螢幕')
        screens_btn.setCheckable(True)
        screens_btn.setToolTip('將左側網站彈出移至另一個螢幕獨立顯示，主視窗專注工作區（再次點擊收回主視窗）')
        screens_btn.toggled.connect(lambda on: self.split_screens(on))
        self.buttons['site_mode'], self.buttons['site'], self.buttons['lite'] = site, hide, lite
        self.buttons['screens'] = screens_btn
        self.lite = True
        self.chosen_mode = 'current'
        stop_btn = QPushButton('■ 停止')
        stop_btn.clicked.connect(self.stop)
        stop_btn.setEnabled(False)
        stop_btn.setVisible(False)
        self.buttons['stop'] = stop_btn
        self._top_right = (site, hide, screens_btn, stop_btn)

        # 其他功能：進階查詢直接置頂，系統設定與年度建檔分組，除錯工具收入「開發人員選項」
        self.more = QMenu(self)
        self.menu_actions = {}
        for text, target in SHORTCUTS.items():
            self.menu_actions[text] = self.more.addAction(text, lambda u=target: self.view.open(u))
        self.more.addSeparator()

        self.menu_actions['prior_doc_flat'] = self.more.addAction(
            '建立前期資料(不分跨)', lambda: self.prior_sheet_dialog('flat')
        )
        self.menu_actions['prior_doc_span'] = self.more.addAction(
            '建立前期資料(分跨)', lambda: self.prior_sheet_dialog('span')
        )
        self.more.addSeparator()

        settings_menu = self.more.addMenu('⚙ 設定')
        self.menu_actions['login'] = settings_menu.addAction('記住帳號密碼…（可存多組，登入頁自動填入）', self.login_dialog)
        self.account_menu = settings_menu.addMenu('登入頁填入帳號')
        self.account_menu.aboutToShow.connect(self.fill_account_menu)
        self.menu_actions['logout'] = settings_menu.addAction('登出 BMS2 網站', self.logout_site)
        settings_menu.addSeparator()
        self.menu_actions['rules'] = settings_menu.addAction('劣化規則與維修單價管理…', self.rules_dialog)
        self.menu_actions['chiefs'] = settings_menu.addAction('單位主管設定…', self.edit_supervisors)
        self.menu_actions['pictures'] = settings_menu.addAction('照片暫存管理（前期缺失照片）…', self.picture_cache_dialog)
        settings_menu.addSeparator()
        self.menu_actions['keys_folder'] = settings_menu.addAction('開啟金鑰資料夾（user_data\\keys）', self.open_keys_folder)
        self.menu_actions['keys_reload'] = settings_menu.addAction(
            '重新掃描金鑰資料夾…', lambda: self.autoload_key_files(force=True, interactive=True)
        )
        self.photo_titles_path = (Path(supervisor_path).parent if supervisor_path else RULES_DIR) / 'photo_titles.json'
        load_custom(self.photo_titles_path)                  # 各縣市政府自訂的六張照片標題（設定入口在 ④ 基本照片頁）
        self.init_custom_schema(Path(supervisor_path).parent if supervisor_path else RULES_DIR)
        self.site_window = None                              # 副螢幕獨立網站視窗
        self.more.addSeparator()

        list_tools_menu = self.more.addMenu('建立新橋梁總表作業')
        self.menu_actions['new_list_workflow'] = list_tools_menu.addAction(
            '📋 開啟建立新橋梁總表作業頁…', self.open_new_list_workflow_dialog
        )
        list_tools_menu.addSeparator()
        self.menu_actions['custom_schema'] = list_tools_menu.addAction(
            '步驟一-1. 編輯縣市總表與自訂欄位…', self.custom_schema_dialog
        )
        self.menu_actions['list_template'] = list_tools_menu.addAction('步驟一-2. 建立空白總表範本…', self.create_list_template)
        self.menu_actions['list_import'] = list_tools_menu.addAction('步驟一-3. 導入前期總表資料…', self.import_prior_list)
        list_tools_menu.addSeparator()
        self.menu_actions['list_ids'] = list_tools_menu.addAction('步驟二-1. 比對橋梁ID與基本資料', lambda: self.batch_basic_ids())
        self.menu_actions['list_prior'] = list_tools_menu.addAction('步驟二-2. 建立前期劣化資料', lambda: self.batch_prior_only())
        self.menu_actions['list_rebuild'] = list_tools_menu.addAction('步驟二-3. 單筆資料修正…', lambda: self.rebuild_prior())

        dev_menu = self.more.addMenu('開發人員選項')
        self.menu_actions['open'] = dev_menu.addAction('開啟掃描檔…', self.open_saved)
        self.menu_actions['open_completed'] = dev_menu.addAction('開啟核對完成檔（now-output 離線檢視／同步）…',
                                                                 lambda: self.open_completed_output_dialog())
        dev_menu.addSeparator()
        self.menu_actions['batch_sync'] = dev_menu.addAction('批次同步已掃描的橋…', lambda: self.batch_sync_sessions())
        self.menu_actions['list_organize'] = dev_menu.addAction('依總表歸類前期與基本資料…', lambda: self.organize_store())
        self.menu_actions['excel_to_google'] = dev_menu.addAction(
            '本機 Excel 比對導入 Google 試算表…', self.import_excel_to_google_dialog
        )
        dev_menu.addSeparator()
        self.menu_actions['schedule_dir'] = dev_menu.addAction(
            '開啟排程快取資料夾（user_data\\schedule）', self.open_schedule_dir
        )
        self.menu_actions['temp'] = dev_menu.addAction('開啟暫存資料夾', self.open_folder)
        self.more.addSeparator()
        self.menu_actions['theme_toggle'] = self.more.addAction('🌙 切換為夜間模式（目前日間）', self.toggle_theme_mode)

        self.schedules, self.schedule_alive = [], True       # 排程清單：[{at: 時間, names: [橋名…]}]（可多筆累加）
        self.watch_queue = WatchQueue()                      # 監看時段輪詢佇列（從總表勾選、上傳穩定緩衝）
        self.last_alive = None
        self.schedule_timer = QTimer(self)
        self.schedule_timer.timeout.connect(self.schedule_tick)
        self.schedule_label = QLabel('')
        self.schedule_label.setStyleSheet('color:#7a4d00;')
        self.run_schedule_now_btn = QPushButton('▶ 立即掃描剩餘排程')
        self.run_schedule_now_btn.setToolTip('提早收工或不等排程時間，立即掃描尚未完成的排程橋梁')
        self.run_schedule_now_btn.clicked.connect(self.run_remaining_schedule_now)
        self.run_schedule_now_btn.hide()
        more = QToolButton()
        more.setText('其他功能')
        more.setMenu(self.more)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        help_btn = QPushButton('？操作速查')
        help_btn.setToolTip('查看 30 秒作業流程圖與顏色意義速查表')
        help_btn.clicked.connect(self.show_quick_guide)
        self.buttons['help'] = help_btn
        logout_btn = QPushButton('登出網站')
        logout_btn.setToolTip('登出 BMS2 網站並回到登入頁（不刪除任何本機資料；作業進行中不會登出）')
        logout_btn.clicked.connect(self.logout_site)
        self.buttons['logout'] = logout_btn
        self.mode_switch = ModeSliderSwitch(('填報作業', '並排檢核', '工作進度', '拍攝照片檢核'), parent=self)
        self.mode_switch.modeChanged.connect(self.set_workspace_mode)
        # 方案 A：左（搜尋與掃描）｜中（模式滑軌）｜右（網站顯示與其他）
        bar.addStretch(1)
        bar.addWidget(self.mode_switch)
        bar.addStretch(1)
        for widget in self._top_right:
            bar.addWidget(widget)
        bar.addWidget(more)
        bar.addWidget(logout_btn)
        bar.addWidget(help_btn)
        self.summary = QLabel('登入網站後，輸入橋名按「開始」：程式自動查詢、找出本期與前期、掃描並配對。目前全程唯讀，不修改網站。')
        self.summary.setWordWrap(True)
        self.summary.setObjectName('SummaryBar')
        return bar

    def _build_check_tab(self, rules_path, supervisor_path):
        """① 核對缺失分頁：狀態膠囊、缺失清單、下一步橫幅、工具列、照片控制、核對卡片與未掃描前的引導頁。"""
        # ① 核對與修改：一張缺失清單（審查與填寫合併成一個狀態）＋下方工作區
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.currentTextChanged.connect(self.refresh_table)
        self.overall_filter = '待處理'
        self.status_buttons = {}
        cards_widget = QWidget()
        cards_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        cards = theme.FlowLayout(cards_widget, hspacing=5, vspacing=4)
        self.status_cards_layout = cards
        for key in OVERALL_CARDS:
            button = QPushButton(OVERALL_LABELS.get(key, key))
            button.setCheckable(True)
            button.setMinimumHeight(26)
            button.setToolTip(OVERALL_TIPS[key])
            button.clicked.connect(lambda _=False, k=key: self.set_overall_filter(k))
            cards.addWidget(button)
            self.status_buttons[key] = button

        # 下一步／待確認引導橫幅（有未確認程式建議顯示橘色提醒；全數核對完顯示綠色一鍵跳轉）
        self.next_step_banner = QFrame()
        self.next_step_banner.setObjectName('NextBanner')
        ns_lay = QHBoxLayout(self.next_step_banner)
        ns_lay.setContentsMargins(10, 5, 10, 5)
        self.next_step_label = QLabel('')
        self.next_step_label.setStyleSheet('color:#1b5e20; font-weight:bold; border:none;')
        self.next_step_label.setWordWrap(True)
        self.next_step_btn = QPushButton('前往 ② 回填網站 →')
        theme.send(self.next_step_btn)
        self.next_step_btn.clicked.connect(self._jump_next_step)
        ns_lay.addWidget(self.next_step_label, 1)
        ns_lay.addWidget(self.next_step_btn)
        self.next_step_banner.hide()
        self.table = QTableWidget(0, len(TABLE_COLUMNS))
        self.table.setHorizontalHeaderLabels(TABLE_COLUMNS)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)    # 斑馬紋（沒有狀態底色的列）
        rows = self.table.verticalHeader()          # 每列固定兩行高；完整內容看滑鼠提示或下方工作區
        rows.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        rows.setDefaultSectionSize(self.table.fontMetrics().lineSpacing() * 2 + 10)
        self.table.currentCellChanged.connect(lambda row, *_: self.select_row(row))
        self.filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)   # 篩選文字不省略
        self.filter.setMinimumWidth(60)        # 空間足夠時完整顯示；視窗很窄時才縮（不撐寬工作區）
        self.table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerItem)        # 捲動一次一列（分段）
        self.table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.table.setItemDelegateForColumn(4, KindBadgeDelegate(self.table))
        # 工具列：照片選項收進下拉、次要動作收進「⋯」，方案 A 與方案 B 皆維持清爽單行
        toolbar_widget = QWidget()
        toolbar_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        toolbar = theme.FlowLayout(toolbar_widget, hspacing=6, vspacing=4)
        self.toolbar_left = toolbar
        self.confirm_all_button = QPushButton('確認全部')     # 確認「程式建議(待確認)」中未確認的高信心判定
        self.confirm_all_button.setToolTip('「程式建議(待確認)」中程式高信心判定、尚未確認的項目：看過沒問題後一次全部確認')
        self.confirm_all_button.clicked.connect(lambda: self.confirm_all())
        self.confirm_all_button.setEnabled(False)
        self.buttons['skip_fix'] = self.skip_button('fix')
        self.card = ReviewCard()
        self.auto_photo_check = None                    # 4.0 的「換筆自動開照片」改為照片區的「自動開啟」
        # 照片控制群組：直接點擊「開啟缺失照片」，期別與顯示選項收進右側下拉選單
        photo_group = QFrame()
        photo_group.setObjectName('ToolbarGroup')
        pg_lay = QHBoxLayout(photo_group)
        pg_lay.setContentsMargins(2, 1, 2, 1)
        pg_lay.setSpacing(2)
        pg_lay.addWidget(self.card.photo_buttons['open'])
        self.photo_options_btn = make_photo_options_button(
            self.card.photo_checks, self.card.photo_buttons['main'], photo_group
        )
        pg_lay.addWidget(self.photo_options_btn)
        toolbar.addWidget(photo_group)
        for key, text, tip, slot in (
                ('fill_rescan', '重新掃描本期', '重新讀取網站本期缺失（前期沿用上次掃描），更新清單', lambda: self.rescan_current()),
                ('fill_plan', '重新整理', '依最新的審查與修改重新計算', lambda: self.build_fill_plan())):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            self.buttons[key] = button
        toolbar.addWidget(self.buttons['fill_rescan'])
        toolbar.addWidget(self.buttons['skip_fix'])
        self.filter_label = QLabel('篩選')
        filter_group = QWidget()
        fg_lay = QHBoxLayout(filter_group)
        fg_lay.setContentsMargins(2, 0, 0, 0)
        fg_lay.setSpacing(4)
        fg_lay.addWidget(self.filter_label)
        fg_lay.addWidget(self.filter)
        toolbar.addWidget(filter_group)
        # 次要工具收進「⋯」選單（不佔主工具列寬度）
        more_check = QToolButton()
        more_check.setText('⋯')
        more_check.setToolTip('更多操作（重新整理、回到缺失主頁面）')
        more_check.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_check_menu = QMenu(more_check)
        act_plan = more_check_menu.addAction('重新整理')
        act_plan.setToolTip(self.buttons['fill_plan'].toolTip())
        act_plan.triggered.connect(self.buttons['fill_plan'].click)
        act_main = more_check_menu.addAction('回到缺失主頁面')
        act_main.setToolTip(self.card.photo_buttons['main'].toolTip())
        act_main.triggered.connect(self.card.photo_buttons['main'].click)
        more_check_menu.aboutToShow.connect(lambda: (
            act_plan.setEnabled(self.buttons['fill_plan'].isEnabled()),
            act_main.setEnabled(self.card.photo_buttons['main'].isEnabled()),
        ))
        more_check.setMenu(more_check_menu)
        toolbar.addWidget(more_check)
        self.card.photo_sides_changed.connect(self.photo_sides_updated)
        self.card.decided.connect(self.decide)
        self.card.moved.connect(self.move)
        self.card.relink.connect(self.relink)
        self.card.photos.connect(self.show_photos)
        self.card.auto_photos.connect(self.auto_photos_changed)
        self.auto_opened = None                      # 自動開啟本期照片：上次開過的那一筆（同一筆不重複開）
        self.card.edited.connect(self.save_edit)
        self.card.kept.connect(lambda: self.keep_current(self.pairs[self.index] if 0 <= self.index < len(self.pairs) else None))
        card_scroll = QScrollArea()
        card_scroll.setWidgetResizable(True)
        card_scroll.setWidget(self.card)
        # 方案 B（網站隱藏）用：清單標題與精簡工具列合併成單一橫列
        self.list_panel = QWidget()
        lp_lay = QVBoxLayout(self.list_panel)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(4)
        self.defect_list_head = QFrame()
        self.defect_list_head.setObjectName('ToolbarCard')
        self.defect_list_head_box = QHBoxLayout(self.defect_list_head)
        self.defect_list_head_box.setContentsMargins(10, 5, 8, 5)
        self.defect_list_head_box.setSpacing(8)
        self.list_title = QLabel('<b>缺失清單</b>')
        self.defect_list_head_box.addWidget(self.list_title)
        self.defect_list_head.hide()
        lp_lay.addWidget(self.defect_list_head)
        lp_lay.addWidget(self.table, 1)
        check_parts = QSplitter(Qt.Orientation.Vertical)
        check_parts.addWidget(self.list_panel)
        check_parts.addWidget(card_scroll)
        check_parts.setChildrenCollapsible(False)
        check_parts.setSizes([290, 560])
        self.check_parts = check_parts

        # 未掃描前的三步驟引導頁（v4.6：合併總表選橋掃描與排程監看）
        welcome = QWidget()
        w_layout = QVBoxLayout(welcome)
        w_layout.addStretch(1)
        w_card = QFrame()
        w_card.setObjectName('WelcomeCard')
        w_card.setMaximumWidth(660)
        wc_layout = QVBoxLayout(w_card)
        wc_layout.setContentsMargins(22, 20, 22, 20)
        wc_layout.setSpacing(10)
        w_title = QLabel(f'歡迎使用 公路橋梁填報助手 {VERSION}')
        w_title.setStyleSheet('font-size:16pt; font-weight:bold; color:#00549e; border:none; padding:0;')
        w_body = QLabel(
            '請依下方三步驟開始作業（① 核對前全程唯讀，不會修改網站資料）：\n\n'
            '  1. 在左側登入 BMS2 橋梁管理系統帳號。\n'
            '  2. 點下方「依總表選擇橋梁掃描 / 排程監看…」挑選今日橋梁（模式 A 立即掃描／模式 B 時段輪詢），\n'
            '     或於上方輸入橋名按「▶ 開始掃描」、從「歷史紀錄」接續舊檔。\n'
            '  3. 依序完成 ① 核對缺失 → ② 回填網站 → ③ 填寫意見 → ④ 基本照片 → ⑤ 匯出比對 → ⑥ 橋梁總表。'
        )
        w_body.setWordWrap(True)
        w_body.setStyleSheet('font-size:10pt; color:#333; border:none; padding:4px 0;')
        w_sched = QPushButton('★ 依總表選擇橋梁掃描 / 排程監看…')
        theme.primary(w_sched)
        w_sched.setMinimumHeight(42)
        w_sched.clicked.connect(lambda: self.schedule_dialog(initial_tab=0))
        w_actions = QHBoxLayout()
        w_open = QPushButton('開啟既有掃描檔…')
        w_open.clicked.connect(self.open_saved)
        w_photo = QPushButton('前往 ④ 基本照片')
        w_photo.clicked.connect(lambda: self.tabs.setCurrentWidget(self.photo_panel))
        w_list = QPushButton('前往 工作進度')
        w_list.clicked.connect(lambda: self.set_workspace_mode(2))
        w_actions.addWidget(w_open)
        w_actions.addWidget(w_photo)
        w_actions.addWidget(w_list)
        w_actions.addStretch()
        wc_layout.addWidget(w_title)
        wc_layout.addWidget(w_body)
        wc_layout.addWidget(w_sched)
        wc_layout.addLayout(w_actions)
        w_center = QHBoxLayout()
        w_center.addStretch()
        w_center.addWidget(w_card)
        w_center.addStretch()
        w_layout.addLayout(w_center)
        w_layout.addStretch(2)

        check_work = QWidget()
        cw_box = QVBoxLayout(check_work)
        cw_box.setContentsMargins(0, 0, 0, 0)
        cw_box.setSpacing(5)
        cw_box.addWidget(self.next_step_banner)
        self.filter_card = QFrame()                      # 方案 A：狀態膠囊＋確認全部＋工具列收成一張卡片
        self.filter_card.setObjectName('ToolbarCard')
        fc_box = QVBoxLayout(self.filter_card)
        fc_box.setContentsMargins(10, 7, 10, 7)
        fc_box.setSpacing(6)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        chips_row.addWidget(cards_widget, 1)
        chips_row.addWidget(self.confirm_all_button, 0, Qt.AlignmentFlag.AlignTop)
        fc_box.addLayout(chips_row)
        fc_box.addWidget(toolbar_widget)
        self.chips_row, self.filter_card_box, self.check_toolbar = chips_row, fc_box, toolbar_widget
        cw_box.addWidget(self.filter_card)
        cw_box.addWidget(check_parts, 1)

        self.check_stack = QStackedWidget()
        self.check_stack.addWidget(welcome)
        self.check_stack.addWidget(check_work)
        self.check_page = QWidget()
        check_box = QVBoxLayout(self.check_page)
        check_box.setContentsMargins(0, 0, 0, 0)
        check_box.addWidget(self.check_stack, 1)
        chosen = None if rules_path else self.chosen_rules_path()          # 其他功能 → 規則表 選擇過的檔案
        self.rules_path = Path(rules_path) if rules_path else (chosen or rules_file())
        self.migrated_rules, self.migrate_problems = 0, []
        self.declined_rules = set()                  # 使用者選擇不新增到規則表的新劣化（本次執行不再詢問）
        for name in OLD_RULES:                       # 舊規則表中程式自動新增的規則搬進使用中的規則表，舊檔移到 backup
            old = resolve_existing(RULES_DIR / name, APP_DIR / 'data' / name)
            if rules_path is None and self.rules_path and self.rules_path.name == RULES_NAME and old.exists():
                try:
                    self.migrated_rules += migrate_auto_rules(old, self.rules_path)
                except FILE_ERRORS as error:  # 規則表開啟中等：不影響啟動，畫面建好後在紀錄提示
                    self.migrate_problems.append(f'{name}：{error}')
        self.supervisor_path = Path(supervisor_path) if supervisor_path else RULES_DIR / 'supervisors.json'
        self.rules, self.rules_error = load_rules_checked(self.rules_path)
        self._local_rules = list(self.rules)
        self._cloud_rules_cache = []
        self._cloud_rules_ts = 0.0
        self._cloud_reported_rules = set()
        self.cloud_rules_count = 0
        self.card.set_rules(self.rules)

