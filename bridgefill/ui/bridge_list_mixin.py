"""⑥ 橋梁總表（本機 Excel 與 Google 試算表同步、前期建檔、跳過流程）Mixin。"""
import json
import re
import shutil
from dataclasses import asdict
from datetime import datetime, time as dt_time
from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, QTime, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication, QTextCursor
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
from ..core.editing import RULES_NAME, load_rules_checked, rules_file
from ..core.fill import (
    DONE, FAILED, KEPT, PENDING as FILL_PENDING, READY, REVIEW, SAME, SKIP,
    FillLog, build_plan, fill_log_path,
)
from ..core.google_sync import GoogleSheetClient, GoogleSyncError, read_profiles, write_profiles
from ..core.inspection import supervisors
from ..core.local_files import APP_DIR
from ..core.matching import KIND_REPAIRED, audit_current_defects, defect_id, defects_from_scan, match_scans, match_scans_fuzzy
from ..core.opinion import (
    OpinionItem, STYLE_COMPACT, STYLE_DETAILED, absorb, apply_choices, blanks,
    choice_label, choices, compose, entries_from, generate, height_text, heights,
    numbering_ok, unresolved, upgrade_saved,
)
from ..core.report import report_name, write_report
from ..core.review import (
    ACCEPTED, CHANGED, KIND_PRIOR_WRONG, PENDING, Review, choices_for, clear_sessions,
    county_of, group_sessions_by_date, review_path, saved_sessions, sessions_before_date,
    sessions_for_dates, site_value,
)
from ..core.scheduler import (
    STATUS_AMBIGUOUS, STATUS_DONE, STATUS_FAILED, STATUS_STABILIZING, STATUS_WAITING,
    WatchItem, WatchQueue, disambiguate_bridge, load_list_bridges,
)
from ..site.pages import (
    group_bridges, needs_choice, parse_basic_data, parse_history,
    parse_inspection, parse_repairs, previous_inspection,
)
from ..site.scan import (
    Stopped, basic_urls, deck_thickness, find_prior, history_url, inventory_id,
    repair_url, scan_basic, scan_inspection, scan_prior, scan_record,
)
from . import credentials, theme
from .fetcher import FetchError
from .filler import FillError, OPINION_KEY, SiteFiller
from .review_card import SiteWindow, WheelSafeCombo
from .ui_constants import (
    BASIC_FOLDER, BridgeChoice, KEEP_ALIVE_SECONDS, LIST_CHECKPOINT, NO_CURRENT_TIP, PRIOR_FOLDER,
    SEARCH_URL, SENDABLE, SENT, SEND_ISSUE, SKIP_TEXT, STEPS, TODO, VERSION,
    changed_rows, history_text, is_bridge_id, repaired_note, roc_year_of, split_names,
)


class BridgeListMixin:
    def list_path(self):
        path = self.layout_ratios().get('list_path', '')
        return Path(path) if path else None

    def load_list_settings(self):
        self.card.set_auto_current(bool(self.layout_ratios().get('auto_current_photos', False)))   # 上次的照片設定
        self.card.set_photo_sides(tuple(self.layout_ratios().get('photo_sides') or ('current',)))
        self.list_auto.setChecked(self.layout_ratios().get('list_auto', True))
        self.list_auto.toggled.connect(lambda on: self.remember_setting('list_auto', bool(on)))
        if getattr(self, 'list_init_toggle', None) is not None:
            has_target = bool(self.list_path() or self.google_client())
            self.list_init_toggle.setChecked(not has_target)
        self.refresh_list_status()

    def build_list_tab(self):
        """⑥ 同步到橋梁總表：集中管理「寫入本機 Excel 檔」與「寫入 Google 試算表」；
        最常用的「本期資料同步」置於最上方，年度初始化與詳細規則收合折疊保持畫面清爽。"""
        page = QWidget()

        def section(title, text):
            box = QFrame()
            box.setObjectName('BasicBar')
            layout = QVBoxLayout(box)
            layout.setContentsMargins(12, 10, 12, 10)
            layout.setSpacing(6)
            head = QLabel(title)
            head.setStyleSheet('font-weight:bold; color:#1f4e78; font-size:9.8pt;')
            body = QLabel(text)
            body.setWordWrap(True)
            body.setStyleSheet('color:#475569; font-size:9pt;')
            layout.addWidget(head)
            layout.addWidget(body)
            return box, layout

        # 1. 寫入目標（本機 Excel 檔案 ⇄ Google 試算表）
        source_box = QGroupBox('寫入目標設定（本機 Excel 檔案 ／ Google 試算表）')
        source_layout = QVBoxLayout(source_box)
        source_layout.setContentsMargins(12, 12, 12, 10)
        source_layout.setSpacing(8)
        self.list_label = QLabel('尚未選擇總表檔')
        self.list_label.setWordWrap(True)
        self.list_label.setStyleSheet('font-weight:bold; color:#0f2c4c;')
        self.list_status = QLabel('')
        self.list_status.setWordWrap(True)
        self.list_status.setStyleSheet('color:#475569; font-size:9pt;')
        self.list_mode_local = QRadioButton('寫入本機 Excel 檔（.xlsx）')
        self.list_mode_google = QRadioButton('寫入 Google 試算表（Apps Script 即時單格同步，多人共用不鎖檔）')
        self.list_mode_group = QButtonGroup(page)
        self.list_mode_group.addButton(self.list_mode_local)
        self.list_mode_group.addButton(self.list_mode_google)
        self.list_mode_local.setChecked(True)
        self.list_mode_local.toggled.connect(self.list_mode_changed)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(14)
        mode_row.addWidget(self.list_mode_local)
        mode_row.addWidget(self.list_mode_google)
        mode_row.addStretch()

        choose = QPushButton('選擇本機 Excel 總表…')
        choose.clicked.connect(self.pick_list_file)
        open_target = QPushButton('開啟總表（檢核）')
        open_target.setToolTip('本機模式：直接用 Excel 開啟目標總表；Google 試算表模式：以瀏覽器開啟雲端試算表方便檢核')
        open_target.clicked.connect(self.open_bridge_list_target)
        cloud_cfg = QPushButton('設定 Google 試算表連線…')
        cloud_cfg.setToolTip('貼上 Google 試算表 Apps Script 網址與金鑰（設定說明見 docs\\Google試算表同步設定.md）')
        cloud_cfg.clicked.connect(self.google_settings_dialog)
        cloud_export = QPushButton('從 Google 試算表匯出正式排版 Excel…')
        cloud_export.setToolTip('從 Google 試算表讀取最新資料，在本機套用 38 欄標準版型產出不跑版 .xlsx')
        cloud_export.clicked.connect(self.export_cloud_xlsx)

        self.google_pick = QComboBox()
        self.google_pick.setMinimumWidth(220)
        self.google_pick.setToolTip('切換要寫入的 Google 試算表（在「設定 Google 試算表連線…」新增多組）')
        self.google_pick.activated.connect(lambda _i: self.use_google_profile(self.google_pick.currentText()))

        # 目標顯示列（獨立一整列，徹底避免長檔名／長試算表名稱被擠成直條）
        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        target_lbl = QLabel('目前目標：')
        target_lbl.setStyleSheet('color:#334155;')
        target_row.addWidget(target_lbl)
        target_row.addWidget(self.list_label, 1)
        target_row.addWidget(self.google_pick)

        # 動作按鈕列（FlowLayout 自動換行，窄視窗也不裁切）
        btn_host = QWidget()
        btn_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        btn_flow = theme.FlowLayout(btn_host, hspacing=6, vspacing=6)
        for btn in (open_target, choose, cloud_cfg, cloud_export):
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_flow.addWidget(btn)

        source_layout.addLayout(mode_row)
        source_layout.addLayout(target_row)
        source_layout.addWidget(btn_host)
        source_layout.addWidget(self.list_status)
        self.list_source_buttons = {'open': open_target, 'choose': choose, 'cloud_cfg': cloud_cfg, 'cloud_export': cloud_export}

        # 2. 最常用：本期資料寫入（置於最上方）
        self.list_buttons = {}
        step3, box3 = section('每日常用　本期資料寫入總表（寫入本機 Excel 或 Google 試算表）',
                              '核對、送出、寫入 ③ 檢測員意見並 ⑤ 比對資料輸出後按「同步目前開啟的橋」（勾選自動同步則於 ⑤ 輸出後自動執行）；'
                              '①②③ 都完成的橋，橋名自動標綠底。使用本機 Excel 時寫入前請先關閉檔案，使用 Google 試算表則不鎖檔。')
        row3 = QHBoxLayout()
        sync = QPushButton('同步目前開啟的橋')
        sync.clicked.connect(lambda: self.sync_bridge_list())
        theme.primary(sync)
        many = QPushButton('批次同步已掃描的橋…')
        many.clicked.connect(lambda: self.batch_sync_sessions())
        self.list_buttons.update(sync=sync, many=many)
        self.buttons['list_sync'] = sync
        auto = QCheckBox('⑤ 比對資料輸出後自動同步')
        self.list_auto = auto
        for widget in (sync, many, auto):
            row3.addWidget(widget)
        row3.addStretch()
        box3.addLayout(row3)

        # 3. 不常用（年度初始化與前期建檔）：預設收合，一鍵展開（亦可從「其他功能 → 年度總表初始化與前期建檔」執行）
        init_toggle = QToolButton()
        init_toggle.setText('▸ 年度初始化與前期建檔工具（換年度／初次建檔用，點此展開）')
        init_toggle.setCheckable(True)
        init_toggle.setStyleSheet('QToolButton{font-weight:bold; color:#1f4e78; border:none; padding:4px 0;}')
        init_container = QWidget()
        init_layout = QVBoxLayout(init_container)
        init_layout.setContentsMargins(0, 0, 0, 0)

        step1, box1 = section('初始化　準備總表（換年度或初次建立時使用）',
                              '建立 38 欄空白範本，或導入去年總表轉成標準格式另存新檔（自動註記「新增」與「解除管養」）。')
        row1 = QHBoxLayout()
        for key, text, slot in (('template', '建立空白總表範本…', self.create_list_template),
                                ('import', '導入前期總表…', self.import_prior_list)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row1.addWidget(button)
            self.list_buttons[key] = button
        row1.addStretch()
        box1.addLayout(row1)

        step2, box2 = section('前期建檔　補齊二代系統ID 與前期劣化資料（本期檢測前執行一次）',
                              '補齊缺漏 ID、批次掃描前期並核對基本資料；中斷可接續，修正錯誤 ID 可單座重建。')
        row2 = QHBoxLayout()
        for key, text, slot in (('ids', '比對橋梁ID與基本資料', lambda: self.batch_basic_ids()),
                                ('prior', '建立前期劣化資料', lambda: self.batch_prior_only()),
                                ('missing', '缺 ID 的橋', lambda: self.show_missing_ids()),
                                ('rebuild', '重新建立前期劣化資料…', lambda: self.rebuild_prior())):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row2.addWidget(button)
            self.list_buttons[key] = button
        row2.addStretch()
        box2.addLayout(row2)
        init_layout.addWidget(step1)
        init_layout.addWidget(step2)

        self.list_init_toggle = init_toggle
        self.list_init_container = init_container
        init_toggle.setChecked(False)
        init_container.setVisible(False)
        init_toggle.setText('▸ 年度初始化與前期建檔工具（換年度／初次建檔用）')

        def toggle_init(on):
            init_container.setVisible(on)
            init_toggle.setText(('▾ ' if on else '▸ ') + '年度初始化與前期建檔工具（換年度／初次建檔用）')
        init_toggle.toggled.connect(toggle_init)

        # 4. 可折疊詳細規則與顏色說明（不佔主畫面）
        help_toggle = QToolButton()
        help_toggle.setText('▸ 詳細規則與顏色說明')
        help_toggle.setCheckable(True)
        help_toggle.setStyleSheet('QToolButton{color:#555; border:none; padding:4px 0;}')
        help_detail = QLabel(
            '・顏色意義：序號綠底＝前期已建檔、黃底＝未完成；橋名綠底＝①②③皆完成；橘底＝與系統資料不同或本期淨高變動。\n'
            '・人工修改保護：程式寫入的儲存格皆附帶「填報助手產生」註記與識別碼，人工改過的內容同步時不會覆寫。\n'
            '・Google 試算表模式：由 Apps Script 透過 LockService 排隊寫入單格，多位同事同時檢視編輯也不會鎖檔；'
            '需要交件時按「從 Google 試算表匯出正式排版 Excel…」即可輸出標準 38 欄不跑版 .xlsx。\n'
            '・資料夾位置：前期與基本資料存於 scan\\縣市政府\\pre-brigdedata 與 pre-brigdeFEdata（已掃過的前期會自動沿用）；'
            '同事 ⑤ 輸出的比對檔放進「判讀結果」後，建檔與同步也會一併帶入。'
        )
        help_detail.setWordWrap(True)
        help_detail.setStyleSheet('background:#f8f9fa; border:1px solid #e0e0e0; border-radius:6px; padding:10px; color:#444;')
        help_detail.hide()

        def toggle_help(on):
            help_detail.setVisible(on)
            help_toggle.setText(('▾ ' if on else '▸ ') + '詳細規則與顏色說明')
        help_toggle.toggled.connect(toggle_help)

        for button in self.list_buttons.values():
            button.setMinimumWidth(40)

        layout = QVBoxLayout(page)
        layout.addWidget(source_box)
        layout.addWidget(step3)
        layout.addWidget(init_toggle)
        layout.addWidget(init_container)
        layout.addWidget(help_toggle)
        layout.addWidget(help_detail)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    def list_is_google(self):
        return self.layout_ratios().get('list_mode') == 'google'

    def google_profiles(self):
        """已存的 Google 試算表連線 {名稱: {url, token}}（2026-11-29：可存多個，依試算表名稱命名）。
        舊版只存一組（google_url／google_token）：當作第一個連線。"""
        saved = self.layout_ratios()
        profiles = {k: dict(v) for k, v in (saved.get('google_profiles') or {}).items() if isinstance(v, dict)}
        if not profiles and (saved.get('google_url') or '').strip():
            profiles['Google 試算表'] = {'url': saved['google_url'].strip(), 'token': (saved.get('google_token') or '').strip()}
        return profiles

    def google_active(self):
        """目前使用的連線名稱（沒有或已刪除時用第一個）。"""
        profiles = self.google_profiles()
        name = self.layout_ratios().get('google_active', '')
        return name if name in profiles else next(iter(profiles), '')

    def use_google_profile(self, name):
        if name and name in self.google_profiles():
            self.remember_setting('google_active', name)
            profile = self.google_profiles()[name]
            self.remember_setting('google_url', profile.get('url', ''))      # 相容：舊版欄位同步為目前連線
            self.remember_setting('google_token', profile.get('token', ''))
            self.log(f'Google 試算表：改用「{name}」')
            self.refresh_list_status()

    def google_client(self):
        profile = self.google_profiles().get(self.google_active()) or {}
        url, token = (profile.get('url') or '').strip(), (profile.get('token') or '').strip()
        return GoogleSheetClient(url, token) if url else None

    def list_mode_changed(self):
        mode = 'google' if self.list_mode_google.isChecked() else 'local'
        self.remember_setting('list_mode', mode)
        self.refresh_list_status()

    def google_settings_dialog(self):
        profiles = self.google_profiles()
        active = self.google_active()
        dialog = QDialog(self)
        dialog.setWindowTitle('Google 試算表雲端連線設定（Apps Script）')
        name_box = QComboBox()
        name_box.setEditable(True)
        name_box.addItems(list(profiles))
        name_box.setCurrentText(active)
        name_box.lineEdit().setPlaceholderText('連線名稱（測試連線後自動帶入試算表名稱，可修改）')
        new_btn, delete_btn = QPushButton('新增'), QPushButton('刪除')
        url_box = QLineEdit((profiles.get(active) or {}).get('url', ''))
        url_box.setPlaceholderText('https://script.google.com/macros/s/.../exec')
        token_box = QLineEdit((profiles.get(active) or {}).get('token', ''))
        token_box.setEchoMode(QLineEdit.EchoMode.Password)
        token_box.setPlaceholderText('在 Code.gs 設定的 SECRET_TOKEN 金鑰')
        sheet_url_box = QLineEdit((profiles.get(active) or {}).get('sheet_url', ''))
        sheet_url_box.setPlaceholderText('選填：Google 試算表檢視網址（測試連線會自動帶入，供「開啟總表」檢核用）')
        status = QLabel('請先在 Google 試算表「擴充功能 → Apps Script」貼上 tools\\google_sheets\\Code.gs 並部署為網頁應用程式。\n'
                        '修改：選連線名稱後直接改網址或金鑰，按「儲存」；改名稱則輸入新名稱後儲存（舊名稱可刪除）。')
        status.setWordWrap(True)
        test_btn = QPushButton('測試連線')

        def run_test():
            client = GoogleSheetClient(url_box.text(), token_box.text())
            try:
                res = client.ping()
                sheets = '、'.join(res.get('sheets') or [])
                status.setText(f"✅ 連線成功：{res.get('title', '')}（工作表：{sheets or '無'}）")
                status.setStyleSheet('color:#2e7d32;')
                title = str(res.get('title') or '').strip()
                if title and (not name_box.currentText().strip() or name_box.currentText() not in profiles):
                    name_box.setCurrentText(title)              # 依試算表（Excel）名稱命名
                if res.get('sheet_url'):
                    sheet_url_box.setText(str(res['sheet_url']).strip())
            except GoogleSyncError as error:
                status.setText(f'⚠ 連線失敗：{error}')
                status.setStyleSheet('color:#c00000;')

        test_btn.clicked.connect(run_test)

        def show(name):
            profile = profiles.get(name) or {}
            if name in profiles:
                url_box.setText(profile.get('url', ''))
                token_box.setText(profile.get('token', ''))
                sheet_url_box.setText(profile.get('sheet_url', ''))

        def add_new():
            name_box.setCurrentText('')
            url_box.clear()
            token_box.clear()
            sheet_url_box.clear()
            status.setText('貼上另一個試算表的 Apps Script 網址與金鑰，按「測試連線」會自動帶入試算表名稱與試算表網址。')
            status.setStyleSheet('')

        def delete():
            name = name_box.currentText().strip()
            if name in profiles and QMessageBox.question(dialog, '刪除連線', f'刪除「{name}」這組連線設定？（不會動到 Google 試算表本身）') \
                    == QMessageBox.StandardButton.Yes:
                profiles.pop(name)
                name_box.removeItem(name_box.findText(name))
                show(name_box.currentText())
        def export_profiles():
            """匯出連線設定（網址＋金鑰）給團隊：預設全部，可只匯出目前這一組。"""
            current = name_box.currentText().strip()
            if current and url_box.text().strip():
                profiles[current] = {'url': url_box.text().strip(), 'token': token_box.text().strip()}
            if not profiles:
                QMessageBox.information(dialog, '匯出連線設定', '還沒有任何連線設定。')
                return
            box = QMessageBox(dialog)
            box.setWindowTitle('匯出連線設定')
            box.setText(f'要匯出哪些連線？\n（檔案含網址與金鑰，請只傳給團隊成員，不要公開分享）')
            every = box.addButton(f'全部（{len(profiles)} 組）', QMessageBox.ButtonRole.AcceptRole)
            one = box.addButton(f'只有「{current}」', QMessageBox.ButtonRole.AcceptRole) if current in profiles else None
            box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() not in (every, one):
                return
            chosen = profiles if box.clickedButton() is every else {current: profiles[current]}
            target, _ = QFileDialog.getSaveFileName(dialog, '匯出 Google 試算表連線設定',
                                                    str(APP_DIR / 'Google試算表連線設定.json'), '連線設定 (*.json)')
            if not target:
                return
            write_profiles(target, chosen)
            status.setText(f'已匯出 {len(chosen)} 組連線：{target}')
            status.setStyleSheet('color:#2e7d32;')

        def import_profiles():
            """匯入團隊給的連線設定檔：同名的連線以檔案內容更新（換網址或金鑰時用），其餘新增。"""
            source, _ = QFileDialog.getOpenFileName(dialog, '匯入 Google 試算表連線設定', str(APP_DIR), '連線設定 (*.json)')
            if not source:
                return
            try:
                items = read_profiles(source)
            except GoogleSyncError as error:
                QMessageBox.warning(dialog, '匯入連線設定', str(error))
                return
            updated = [k for k in items if k in profiles and profiles[k] != items[k]]
            added = [k for k in items if k not in profiles]
            profiles.update(items)
            for name in added:
                name_box.addItem(name)
            name_box.setCurrentText(next(iter(items)))
            show(name_box.currentText())
            status.setText(f'已匯入：新增 {len(added)} 組、更新 {len(updated)} 組（按「儲存」後生效）'
                           + (f'；更新：{"、".join(updated)}' if updated else ''))
            status.setStyleSheet('color:#2e7d32;')
        export_btn, import_btn = QPushButton('匯出…'), QPushButton('匯入…')
        export_btn.setToolTip('把連線設定（網址與金鑰）存成檔案，給團隊成員匯入')
        import_btn.setToolTip('匯入團隊給的連線設定檔；同名的連線會更新網址與金鑰（換金鑰時用）')
        export_btn.clicked.connect(export_profiles)
        import_btn.clicked.connect(import_profiles)
        name_box.currentTextChanged.connect(show)
        new_btn.clicked.connect(add_new)
        delete_btn.clicked.connect(delete)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('儲存')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form = QGridLayout()
        form.addWidget(QLabel('連線名稱'), 0, 0)
        form.addWidget(name_box, 0, 1)
        names_row = QHBoxLayout()
        names_row.addWidget(new_btn)
        names_row.addWidget(delete_btn)
        names_row.addWidget(export_btn)
        names_row.addWidget(import_btn)
        form.addLayout(names_row, 0, 2)
        form.addWidget(QLabel('網頁應用程式網址'), 1, 0)
        form.addWidget(url_box, 1, 1)
        form.addWidget(QLabel('連線金鑰 Token'), 2, 0)
        form.addWidget(token_box, 2, 1)
        form.addWidget(test_btn, 2, 2)
        form.addWidget(QLabel('試算表網址（檢核）'), 3, 0)
        form.addWidget(sheet_url_box, 3, 1, 1, 2)
        layout = QVBoxLayout(dialog)
        layout.addLayout(form)
        layout.addWidget(status)
        layout.addWidget(buttons)
        dialog.resize(640, 240)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            name = name_box.currentText().strip() or 'Google 試算表'
            if url_box.text().strip():
                entry = {'url': url_box.text().strip(), 'token': token_box.text().strip()}
                if sheet_url_box.text().strip():
                    entry['sheet_url'] = sheet_url_box.text().strip()
                profiles[name] = entry
            self.remember_setting('google_profiles', profiles)
            self.remember_setting('google_active', name if name in profiles else next(iter(profiles), ''))
            self.use_google_profile(self.google_active())
            self.list_mode_google.setChecked(True)
            self.remember_setting('list_mode', 'google')
            self.refresh_list_status()
        else:
            self.remember_setting('google_profiles', self.google_profiles())   # 取消：不變（含舊版轉換）

    def open_bridge_list_target(self):
        """開啟目前設定的橋梁總表（本機 Excel 檔直接開啟；Google 試算表以瀏覽器開啟方便檢核）。"""
        if self.list_is_google():
            profiles = self.google_profiles()
            active = self.google_active()
            profile = dict(profiles.get(active) or {})
            sheet_url = str(profile.get('sheet_url') or '').strip()
            if not sheet_url:
                client = self.google_client()
                if client is None:
                    QMessageBox.information(self, '開啟總表', '尚未設定 Google 試算表連線，請先按「設定 Google 試算表連線…」。')
                    return
                try:
                    res = client.ping()
                    sheet_url = str(res.get('sheet_url') or '').strip()
                except GoogleSyncError:
                    sheet_url = ''
                if sheet_url and active:
                    profile['sheet_url'] = sheet_url
                    profiles[active] = profile
                    self.remember_setting('google_profiles', profiles)
            if not sheet_url:
                entered, ok = QInputDialog.getText(
                    self, '開啟 Google 試算表',
                    '目前尚未記錄試算表檢視網址（更新部署最新版 Code.gs 後會自動帶入）。\n'
                    '請貼上此 Google 試算表的瀏覽器網址（只需貼一次，程式會自動記住）：',
                )
                sheet_url = entered.strip() if ok else ''
                if not sheet_url:
                    return
                if active:
                    profile['sheet_url'] = sheet_url
                    profiles[active] = profile
                    self.remember_setting('google_profiles', profiles)
            QDesktopServices.openUrl(QUrl(sheet_url))
            theme.show_toast(self, '✓ 已在瀏覽器開啟 Google 試算表', kind='info')
            return
        path = self.list_path()
        if path is None or not path.is_file():
            QMessageBox.information(self, '開啟總表', '尚未選擇本機 Excel 總表檔（或檔案已移動），請先選擇總表檔。')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        theme.show_toast(self, f'✓ 已開啟總表：{path.name}', kind='info')

    def export_cloud_xlsx(self):
        client = self.google_client()
        if client is None:
            QMessageBox.information(self, '從雲端匯出 Excel', '請先按「設定雲端連線…」輸入 Google Apps Script 網址與金鑰。')
            return
        year = roc_year_of(f'{self.this_year()}-01-01')
        base = self.safe_name(self.google_active() or f'{year}年北雲林自檢橋梁總表')
        target, _ = QFileDialog.getSaveFileName(self, '匯出正式排版總表 Excel',
                                                str(APP_DIR / f'{base}-正式排版.xlsx'), 'Excel 檔 (*.xlsx)')
        if not target:
            return
        self.set_busy(True)
        try:
            summary = client.export_to_xlsx(target, year=year)
        except GoogleSyncError as error:
            self.log(f'雲端匯出失敗：{error}')
            QMessageBox.warning(self, '從雲端匯出 Excel', str(error))
            return
        finally:
            self.set_busy(False)
        self.log('雲端匯出正式排版 Excel：' + '；'.join(summary))
        QMessageBox.information(self, '從雲端匯出 Excel', f'已匯出正式排版總表：\n{target}\n\n' + '\n'.join(summary))

    def pick_list_file(self):
        start = str(self.list_path().parent if self.list_path() else APP_DIR)
        name, _ = QFileDialog.getOpenFileName(self, '選擇橋梁總表', start, 'Excel 檔 (*.xlsx)')
        if name:
            self.use_list_file(name)

    def use_list_file(self, name):
        self.remember_setting('list_path', str(name))
        self.log(f'橋梁總表：{name}')
        self.refresh_list_status()

    def missing_ids(self):
        """總表中沒有二代系統ID 的橋：[(工作表, 序號, 橋名)]；讀不到總表回傳 None。"""
        path = self.list_path()
        if path is None or not path.is_file():
            return None
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError:
            return None
        found = []
        for sheet in book.worksheets:
            for row, ident, name in list_template.bridge_rows(sheet):
                if not ident:
                    serial = sheet.cell(row, 1).value
                    found.append((sheet.title, '' if serial is None else str(serial), name or f'第 {row} 列'))
        return found

    def show_missing_ids(self):
        """列出缺二代系統ID 的橋（工作表、序號、橋名），並提示補齊方式。"""
        found = self.missing_ids()
        if found is None:
            QMessageBox.information(self, '缺 ID 的橋', '讀不到總表檔（請先選擇總表，或關閉開著的 Excel）。')
            return
        if not found:
            QMessageBox.information(self, '缺 ID 的橋', '總表中每座橋都已有二代系統ID。')
            return
        lines, sheet = [], None
        for title, serial, name in found:
            if title != sheet:
                lines.append(f'【{title}】')
                sheet = title
            lines.append(f'　序號 {serial or "—"}　{name}')
        dialog = QDialog(self)
        dialog.setWindowTitle('缺 ID 的橋')
        listing = QPlainTextEdit('\n'.join(lines))
        listing.setReadOnly(True)
        tip = QLabel(f'共 {len(found)} 座沒有二代系統ID。補齊方式：按「比對橋梁ID與基本資料」由程式依橋名查詢'
                     '（同名多座會跳出手動配對），或在總表「二代系統ID」欄手動填入後存檔關閉。')
        tip.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('關閉')
        start_ids = buttons.addButton('比對橋梁ID與基本資料', QDialogButtonBox.ButtonRole.ActionRole)
        start_ids.clicked.connect(lambda: (dialog.accept(), self.batch_basic_ids()))
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(tip)
        layout.addWidget(listing, 1)
        layout.addWidget(buttons)
        dialog.resize(460, 380)
        dialog.exec()

    def list_status_counts(self):
        """總表進度：(座數, 有 ID 座數, 前期已建檔（序號綠色）座數)；讀不到回傳 None。"""
        path = self.list_path()
        if path is None or not path.is_file():
            return None
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError:
            return None
        total = with_id = built = 0
        for sheet in book.worksheets:
            heads = {bridge_list.key(c.value): c.column for c in sheet[1] if c.value}
            for row, ident, name in list_template.bridge_rows(sheet):
                total += 1
                with_id += bool(ident)
                built += bridge_list.serial_done(sheet, row, heads)
        return total, with_id, built

    def refresh_list_status(self):
        """步驟按鈕顯示進度與防呆：沒有總表時建檔、同步按鈕停用；完成的步驟標「已完成」（再按會先確認）。"""
        if not hasattr(self, 'list_buttons'):
            return
        is_cloud = self.list_is_google()
        self.list_mode_google.blockSignals(True)
        self.list_mode_local.blockSignals(True)
        self.list_mode_google.setChecked(is_cloud)
        self.list_mode_local.setChecked(not is_cloud)
        self.list_mode_google.blockSignals(False)
        self.list_mode_local.blockSignals(False)
        if hasattr(self, 'list_source_buttons'):
            self.list_source_buttons['choose'].setVisible(not is_cloud)
            self.list_source_buttons['cloud_cfg'].setVisible(is_cloud)
            self.list_source_buttons['cloud_export'].setVisible(is_cloud)
            open_btn = self.list_source_buttons.get('open')
            if open_btn is not None:
                open_btn.setText('開啟試算表（檢核）' if is_cloud else '開啟 Excel（檢核）')
                open_btn.setEnabled(bool(self.google_client()) if is_cloud else bool(self.list_path() and self.list_path().is_file()))
            names = list(self.google_profiles())
            self.google_pick.blockSignals(True)
            self.google_pick.clear()
            self.google_pick.addItems(names)
            self.google_pick.setCurrentText(self.google_active())
            self.google_pick.blockSignals(False)
            self.google_pick.setVisible(is_cloud and len(names) > 1)
        current = self.current_header.get('橋梁名稱', '') if self.pairs else ''
        if is_cloud:
            client = self.google_client()
            ready = client is not None
            self.list_label.setText(f'Google 試算表：{self.google_active()}' if ready else '尚未設定 Google Apps Script 連線（請按「設定雲端連線…」）')
            self.list_status.setText('☁ 多人共用模式：直接更新 Google 試算表單格，不鎖檔、不破壞版型；需要交付檔案時按「從雲端匯出正式排版 Excel…」。'
                                     if ready else '⚠ 尚未設定雲端網址與金鑰')
            for key in ('ids', 'prior', 'many', 'missing', 'rebuild'):
                self.list_buttons[key].setEnabled(False)
            self.list_buttons['missing'].setVisible(False)
            self.list_buttons['sync'].setEnabled(ready and bool(current) and not self.busy)
            self.list_buttons['sync'].setText(f'同步到 Google 試算表（{current}）' if current else '同步到 Google 試算表（尚未開啟橋梁）')
            return
        path = self.list_path()
        self.list_label.setText(str(path) if path else '尚未選擇總表檔（步驟 1）')
        counts = self.list_status_counts() if not self.busy else None
        ready = counts is not None
        if path and not ready and not self.busy:
            self.list_status.setText('⚠ 總表檔讀不到（被移動、刪除或正在 Excel 中開啟），請關閉 Excel 或重新選擇')
        elif ready:
            total, with_id, built = counts
            self.list_status.setText(f'共 {total} 座｜已有二代系統ID {with_id} 座｜前期已建檔（序號綠色）{built} 座')
        else:
            self.list_status.setText('')
        if ready:
            total, with_id, built = counts
            self.list_buttons['ids'].setText('比對橋梁ID與基本資料' + ('（已完成）' if with_id >= total and total
                                                                     else f'（尚缺 ID {total - with_id} 座）'))
            self.list_buttons['prior'].setText('建立前期劣化資料' + ('（已完成）' if built >= total and total
                                                                   else f'（已建檔 {built}／{total}）'))
        missing = counts[0] - counts[1] if ready else 0
        self.list_buttons['missing'].setVisible(missing > 0)           # 有缺 ID 才顯示
        self.list_buttons['missing'].setText(f'缺 ID 的橋（{missing} 座）')
        for key in ('ids', 'prior', 'many', 'missing', 'rebuild'):
            self.list_buttons[key].setEnabled(ready and not self.busy)
        self.list_buttons['sync'].setEnabled(ready and bool(current) and not self.busy)
        self.list_buttons['sync'].setText(f'同步目前開啟的橋（{current}）' if current else '同步目前開啟的橋（尚未開啟橋梁）')

    def create_list_template(self):
        """步驟 1：建立空白標準總表（工作表名稱可輸入多個，例：西螺、莿桐、二崙）。"""
        if self.list_path() and self.list_path().is_file() and QMessageBox.question(
                self, '建立空白總表範本', f'目前已選擇總表：\n{self.list_path()}\n\n仍要建立新的空白範本嗎？（不會改動目前的總表）') \
                != QMessageBox.StandardButton.Yes:
            return
        names, ok = QInputDialog.getText(self, '建立空白總表範本', '工作表名稱（可多個，以、或逗號分隔，例：西螺、莿桐）：',
                                         text='橋梁總表')
        if not ok:
            return
        year = roc_year_of(f'{self.this_year()}-01-01')
        target, _ = QFileDialog.getSaveFileName(self, '儲存空白總表', str(APP_DIR / f'{year}年度橋梁總表.xlsx'), 'Excel 檔 (*.xlsx)')
        if not target:
            return
        sheets = split_names(names) or ['橋梁總表']
        list_template.new_template(target, year, sheets)
        self.use_list_file(target)
        QMessageBox.information(self, '建立空白總表範本', f'已建立：{target}\n\n請用 Excel 開啟，依序填「序號」「橋梁名稱」'
                                '（二代系統ID 知道就填），存檔並關閉後，到步驟 2 按「比對橋梁ID與基本資料」。')

    def import_prior_list(self):
        """步驟 1：導入前期總表 → 轉成程式格式另存新檔；可選本期檢測橋梁清單，標示新增與解除管養。"""
        start = str(self.list_path().parent if self.list_path() else APP_DIR)
        prior, _ = QFileDialog.getOpenFileName(self, '選擇前期總表（舊格式也可以）', start, 'Excel 檔 (*.xlsx)')
        if not prior:
            return
        current = ''
        if QMessageBox.question(self, '導入前期總表', '有沒有本期檢測橋梁清單（建立空白範本填好的檔案）？\n'
                                '有的話選「Yes」選擇清單：清單有、前期沒有的橋加在最後並註記「新增」，前期有、清單沒有的註記「解除管養」。\n'
                                '沒有就選「No」，直接沿用前期的橋。') == QMessageBox.StandardButton.Yes:
            current, _ = QFileDialog.getOpenFileName(self, '選擇本期檢測橋梁清單', str(Path(prior).parent), 'Excel 檔 (*.xlsx)')
        year = roc_year_of(f'{self.this_year()}-01-01')
        target, _ = QFileDialog.getSaveFileName(self, '另存為程式格式的總表', str(Path(prior).with_name(f'{year}年度橋梁總表.xlsx')),
                                                'Excel 檔 (*.xlsx)')
        if not target:
            return
        if Path(target).resolve() == Path(prior).resolve():
            QMessageBox.information(self, '導入前期總表', '請另存成新檔，不要覆蓋前期總表。')
            return
        try:
            report = list_template.import_prior(prior, target, year, current or None)
        except Exception as error:  # 格式看不懂、檔案開著
            QMessageBox.warning(self, '導入前期總表', f'導入失敗：{error}')
            return
        for line in report:
            self.log(f'導入前期總表：{line}')
        self.use_list_file(target)
        added = sum('新增' in line for line in report)
        removed = sum('解除管養' in line for line in report)
        QMessageBox.information(self, '導入前期總表', f'已轉成程式格式：{target}\n'
                                + '\n'.join(line for line in report if '導入' in line)
                                + (f'\n新增 {added} 座、解除管養 {removed} 座（序號已註記）' if current else '')
                                + '\n\n下一步：步驟 2「建立前期劣化資料」。')

    def batch_basic_ids(self, sheet_name=None, ask=True, restart=False):
        """步驟 2：比對橋梁ID與基本資料（只讀基本資料）。沒有 ID 的依橋名查詢寫回 ID；同名多座或查無的最後手動配對。"""
        path = self.list_ready(ask)
        if path is None:
            return {}
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError as error:
            if ask:
                QMessageBox.warning(self, '橋梁總表', str(error))
            return {}
        if sheet_name is None:
            names = ['（全部工作表）'] + [n for n in book.sheetnames if n != list_template.GUIDE_SHEET]
            sheet_name, ok = QInputDialog.getItem(self, '比對橋梁ID與基本資料', '處理哪個工作表：', names, 0, False)
            if not ok:
                return {}
        sheets = ([n for n in book.sheetnames if n != list_template.GUIDE_SHEET]
                  if sheet_name in ('（全部工作表）', '') else [sheet_name])
        rows = [(sheet, ident, name) for sheet in sheets for _, ident, name in list_template.bridge_rows(book[sheet])]
        missing = [r for r in rows if not r[1]]
        if ask:
            box = QMessageBox(self)
            box.setWindowTitle('比對橋梁ID與基本資料')
            if missing:
                box.setText(f'共 {len(rows)} 座，沒有二代系統ID {len(missing)} 座。\n依橋名查詢並寫回 ID、核對基本資料（唯讀）；'
                            '同名多座或查無的，最後跳出手動配對。期間請勿開啟總表檔。')
                go = box.addButton(f'只處理沒有 ID 的（{len(missing)} 座）', QMessageBox.ButtonRole.AcceptRole)
            else:
                box.setText(f'共 {len(rows)} 座都已有二代系統ID（此步驟已完成）。\n要重新核對全部橋梁的基本資料嗎？')
                go = None
            again = box.addButton(f'全部重新核對（{len(rows)} 座）', QMessageBox.ButtonRole.DestructiveRole)
            box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() not in (go, again) or box.clickedButton() is None:
                return {}
            restart = box.clickedButton() is again
        jobs = [(ident, name) for _, ident, name in rows if restart or not ident]
        only = sheets[0] if len(sheets) == 1 else None
        results = self.run_list_batch(jobs, '比對橋梁ID與基本資料', ask, path, book, only, basic=True) if jobs else {}
        self.refresh_list_status()
        return results

    def list_ready(self, ask):
        path = self.list_path()
        if path is None or not path.is_file():
            if ask:
                QMessageBox.information(self, '橋梁總表', '請先在「⑥ 同步到橋梁總表」選擇總表檔。')
            return None
        if self.busy:
            if ask:
                QMessageBox.information(self, '橋梁總表', '程式正在處理其他工作，完成後再同步。')
            return None
        return path

    def history_records(self, inventory):
        return parse_history(self.fetcher.get(history_url(inventory)))

    def repair_sources(self, inventory, bridge, history, before_year):
        """歷年維修紀錄（唯讀）＋前期以前維修那次檢測的缺失（找原本位置；已建檔的沿用）。"""
        try:
            repairs = parse_repairs(self.fetcher.get(repair_url(inventory)))
        except (FetchError, PermissionError) as error:          # 讀不到維修紀錄不影響其他欄位
            self.log(f'橋梁總表：讀取歷年維修紀錄失敗（{error}），過去維修紀錄不更新')
            return None, {}
        triggers = {}
        for record in repairs:
            if record.year is None or not before_year or record.year >= before_year or record.inspect_date in triggers:
                continue
            found = next((r for r in history if r.date == record.inspect_date and r.edit_url), None)
            if found is None:
                continue
            try:
                scan, message = self.cached_scan(found, bridge)
            except (FetchError, PermissionError, ValueError) as error:
                self.log(f'橋梁總表：{record.year}年維修前的檢測 {found.date} 讀取失敗：{error}')
                continue
            self.log(f'橋梁總表：{record.year}年維修前的檢測 {found.date}：{message}')
            triggers[record.inspect_date] = defects_from_scan(scan, '維修前')
        return repairs, triggers

    def list_header(self, head):
        """總表用的本期表頭：橋下有無堆放雜物、是否疑似鹽害橋梁網站還沒填時，用 ③ 畫面上的值（預設帶前期），再沒有用前期。"""
        head = dict(head)
        shown = self.basic_values() if hasattr(self, 'basic_inputs') else {}
        for key in ('橋下有無堆放雜物', '是否疑似鹽害橋梁'):
            if not str(head.get(key, '') or '').strip():
                head[key] = shown.get(key) or self.prior_header.get(key, '')
        return head

    def photos_uploaded(self, inventory, basic, date, agency=''):
        """網站照片簿（唯讀）是否已有本年度六張基本照片：任一版本（跨水橋／陸橋／雲林縣）的六個標題都在就算；
        讀不到回傳 None（總表不填）。"""
        year = str(date or '')[:4] or self.this_year()
        try:
            photos = parse_photo_list(self.fetcher.get(photo_list_url(inventory)))
        except (FetchError, PermissionError, ValueError):
            return None
        return six_uploaded(photos, year)

    def photos_done(self, name):
        bridge = self.photo_bridge or {}
        slots = self.photo_panel.plan.slots if bridge.get('name') == name else []
        return bool(slots) and all(s.status.startswith(('已上傳', '網站已有')) for s in slots)

    def session_pending(self):
        """還沒完成的步驟（橋名上綠色的條件是 ①②③ 都完成）；全部完成回傳空清單。"""
        if not self.pairs:
            return ['尚未開啟橋梁']
        pending = []
        skipped = getattr(self.review, 'skipped', {}) or {}
        todo = 0 if 'fix' in skipped else sum(1 for p in self.pairs if self.needs_attention(p))
        if todo:
            pending.append(f'① 還有 {todo} 筆待處理或未確認')
        counts = {}
        for item in ([] if 'fix' in skipped else self.fill_items):     # 人工認可已完成：①② 不再檢查
            counts[item.status] = counts.get(item.status, 0) + 1
        for status, text in ((READY, '可送出未送出'), (FILL_PENDING, '送出待確認'), (FAILED, '送出失敗'), (REVIEW, '需確認')):
            if counts.get(status):
                pending.append(f'② 還有 {counts[status]} 筆{text}')
        written = bool(self.fill_log) and self.fill_log.get(OPINION_KEY).get('status') == DONE
        if not written and 'opinion' not in skipped and not str(self.current_header.get('檢測員意見', '') or '').strip():
            pending.append('③ 檢測員意見尚未寫入網站')                # 網站已有意見（手動寫入）也算完成
        return pending

    def skip_button(self, step):
        button = QPushButton(SKIP_TEXT[step][0])
        button.setMinimumWidth(40)
        button.setToolTip('不需要再修改、送出：直接認可這些步驟已完成（例：其他人已在網站處理完成），'
                          '之後可直接比對資料輸出、同步橋梁總表；再按一次取消認可' if step == 'fix' else
                          '檢測員意見已由其他人寫好（或不需由本程式寫入）：直接認可 ③ 已完成；再按一次取消認可')
        button.clicked.connect(lambda: self.skip_step(step))
        return button

    def _confirm_skip_fix_dialog(self, issues):
        """按下「認可已完成（跳過①②）」時的輔助檢核視窗：列出本期漏填／空白欄位，並說明後續模糊比對與不自動同步規則。"""
        total_cur = sum(1 for p in self.pairs if p.current is not None)
        dlg = QDialog(self)
        dlg.setWindowTitle('認可已完成（跳過①②）— 本期漏填／空白輔助檢核')
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        banner = QFrame()
        banner.setObjectName('WarnBanner' if issues else 'NextBanner')
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(12, 8, 12, 8)
        if issues:
            b_lbl = QLabel(
                f'<b>⚠ 輔助檢核發現 {len(issues)}／{total_cur} 筆本期缺失有漏填或空白欄位</b><br>'
                '<span style="color:#6b4400;">雙擊下方任一列可直接關閉視窗並跳回該筆檢查補填；若確認無須修改仍可直接認可繼續。</span>'
            )
            b_lbl.setStyleSheet('color:#8a4500; border:none;')
        else:
            b_lbl = QLabel(
                f'<b>✓ 已檢核本期全部 {total_cur} 筆缺失：所有必填欄位（DERU、類型、位置、工法、數量、單位、單價、備註）皆完整無漏填</b>'
            )
            b_lbl.setStyleSheet('color:#1b5e20; border:none;')
        b_lbl.setWordWrap(True)
        b_lay.addWidget(b_lbl)
        layout.addWidget(banner)

        jumped = {'pair': None}
        if issues:
            tbl = QTableWidget(len(issues), 4)
            tbl.setHorizontalHeaderLabels(('構件', '編號', '漏填／空白項目', '目前備註'))
            tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
            tbl.setAlternatingRowColors(True)
            tbl.verticalHeader().setVisible(False)
            tbl.verticalHeader().setDefaultSectionSize(28)
            hh = tbl.horizontalHeader()
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
            bold_font = QFont()
            bold_font.setBold(True)
            for r, issue in enumerate(issues):
                it0 = QTableWidgetItem(issue.component or '—')
                it1 = QTableWidgetItem(issue.code or '—')
                it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it2 = QTableWidgetItem('、'.join(issue.missing))
                it2.setFont(bold_font)
                it2.setForeground(QColor('#b91c1c'))
                it3 = QTableWidgetItem(issue.remark or '（空白）')
                if not issue.remark:
                    it3.setForeground(QColor('#94a3b8'))
                tbl.setItem(r, 0, it0)
                tbl.setItem(r, 1, it1)
                tbl.setItem(r, 2, it2)
                tbl.setItem(r, 3, it3)

            def jump_to(row, _col):
                if 0 <= row < len(issues):
                    jumped['pair'] = issues[row].pair
                    dlg.reject()

            tbl.cellDoubleClicked.connect(jump_to)
            layout.addWidget(tbl, 1)

        info = QFrame()
        info.setObjectName('BasicBar')
        i_lay = QVBoxLayout(info)
        i_lay.setContentsMargins(12, 8, 12, 8)
        i_lbl = QLabel(
            '<b>認可後作業模式說明：</b><br>'
            '1. <b>不修改網站缺失</b>：③ 填寫意見將直接依照網站目前已填好的資料產生，方便快速完成意見與下橋路徑。<br>'
            '2. <b>⑤ 匯出改採「最大化模糊比對」</b>：針對可判讀資料盡量自動配對，照常產出前後期總表、U值變化、新增劣化、未建（漏建）劣化供自行核對。<br>'
            '3. <b>不自動同步橋梁總表</b>：為避免未經人工核對的模糊比對結果直接覆寫總表，輸出比對 Excel 後<b>不會</b>自動同步總表（下橋路徑仍可於 ⑤ 單獨寫入）。'
        )
        i_lbl.setWordWrap(True)
        i_lbl.setStyleSheet('color:#334155; font-size:9pt;')
        i_lay.addWidget(i_lbl)
        layout.addWidget(info)

        cancel_btn = QPushButton('返回檢查' if issues else '取消')
        ok_btn = QPushButton('仍直接認可已完成（跳過①②）' if issues else '確認認可已完成（跳過①②）')
        theme.primary(ok_btn)
        cancel_btn.clicked.connect(dlg.reject)
        ok_btn.clicked.connect(dlg.accept)
        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)
        dlg.resize(740, 480 if issues else 260)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        return accepted, jumped['pair']

    def skip_step(self, step, ask=True):
        """認可已完成／取消認可：記在審查紀錄（重新開啟仍有效）；橋名完成判斷、分頁 ✓ 都以此為準。
        認可 ①② 時先執行本期漏填／空白輔助檢核；認可後 ③ 依網站實際填寫資料產生意見，⑤ 採最大化模糊比對輸出且不自動同步總表。"""
        if not self.pairs:
            return False
        skipped = self.review.skipped
        label = '①核對與修改、②送出資料' if step == 'fix' else '③檢測員意見'
        if step in skipped:
            if ask and QMessageBox.question(self, '取消認可', f'取消「{label}」的人工認可，恢復依實際進度判斷？') \
                    != QMessageBox.StandardButton.Yes:
                return True
            skipped.pop(step)
            if step == 'fix' and not self.review.opinion.get('items'):
                self.opinion_items = []
            self.log(f'取消認可：{label}')
        else:
            if step == 'fix' and ask:
                issues = audit_current_defects(self.pairs, self.review)
                ok, jump_pair = self._confirm_skip_fix_dialog(issues)
                if jump_pair is not None:
                    self.set_overall_filter('全部')
                    self.tabs.setCurrentWidget(self.check_page)
                    for idx, p in enumerate(self.visible):
                        if p.key == jump_pair.key:
                            self.open_card(idx)
                            break
                    return False
                if not ok:
                    return False
                if issues:
                    self.log(f'認可前輔助檢核：發現 {len(issues)} 筆缺失有漏填／空白（使用者仍選擇直接認可）')
                else:
                    self.log('認可前輔助檢核：本期所有缺失必填欄位皆完整無漏填')
            elif ask and QMessageBox.question(
                    self, '認可已完成', f'直接認可「{label}」已完成，不再修改、送出？\n'
                    '（程式不會修改網站；適用於其他人已處理完成的橋）') \
                    != QMessageBox.StandardButton.Yes:
                return False
            skipped[step] = datetime.now().isoformat(timespec='seconds')
            if step == 'fix' and not self.review.opinion.get('items'):
                self.opinion_items = []
            self.log(f'人工認可已完成：{label}（跳過流程；匯出將採最大化模糊比對且不自動同步總表）'
                     if step == 'fix' else f'人工認可已完成：{label}（跳過流程）')
            if step == 'fix' and ask:
                theme.show_toast(self, '✓ 已認可 ①②（意見依網站現值，匯出採模糊比對且不自動同步總表）', kind='info', ms=3600)
        self.review.save(self.review_file)
        self.update_step_badges()
        self.refresh_list_status()
        return step in skipped

    def refresh_skip_buttons(self):
        skipped = getattr(self.review, 'skipped', {}) or {}
        for key, step in (('skip_fix', 'fix'), ('skip_fix2', 'fix'), ('skip_opinion', 'opinion')):
            button = self.buttons.get(key)
            if button is not None:
                button.setText(SKIP_TEXT[step][1 if step in skipped else 0])
                button.setEnabled(bool(self.pairs) and not self.busy)

    def session_done(self):
        """①②③ 都完成：沒有待處理／未確認、填寫清單沒有未送出或待確認、網站已有檢測員意見。"""
        return not self.session_pending()

    def sync_bridge_list(self, ask=True):
        """把目前開啟的橋同步到清單（本期已建立；支援本機 Excel 與 Google 試算表）。"""
        is_cloud = self.list_is_google()
        client = self.google_client() if is_cloud else None
        path = None if is_cloud else self.list_ready(ask)
        if is_cloud and client is None:
            if ask:
                QMessageBox.information(self, 'Google 試算表', '尚未設定 Google Apps Script 網址與金鑰，請先按「設定雲端連線…」。')
            return False
        if (not is_cloud and path is None) or not self.pairs:
            return False
        head, name = self.current_header, self.current_header.get('橋梁名稱', '')
        self.set_busy(True)
        try:
            # Google 總表：前期與基本資料已在導入的 Excel 中建好，只寫本期（不重讀歷史、維修紀錄與基本資料，2026-11-28）
            history = [] if is_cloud else self.history_records(self.inventory)
            prior_year, now_year = roc_year_of(self.prior_header.get('檢測日期')), roc_year_of(head.get('檢測日期'))
            entries = {e.key: e for e in entries_from(self.pairs, self.review, self.planned_values)}
            # 前期觀測劣化以前期為主：前期有、本期仍存在的缺失，用前期的敘述（套 Excel 規則修正）、前期 U、前期年份
            still = [p.prior for p in self.pairs if p.prior is not None and p.current is not None]
            prior_items = bridge_list.prior_items(still, prior_year, self.rules)
            new_items, repaired_now = [], []
            for pair in self.pairs:
                entry = entries.get(pair.key) if pair.current is not None else None
                if pair.prior is None and entry is not None:
                    new_items.append((entry, now_year))
                elif pair.current is None and pair.prior is not None and (pair.kind == KIND_REPAIRED or pair.prior.repaired):
                    line = bridge_list.member_lines([bridge_list.corrected(pair.prior, self.rules)])[0]
                    repaired_now.append((now_year, f'{line}（{now_year}年{repaired_note(pair.prior)}）'))
            current_scan = self.read_scan(head.get('檢測日期', ''), name, '檢測')
            if is_cloud:
                repairs, triggers, basic = None, {}, {}
            else:
                repairs, triggers = self.repair_sources(self.inventory, name, history, prior_year)
                basic = parse_basic_data(self.fetcher.get(basic_urls(self.inventory)['basic'])).values
            later = [(prior_year, p.prior) for p in self.pairs if p.prior is not None] + \
                    [(now_year, p.current) for p in self.pairs if p.current is not None]
            head = self.list_header(head)
            photos = True if self.photos_done(name) else self.photos_uploaded(self.inventory, basic, head.get('檢測日期', ''),
                                                                    head.get('管理機關', ''))
            sources = bridge_list.Sources(
                self.inventory, head, basic, prior_items, new_items, list(entries.values()), repairs, repaired_now,
                later, prior_year, triggers, bridge_list.heights_value(self.prior_header.get('檢測員意見')),
                bridge_list.heights_value(head.get('檢測員意見')), bridge_list.railing_height(current_scan),
                photos, self.session_done())
            sources.access_path, sources.access_aux = self.access_texts()
            sources.special_note = self.access_note.text().strip() if hasattr(self, 'access_note') else ''
            sources.custom_values = self.export_custom_values_map() if hasattr(self, 'export_custom_values_map') else {}
            sources.current_only = is_cloud
            sources.deck = '' if is_cloud else self.read_deck(self.inventory, name)
            report = client.sync_bridge(sources) if is_cloud else bridge_list.write(path, sources, APP_DIR / 'backup')
            pending = self.session_pending()
            report.insert(1, '①②③ 都已完成：填入「系統填寫完成」日期，橋名改為綠色' if not pending else
                          '橋名尚未改綠色（①②③ 都完成才會）：' + '；'.join(pending))
        except (FetchError, PermissionError, ValueError, bridge_list.ListError, Stopped) as error:
            self.log(f'橋梁總表同步失敗：{error}')
            if ask:
                QMessageBox.warning(self, '橋梁總表', str(error))
            return False
        finally:
            self.set_busy(False)
        self.show_list_report(report, ask)
        return True

    def sync_prior_only(self):
        """尚無本期的橋：整理「前期觀測劣化」（前期全部缺失）與過去維修紀錄（不動本期新增欄）。"""
        path = self.list_ready(True)
        if path is None:
            return
        name, ok = QInputDialog.getText(self, '只整理前期', '橋名（尚無本期紀錄也可以）：', text=self.bridge_name.text())
        if not ok or not name.strip():
            return
        self.set_busy(True)
        try:
            bridge = self.find_bridge(name.strip())
            if bridge is None:
                return
            report = self.write_prior_only(path, bridge.inventory_id, bridge.name)
        except (FetchError, PermissionError, ValueError, bridge_list.ListError, Stopped) as error:
            self.log(f'橋梁總表同步失敗：{error}')
            QMessageBox.warning(self, '橋梁總表', str(error))
            return
        finally:
            self.set_busy(False)
        self.show_list_report(report, True)

    def prior_only_sources(self, inventory, name):
        """一座橋只整理前期（尚無本期）的資料：前期掃描（已建檔沿用）、維修紀錄、基本資料。錯誤直接丟出。
        有更早的維修紀錄才往前掃描維修前那次檢測；沒有維修紀錄只讀前期。"""
        history = self.history_records(inventory)
        latest = history[0] if history else None
        prior_record = (previous_inspection(history, latest.inspect_id, latest.date)
                        if latest and latest.date.startswith(self.this_year()) else latest)
        if prior_record is None:
            return self.new_bridge_sources(inventory, name, latest)
        name = name or prior_record.bridge
        prior_scan, message = self.cached_scan(prior_record, name)
        self.log(f'橋梁總表：{name} 前期 {prior_record.date}：{message}')
        prior_year = roc_year_of(prior_record.date)
        prior_defects = defects_from_scan(prior_scan, '前期')
        items = bridge_list.prior_items(prior_defects, prior_year, self.rules)
        repairs, triggers = self.repair_sources(inventory, name, history, prior_year)
        header = dict(prior_scan.get('header', {}))
        basic = self.fetch_basic_values(inventory, name, header.get('管理機關', ''))
        sources = bridge_list.Sources(
            str(inventory), header, basic, items, None, [], repairs, [],
            [(prior_year, d) for d in prior_defects], prior_year, triggers,
            bridge_list.heights_value(header.get('檢測員意見')), '', bridge_list.railing_height(prior_scan))
        self.add_report_data(sources, name, prior_year)
        sources.photos_done = self.photos_uploaded(inventory, basic, f'{self.this_year()}-01-01', header.get('管理機關', ''))
        sources.deck = self.read_deck(inventory, name)
        return sources

    def new_bridge_sources(self, inventory, name, latest):
        """沒有前期檢測紀錄（新建橋梁）：前期觀測劣化寫「本橋為新建橋梁，未有前期資料」，基本資料照常核對
        （2026-11-25 使用者需求；之前當作失敗、序號標黃）。latest：本年度紀錄（有的話）。"""
        basic = self.fetch_basic_values(inventory, name, latest.agency if latest else '')
        header = {'橋梁名稱': name or (latest.bridge if latest else ''), '橋梁編號': latest.code if latest else '',
                  '管理機關': latest.agency if latest else ''}
        sources = bridge_list.Sources(str(inventory), header, basic, new_bridge=True)
        self.log(f"橋梁總表：{header['橋梁名稱']} 沒有前期檢測紀錄，前期觀測劣化寫「{bridge_list.NEW_BRIDGE_TEXT}」")
        self.add_report_data(sources, header['橋梁名稱'], None)
        sources.photos_done = self.photos_uploaded(inventory, basic, f'{self.this_year()}-01-01', header['管理機關'])
        sources.deck = self.read_deck(inventory, header['橋梁名稱'])
        return sources

    def add_report_data(self, sources, name, prior_year):
        """判讀結果資料夾有這座橋本年度的比對 Excel（自己或其他人用 ⑤ 輸出的）：一併寫入本期資料——
        前期觀測劣化改為前期有、本期仍存在的，加上本期新增、已維修、本期淨高（2026-11-24 使用者需求）。"""
        report = next((r for r in map(bridge_list.read_report, bridge_list.report_files(self.output_dir, name))
                       if r is not None and r.current_date.startswith(self.this_year())), None)
        if report is None:
            return False
        now_year = roc_year_of(report.current_date)
        rules = self.rules
        sources.prior_items = bridge_list.prior_items(report.prior_still, prior_year, rules)
        sources.new_items = [(bridge_list.corrected(d, rules), now_year) for d in report.new]
        sources.current_entries = [bridge_list.corrected(d, rules) for d in report.current]
        sources.repaired_now = [(now_year, bridge_list.member_lines([bridge_list.corrected(d, rules)])[0] +
                                 f'（{now_year}年{repaired_note(d)}）') for d in report.repaired]
        sources.later_defects += [(now_year, d) for d in report.current]
        sources.current_height = report.height
        sources.access_path, sources.access_aux = report.access_path, report.access_aux
        sources.header = dict(sources.header, 檢測日期=report.current_date)
        self.log(f'橋梁總表：{name} 使用判讀結果的比對資料 {report.path.name}（本期 {report.current_date}）寫入本期資料')
        return True

    def list_sources(self, inventory, name, basic=False):
        return self.basic_only_sources(inventory, name) if basic else self.prior_only_sources(inventory, name)

    def basic_only_sources(self, inventory, name):
        """只比對 ID 與基本資料：讀基本資料頁（一頁，唯讀），核對系統資料欄位。"""
        basic = self.fetch_basic_values(inventory, name)
        sources = bridge_list.Sources(str(inventory), {'橋梁名稱': basic.get('bridge_name', '') or name}, basic,
                                      only_basic=True)
        sources.deck = self.read_deck(inventory, name)
        return sources

    def read_deck(self, inventory, name=''):
        """橋面板厚（橋梁總表，2026-11-28）：構件 → 橋孔資料表 → 各孔橋面板明細（只讀）。讀不到回傳空白，不影響其他欄位。"""
        if not inventory:
            return ''
        try:
            found = deck_thickness(inventory, self.fetcher.get, self.fetcher.call)
        except Stopped:
            raise
        except Exception as error:                     # 讀不到橋面板厚不影響其他欄位
            self.log(f'橋梁總表：{name or inventory} 橋面板厚讀取失敗：{error}')
            return ''
        for problem in found['problems']:
            self.log(f'橋梁總表：{name or inventory} 橋面板厚：{problem}')
        values = set(found['spans'].values())
        if len(values) > 1:
            self.log(f"橋梁總表：{name or inventory} 各孔橋面板厚不同（" +
                     '、'.join(f'{k}={v}' for k, v in found['spans'].items()) + f"），總表填最多孔的 {found['value']} m")
        elif not found['value']:
            self.log(f'橋梁總表：{name or inventory} 網站橋面板明細沒有厚度，橋面板厚不填')
        return found['value']

    def write_prior_only(self, path, inventory, name):
        return bridge_list.write(path, self.prior_only_sources(inventory, name), APP_DIR / 'backup')

    def list_rows(self, book, sheet_name):
        """總表某工作表的橋：[(二代系統ID, 橋名, 已整理)]（沒有 ID 的用橋名查詢；已整理＝序號綠色）。"""
        sheet = book[sheet_name]
        heads = {bridge_list.key(c.value): c.column for c in sheet[1] if c.value}
        id_col, name_col = heads.get(bridge_list.key('二代系統ID')), heads.get(bridge_list.key('橋梁名稱'))
        rows = []
        for row in range(2, sheet.max_row + 1):
            name = str(sheet.cell(row, name_col).value or '').strip() if name_col else ''
            value = sheet.cell(row, id_col).value if id_col else None
            ident = str(int(value)) if isinstance(value, (int, float)) else str(value or '').strip()
            if name or ident:
                rows.append((ident, name, bridge_list.serial_done(sheet, row, heads)))
        return rows

    def batch_prior_only(self, sheet_name=None, ask=True, restart=False):
        """批次整理前期：總表某工作表的每座橋只整理前期。序號已是綠色（整理過）的跳過，可中斷後接續。"""
        path = self.list_ready(ask)
        if path is None:
            return {}
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError as error:
            if ask:
                QMessageBox.warning(self, '橋梁總表', str(error))
            return {}
        if sheet_name is None:
            sheet_name, ok = QInputDialog.getItem(self, '建立前期劣化資料', '處理哪個工作表：',
                                                  ['（全部工作表）'] + [n for n in book.sheetnames
                                                                     if n != list_template.GUIDE_SHEET], 0, False)
            if not ok:
                return {}
        every = sheet_name == '（全部工作表）'
        names = [n for n in book.sheetnames if n != list_template.GUIDE_SHEET] if every else [sheet_name]
        rows = [r for name in names for r in self.list_rows(book, name)]
        done = sum(1 for *_, finished in rows if finished)
        if ask:
            box = QMessageBox(self)
            box.setWindowTitle('建立前期劣化資料')
            box.setText(f'「{sheet_name}」共 {len(rows)} 座橋，序號綠色（已整理）{done} 座。\n'
                        '逐座讀取前期、維修紀錄與基本資料（唯讀）後寫入總表，每 10 座存檔一次；'
                        '完成的序號標綠色、未完成標黃色，中斷後再按一次會從未完成的接續。\n'
                        '第一次每座約 1～2 分鐘，已建檔的會沿用。期間請勿開啟總表檔。')
            if done >= len(rows):                       # 防呆：已全部建檔
                box.setText(f'「{sheet_name}」{len(rows)} 座的前期劣化資料都已建檔（序號綠色，此步驟已完成）。\n'
                            '要全部重新建檔嗎？（會重新整理前期觀測劣化、維修紀錄並核對基本資料）')
                go = None
            else:
                go = box.addButton(f'接續（{len(rows) - done} 座）', QMessageBox.ButtonRole.AcceptRole)
            again = box.addButton(f'全部重新（{len(rows)} 座）', QMessageBox.ButtonRole.DestructiveRole)
            box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is None or box.clickedButton() not in (go, again):
                return {}
            restart = box.clickedButton() is again
        jobs = [(ident, name) for ident, name, finished in rows if restart or not finished]
        results = self.run_list_batch(jobs, f'建立前期劣化資料（{sheet_name}）', ask, path, book, None if every else sheet_name)
        self.refresh_list_status()
        return results

    def rebuild_prior(self, inventory=None, ask=True):
        """重新建立單座橋的前期劣化資料（2026-11-25 使用者需求，例：二代系統ID 填錯更正後）：
        輸入（更正後的）二代系統ID → 總表找到該列 → 清掉程式整理的資料、舊的前期掃描檔移到 backup →
        重新讀取基本資料與前期資料並建檔。回傳 {橋名: 結果}。"""
        path = self.list_ready(ask)
        if path is None or self.busy:
            return {}
        if inventory is None:
            inventory, ok = QInputDialog.getText(
                self, '重新建立前期劣化資料',
                '輸入要重新建立的橋的二代系統ID（請先在總表把錯的 ID 改成正確的，存檔並關閉 Excel）：')
            if not ok:
                return {}
        inventory = str(inventory).strip()
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError as error:
            if ask:
                QMessageBox.warning(self, '重新建立前期劣化資料', str(error))
            return {}
        sheet, row, name = bridge_list.clear_row(book, inventory)
        if sheet is None:
            message = f'總表中找不到二代系統ID「{inventory}」，請先在總表填入正確的 ID 後存檔關閉，再重新操作。'
            self.log(f'重新建立前期劣化資料：{message}')
            if ask:
                QMessageBox.information(self, '重新建立前期劣化資料', message)
            return {}
        if ask and QMessageBox.question(
                self, '重新建立前期劣化資料',
                f'找到：{sheet.title} 第 {row} 列「{name}」（ID {inventory}）。\n\n'
                '會清掉這一列程式整理的資料（前期／本期劣化、維修紀錄、淨高、基本資料核對等；ID、橋名、下橋路徑與輔助設備保留），'
                '舊的前期掃描檔移到 backup，重新讀取基本資料與前期資料後建檔。要繼續嗎？') != QMessageBox.StandardButton.Yes:
            return {}
        moved = self.retire_prior_files(name)
        self.log(f'重新建立前期劣化資料：{sheet.title} {name}（ID {inventory}）已清除舊資料'
                 + (f'，舊前期掃描檔 {moved} 個移到 backup' if moved else ''))
        results = self.run_list_batch([(inventory, name)], f'重新建立前期劣化資料（{name}）', ask, path, book, sheet.title)
        self.refresh_list_status()
        return results

    def organize_store(self, ask=True, catalog=None):
        """依總表歸類前期與基本資料（2026-11-28 使用者需求：舊版的前期掃描檔沒有依縣市政府、工作表歸類）。
        讀總表（本機 Excel 或 Google 試算表）每座橋的工作表、橋名、ID，把 temp\\scan 與 scan 中位置不對的檔案搬到
        scan\\縣市政府\\pre-brigdedata（前期）、pre-brigdeFEdata（基本資料）\\工作表。catalog：測試用。回傳 (搬移數, 說明)。"""
        from ..core import store_organize
        if self.busy:
            return 0, []
        if catalog is None:
            use_cloud = self.list_is_google()
            client = self.google_client() if use_cloud else None
            path = None if use_cloud else self.list_path()
            if (use_cloud and client is None) or (not use_cloud and not (path and Path(path).is_file())):
                if ask:
                    QMessageBox.information(self, '依總表歸類', '請先到「⑥ 同步到橋梁總表」選擇總表檔（或設定 Google 試算表）。')
                return 0, []
            try:
                catalog = load_list_bridges(local_path=None if use_cloud else path, google_client=client)
            except Exception as error:
                if ask:
                    QMessageBox.warning(self, '依總表歸類', f'無法讀取橋梁總表：{error}')
                return 0, []
        moves, notes = store_organize.plan(
            catalog.get('bridges') or [], self.store_dir, self.scan_dir, self.login_agency, review_dir=self.review_dir
        )
        if not moves:
            text = '前期、基本資料與本期暫存檔都已依總表縣市／鄉鎮市歸類，不需搬移。' + ('\n\n' + '\n'.join(notes[:15]) if notes else '')
            if ask:
                QMessageBox.information(self, '依總表歸類', text)
            self.log('依總表歸類：' + text.replace('\n', ' '))
            return 0, notes

        def _rel_label(target_path):
            for base in (self.store_dir.parent, self.store_dir, self.temp_dir):
                try:
                    return str(target_path.parent.relative_to(base))
                except ValueError:
                    continue
            return str(target_path.parent)

        sample = '\n'.join(f'・{s.name} → {_rel_label(t)}' for s, t in moves[:12])
        if ask and QMessageBox.question(
                self, '依總表歸類',
                f'找到 {len(moves)} 個檔案要依縣市政府／表中鄉鎮市（帶數字）歸類至 scan\\ 與 temp\\：\n'
                f'{sample}' + ('\n…' if len(moves) > 12 else '') + '\n\n要搬移嗎？（只搬移檔案，內容不變）') \
                != QMessageBox.StandardButton.Yes:
            return 0, notes
        moved, more = store_organize.apply(moves)
        notes += more
        summary = f'依總表歸類：已搬移 {moved}／{len(moves)} 個檔案' + (f'；{len(notes)} 個未搬移' if notes else '')
        self.log(summary + ('：' + '；'.join(notes) if notes else ''))
        if ask:
            QMessageBox.information(self, '依總表歸類', summary + ('\n\n' + '\n'.join(notes[:15]) if notes else ''))
        return moved, notes

    def retire_prior_files(self, bridge):
        """這座橋的前期掃描檔（存放資料夾與舊位置）移到 backup，讓重新建檔時重新掃描。回傳移動的檔數。"""
        files = self.prior_files(bridge) if bridge else []
        if not files:
            return 0
        target = self.store_dir.parent / 'backup' / f'前期重建-{datetime.now():%Y%m%d-%H%M%S}'
        target.mkdir(parents=True, exist_ok=True)
        moved = 0
        for path in files:
            try:
                shutil.move(str(path), str(target / path.name))
                moved += 1
            except OSError as error:
                self.log(f'舊前期掃描檔無法移動：{path.name}：{error}')
        return moved

    def run_list_batch(self, jobs, title, ask, path, book=None, only=None, basic=False):
        """依序處理 [(ID 或空白, 橋名)]：只整理前期（basic=True：只比對 ID 與基本資料），寫入已開啟的總表，
        每 10 座存檔一次（開始前先備份）；沒有 ID 的查到唯一一座就把 ID 寫回總表。前期建檔完成的序號標綠、失敗標黃。
        單座失敗不影響其他座；停止或檔案被鎖住時先存檔再結束。回傳 {橋名: 結果}。"""
        results = {}
        try:
            book = book or bridge_list.open_book(path)
            bridge_list.save_book(book, path, APP_DIR / 'backup')       # 開始前備份並確認檔案可寫入
        except bridge_list.ListError as error:
            self.log(f'{title}：{error}')
            if ask:
                QMessageBox.warning(self, '橋梁總表', str(error))
            return results
        self.stop_requested = False
        pending, unmatched, demolished = 0, [], []
        for number, (ident, name) in enumerate(jobs, 1):
            if self.stop_requested:
                results[name or ident] = '已停止'
                continue
            self.statusBar().showMessage(f'{title} {number}／{len(jobs)}：{name or ident}')
            self.set_busy(True)
            located = bridge_list.find_row(book, ident, '', name, only)[0]
            self.list_sheet = only or (located.title if located is not None else '')   # 存放資料夾依工作表分開
            try:
                if not ident:
                    found = self.find_bridge(name, unattended=True)
                    self.store_folder(PRIOR_FOLDER, found.agency or found.place)        # 記下縣市（存放資料夾）
                    bridge_list.set_inventory_id(book, name, found.inventory_id, only)
                    ident = found.inventory_id
                sources = self.list_sources(ident, name, basic)
                report = bridge_list.write_row(book, sources, only)
                results[name or ident] = '完成'
                for line in report:
                    self.log(f'橋梁總表：{line}')
                self.note_demolished(demolished, book, ident, name, sources, only)
            except BridgeChoice as error:                       # 多座同名／查無且沒有 ID：批次結束後手動配對
                results[name or ident] = f'待配對：{error}'
                unmatched.append((name, error.bridges))
                self.log(f'{title}：{name}：{error}')
                bridge_list.mark_failed(book, ident, name, only)
            except (FetchError, PermissionError, ValueError, bridge_list.ListError, Stopped) as error:
                results[name or ident] = f'失敗：{error}'
                self.log(f'{title}：{name or ident}：{error}')
                bridge_list.mark_failed(book, ident, name, only)
            finally:
                self.set_busy(False)
            pending += 1
            if pending >= LIST_CHECKPOINT:                    # 斷點：每 10 座存檔一次
                try:
                    bridge_list.save_book(book, path)
                    self.log(f'{title}：已存檔（{number}／{len(jobs)}）')
                    pending = 0
                except bridge_list.ListError as error:
                    self.log(f'{title}：{error}，已停止')
                    self.stop_requested = True
        self.list_sheet = only or ''
        if unmatched and ask and not self.stop_requested:
            results.update(self.match_by_hand(unmatched, book, only, title, basic))
        self.list_sheet = ''
        try:
            bridge_list.save_book(book, path)
        except bridge_list.ListError as error:
            self.log(f'{title}：最後存檔失敗：{error}（本次結果未寫入，請關閉總表後重新執行）')
        done = sum(v == '完成' for v in results.values())
        summary = f'{title}：完成 {done}／{len(jobs)} 座'
        self.log(summary + '；' + '、'.join(f'{k}：{v}' for k, v in results.items() if v != '完成'))
        self.statusBar().showMessage(summary, 10000)
        if ask:
            failed = [f'・{k}：{v}' for k, v in results.items() if v != '完成']
            QMessageBox.information(self, '橋梁總表', summary + ('\n\n未完成（序號已標黃色，下次接續）：\n' + '\n'.join(failed[:20])
                                                            if failed else ''))
        if demolished:
            self.log(f'{title}：系統標示「已拆除」的橋 {len(demolished)} 座：' +
                     '、'.join(f"{d['sheet']} {d['name']}（ID {d['id']}，系統名稱 {d['site']}）" for d in demolished))
            if ask and not self.stop_requested:
                results.update(self.review_demolished(demolished, path, title, basic))
        return results

    def note_demolished(self, demolished, book, ident, name, sources, only):
        """系統橋名或總表橋名有「已拆除」：記下這座橋所在的工作表、列與當時的 ID、橋名（批次結束後警告並檢核）。"""
        site = str(sources.basic.get('bridge_name') or sources.header.get('橋梁名稱') or '')
        if '已拆除' not in site + str(name or ''):
            return
        sheet, row, _ = bridge_list.find_row(book, ident, '', name, only)
        if sheet is not None:
            demolished.append({'sheet': sheet.title, 'row': row, 'id': str(ident), 'name': name, 'site': site})

    def review_demolished(self, demolished, path, title, basic=False):
        """已拆除警告（2026-11-25 使用者需求）：列出系統標示已拆除的橋，請使用者在總表確認、修正（例：更正二代系統ID、
        改填新橋、序號註記「解除管養」）後存檔關閉；按「重新掃描異動」只重新整理 ID 或橋名有改過的橋。回傳 {橋名: 結果}。"""
        lines = '\n'.join(f"・{d['sheet']} 第 {d['row']} 列：{d['name']}（ID {d['id']}；系統名稱：{d['site']}）" for d in demolished)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle('已拆除的橋梁')
        box.setText(f'以下 {len(demolished)} 座橋在系統中標示為「已拆除」，可能是二代系統ID 填錯或已改建新橋：\n\n{lines}\n\n'
                    '請用 Excel 開啟總表確認並修正（更正「二代系統ID」、橋名，或在序號註記「解除管養」），'
                    '存檔並關閉 Excel 後按「重新掃描異動」：只重新整理 ID 或橋名有改過的橋。')
        again = box.addButton('重新掃描異動', QMessageBox.ButtonRole.AcceptRole)
        box.addButton('不用，維持現狀', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not again:
            return {}
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError as error:
            QMessageBox.warning(self, '橋梁總表', str(error))
            return {}
        jobs, skipped = changed_rows(book, demolished)
        for line in skipped:
            self.log(f'{title}：已拆除檢核：{line}')
        if not jobs:
            QMessageBox.information(self, '已拆除的橋梁', '總表中這些橋的二代系統ID 與橋名都沒有改變，未重新掃描。')
            return {}
        results = {}
        for sheet, ident, name in jobs:
            self.log(f'{title}：已拆除檢核：{sheet} {name} 已修正（ID {ident or "空白"}），重新掃描')
            results.update(self.run_list_batch([(ident, name)], f'{title}（已拆除檢核）', False, path, None, sheet, basic))
        QMessageBox.information(self, '已拆除的橋梁', '重新掃描完成：\n' +
                                '\n'.join(f'・{k}：{v}' for k, v in results.items()))
        return results

    def match_by_hand(self, unmatched, book, only, title, basic=False):
        """手動配對：沒有 ID 且橋名查到多座（或查無）的橋，逐座選擇正確的橋（可重新查詢其他關鍵字），
        選定後把二代系統ID 寫進總表並整理。回傳 {橋名: 結果}。"""
        chosen = self.choose_matches(unmatched)
        results = {}
        for name, bridge in chosen.items():
            if bridge is None:
                results[name] = '待配對：略過'
                continue
            self.set_busy(True)
            try:
                bridge_list.set_inventory_id(book, name, bridge.inventory_id, only)
                report = bridge_list.write_row(book, self.list_sources(bridge.inventory_id, name, basic), only)
                results[name] = '完成'
                self.log(f'{title}：手動配對 {name} → {bridge.name}（ID {bridge.inventory_id}）')
                for line in report:
                    self.log(f'橋梁總表：{line}')
            except (FetchError, PermissionError, ValueError, bridge_list.ListError, Stopped) as error:
                results[name] = f'失敗：{error}'
                self.log(f'{title}：手動配對 {name}：{error}')
            finally:
                self.set_busy(False)
        return results

    def choose_matches(self, unmatched):
        """手動配對視窗：每座一列（總表橋名｜候選橋下拉｜重新查詢…）。回傳 {總表橋名: BridgeMatch 或 None（略過）}。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('手動配對橋梁')
        grid = QGridLayout()
        grid.addWidget(QLabel('總表橋名'), 0, 0)
        grid.addWidget(QLabel('選擇網站上的橋（橋名｜二代系統ID｜管理機關｜所在地｜最新檢測）'), 0, 1)
        combos = {}

        def fill(combo, bridges):
            combo.clear()
            combo.addItem('（略過，不配對）', None)
            for bridge in bridges:
                latest = bridge.latest.date if bridge.latest else '—'
                combo.addItem(f'{bridge.name}｜{bridge.inventory_id}｜{bridge.agency}｜{bridge.place}｜{latest}', bridge)
            combo.setCurrentIndex(1 if len(bridges) == 1 else 0)

        def research(name, combo):
            word, ok = QInputDialog.getText(dialog, '重新查詢', f'「{name}」改用哪個關鍵字查詢（例：部分橋名）：', text=name)
            if not ok or not word.strip():
                return
            try:
                fill(combo, group_bridges(parse_history(self.fetcher.search(word.strip()))))
            except (FetchError, PermissionError, ValueError) as error:
                QMessageBox.warning(dialog, '重新查詢', str(error))
        for row, (name, bridges) in enumerate(unmatched, 1):
            combo = WheelSafeCombo()
            combo.setMinimumContentsLength(40)
            fill(combo, bridges)
            again = QPushButton('重新查詢…')
            again.clicked.connect(lambda _=False, n=name, c=combo: research(n, c))
            grid.addWidget(QLabel(name + ('' if bridges else '（查無）')), row, 0)
            grid.addWidget(combo, row, 1)
            grid.addWidget(again, row, 2)
            combos[name] = combo
        holder = QWidget()
        holder.setLayout(grid)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('配對並整理')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f'下列 {len(unmatched)} 座在總表沒有二代系統ID，橋名查到多座相似的橋（或查無），請選擇正確的橋。\n'
                                '選定後會把二代系統ID 寫進總表（下次就不用再選），並整理前期。'))
        layout.addWidget(scroll, 1)
        layout.addWidget(buttons)
        dialog.resize(900, 420)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return {}
        return {name: combo.currentData() for name, combo in combos.items()}

    def batch_sync_sessions(self, items=None, ask=True):
        """批次同步已掃描的橋：勾選歷史紀錄中的多座，逐座開啟並同步（未核對的用網站現值）。"""
        path = self.list_ready(ask)
        if path is None:
            return {}
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        if items is None:
            items = self.choose_sessions(sessions, '批次同步已掃描的橋', '勾選要同步到橋梁總表的橋：')
            if not items:
                return {}
        opened = next((i['path'] for i in sessions if (i['bridge'], i['date']) == (self.review.bridge, self.review.current_date)),
                      None)
        results = {}
        for item in items:
            if self.stop_requested:
                results[item['bridge']] = '已停止'
                continue
            if not list(Path(item['path']).parent.glob(f"*-{item['bridge']}-前期.json")) and not self.prior_files(item['bridge']):
                results[item['bridge']] = '失敗：找不到前期掃描檔'
                continue
            self.load_saved(item['path'])
            results[item['bridge']] = '完成' if self.sync_bridge_list(ask=False) else '失敗（見紀錄）'
        if opened:
            self.load_saved(opened)                    # 回到原本開著的橋
        done = sum(v == '完成' for v in results.values())
        summary = f'批次同步：完成 {done}／{len(items)} 座'
        self.log(summary + '；' + '、'.join(f'{k}：{v}' for k, v in results.items()))
        if ask:
            QMessageBox.information(self, '橋梁總表', summary)
        return results

    def choose_sessions(self, sessions, title, text):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        listing = QListWidget()
        for item in sessions:
            row = QListWidgetItem(history_text(item))
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Unchecked)
            listing.addItem(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        everything = buttons.addButton('全選', QDialogButtonBox.ButtonRole.ActionRole)
        everything.clicked.connect(lambda: [listing.item(i).setCheckState(Qt.CheckState.Checked) for i in range(listing.count())])
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(text))
        layout.addWidget(listing)
        layout.addWidget(buttons)
        dialog.resize(760, 420)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        return [sessions[i] for i in range(listing.count()) if listing.item(i).checkState() == Qt.CheckState.Checked]

    def read_scan(self, date, bridge, kind):
        path = self.scan_dir / self.safe_name(f'{date}-{bridge}-{kind}.json')
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def show_list_report(self, report, ask):
        self.refresh_list_status()
        for line in report:
            self.log(f'橋梁總表：{line}')
        self.statusBar().showMessage('橋梁總表已同步：' + report[0], 10000)
        if ask:
            QMessageBox.information(self, '橋梁總表', '已同步：\n' + '\n'.join(f'・{line}' for line in report[:25]))

    def import_excel_to_google_dialog(self):
        """其他功能 → 年度總表初始化與前期建檔 → 本機 Excel 比對導入 Google 試算表（v4.10）：
        將原本寫在本機 Excel 總表的已完成檢測橋梁資料，與雲端 Google 試算表逐橋逐欄比對差異，預覽確認後批次寫入雲端。"""
        from ..core.google_sync import compare_excel_with_cloud

        profiles = self.google_profiles()
        if not profiles:
            QMessageBox.information(
                self, '本機 Excel 導入 Google 試算表',
                '尚未設定 Google 試算表連線，請先到「⑥ 橋梁總表」切換 Google 試算表並設定 Apps Script 網址與金鑰。',
            )
            return

        dlg = QDialog(self)
        dlg.setWindowTitle('本機 Excel 比對導入 Google 試算表（已完成檢測橋梁同步）')
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # ── 頂部來源與目標設定卡 ──
        top_card = QFrame()
        top_card.setObjectName('BasicBar')
        tc = QGridLayout(top_card)
        tc.setContentsMargins(12, 9, 12, 9)
        tc.setHorizontalSpacing(8)
        tc.setVerticalSpacing(6)

        init_xlsx = str(self.list_path() or '')
        excel_edit = QLineEdit(init_xlsx)
        excel_edit.setPlaceholderText('選擇原本填寫的本機橋梁總表 Excel（.xlsx）…')
        btn_pick_xl = QPushButton('選擇 Excel…')

        profile_combo = QComboBox()
        profile_combo.addItems(list(profiles.keys()))
        if self.google_active() in profiles:
            profile_combo.setCurrentText(self.google_active())
        btn_compare = QPushButton('🔍 開始比對差異')
        theme.primary(btn_compare)

        tc.addWidget(QLabel('本機 Excel 總表'), 0, 0)
        tc.addWidget(excel_edit, 0, 1)
        tc.addWidget(btn_pick_xl, 0, 2)
        tc.addWidget(QLabel('目標 Google 試算表'), 1, 0)
        tc.addWidget(profile_combo, 1, 1)
        tc.addWidget(btn_compare, 1, 2)
        tc.setColumnStretch(1, 1)
        outer.addWidget(top_card)

        # ── 篩選與寫入策略列 ──
        filter_row = theme.FlowLayout(hspacing=10, vspacing=4)
        sheet_combo = QComboBox()
        sheet_combo.addItem('全部工作表')
        sheet_combo.setMinimumWidth(110)
        only_done_cb = QCheckBox('僅顯示已完成／有本期資料的橋')
        only_done_cb.setChecked(True)
        only_diff_cb = QCheckBox('只顯示有差異的橋')
        only_diff_cb.setChecked(True)
        rb_overwrite = QRadioButton('以 Excel 覆蓋有差異欄位（推薦導入已完成橋梁）')
        rb_blank = QRadioButton('僅補齊 Google 試算表空白格')
        rb_overwrite.setChecked(True)
        mode_grp = QButtonGroup(dlg)
        mode_grp.addButton(rb_overwrite, 0)
        mode_grp.addButton(rb_blank, 1)

        s_wrap = QWidget()
        sl = QHBoxLayout(s_wrap)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        sl.addWidget(QLabel('工作表'))
        sl.addWidget(sheet_combo)
        filter_row.addWidget(s_wrap)
        filter_row.addWidget(only_done_cb)
        filter_row.addWidget(only_diff_cb)
        filter_row.addWidget(rb_overwrite)
        filter_row.addWidget(rb_blank)
        outer.addLayout(filter_row)

        # ── 主比對清單表格 ──
        table = QTableWidget(0, 6)
        table.setHorizontalHeaderLabels(('導入', '工作表', '橋梁名稱', '二代系統 ID', 'Excel 狀態', '比對差異摘要'))
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(28)
        hh = table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(0, 44)
        table.setColumnWidth(1, 84)
        table.setColumnWidth(3, 98)
        table.setColumnWidth(4, 106)
        outer.addWidget(table, 3)

        # ── 下方欄位差異明細預覽 ──
        detail_lbl = QLabel('<b>差異明細預覽</b>（點選上方任一座橋查看逐欄原值 ➜ 導入值；公式欄與空白格一律安全跳過）')
        detail_lbl.setStyleSheet('color:#334155; font-size:9pt;')
        outer.addWidget(detail_lbl)

        detail_tbl = QTableWidget(0, 3)
        detail_tbl.setHorizontalHeaderLabels(('欄位名稱', 'Google 試算表現值', '➜ 本機 Excel 導入值'))
        detail_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        detail_tbl.setAlternatingRowColors(True)
        detail_tbl.verticalHeader().setVisible(False)
        detail_tbl.verticalHeader().setDefaultSectionSize(26)
        dh = detail_tbl.horizontalHeader()
        dh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        dh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        detail_tbl.setMaximumHeight(155)
        outer.addWidget(detail_tbl, 2)

        # ── 進度條與狀態 ──
        progress = QProgressBar()
        progress.hide()
        status_lbl = QLabel('請選擇本機 Excel 總表後按「🔍 開始比對差異」。')
        status_lbl.setWordWrap(True)
        status_lbl.setStyleSheet('color:#475569;')
        outer.addWidget(progress)
        outer.addWidget(status_lbl)

        # ── 底部單一整合操作列 ──
        btn_sel_all = QPushButton('全選可導入')
        btn_sel_none = QPushButton('取消全選')
        count_lbl = QLabel('')
        count_lbl.setStyleSheet('color:#00549e; font-weight:bold;')
        btn_close = QPushButton('關閉')
        btn_write = QPushButton('✓ 寫入勾選的橋至 Google 試算表')
        btn_write.setEnabled(False)
        theme.send(btn_write)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(btn_sel_all)
        footer.addWidget(btn_sel_none)
        footer.addWidget(count_lbl, 1)
        footer.addWidget(btn_close)
        footer.addWidget(btn_write)
        outer.addLayout(footer)

        state = {'cloud_data': None, 'all_diffs': [], 'visible': [], 'checked': set(), 'running': False}
        bold_font = QFont()
        bold_font.setBold(True)

        def item_key(d):
            return (d.sheet, d.row, d.inventory_id, d.name)

        def active_client():
            pname = profile_combo.currentText()
            p = profiles.get(pname) or {}
            url = str(p.get('url') or '').strip()
            return GoogleSheetClient(url, str(p.get('token') or '').strip()) if url else None

        def update_counts():
            chosen = [d for d in state['all_diffs'] if item_key(d) in state['checked'] and d.matched_cloud and d.diffs]
            cells = sum(len(d.diffs) for d in chosen)
            count_lbl.setText(f'已勾選 {len(chosen)} 座（共 {cells} 格將寫入）' if state['all_diffs'] else '')
            btn_write.setEnabled(bool(chosen) and not state['running'])

        def show_details(row_idx):
            detail_tbl.setRowCount(0)
            if not 0 <= row_idx < len(state['visible']):
                return
            d = state['visible'][row_idx]
            detail_lbl.setText(f'<b>差異明細預覽</b>：{d.sheet} — {d.name}（ID {d.inventory_id or "—"}，共 {len(d.diffs)} 欄差異）')
            detail_tbl.setRowCount(len(d.diffs))
            for r, (_k, label, cl_v, ex_v) in enumerate(d.diffs):
                c0 = QTableWidgetItem(label)
                c0.setFont(bold_font)
                c1 = QTableWidgetItem(cl_v or '（空白）')
                c1.setForeground(QColor('#64748b'))
                c2 = QTableWidgetItem(ex_v)
                c2.setFont(bold_font)
                c2.setForeground(QColor('#00549e'))
                detail_tbl.setItem(r, 0, c0)
                detail_tbl.setItem(r, 1, c1)
                detail_tbl.setItem(r, 2, c2)

        def rebuild_table():
            table.blockSignals(True)
            table.setRowCount(0)
            state['visible'] = []
            sel_s = sheet_combo.currentText()
            want_done = only_done_cb.isChecked()
            want_diff = only_diff_cb.isChecked()
            for d in state['all_diffs']:
                if sel_s != '全部工作表' and d.sheet != sel_s:
                    continue
                if want_done and not d.has_current_data:
                    continue
                if want_diff and d.matched_cloud and not d.diffs:
                    continue
                state['visible'].append(d)
            table.setRowCount(len(state['visible']))
            for r, d in enumerate(state['visible']):
                can_import = d.matched_cloud and bool(d.diffs)
                chk = QTableWidgetItem('')
                chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if can_import:
                    chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                    chk.setCheckState(Qt.CheckState.Checked if item_key(d) in state['checked'] else Qt.CheckState.Unchecked)
                else:
                    chk.setFlags(Qt.ItemFlag.ItemIsSelectable)
                c1 = QTableWidgetItem(d.sheet)
                c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                c2 = QTableWidgetItem(d.name)
                c2.setFont(bold_font)
                c3 = QTableWidgetItem(d.inventory_id or '—')
                c3.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                c4 = QTableWidgetItem(d.status_tag)
                c4.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                c4.setForeground(QColor('#1b5e20') if d.completed else (QColor('#00549e') if d.has_current_data else QColor('#64748b')))
                if not d.matched_cloud:
                    summary_txt = '⚠ 雲端試算表查無此橋（未導入）'
                    c5 = QTableWidgetItem(summary_txt)
                    c5.setForeground(QColor('#b45309'))
                elif not d.diffs:
                    c5 = QTableWidgetItem('✓ 兩邊資料已完全一致')
                    c5.setForeground(QColor('#64748b'))
                else:
                    names = [lbl.split('(')[0] for _, lbl, _, _ in d.diffs]
                    preview = '、'.join(names[:4]) + ('…' if len(names) > 4 else '')
                    c5 = QTableWidgetItem(f'將更新 {len(d.diffs)} 欄：{preview}')
                    c5.setForeground(QColor('#00549e'))
                table.setItem(r, 0, chk)
                table.setItem(r, 1, c1)
                table.setItem(r, 2, c2)
                table.setItem(r, 3, c3)
                table.setItem(r, 4, c4)
                table.setItem(r, 5, c5)
            table.blockSignals(False)
            if state['visible']:
                table.selectRow(0)
                show_details(0)
            else:
                detail_tbl.setRowCount(0)
            update_counts()

        def recompute_diffs():
            xl = Path(excel_edit.text().strip())
            if not xl.is_file() or state['cloud_data'] is None:
                return
            try:
                diffs = compare_excel_with_cloud(xl, state['cloud_data'], fill_blank_only=rb_blank.isChecked())
            except bridge_list.ListError as error:
                QMessageBox.warning(dlg, '讀取 Excel 失敗', str(error))
                return
            state['all_diffs'] = diffs
            # 預設自動勾選「已完成／有本期資料且雲端有對應差異」的橋
            state['checked'] = {
                item_key(d) for d in diffs if d.matched_cloud and d.diffs and d.has_current_data
            }
            sheets = list(dict.fromkeys(d.sheet for d in diffs))
            cur_s = sheet_combo.currentText()
            sheet_combo.blockSignals(True)
            sheet_combo.clear()
            sheet_combo.addItem('全部工作表')
            sheet_combo.addItems(sheets)
            if cur_s in sheets:
                sheet_combo.setCurrentText(cur_s)
            sheet_combo.blockSignals(False)
            rebuild_table()
            n_diff = sum(1 for d in diffs if d.matched_cloud and d.diffs)
            n_done = sum(1 for d in diffs if d.matched_cloud and d.diffs and d.has_current_data)
            n_miss = sum(1 for d in diffs if not d.matched_cloud)
            status_lbl.setText(
                f'比對完成：Excel 共 {len(diffs)} 座橋；其中 {n_diff} 座與雲端有差異（已完成／有本期資料 {n_done} 座已預設勾選）'
                + (f'；{n_miss} 座雲端查無對應列。' if n_miss else '。')
            )
            status_lbl.setStyleSheet('color:#00549e; font-weight:bold;')

        def run_compare():
            xl = Path(excel_edit.text().strip())
            if not xl.is_file():
                QMessageBox.information(dlg, '選擇 Excel', '請先選擇有效的本機 Excel 橋梁總表檔（.xlsx）。')
                return
            client = active_client()
            if client is None:
                QMessageBox.information(dlg, 'Google 試算表', '選定的 Google 試算表連線無效。')
                return
            status_lbl.setText('正在從 Google 試算表讀取雲端最新資料並逐格比對，請稍候…')
            status_lbl.setStyleSheet('color:#475569;')
            QApplication.processEvents()
            try:
                state['cloud_data'] = client.export_all()
            except GoogleSyncError as error:
                status_lbl.setText(f'讀取 Google 試算表失敗：{error}')
                status_lbl.setStyleSheet('color:#b91c1c;')
                QMessageBox.warning(dlg, '讀取雲端失敗', str(error))
                return
            recompute_diffs()

        def pick_excel():
            start = str(Path(excel_edit.text()).parent if excel_edit.text().strip() else APP_DIR)
            chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇本機橋梁總表 Excel', start, 'Excel 檔 (*.xlsx)')
            if chosen:
                excel_edit.setText(chosen)

        def on_item_changed(item):
            if item.column() != 0:
                return
            r = item.row()
            if 0 <= r < len(state['visible']):
                d = state['visible'][r]
                if item.checkState() == Qt.CheckState.Checked:
                    state['checked'].add(item_key(d))
                else:
                    state['checked'].discard(item_key(d))
                update_counts()

        def select_visible(on):
            table.blockSignals(True)
            for r, d in enumerate(state['visible']):
                if not (d.matched_cloud and d.diffs):
                    continue
                chk = table.item(r, 0)
                if chk is not None:
                    chk.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                if on:
                    state['checked'].add(item_key(d))
                else:
                    state['checked'].discard(item_key(d))
            table.blockSignals(False)
            update_counts()

        def run_write():
            chosen = [d for d in state['all_diffs'] if item_key(d) in state['checked'] and d.matched_cloud and d.diffs]
            if not chosen:
                return
            client = active_client()
            if client is None:
                return
            total_cells = sum(len(d.diffs) for d in chosen)
            ans = QMessageBox.question(
                dlg, '確認寫入 Google 試算表',
                f'確定將勾選的 {len(chosen)} 座橋（共 {total_cells} 個差異欄位）寫入 Google 試算表「{profile_combo.currentText()}」？\n\n'
                '（身分識別欄、公式欄與 Excel 空白格均已自動排除；已填「系統填寫完成」的橋名將同步上綠底）',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
            state['running'] = True
            btn_write.setEnabled(False)
            btn_compare.setEnabled(False)
            progress.setRange(0, len(chosen))
            progress.setValue(0)
            progress.show()
            ok_cnt, fail_msgs = 0, []
            for idx, d in enumerate(chosen, 1):
                status_lbl.setText(f'正在寫入 ({idx}/{len(chosen)})：{d.sheet} — {d.name}（{len(d.diffs)} 欄）…')
                QApplication.processEvents()
                try:
                    client.import_excel_bridge(d)
                    ok_cnt += 1
                    self.log(f'Excel 導入 Google 試算表：{d.sheet} {d.name}（更新 {len(d.diffs)} 欄）')
                except GoogleSyncError as error:
                    fail_msgs.append(f'{d.sheet} {d.name}：{error}')
                    self.log(f'Excel 導入 Google 試算表失敗（{d.name}）：{error}')
                progress.setValue(idx)
                QApplication.processEvents()
            state['running'] = False
            btn_compare.setEnabled(True)
            summary = f'✓ 導入完成：成功寫入 {ok_cnt}／{len(chosen)} 座橋至 Google 試算表「{profile_combo.currentText()}」'
            if fail_msgs:
                summary += f'（失敗 {len(fail_msgs)} 座）'
            status_lbl.setText(summary)
            status_lbl.setStyleSheet('color:#1b5e20; font-weight:bold;' if not fail_msgs else 'color:#b45309; font-weight:bold;')
            theme.show_toast(self, summary, kind='success' if not fail_msgs else 'warn', ms=4000)
            if fail_msgs:
                QMessageBox.warning(dlg, '部分橋梁導入失敗', summary + '\n\n' + '\n'.join(fail_msgs[:15]))
            else:
                QMessageBox.information(dlg, '導入完成', summary + '\n\n將自動重新比對確認兩邊已同步。')
                run_compare()

        btn_pick_xl.clicked.connect(pick_excel)
        btn_compare.clicked.connect(run_compare)
        sheet_combo.currentIndexChanged.connect(lambda *_: rebuild_table())
        only_done_cb.toggled.connect(lambda *_: rebuild_table())
        only_diff_cb.toggled.connect(lambda *_: rebuild_table())
        rb_overwrite.toggled.connect(lambda *_: recompute_diffs() if state['cloud_data'] is not None else None)
        table.itemChanged.connect(on_item_changed)
        table.currentCellChanged.connect(lambda r, *_: show_details(r))
        btn_sel_all.clicked.connect(lambda: select_visible(True))
        btn_sel_none.clicked.connect(lambda: select_visible(False))
        btn_close.clicked.connect(dlg.reject)
        btn_write.clicked.connect(run_write)

        dlg.resize(900, 660)
        dlg.exec()
