"""公路橋梁填報助手：主視窗核心（已模組化拆分至 ui_constants / review_card / scan_pipeline_mixin / review_table_mixin / fill_mixin / schedule_mixin / bridge_list_mixin / opinion_mixin / photo_export_mixin / custom_fields_mixin / prior_sheet_mixin / dialogs_mixin）。

用法：
    python -m bridgefill.ui.main_window
"""
import json
import re
import shutil
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, QTime, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication,
    QKeySequence, QShortcut, QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTabWidget, QTimeEdit, QToolButton, QVBoxLayout, QWidget,
)

from ..core import access as access_mod, bridge_list, list_template, store_organize
from ..core.basic_info import NAMES as BASIC_NAMES, OPTIONS as BASIC_OPTIONS
from ..core.basic_info import changes as basic_changes, defaults as basic_defaults, options as basic_options
from ..core.bridge_photos import (
    BUILT_IN, CUSTOM, CUSTOM_KINDS, VERSIONS, PhotoPlan, government, load_custom,
    parse_photo_list, photo_list_url, rename_plan, save_custom, six_uploaded, year_photos,
)
from ..core.conditions import aliases
from ..core.editing import (
    EDIT_FIELDS, RULES_NAME, best_rule, describe, load_rules, load_rules_checked,
    pattern_tags, ranked_rules, replace_pattern, rules_file, split_remark,
)
from ..core.fill import (
    DONE, FAILED, KEPT, PENDING as FILL_PENDING, READY, REVIEW, SAME, SKIP,
    TEXT_FIELDS, FillLog, adopt_prior_method, build_plan, fill_log_path,
    plan_item, proposal_for, shape_remark, standardize, tidy_locations,
)
from ..core.google_sync import GoogleSheetClient, GoogleSyncError
from ..core.inspection import supervisors
from ..core.local_files import APP_DIR
from ..core.manual import apply_manual, candidates
from ..core.matching import KIND_REPAIRED, defect_id, defects_from_scan, match_scans
from ..core.opinion import (
    OpinionItem, STYLE_COMPACT, STYLE_DETAILED, absorb, apply_choices, blanks,
    choice_label, choices, compose, entries_from, generate, height_text, heights,
    numbering_ok, unresolved, upgrade_saved,
)
from ..core.policy import automatic_plan
from ..core.prior_merge import COUNT_UNITS, merge_with_prior, normalize_size, only_size, quantity, size_part
from ..core.remarks import parse as parse_remark
from ..core.report import report_name, write_report
from ..core.review import (
    ACCEPTED, CHANGED, KIND_PRIOR_WRONG, PENDING, Review, choices_for, clear_sessions,
    county_of, group_sessions_by_date, review_path, saved_sessions, sessions_before_date,
    sessions_for_dates, site_value,
)
from ..core.rule_add import NO_RULE, add_rules, append_rule_keyword, migrate_auto_rules, suggest_rule, writable_rules_file
from ..core.scheduler import (
    STATUS_AMBIGUOUS, STATUS_DONE, STATUS_DRIFT, STATUS_FAILED, STATUS_STABILIZING, STATUS_WAITING,
    WatchItem, WatchQueue, disambiguate_bridge, is_demolished, load_list_bridges, page_fingerprint,
)
from ..core.storage import (
    NOW_CHECK_FOLDER, NOW_DATA_FOLDER, NOW_OUTPUT_FOLDER,
    check_file_path, output_file_path, resolve_county, resolve_township_folder,
    scan_bucket, temp_bucket, temp_root_of, write_completed_output,
)
from ..site.pages import (
    group_bridges, needs_choice, parse_basic_data, parse_history,
    parse_inspection, parse_repairs, previous_inspection,
)
from ..site.scan import (
    Stopped, basic_urls, deck_thickness, find_prior, history_url, inventory_id,
    repair_url, scan_basic, scan_inspection, scan_prior, scan_record,
)
from ..site.session import LOGIN_URL
from . import credentials, theme
from .bridge_list_mixin import BridgeListMixin
from .browser import PROFILE_DIR, SHORTCUTS, SiteView, make_profile, set_lite
from .custom_fields_mixin import CustomFieldsMixin
from .dialogs_mixin import DialogsMixin
from .fill_mixin import FillMixin
from .fetcher import FetchError, PageFetcher
from .filler import FillError, OPINION_KEY, SiteFiller
from .opinion_mixin import OpinionMixin
from .photo_export_mixin import PhotoExportMixin
from .photo_panel import PhotoPanel
from .prior_sheet_mixin import PriorSheetMixin
from .review_table_mixin import ReviewTableMixin
from .scan_pipeline_mixin import ScanPipelineMixin
from .review_card import FitView, OneLineLabel, ReviewCard, SiteWindow, WheelSafeCombo
from .schedule_mixin import ScheduleMixin
from .ui_constants import (
    ADVICE, APP_RELEASE, BASIC_FOLDER, COMPARE_SHARE, CONFIRMED_SENDABLE, FIELDS, FILL_BUTTONS, FILL_COLORS,
    FILL_COLUMNS, FILTERS, GOOD_UNABLE, KEEP_ALIVE_SECONDS, LIST_CHECKPOINT, NETWORK_FAILURES, NO_CURRENT_TIP, NOTHING,
    OLD_RULES, OUTPUT_DIR, OVERALL_CARDS, OVERALL_COLORS, OVERALL_LABELS, OVERALL_TIPS, PAGE_WIDTH, PRIOR_FOLDER,
    REVIEW_DIR, SCAN_DIR, SEARCH_URL, SENDABLE, SEND_ISSUE, SENT, SHORT_TOOLBAR,
    SITE_LABELS, SITE_MODES, SITE_SHARE, SKIP_TEXT, STEPS, STORE_DIR, TABLE_COLUMNS, TABLE_WIDTHS,
    TODO, VERSION, ZOOM_RANGE, BridgeChoice, changed_rows, component_label, field_value, fit_columns,
    fit_zoom, format_fill_changes, history_text, is_bridge_id, open_photos, remark_lines, repaired_note,
    roc_year_of, row_detail_url, short_fill_source, site_width, split_names, tidy_format,
)


class MainWindow(ScanPipelineMixin, ReviewTableMixin, FillMixin, ScheduleMixin, BridgeListMixin, OpinionMixin, PhotoExportMixin, CustomFieldsMixin, PriorSheetMixin, DialogsMixin, QMainWindow):
    def __init__(self, url=LOGIN_URL, profile_dir=PROFILE_DIR, scan_dir=SCAN_DIR, review_dir=REVIEW_DIR,
                 delay_ms=500, rewrite=None, output_dir=OUTPUT_DIR, rules_path=None, supervisor_path=None, store_dir=None):
        super().__init__()
        theme.apply(QApplication.instance())          # 外觀：方案 A（Windows 11 辦公風）
        self.setWindowTitle(f'公路橋梁填報助手 {VERSION}')
        self.resize(1680, 960)
        self.scan_dir, self.review_dir, self.output_dir = Path(scan_dir), Path(review_dir), Path(output_dir)
        self.temp_dir = temp_root_of(self.scan_dir)
        self.store_dir = Path(store_dir) if store_dir else (STORE_DIR if Path(scan_dir) == SCAN_DIR
                                                             else Path(scan_dir).parent / 'store')
        self.login_agency, self.list_sheet = '', ''   # 最近看到的管理機關（存放資料夾）；總表處理中的工作表
        self.pairs, self.visible, self.review, self.review_file = [], [], Review(), None
        self.good_unable_rows = []                    # 本期「良好／無法檢測」構件列（單獨管理照片，不參與送出判斷）
        self.auto_pairs, self.order, self.prior_main, self.current_main = [], {}, '', ''
        self.current_header, self.prior_header = {}, {}
        self.index = -1
        self.busy = self.stop_requested = False
        self.profile = make_profile(profile_dir, self)
        self.view = FitView(self.profile, self)             # 本期網站
        self.prior_view = FitView(self.profile, self)       # 前期網站（照片比對、查看前期資料）
        self.prior_view.hide()
        for view, side in ((self.view, 'current'), (self.prior_view, 'prior')):   # 網站以 window.close() 關閉第二級頁
            view.page().windowCloseRequested.connect(lambda side=side: self.site_closed_window(side))
        self.fetcher = PageFetcher(self.profile, self, delay_ms=delay_ms, rewrite=rewrite)

        # 上方：橋名 → 開始；網站選單（含精簡網頁）；常用捷徑與 ？操作速查
        bar = QHBoxLayout()
        self.bridge_name = QLineEdit()
        self.bridge_name.setPlaceholderText('橋名（例：產業一號橋）或二代系統ID（同名橋用 ID），按 Enter 或「開始掃描」')
        self.bridge_name.setMinimumWidth(220)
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
        bar.addWidget(QLabel('橋名'))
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
        hide.setToolTip('隱藏／顯示網站（顯示時恢復左邊選的本期、前期或兩者並排）')
        hide.clicked.connect(self.toggle_site)
        screens_btn = QPushButton('網站移至副螢幕')
        screens_btn.setCheckable(True)
        screens_btn.setToolTip('將左側網站彈出移至另一個螢幕獨立顯示，主視窗專注工作區（再次點擊收回主視窗）')
        screens_btn.toggled.connect(lambda on: self.split_screens(on))
        bar.addWidget(site)
        bar.addWidget(hide)
        bar.addWidget(screens_btn)
        self.buttons['site_mode'], self.buttons['site'], self.buttons['lite'] = site, hide, lite
        self.buttons['screens'] = screens_btn
        self.lite = True
        self.chosen_mode = 'current'
        stop_btn = QPushButton('■ 停止')
        stop_btn.clicked.connect(self.stop)
        stop_btn.setEnabled(False)
        bar.addWidget(stop_btn)
        self.buttons['stop'] = stop_btn
        bar.addStretch()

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
        settings_menu.addSeparator()
        self.menu_actions['rules'] = settings_menu.addAction('劣化規則與維修單價管理…', self.rules_dialog)
        self.menu_actions['chiefs'] = settings_menu.addAction('單位主管設定…', self.edit_supervisors)
        self.photo_titles_path = (Path(supervisor_path).parent if supervisor_path else APP_DIR / 'data') / 'photo_titles.json'
        load_custom(self.photo_titles_path)                  # 各縣市政府自訂的六張照片標題（設定入口在 ④ 基本照片頁）
        self.init_custom_schema(Path(supervisor_path).parent if supervisor_path else APP_DIR / 'data')
        self.site_window = None                              # 副螢幕獨立網站視窗
        self.more.addSeparator()

        list_tools_menu = self.more.addMenu('年度總表初始化與前期建檔')
        self.menu_actions['list_template'] = list_tools_menu.addAction('建立空白總表範本…', self.create_list_template)
        self.menu_actions['list_import'] = list_tools_menu.addAction('導入前期總表…', self.import_prior_list)
        list_tools_menu.addSeparator()
        self.menu_actions['list_ids'] = list_tools_menu.addAction('比對橋梁ID與基本資料', lambda: self.batch_basic_ids())
        self.menu_actions['list_prior'] = list_tools_menu.addAction('建立前期劣化資料', lambda: self.batch_prior_only())
        self.menu_actions['list_rebuild'] = list_tools_menu.addAction('重新建立前期劣化資料…', lambda: self.rebuild_prior())
        self.menu_actions['list_organize'] = list_tools_menu.addAction('依總表歸類前期與基本資料…', lambda: self.organize_store())
        list_tools_menu.addSeparator()
        self.menu_actions['excel_to_google'] = list_tools_menu.addAction(
            '本機 Excel 比對導入 Google 試算表…', self.import_excel_to_google_dialog
        )
        self.menu_actions['custom_schema'] = list_tools_menu.addAction(
            '縣市自訂總表編輯與產生…', self.custom_schema_dialog
        )

        dev_menu = self.more.addMenu('開發人員選項')
        self.menu_actions['open'] = dev_menu.addAction('開啟掃描檔…', self.open_saved)
        self.menu_actions['temp'] = dev_menu.addAction('開啟暫存資料夾', self.open_folder)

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
        bar.addWidget(more)
        bar.addWidget(help_btn)
        self.summary = QLabel('登入網站後，輸入橋名按「開始」：程式自動查詢、找出本期與前期、掃描並配對。目前全程唯讀，不修改網站。')
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet('background:#eef4fb; padding:6px; border-radius:6px;')

        # ① 核對與修改：一張缺失清單（審查與填寫合併成一個狀態）＋下方工作區
        self.filter = QComboBox()
        self.filter.addItems(FILTERS)
        self.filter.currentTextChanged.connect(self.refresh_table)
        self.overall_filter = '待處理'
        self.status_buttons = {}
        cards_widget = QWidget()
        cards_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        cards = theme.FlowLayout(cards_widget, hspacing=5, vspacing=4)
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
        # 工具列（v4.7 FlowLayout 自動換行，1080p 絕不切字）
        toolbar_widget = QWidget()
        toolbar_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        toolbar = theme.FlowLayout(toolbar_widget, hspacing=6, vspacing=4)
        self.toolbar_left = toolbar
        self.side_toggle = QPushButton('工作區放右側')
        self.side_toggle.setCheckable(True)
        self.side_toggle.setToolTip('1080p 等矮螢幕：清單與工作區左右並排，捲動清單時不必縮小工作區（設定會記住）')
        self.side_toggle.toggled.connect(self.set_work_side)
        self.confirm_all_button = QPushButton('確認全部')     # 確認「程式建議(待確認)」中未確認的高信心判定
        self.confirm_all_button.setToolTip('「程式建議(待確認)」中程式高信心判定、尚未確認的項目：看過沒問題後一次全部確認')
        self.confirm_all_button.clicked.connect(lambda: self.confirm_all())
        self.confirm_all_button.setEnabled(False)
        self.buttons['skip_fix'] = self.skip_button('fix')
        self.card = ReviewCard()
        self.auto_photo_check = None                    # 4.0 的「換筆自動開照片」改為照片區的「自動開啟」
        # 照片控制群組：收成一個圓角膠囊群組，垂直完全置中且絕不在換行時被拆散
        photo_group = QFrame()
        photo_group.setObjectName('ToolbarGroup')
        pg_lay = QHBoxLayout(photo_group)
        pg_lay.setContentsMargins(4, 2, 4, 2)
        pg_lay.setSpacing(6)
        pg_lay.addWidget(self.card.photo_buttons['open'])
        for key in ('current', 'prior', 'auto'):
            pg_lay.addWidget(self.card.photo_checks[key])
        pg_lay.addWidget(self.card.photo_buttons['main'])
        toolbar.addWidget(photo_group)
        toolbar.addWidget(self.confirm_all_button)
        toolbar.addWidget(self.buttons['skip_fix'])
        toolbar.addWidget(self.side_toggle)
        for key, text, tip, slot in (
                ('fill_rescan', '重新掃描本期', '重新讀取網站本期缺失（前期沿用上次掃描），更新清單', lambda: self.rescan_current()),
                ('fill_plan', '重新整理', '依最新的審查與修改重新計算', lambda: self.build_fill_plan())):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            toolbar.addWidget(button)
            self.buttons[key] = button
        self.filter_label = QLabel('進階篩選')
        filter_group = QWidget()
        fg_lay = QHBoxLayout(filter_group)
        fg_lay.setContentsMargins(2, 0, 0, 0)
        fg_lay.setSpacing(5)
        fg_lay.addWidget(self.filter_label)
        fg_lay.addWidget(self.filter)
        toolbar.addWidget(filter_group)
        self.card.photo_sides_changed.connect(lambda sides: self.remember_setting('photo_sides', list(sides)))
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
        check_parts = QSplitter(Qt.Orientation.Vertical)
        check_parts.addWidget(self.table)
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
        w_list = QPushButton('前往 ⑥ 橋梁總表')
        w_list.clicked.connect(lambda: self.tabs.setCurrentWidget(self.list_tab))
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
        cw_box.addWidget(cards_widget)
        cw_box.addWidget(toolbar_widget)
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
        self.migrated_rules = 0
        self.declined_rules = set()                  # 使用者選擇不新增到規則表的新劣化（本次執行不再詢問）
        for name in OLD_RULES:                       # 舊規則表中程式自動新增的規則搬進使用中的規則表，舊檔移到 backup
            old = APP_DIR / 'data' / name
            if rules_path is None and self.rules_path and self.rules_path.name == RULES_NAME and old.exists():
                try:
                    self.migrated_rules += migrate_auto_rules(old, self.rules_path)
                except Exception:  # 規則表開啟中等：不影響啟動
                    pass
        self.supervisor_path = Path(supervisor_path) if supervisor_path else APP_DIR / 'data' / 'supervisors.json'
        self.rules, self.rules_error = load_rules_checked(self.rules_path)
        self.card.set_rules(self.rules)

        # ② 回填網站：人性化逐行色標差異（原值 ➜ 新值）、區分「✓ 已確認可送出」與「⏳ 未確認」、雙擊跳回 ① 修改
        fill = QWidget()
        fill_box = QVBoxLayout(fill)
        fill_box.setSpacing(6)
        explain = QLabel('列出將寫入網站的欄位變更（每欄一行：灰字原值 ➜ 粗藍新值）；雙擊任一列可回到「① 核對缺失」修改或確認。'
                         '支援整批送出、依構件送出，或 Ctrl／Shift 多選送出，每筆送出後皆重新開啟回讀核對。')
        explain.setWordWrap(True)
        explain.setStyleSheet('color:#444;')
        self.fill_summary = QLabel('')
        self.fill_filter = 'all'
        self.fill_filter_buttons = {}
        fill_pills_widget = QWidget()
        fill_pills_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        fill_pills = theme.FlowLayout(fill_pills_widget, hspacing=5, vspacing=4)
        for fkey, flabel, fbg, ftip in (
            ('confirmed', '✓ 可立即送出', '#d4edda', '已在 ① 確認完成，按下送出即寫入網站'),
            ('unconfirmed', '⏳ 尚未確認', '#fff7db', '尚未在 ① 按確認；雙擊可回到 ① 核對確認'),
            ('done', '已送出', '#ddebf7', '已寫入網站並回讀一致'),
            ('issue', '異常／待確認', '#f8cbad', '送出結果不明或失敗，請核對待確認'),
            ('all', '全部', '#ffffff', '顯示所有待送出與已送出項目'),
        ):
            fb = QPushButton(flabel)
            fb.setCheckable(True)
            fb.setToolTip(ftip)
            fb.clicked.connect(lambda _=False, k=fkey: self.set_fill_filter(k))
            fill_pills.addWidget(fb)
            self.fill_filter_buttons[fkey] = (fb, flabel, fbg)

        self.fill_table = QTableWidget(0, len(FILL_COLUMNS))
        self.fill_table.setHorizontalHeaderLabels(FILL_COLUMNS)
        self.fill_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.fill_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.fill_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)    # 多選：Ctrl／Shift＋點選
        self.fill_table.setWordWrap(True)
        self.fill_table.setAlternatingRowColors(False)
        self.fill_table.setItemDelegateForColumn(2, theme.HtmlDiffDelegate(self.fill_table))
        fh = self.fill_table.horizontalHeader()
        fh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        fh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        fh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        fh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.fill_table.setColumnWidth(0, 82)
        self.fill_table.setColumnWidth(1, 130)
        self.fill_table.setColumnWidth(3, 105)
        self.fill_table.setMinimumWidth(200)
        self.fill_table.cellDoubleClicked.connect(self.open_fill_item)
        self.fill_table.itemSelectionChanged.connect(self.refresh_send_buttons)
        self.fill_component = QComboBox()
        self.fill_component.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.fill_component.setToolTip('只列出這個構件；「送出此構件」送出這個構件全部「可送出」的項目')
        self.fill_component.currentIndexChanged.connect(lambda _: self.refresh_fill_table())
        actions_widget = QWidget()
        actions_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        actions = theme.FlowLayout(actions_widget, hspacing=6, vspacing=4)
        comp_group = QWidget()
        cg_lay = QHBoxLayout(comp_group)
        cg_lay.setContentsMargins(0, 0, 0, 0)
        cg_lay.setSpacing(5)
        cg_lay.addWidget(QLabel('構件'))
        cg_lay.addWidget(self.fill_component)
        actions.addWidget(comp_group)
        for key, text, tip, slot in (
                ('send_component', '送出此構件', '送出目前選的構件全部「已確認可送出」的項目（逐筆送出並回讀核對；遇到結果不明立即停止）',
                 lambda: self.fill_component_items()),
                ('send_one', '送出選取的項目', '只送出表格中選取的項目（可多選：Ctrl／Shift＋點選、Ctrl＋A 全選；'
                 '可送出、送出待確認或失敗的才會送出）', lambda: self.fill_selected()),
                ('send_all', '整批送出', '填寫全部「已確認可送出」：逐筆送出並回讀核對；遇到結果不明立即停止', lambda: self.fill_all()),
                ('verify_pending', '核對待確認', '網路恢復後只重新讀取網站、不送出：已寫入的改為已完成，'
                 '沒寫入的改回可再送出，其他維持待確認', lambda: self.verify_pending())):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            actions.addWidget(button)
            self.buttons[key] = button
        self.buttons['skip_fix2'] = self.skip_button('fix')
        actions.addWidget(self.buttons['skip_fix2'])
        self.fill_summary.setWordWrap(True)
        fill_box.addWidget(explain)
        fill_box.addWidget(fill_pills_widget)
        fill_box.addWidget(actions_widget)
        fill_box.addWidget(self.fill_summary)
        fill_box.addWidget(self.fill_table, 1)
        self.fill_items, self.fill_visible, self.fill_log, self.filler = [], [], None, None
        self.sending = None              # 送出中：{bridge, date, done, total}（期間可開其他已掃描的橋）

        # ③ 填寫意見（v4.6：左欄專注條目清單，右上方橘色雙欄【…】待填卡片緊鄰意見預覽、填完自動收合）
        opinion = QWidget()
        box = QVBoxLayout(opinion)
        box.setSpacing(6)
        row = QHBoxLayout()
        self.opinion_style_combo = QComboBox()
        self.opinion_style_combo.addItem('詳細版（含位置）', STYLE_DETAILED)
        self.opinion_style_combo.addItem('精簡版（跨構件合併、E≧3獨立判斷）', STYLE_COMPACT)
        self.opinion_style_combo.setToolTip('詳細版：列出各構件位置（S1、S3主梁…）；\n'
                                            '精簡版：U=2 且 E<3 不列位置、跨構件合併同樣態；E≧3 獨立出來人工判斷是否維修（伸縮縫漏水不計入）')
        self.opinion_style_combo.activated.connect(self.opinion_style_changed)
        row.addWidget(QLabel('意見版本'))
        row.addWidget(self.opinion_style_combo)
        for key, text, hint, slot in (('opinion_build', '重新產生', '依目前的審查與修改重新產生（會取代右側手動修改）',
                                       lambda: self.build_opinion(force=True)),
                                      ('opinion_write', '↑ 寫入網站（檢測員意見）', '把右側意見寫入本期缺失主頁面的「檢測員意見」並送出',
                                       lambda: self.write_opinion())):
            button = QPushButton(text)
            button.setToolTip(hint)
            button.clicked.connect(slot)
            row.addWidget(button)
            self.buttons[key] = button
        self.buttons['skip_opinion'] = self.skip_button('opinion')
        row.addWidget(self.buttons['skip_opinion'])
        self.opinion_status = QLabel('')
        self.opinion_status.setWordWrap(True)
        row.addWidget(self.opinion_status, 1)

        self.opinion_list = QListWidget()
        self.opinion_list.setWordWrap(True)                 # 長文字自動換行，不用左右捲動
        self.opinion_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.opinion_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.opinion_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.opinion_list.setSpacing(2)
        self.opinion_list.itemChanged.connect(lambda _: self.opinion_changed())
        left_box = QGroupBox('條目清單（勾選即時增減）')
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(6, 6, 6, 6)
        left_lay.addWidget(self.opinion_list)
        left_box.setMinimumWidth(140)

        # 右上方：橘色雙欄【…】待填卡片（原本擠在左下角，現緊鄰意見編輯框，填完自動收合）
        self.choice_card = QFrame()
        self.choice_card.setObjectName('ChoiceCard')
        cc_lay = QVBoxLayout(self.choice_card)
        cc_lay.setContentsMargins(10, 7, 10, 7)
        cc_lay.setSpacing(6)
        cc_head = QHBoxLayout()
        cc_head.setContentsMargins(0, 0, 0, 0)
        self.choice_heading = QLabel('★ 待選與待填【…】（點選後下方意見即時更新，全部填完自動收合）')
        self.choice_heading.setStyleSheet('color:#9a4d00; font-weight:bold; border:none;')
        self.choice_heading.setWordWrap(True)
        self.choice_toggle_btn = QToolButton()
        self.choice_toggle_btn.setText('收合')
        self.choice_toggle_btn.setCheckable(True)
        self.choice_toggle_btn.setChecked(True)
        self.choice_toggle_btn.setArrowType(Qt.ArrowType.DownArrow)
        self.choice_toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        cc_head.addWidget(self.choice_heading, 1)
        cc_head.addWidget(self.choice_toggle_btn)
        cc_lay.addLayout(cc_head)
        self.choice_box = QWidget()
        self.choice_form = QGridLayout(self.choice_box)
        self.choice_form.setContentsMargins(0, 0, 0, 0)
        self.choice_form.setHorizontalSpacing(10)
        self.choice_form.setVerticalSpacing(5)
        self.choice_form.setColumnStretch(1, 1)
        self.choice_form.setColumnStretch(3, 1)
        self.choice_scroll = QScrollArea()
        self.choice_scroll.setWidgetResizable(True)
        self.choice_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.choice_scroll.setMaximumHeight(185)
        self.choice_scroll.setWidget(self.choice_box)
        cc_lay.addWidget(self.choice_scroll)

        def toggle_choice_card(on):
            self.choice_scroll.setVisible(on)
            self.choice_toggle_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
            self.choice_toggle_btn.setText('收合' if on else '展開修改')
        self.choice_toggle_btn.toggled.connect(toggle_choice_card)
        self.choice_card.hide()

        self.opinion_edit = QPlainTextEdit()
        self.opinion_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.opinion_edit.textChanged.connect(self.opinion_typed)
        self.prior_opinion = QPlainTextEdit(readOnly=True)
        self.site_opinion = QPlainTextEdit(readOnly=True)
        editor = QWidget()
        editor_box = QVBoxLayout(editor)
        editor_box.setContentsMargins(0, 0, 0, 0)
        editor_box.setSpacing(6)
        editor_box.addWidget(self.choice_card)
        heading = QLabel('意見全文預覽（可直接修改）')
        heading.setStyleSheet('font-weight:bold;')
        advice = QGridLayout()                       # 2×2，避免工作區被撐寬
        advice.setContentsMargins(0, 0, 0, 0)
        advice.addWidget(heading, 0, 0)
        advice.addWidget(QLabel('快捷改寫建議：'), 1, 0, Qt.AlignmentFlag.AlignRight)
        for number, text in enumerate(ADVICE):
            button = QPushButton(text.replace('建議', ''))
            button.setToolTip(f'游標所在那一條改成「{text}」（沒有建議時補上）；游標不在編號條目上時插入在游標處')
            button.clicked.connect(lambda _=False, t=text: self.insert_advice(t))
            advice.addWidget(button, number // 2, number % 2 + 1)
        advice.setColumnStretch(3, 1)
        editor_box.addLayout(advice)
        editor_box.addWidget(self.opinion_edit, 1)
        references = QTabWidget()                    # 參考資料收成分頁，畫面只留一個主要編輯框
        references.addTab(self.site_opinion, '網站目前的意見')
        references.addTab(self.prior_opinion, '前期意見（可複製本橋特有文字）')
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(editor)
        right.addWidget(references)
        right.setSizes([640, 170])
        right.setMinimumWidth(240)
        parts = QSplitter(Qt.Orientation.Horizontal)
        parts.addWidget(left_box)
        parts.addWidget(right)
        parts.setSizes([310, 560])
        box.addLayout(row)
        box.addWidget(self.build_basic_box())
        box.addWidget(parts, 1)
        self.opinion_items, self.opinion_inputs, self.opinion_values, self.opinion_loading = [], {}, {}, False
        self.height_line = ''
        self.opinion_tab = opinion
        self.send_tab = self.fill_tab = fill          # ② 回填網站
        self.photo_panel = PhotoPanel()
        self.photo_panel.changed.connect(self.save_photo_plan)
        self.photo_panel.changed.connect(self.update_photo_badge)
        self.photo_panel.upload.connect(self.upload_photos)
        self.photo_panel.choose.connect(self.photo_choose_bridge)
        self.photo_panel.choose_list.connect(self.photo_choose_from_list)
        self.photo_panel.rename.connect(self.rename_photo_titles)
        self.photo_panel.edit_titles.connect(self.photo_titles_dialog)
        self.photo_bridge = None          # 照片的橋：{name, date, inventory, agency, river_cross}（可不掃描，只選橋）
        self.access_bridge = None         # 下橋路徑的目標橋（可獨立從總表選橋編輯並單獨寫入總表）
        self.photo_panel.upload_button.setEnabled(False)
        self.inventory = ''
        for key in FILL_BUTTONS:
            self.buttons[key].setEnabled(False)

        # ⑤ 下橋路徑／匯出（v4.12 三區塊設計：一、下橋路徑與輔助設備｜二、其他自訂項目填寫｜三、匯出前後期比對 Excel）
        export_scroll = QScrollArea()
        export_scroll.setWidgetResizable(True)
        export_scroll.setFrameShape(QFrame.Shape.NoFrame)
        export = QWidget()
        export_box = QVBoxLayout(export)
        export_box.setContentsMargins(6, 6, 6, 6)
        export_box.setSpacing(10)

        # 區塊一（上方）：下橋路徑與輔助設備（補充備註有填時自動同步至「其他檢測特殊情形」）
        export_box.addWidget(self.build_access_box())

        # 區塊二（中間）：其他自訂項目填寫（緊湊膠囊按鈕＋點選原地展開編輯）
        export_box.addWidget(self.build_custom_box())

        # 區塊三（下方）：匯出前後期比對 Excel
        export_group = QGroupBox('三、匯出前後期比對 Excel（需先完成掃描與核對，存至「判讀結果」資料夾）')
        eg_lay = QVBoxLayout(export_group)
        eg_lay.setContentsMargins(12, 12, 12, 10)
        eg_lay.setSpacing(8)
        explain = QLabel('輸出後可依「⑥ 橋梁總表」設定自動同步；請勾選本次要一併產出的工作表：')
        explain.setWordWrap(True)
        explain.setStyleSheet('color:#475569;')
        eg_lay.addWidget(explain)

        self.export_skip_banner = QFrame()
        self.export_skip_banner.setObjectName('WarnBanner')
        esb_lay = QHBoxLayout(self.export_skip_banner)
        esb_lay.setContentsMargins(10, 6, 10, 6)
        esb_lbl = QLabel(
            '⚡ <b>目前為「認可已完成（跳過①②）」模式</b>：輸出將以網站現值採<b>最大化模糊比對</b>自動產出前後期總表、'
            'U值變化、新增劣化、疑似漏建供自行核對，且<b>不會自動同步至橋梁總表</b>。'
        )
        esb_lbl.setWordWrap(True)
        esb_lbl.setStyleSheet('color:#8a4500; border:none; font-size:9pt;')
        esb_lay.addWidget(esb_lbl)
        self.export_skip_banner.hide()
        eg_lay.addWidget(self.export_skip_banner)

        self.export_options = {}
        opt_grid = QGridLayout()
        opt_grid.setHorizontalSpacing(16)
        opt_grid.setVerticalSpacing(6)
        always_cb = QCheckBox('前後期總表比對（預設必產出）')
        always_cb.setChecked(True)
        always_cb.setEnabled(False)
        always_cb.setToolTip('一定輸出：含前後期 DERU／劣化類型／備註／數量／單位、程式判定、最終判定與變化')
        opt_grid.addWidget(always_cb, 0, 0)
        sheet_specs = (
            ('U值增減', 'U值變化', '前後期都有、U 值不同（以修改後 U 值為準）'),
            ('新增劣化', '新增劣化', '最終判定為本期新增之劣化'),
            ('未建（漏建）劣化', '未建（漏建）劣化', '最終判定為確實漏建或疑似漏建'),
            ('淨高', '橋下（梁下）淨高', '彙整前期／本期意見淨高、草稿與基本資料淨高'),
            ('下橋路徑', '下橋路徑', '輸出本橋的下橋路徑(ABCD)與輔助設備(A/B)'),
            ('其他自訂項目', '其他自訂項目', '偵測到有自訂欄位或特殊情形備註時，一併輸出為「其他自訂項目」工作表'),
        )
        for idx, (key, label, tip) in enumerate(sheet_specs, 1):
            opt_cb = QCheckBox(label)
            opt_cb.setToolTip(tip)
            opt_cb.setChecked(True)
            opt_grid.addWidget(opt_cb, idx // 3, idx % 3)
            self.export_options[key] = opt_cb
        eg_lay.addLayout(opt_grid)
        self.refresh_export_custom_option()

        export_card = QFrame()
        export_card.setObjectName('ExportCard')
        ec_lay = QVBoxLayout(export_card)
        ec_lay.setContentsMargins(12, 8, 12, 8)
        ec_lay.setSpacing(6)
        ec_row = theme.FlowLayout(hspacing=8, vspacing=6)
        self.buttons['export'] = QPushButton('▶ 輸出比對 Excel')
        self.buttons['export'].clicked.connect(lambda: self.export_report())
        self.buttons['export'].setEnabled(False)
        self.buttons['results'] = QPushButton('開啟判讀結果資料夾')
        self.buttons['results'].setToolTip('開啟「判讀結果」資料夾查看輸出的前後期比對 Excel')
        self.buttons['results'].clicked.connect(self.open_results)
        self.export_auto_open = QCheckBox('輸出完成後自動開啟資料夾')
        self.export_auto_open.setChecked(True)
        self.export_auto_open.toggled.connect(lambda on: self.remember_setting('export_auto_open', bool(on)))
        ec_row.addWidget(self.buttons['export'])
        ec_row.addWidget(self.buttons['results'])
        ec_row.addWidget(self.export_auto_open)
        self.export_status = QLabel('')
        self.export_status.setWordWrap(True)
        self.export_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ec_lay.addLayout(ec_row)
        ec_lay.addWidget(self.export_status)
        eg_lay.addWidget(export_card)

        export_box.addWidget(export_group)
        export_box.addStretch()
        export_scroll.setWidget(export)

        self.output = QPlainTextEdit(readOnly=True)
        self.output.setFont(QFont('Consolas', 9))
        self.tabs = QTabWidget()
        self.list_tab = self.build_list_tab()
        for widget, text in zip((self.check_page, fill, self.opinion_tab, self.photo_panel, export_scroll, self.list_tab), STEPS):
            self.tabs.addTab(widget, text)
        self.tabs.currentChanged.connect(self.tab_changed)
        log_box = QWidget()
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(0, 0, 0, 0)
        self.log_toggle = QToolButton()
        self.log_toggle.setText('紀錄')
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setAutoRaise(True)
        self.log_toggle.setToolTip('收合／展開紀錄（收合後清單與工作區更高）')
        self.log_toggle.toggled.connect(self.set_log_visible)
        log_layout.addWidget(self.log_toggle)
        log_layout.addWidget(self.output)
        self.work = QSplitter(Qt.Orientation.Vertical)     # 右側工作區：上步驟、下紀錄（可拖拉高度）
        self.work.addWidget(self.tabs)
        self.work.addWidget(log_box)
        self.work.setSizes([820, 100])

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.sites = QSplitter(Qt.Orientation.Horizontal)
        self.sites.addWidget(self.prior_view)
        self.sites.addWidget(self.view)
        self.splitter.addWidget(self.sites)
        self.splitter.addWidget(self.work)
        self.splitter.setSizes([980, 700])
        self.layout_file = self.scan_dir.parent / 'layout.json'
        self.load_list_settings()
        self.refresh_screens()
        if self.layout_ratios().get('split_screens') and len(QGuiApplication.screens()) > 1:
            QTimer.singleShot(0, lambda: self.buttons['screens'].setChecked(True))   # 上次使用副螢幕：啟動後沿用
        self.splitter.splitterMoved.connect(self.remember_layout)
        # 查到橋梁後先開基本資料，請使用者確認是這座橋再掃描
        self.pending_bridge = None
        self.confirm_bar = QFrame()
        self.confirm_bar.setStyleSheet('QFrame{background:#fff2cc; border-radius:6px;}')
        confirm = QHBoxLayout(self.confirm_bar)
        self.confirm_text = QLabel('')
        self.confirm_text.setWordWrap(True)
        yes, no = QPushButton('是這座橋，開始掃描'), QPushButton('不是，取消')
        yes.setStyleSheet('font-weight:bold;')
        yes.clicked.connect(lambda: self.confirm_bridge(True))
        no.clicked.connect(lambda: self.confirm_bridge(False))
        confirm.addWidget(self.confirm_text, 1)
        confirm.addWidget(yes)
        confirm.addWidget(no)
        self.confirm_buttons = (yes, no)
        self.confirm_bar.hide()
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.addLayout(bar)
        layout.addWidget(self.confirm_bar)
        layout.addWidget(self.summary)
        layout.addWidget(self.splitter, 1)
        self.setCentralWidget(root)
        # 讀取網頁的進度條（像一般瀏覽器）：左側網站與背景讀取都會顯示
        self.load_label = QLabel('')
        self.load_bar = QProgressBar()
        self.load_bar.setRange(0, 100)
        self.load_bar.setFixedWidth(180)
        self.load_bar.setTextVisible(True)
        self.zoom_label = QLabel('')
        self.zoom_label.setToolTip('網頁縮放比例：依網站面板寬度自動調整（60%～100%）')
        self.statusBar().addPermanentWidget(self.schedule_label)
        self.statusBar().addPermanentWidget(self.run_schedule_now_btn)
        self.statusBar().addPermanentWidget(self.zoom_label)
        for view in (self.view, self.prior_view):
            view.zoomed.connect(lambda _z: self.show_zoom())
        self.statusBar().addPermanentWidget(self.load_label)
        self.statusBar().addPermanentWidget(self.load_bar)
        self.load_bar.hide()
        self.loading = {}
        for page, name in ((self.view.page(), '本期網站'), (self.prior_view.page(), '前期網站'),
                           (self.fetcher.page, '背景讀取')):
            self.watch_loading(page, name)
        self.view.loadFinished.connect(self.autofill_login)
        self.check_page.installEventFilter(self)          # 依寬度切換工具列完整／簡短名稱
        # 三級按鈕視覺階層：主作業藍（primary）／寫入網站綠（send）／停止危險紅（danger）
        theme.primary(self.start_button, self.card.accept_button, self.buttons['export'])
        theme.send(self.confirm_all_button, self.buttons['send_all'], self.buttons['opinion_write'],
                   self.photo_panel.upload_button, self.run_schedule_now_btn)
        theme.danger(self.buttons['stop'])
        # 鍵盤快捷鍵（於 ① 核對缺失生效）：Alt+↓ 確認並下一筆、Alt+↑ 上一筆、Ctrl+E 修改本期
        self._shortcuts = []
        for seq, handler in (
            ('Alt+Down', self._shortcut_accept_next),
            ('Alt+Up', self._shortcut_prev),
            ('Ctrl+E', self._shortcut_toggle_edit),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(handler)
            self._shortcuts.append(sc)
        self.set_sites(current=True)
        saved = self.layout_ratios()
        self.side_toggle.setChecked(bool(saved.get('work_side')))
        if 'export_auto_open' in saved:
            self.export_auto_open.setChecked(bool(saved.get('export_auto_open')))
        if saved.get('opinion_style') == STYLE_COMPACT:
            self.opinion_style_combo.setCurrentIndex(1)
        if saved.get('log_hidden'):
            self.log_toggle.setChecked(False)
        self.view.open(url)
        if self.migrated_rules:
            self.log(f'舊規則表中自動新增的 {self.migrated_rules} 條規則已搬入 {RULES_NAME}（舊檔移到 backup）')
        if self.rules:
            self.log(f'規則表：{Path(self.rules_path).name}（{len(self.rules)} 條規則）')
        else:                                          # 沒讀到規則：明白提示，避免無法導入規則卻不知道
            self.log(f'⚠ 沒有讀到規則表：{self.rules_error}。請到「其他功能 → 規則表」重新讀取或選擇檔案')
            self.statusBar().showMessage('⚠ 沒有讀到規則表，請到「其他功能 → 規則表」檢查', 15000)

    def tab_changed(self, _index=0):
        widget = self.tabs.currentWidget()
        if widget is self.send_tab:
            self.build_fill_plan()
        elif widget is self.opinion_tab:
            self.build_opinion()
        elif widget is self.photo_panel:
            self.check_photo_book()
        elif widget is self.list_tab:
            self.refresh_list_status()

    def log(self, message):
        self.output.appendPlainText(f'{datetime.now():%H:%M:%S} {message}')

    def set_busy(self, busy):
        self.busy = busy
        for key in ('open',):
            if key in self.menu_actions:
                self.menu_actions[key].setEnabled(not busy)
        self.buttons['export'].setEnabled(not busy and bool(self.pairs))
        for key in FILL_BUTTONS:
            self.buttons[key].setEnabled(not busy and bool(self.pairs))
        if hasattr(self, 'fill_component'):
            self.refresh_send_buttons()          # 送出選取／此構件：依選取與構件決定能不能按
        self.start_button.setEnabled(not busy)
        self.buttons['stop'].setEnabled(busy)

    def stop(self):
        self.stop_requested = True
        self.log('停止中，完成目前這一頁後停止…')

    def show_zoom(self):
        parts = [f'{name} {round(view.zoomFactor() * 100)}%' for name, view in (('本期', self.view), ('前期', self.prior_view))
                 if view.isVisibleTo(self)]
        self.zoom_label.setText('網頁縮放：' + '｜'.join(parts) if parts else '')

    def watch_loading(self, page, name):
        page.loadStarted.connect(lambda: self.show_loading(name, 0))
        page.loadProgress.connect(lambda value: self.show_loading(name, value))
        page.loadFinished.connect(lambda _ok: self.show_loading(name, None))

    def show_loading(self, name, value):
        """value=None 表示這個頁面載入完成；全部完成才隱藏進度條。"""
        if value is None or value >= 100:
            self.loading.pop(name, None)
        else:
            self.loading[name] = value
        if not self.loading:
            self.load_bar.hide()
            self.load_label.setText('')
            return
        name, value = next(reversed(self.loading.items()))
        self.load_label.setText(f'{name}載入中')
        self.load_bar.setValue(value)
        self.load_bar.show()

    def toggle_lite(self):
        """精簡網頁 ↔ 完整網頁（只改畫面，不重新載入、不影響資料）。"""
        self.lite = not self.lite
        set_lite(self.profile, self.lite, (self.view, self.prior_view))
        self.buttons['lite'].setText('顯示完整網頁（目前為精簡網頁）' if self.lite else '切換為精簡網頁（目前為完整網頁）')
        self.log('網站顯示：' + ('精簡網頁' if self.lite else '完整網頁'))

    def site_mode(self):
        prior, current = self.prior_view.isVisibleTo(self), self.view.isVisibleTo(self)
        return 'both' if prior and current else 'prior' if prior else 'current' if current else 'none'

    def set_site_mode(self, mode):
        """選單選擇顯示哪個網站（會記住，「顯示網站」時恢復）。"""
        self.set_sites(prior=mode in ('prior', 'both'), current=mode in ('current', 'both'))

    def toggle_site(self):
        """隱藏全部網站；再按一次依選單目前的選擇顯示。"""
        if self.site_mode() != 'none':
            self.set_sites(prior=False, current=False)
        else:
            self.set_site_mode(self.chosen_mode)

    def show_site(self, visible=True):
        self.set_sites(current=visible)

    def set_sites(self, prior=None, current=None, open_default=True):
        for view, on in ((self.prior_view, prior), (self.view, current)):
            if on is None:
                continue
            view.setVisible(on)
            if open_default and on and view is self.prior_view and self.prior_main and self.prior_view.url().isEmpty():
                self.prior_view.open(self.prior_main)       # 第一次顯示前期網站時開前期缺失主頁面
        mode = self.site_mode()
        if mode != 'none':
            self.chosen_mode = mode
        self.site_actions[self.chosen_mode].setChecked(True)
        self.buttons['site_mode'].setText(SITE_LABELS[self.chosen_mode])
        self.buttons['site'].setText('隱藏網站' if mode != 'none' else '顯示網站')
        self.show_zoom()
        if mode != 'none' and self.site_window is None:          # 雙螢幕時網站在另一個視窗，不調整分隔線
            total = max(self.splitter.width(), self.width(), 1000)
            saved = self.layout_ratios().get(mode)
            sites = int(total * saved) if saved else site_width(total, mode)
            self.splitter.setSizes([sites, total - sites])
            if mode == 'both':
                self.sites.setSizes([1, 1])

    def layout_ratios(self):
        try:
            return json.loads(self.layout_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def remember_setting(self, key, value):
        ratios = self.layout_ratios()
        ratios[key] = value
        try:
            self.layout_file.parent.mkdir(parents=True, exist_ok=True)
            self.layout_file.write_text(json.dumps(ratios), encoding='utf-8')
        except OSError:
            pass

    def set_work_side(self, side):
        """① 的清單與工作區：上下（預設）或左右並排。"""
        self.check_parts.setOrientation(Qt.Orientation.Horizontal if side else Qt.Orientation.Vertical)
        total = sum(self.check_parts.sizes()) or 800
        self.check_parts.setSizes([int(total * (0.45 if side else 0.38)), int(total * (0.55 if side else 0.62))])
        self.side_toggle.setText('工作區放下方' if side else '工作區放右側')
        self.fit_toolbar()
        self.remember_setting('work_side', bool(side))

    TOOLBAR_SHORT = {'開啟缺失照片': '開照片', '回到缺失主頁面': '回主頁面', '工作區放右側': '放右側',
                     '工作區放下方': '放下方', '重新掃描本期': '重掃本期', '重新整理': '重整', '進階篩選': '篩選'}

    def toolbar_widgets(self):
        return ([self.card.photo_buttons[k] for k in ('open', 'main')] +
                [self.confirm_all_button, self.side_toggle, self.buttons['fill_rescan'], self.buttons['fill_plan'],
                 self.filter_label])

    def fit_toolbar(self):
        """v4.7 工具列已改用 FlowLayout 自動換行，不再壓縮按鈕成縮寫字樣，保留此函式相容舊呼叫點。"""
        for widget in self.toolbar_widgets():
            text = widget.text()
            original = next((k for k, v in self.TOOLBAR_SHORT.items() if v == text), text)
            if original != text:
                widget.setText(original)

    def eventFilter(self, obj, event):
        if obj is getattr(self, 'check_page', None) and event.type() == QEvent.Type.Resize:
            self.fit_toolbar()
        return super().eventFilter(obj, event)

    def set_log_visible(self, on):
        self.output.setVisible(on)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        total = sum(self.work.sizes()) or 900
        bar = self.log_toggle.sizeHint().height() + 2
        self.work.setSizes([max(total - 100, 100), 100] if on else [total - bar, bar])   # 收合時空間全給清單與工作區
        self.remember_setting('log_hidden', not on)

    def remember_layout(self, *_):
        mode = self.site_mode()
        sizes = self.splitter.sizes()
        if mode == 'none' or sum(sizes) <= 0:
            return
        ratios = self.layout_ratios()
        ratios[mode] = round(sizes[0] / sum(sizes), 3)
        try:
            self.layout_file.parent.mkdir(parents=True, exist_ok=True)
            self.layout_file.write_text(json.dumps(ratios), encoding='utf-8')
        except OSError:
            pass

    def site_closed_window(self, side):
        """網站在第二級頁（彈出視窗）操作完成後呼叫 window.close()：內嵌網站沒有另開視窗，改為回到該期的缺失主頁面。"""
        view, url = (self.view, self.current_main) if side == 'current' else (self.prior_view, self.prior_main)
        if url:
            self.log('網站關閉了第二級頁，回到' + ('本期' if side == 'current' else '前期') + '缺失主頁面')
            view.leave_to(url)

    def auto_photos_changed(self, on):
        """勾選「自動開啟」：立刻開目前這筆，之後換筆依勾選的期別自動開；設定會記住。"""
        self.remember_setting('auto_current_photos', bool(on))
        sides = '＋'.join({'current': '本期', 'prior': '前期'}[k] for k in self.card.photo_sides()) or '（未勾期別）'
        self.log('缺失照片：' + (f'自動開啟（{sides}，換筆時自動開啟）' if on else '取消自動開啟'))
        self.statusBar().showMessage('缺失照片：' + ('自動開啟' if on else '取消自動開啟'), 5000)
        self.auto_opened = None
        if on and 0 <= self.index < len(self.pairs):
            self.auto_opened = self.pairs[self.index]
            choice = self.card.photo_choice(self.auto_opened)
            if choice:
                self.show_photos(choice)

    def show_photos(self, which):
        """本期照片（編輯頁，可直接刪照片）、前期照片（檢視頁）、前後期照片比對（另開視窗並排）。"""
        if not 0 <= self.index < len(self.pairs):
            return
        pair = self.pairs[self.index]
        if which == 'none':
            self.statusBar().showMessage('請勾選「本期」或「前期」（這筆沒有勾選期別的照片）', 6000)
            return
        if which == 'main':
            if self.site_mode() == 'none':
                self.set_site_mode(self.chosen_mode)
            for view, url in ((self.view, self.current_main), (self.prior_view, self.prior_main)):
                if url and view.isVisibleTo(self):
                    view.leave_to(url)
            return
        if (which == 'prior' and not pair.prior) or (which == 'current' and not pair.current) or \
                (which == 'compare' and not (pair.prior and pair.current)):
            QMessageBox.information(self, '照片', '本期新增的缺失沒有前期照片。' if not pair.prior else '這筆本期沒有建立，沒有本期照片。')
            return
        compare = which == 'compare'
        sides = ('prior', 'current') if compare else (which,)
        for side in sides:
            defect = pair.current if side == 'current' else pair.prior
            # 比對時本期也用檢視頁（只看照片）；單看本期照片用編輯頁（可直接刪照片）
            url = defect.damage_url(edit=side == 'current' and not compare) if defect else ''
            if not url:
                QMessageBox.information(self, '照片', '這筆沒有第二級缺失頁的連結（請重新掃描）。')
                return
            self.set_sites(**{side: True}, open_default=False)
            open_photos(self.view if side == 'current' else self.prior_view, url, photos_only=compare)
            self.log(f"開啟{'本期' if side == 'current' else '前期'}照片：{defect.component} {defect.remark.strip()}（der_id {defect.der_id}）")
        if compare:                                   # 只看照片：網站區縮到約 45%，工作區按鈕不被壓縮
            total = max(self.splitter.width(), 1000)
            sites = int(total * COMPARE_SHARE)
            self.splitter.setSizes([sites, total - sites])
            self.sites.setSizes([1, 1])

    def save_edit(self, values):
        if not 0 <= self.index < len(self.pairs):
            return
        pair = self.pairs[self.index]
        kept = self.review.set_edit(pair, values, manual=True)
        self.review.save(self.review_file)
        self.log(f'修改本期：{pair.current.component}：' + (describe(kept) if kept else '還原為網站值'))
        if self.card.pair is pair:
            self.card.mark()
            self.card.saved_values = self.card.values()
            if kept:
                self.card.edit_status.setText('✓ 已自動暫存（尚未寫入網站，請於 ② 回填網站）')
                theme.show_toast(self, '✓ 已自動暫存修改（尚未寫入網站）', ms=2000)
        self.refresh_table()
        if self.fill_items:
            self.build_fill_plan()
        self.refresh_fill_status()
        self.update_summary()

    def open_folder(self):
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.temp_dir)))

    def open_results(self):
        self.output_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output_dir)))

    def session_basic(self, head):
        """本期掃描時存下的基本資料（scan\\縣市政府\\表中鄉鎮市\\pre-brigdeFEdata；亦相容舊位置）；讀不到回傳空 dict。"""
        bridge = head.get('橋梁名稱', '')
        date = head.get('檢測日期', '')
        name = self.safe_name(f"{date}-{bridge}-基本資料.json")
        agency = head.get('管理機關') or head.get('所在地') or ''
        candidates_list = self.stored_files(name, agency) + [self.scan_dir / name]
        if bridge:
            candidates_list += self.stored_files(self.safe_name(f'*-{bridge}-基本資料.json'), agency)
        for path in candidates_list:
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                return data
        return {}

    def basic_values_saved(self):
        """本期掃描時存下的基本資料欄位（橋下淨高等）；讀不到回傳空 dict。"""
        data = self.session_basic(self.current_header)
        return data.get('values', data) if isinstance(data, dict) else {}

    def closeEvent(self, event):
        if self.site_window is not None:
            self.site_window.closing = None
            self.site_window.close()
        self.stop_requested = True
        self.fetcher.release()
        if self.filler is not None:
            self.filler.release()
        self.prior_view.release()
        self.view.release()
        super().closeEvent(event)




def parse_args(argv):
    """命令列：--bridges 橋1,橋2,橋3 --at 16:00（Windows 工作排程器開啟程式時帶入排程掃描）。"""
    import argparse
    parser = argparse.ArgumentParser(prog='填報助手')
    parser.add_argument('--bridges', default='', help='排程掃描的橋名，以逗號或、分隔')
    parser.add_argument('--at', default='', help='排程掃描時間 HH:MM（今天；已過則為明天）')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow()
    window.showMaximized()          # 依螢幕解析度放到最大，網站與工作區比例、網頁縮放隨之調整
    names = split_names(args.bridges)
    if names and args.at:
        when = QTime.fromString(args.at, 'H:mm')
        if when.isValid():
            window.set_schedule(names, when)
            window.summary.setText(window.schedule_label.text() + '。請先在左側登入網站，程式會保持登入並在時間到時掃描。')
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
