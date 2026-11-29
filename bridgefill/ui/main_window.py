"""公路橋梁填報助手：主視窗核心（已模組化拆分至 ui_constants / review_card / window_layout_mixin / scan_pipeline_mixin / review_table_mixin / fill_mixin / schedule_mixin / bridge_list_mixin / google_list_mixin / list_batch_mixin / opinion_mixin / photo_export_mixin / custom_fields_mixin / prior_sheet_mixin / dialogs_mixin / rules_mixin）。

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
from .google_list_mixin import GoogleListMixin
from .list_batch_mixin import ListBatchMixin
from .fetcher import FetchError, PageFetcher
from .filler import FillError, OPINION_KEY, SiteFiller
from .opinion_mixin import OpinionMixin
from .photo_export_mixin import PhotoExportMixin
from .photo_panel import PhotoPanel
from .prior_sheet_mixin import PriorSheetMixin
from .review_table_mixin import ReviewTableMixin
from .rules_mixin import RulesMixin
from .scan_pipeline_mixin import ScanPipelineMixin
from .review_card import FitView, OneLineLabel, ReviewCard, SiteWindow, WheelSafeCombo
from .schedule_mixin import ScheduleMixin
from .window_layout_mixin import WindowLayoutMixin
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


class MainWindow(WindowLayoutMixin, ScanPipelineMixin, ReviewTableMixin, FillMixin, ScheduleMixin, BridgeListMixin, GoogleListMixin, ListBatchMixin, OpinionMixin, PhotoExportMixin, CustomFieldsMixin, PriorSheetMixin, DialogsMixin, RulesMixin, QMainWindow):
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

        # 版面（window_layout_mixin）：上方工具列 → ①②③⑤ 分頁 → 右側工作區 → 主視窗組合
        bar = self._build_top_bar(supervisor_path)
        self._build_check_tab(rules_path, supervisor_path)
        fill = self._build_fill_tab()
        self._build_opinion_tab(fill)
        export_scroll = self._build_export_tab()
        self._build_work_area(export_scroll, fill)
        self._build_root(bar)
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
        """設定（layout.json）；Google 金鑰從 Windows 認證管理員補回。"""
        try:
            settings = json.loads(self.layout_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}
        try:
            return credentials.restore_tokens(settings)
        except OSError as error:
            self.log(f'讀取認證管理員的 Google 金鑰失敗：{error}')
            return settings

    def write_settings(self, settings):
        """存設定；Google 金鑰移到 Windows 認證管理員，設定檔只留網址。"""
        try:
            settings = credentials.stash_tokens(settings)
        except OSError as error:                       # 認證管理員寫入失敗：保留在設定檔，不讓金鑰遺失
            self.log(f'Google 金鑰存入認證管理員失敗，暫存在設定檔：{error}')
        try:
            self.layout_file.parent.mkdir(parents=True, exist_ok=True)
            self.layout_file.write_text(json.dumps(settings), encoding='utf-8')
        except OSError as error:
            self.log(f'設定存檔失敗：{error}')

    def migrate_tokens(self):
        """舊版設定檔裡的明文 Google 金鑰：有認證管理員時搬過去。"""
        try:
            raw = json.loads(self.layout_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if credentials.available() and credentials.has_plain_tokens(raw):
            self.write_settings(self.layout_ratios())
            self.log('Google 金鑰已從設定檔搬到 Windows 認證管理員')

    def remember_setting(self, key, value):
        ratios = self.layout_ratios()
        ratios[key] = value
        self.write_settings(ratios)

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
        self.write_settings(ratios)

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
