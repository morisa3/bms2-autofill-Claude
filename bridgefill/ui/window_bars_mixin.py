"""主視窗上方工具列與「檢核」分頁的版面建構。

（由 window_layout_mixin.py 拆出；WindowLayoutMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtCore import QSize, QTimer, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QStackedWidget, QTableWidget, QToolButton, QVBoxLayout, QWidget,
)
from ..core.errors import FILE_ERRORS
from ..core.bridge_photos import load_custom
from ..core.editing import RULES_NAME, load_rules_checked, rules_file
from ..core import supervisors
from ..core.local_files import APP_DIR, KEYS_DIR, RULES_DIR, resolve_existing
from ..core.rule_add import migrate_auto_rules
from ..core.scheduler import WatchQueue
from . import theme
from .account_switch import AccountSwitch
from .check_layout import CardFitter, DefectColumns
from .browser import SHORTCUTS
from .fold_menu import FoldMenu
from .side_compare_dialog import ModeSliderSwitch
from .layout_widgets import (
    KindBadgeDelegate, SiteRail, StripeDelegate, _SteppedChoiceScrollArea, make_photo_options_button,  # noqa: F401
)
from .progress_widgets import ElidedLabel
from .review_card import ReviewCard
from .rule_writer import RuleWriter
from .step_bar import CardGrid, StatusCard
from .u_alert import UTagDelegate
from .ui_constants import (
    FILTERS, NOTHING, OLD_RULES, OVERALL_CARDS, OVERALL_LABELS, OVERALL_TIPS, SEND_ISSUE, SENT, SITE_MODES, TABLE_COLUMNS, U_CHANGE, VERSION,
)


class WindowBarsMixin:
    def _build_top_bar(self, supervisor_path):
        """上方工具列：橋名、開始掃描、總表選橋／排程、歷史紀錄、網站顯示、副螢幕、停止、其他功能與操作速查。"""
        # 兩排：第一排切換功能與共用按鈕（回傳的 bar）；第二排是橋梁與網站（bridge_row）
        bar, bridge_row = QHBoxLayout(), QHBoxLayout()
        self.bridge_row = bridge_row
        self.bridge_name = QLineEdit()
        self.bridge_name.setPlaceholderText('🔍 橋名或二代系統ID，Enter 掃描')
        self.bridge_name.setToolTip('輸入橋名（例：範例一號橋）或二代系統ID（同名橋請用 ID 區分），按 Enter 或「▶ 開始掃描」')
        self.bridge_name.setMinimumWidth(220)
        self.bridge_name.setMaximumWidth(340)
        self.bridge_name.returnPressed.connect(lambda: self.unsent.allow('換橋') and self.run_by_name())
        self.start_button = QPushButton('▶ 開始掃描')
        self.start_button.clicked.connect(lambda: self.unsent.allow('換橋') and self.run_by_name())
        # 歷史紀錄：之前掃描過的橋，選了直接接續審查，不必重新掃描
        history = QPushButton('歷史紀錄')
        history.setToolTip('之前掃描過的橋：依總表、鄉鎮挑選或搜尋橋名，直接接續審查與修改，不必重新掃描')
        history.clicked.connect(lambda: self.open_history())
        schedule_btn = QPushButton('排程掃描')
        schedule_btn.setToolTip('從橋梁總表勾選多座橋立即依序掃描（模式 A），或設定監看時段自動輪詢（模式 B）')
        schedule_btn.clicked.connect(self.schedule_dialog)
        self.app_title = QLabel('公路橋梁填報助手')
        self.app_title.setObjectName('AppTitle')
        bar.addWidget(self.app_title)
        for widget in (self.bridge_name, self.start_button, schedule_btn, history):
            bridge_row.addWidget(widget)
        self.buttons = {'history': history, 'schedule': schedule_btn}
        # 網站顯示：一個選單，整合本期／前期／並排與精簡網頁切換
        site = QToolButton()
        site.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.site_menu = QMenu(self)
        theme.round_menu(self.site_menu)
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

        # 其他功能：查詢直接置頂，其餘依分類收合（滑過去才展開）；總表相關工具在「工作進度 → 總表工具」（fill_list_tools）
        self.more = FoldMenu(self)
        self.menu_actions = {}
        for text, target in SHORTCUTS.items():
            self.menu_actions[text] = self.more.addAction(text, lambda u=target: self.view.open(u))
        self.menu_actions['jump'] = self.more.addAction('快速跳轉…\tCtrl+K', lambda: self.quick_jump.popup())
        self.more.addSeparator()

        self.account_switch = AccountSwitch(self)            # 頂欄「切換帳號」
        settings = self.more.section('設定與管理')
        for key, text, tip, slot in (
                ('login', '記住帳號密碼…', '可存多組，登入頁自動填入', self.login_dialog),
                ('cloud_list', '同步設定（Google 試算表）…', '', self.google_settings_dialog),
                ('rules', '劣化規則與維修單價管理…', '', self.rules_dialog),
                ('chiefs', '單位主管設定…', '', self.edit_supervisors),
                ('work_year', '作業年度…', '判斷哪一筆檢測是本期', self.work_year_dialog),
                ('pictures', '照片暫存管理…', '', self.picture_cache_dialog),
                ('keys_reload', '重新掃描金鑰資料夾…', '把新的連線檔放進金鑰資料夾後，不重開程式直接載入',
                 lambda: self.autoload_key_files(force=True, interactive=True))):
            self.menu_actions[key] = settings.addAction(text, slot)
            self.menu_actions[key].setToolTip(tip or text)
        self.more.addSeparator()
        self.work_role.build_menu(self.more.section('使用模式'))
        self.more.addSeparator()
        dev = self.more.section('開發人員選項')
        self.menu_actions['open'] = dev.addAction('開啟掃描檔…', self.open_saved)
        self.menu_actions['open_completed'] = dev.addAction('開啟核對完成檔（離線檢視／同步）…', lambda: self.open_completed_output_dialog())
        dev.addSeparator()
        for key, text, tip, slot in (('keys_folder', '開啟金鑰資料夾', 'user_data\\keys', self.open_keys_folder),
                                     ('schedule_dir', '開啟排程快取資料夾', 'user_data\\schedule', self.open_schedule_dir),
                                     ('temp', '開啟暫存資料夾', '開啟暫存資料夾', self.open_folder)):
            self.menu_actions[key] = dev.addAction(text, slot)
            self.menu_actions[key].setToolTip(tip)
        self.photo_titles_path = (Path(supervisor_path).parent if supervisor_path else RULES_DIR) / 'photo_titles.json'
        load_custom(self.photo_titles_path)                  # 各縣市政府自訂的六張照片標題（設定入口在 ④ 基本照片頁）
        self.init_custom_schema(Path(supervisor_path).parent if supervisor_path else RULES_DIR)
        self.site_window = None                              # 副螢幕獨立網站視窗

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
        help_btn = QPushButton('操作速查')
        help_btn.setToolTip('查看 30 秒作業流程圖與顏色意義速查表')
        help_btn.clicked.connect(self.show_quick_guide)
        self.buttons['help'] = help_btn
        self.buttons['account'] = self.account_switch.button
        theme_btn = QPushButton('夜間模式')
        theme_btn.setToolTip('切換日間／夜間模式')
        theme_btn.clicked.connect(self.toggle_theme_mode)
        self.buttons['theme'] = theme_btn
        self.mode_switch = ModeSliderSwitch(('填報作業', '並排檢核', '工作進度', '照片核對', '資料下載', '工作月報'), parent=self)
        self.mode_switch.modeChanged.connect(self.set_workspace_mode)
        bar.addStretch(1)
        bar.addWidget(self.mode_switch)
        bar.addStretch(1)
        more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.top_icons = ((more, 'gear'), (self.account_switch.button, 'user'), (theme_btn, 'moon'), (help_btn, 'help'))
        tools = QHBoxLayout()
        tools.setSpacing(6)
        for button, _icon in self.top_icons:
            button.setFixedHeight(28)                    # 與功能滑軌畫出來的高度相同
            button.setIconSize(QSize(14, 14))
            tools.addWidget(button)
        bar.addLayout(tools)
        self.summary = ElidedLabel('登入網站後，輸入橋名按「開始」：程式自動查詢、找出本期與前期、掃描並配對。目前全程唯讀，不修改網站。')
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
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)                       # 高度依實際寬度算；不設上限，最後一列才不會被切掉
        cards_widget.setSizePolicy(policy)
        cards = CardGrid(cards_widget)
        self.status_cards_layout = cards
        for key in OVERALL_CARDS:
            button = StatusCard(OVERALL_LABELS.get(key, key))
            button.optional = key in (SENT, SEND_ISSUE, NOTHING)
            button.setToolTip(OVERALL_TIPS[key])
            button.clicked.connect(lambda _=False, k=key: self.set_overall_filter(k))
            cards.addWidget(button)
            self.status_buttons[key] = button
        self.status_buttons[U_CHANGE].hide()          # 有 U 值異動才顯示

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
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.defect_columns = DefectColumns(self.table)      # 欄寬、列高依視窗寬度與內容調整
        self.defect_columns.set_names(TABLE_COLUMNS)
        self.table.setAlternatingRowColors(True)    # 斑馬紋（沒有狀態底色的列）
        rows = self.table.verticalHeader()          # 每列一或兩行；完整內容看滑鼠提示或下方工作區
        rows.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        rows.setDefaultSectionSize(self.table.fontMetrics().lineSpacing() * 2 + 10)
        self.table.currentCellChanged.connect(lambda row, *_: self.select_row(row))
        self.filter.setFixedWidth(108)          # 工具列維持一行；較長的篩選名稱在展開的清單與滑鼠提示看得到
        self.filter.view().setMinimumWidth(190)
        self.filter.currentTextChanged.connect(self.filter.setToolTip)
        self.table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerItem)        # 捲動一次一列（分段）
        self.table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.table.setItemDelegateForColumn(0, StripeDelegate(self.table))
        self.table.setItemDelegateForColumn(4, KindBadgeDelegate(self.table))
        self.table.setItemDelegateForColumn(1, UTagDelegate(self.table))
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
        pg_lay.setContentsMargins(2, 0, 2, 0)
        pg_lay.setSpacing(2)
        pg_lay.addWidget(self.card.photo_buttons['open'])
        self.photo_options_btn = make_photo_options_button(
            self.card.photo_checks, photo_group
        )
        pg_lay.addWidget(self.photo_options_btn)
        toolbar.addWidget(photo_group)
        for key, text, tip, slot in (
                ('fill_rescan', '重新掃描本期', '重新讀取網站本期缺失（前期沿用上次掃描），更新清單；按下後會先說明並確認', lambda: self.ask_rescan_current()),
                ('fill_plan', '重新整理', '依最新的審查與修改重新計算', lambda: self.build_fill_plan())):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            self.buttons[key] = button
        toolbar.addWidget(self.card.photo_buttons['main'])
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
        more_check.setToolTip('更多操作（重新整理）')
        more_check.setStyleSheet('QToolButton { padding: 0; } QToolButton::menu-indicator { image: none; }')
        more_check.setFixedSize(34, 30)                       # 125% 顯示比例時整條工具列仍排得進一行
        more_check.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_check_menu = QMenu(more_check)
        act_plan = more_check_menu.addAction('重新整理')
        act_plan.setToolTip(self.buttons['fill_plan'].toolTip())
        act_plan.triggered.connect(self.buttons['fill_plan'].click)
        more_check_menu.aboutToShow.connect(lambda: act_plan.setEnabled(self.buttons['fill_plan'].isEnabled()))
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
        self.card_fitter = CardFitter(check_parts, card_scroll, self.card, self.table)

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
        self.work_role.extra.append(w_list)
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
        cw_box.setSpacing(3)
        cw_box.addWidget(self.next_step_banner)
        self.filter_card = QFrame()                      # 狀態數字卡＋確認全部；網站顯示時工具列也在這裡
        self.filter_card.setObjectName('ToolbarCard')
        fc_box = QVBoxLayout(self.filter_card)
        fc_box.setContentsMargins(10, 3, 10, 3)
        fc_box.setSpacing(4)
        chips_row = QHBoxLayout()
        chips_row.setSpacing(8)
        chips_row.addWidget(cards_widget, 1)
        chips_row.addWidget(self.confirm_all_button, 0, Qt.AlignmentFlag.AlignVCenter)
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
        self.supervisor_path = Path(supervisor_path) if supervisor_path else KEYS_DIR / supervisors.SUPERVISOR_FILE
        if supervisor_path is None:                  # 舊版存在規則資料夾的主管設定搬進 user_data\\keys
            supervisors.migrate(self.supervisor_path, [RULES_DIR / 'supervisors.json', APP_DIR / 'data' / 'supervisors.json'])
        self.rules, self.rules_error = load_rules_checked(self.rules_path)
        self._local_rules = list(self.rules)
        self._cloud_rules_cache = []
        self._cloud_rules_ts = 0.0
        self._cloud_reported_rules = set()
        self.rule_writer = RuleWriter(self)
        self.cloud_rules_count = 0
        self.card.set_rules(self.rules)

