"""⑥ 橋梁總表（本機 Excel 與 Google 試算表同步、前期建檔、跳過流程）Mixin。"""
import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea,
    QSizePolicy, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..core import bridge_list, list_template
from ..core.bridge_photos import parse_photo_list, photo_list_url, six_uploaded
from ..core.fill import DONE, FAILED, PENDING as FILL_PENDING, READY, REVIEW
from ..core.google_sync import GoogleSyncError, script_version_warning
from ..core.local_files import APP_DIR, BACKUP_DIR, EXPORTED_LISTS_DIR, SHEETS_DIR
from ..core.matching import KIND_REPAIRED, audit_current_defects, defects_from_scan
from ..core.opinion import entries_from
from ..core.storage import atomic_write_json
from ..site.pages import parse_basic_data, parse_history, parse_repairs
from ..site.scan import Stopped, basic_urls, deck_thickness, history_url, repair_url
from . import theme
from .fetcher import SessionExpiredError
from .fetcher import FetchError
from .filler import OPINION_KEY
from .ui_constants import SKIP_TEXT, repaired_note, roc_year_of, run_bg, split_names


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
        self.list_status.setStyleSheet('QLabel { color:#475569; font-size:9pt; }')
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
        cloud_stats_btn = QPushButton('更新雲端進度')
        cloud_stats_btn.setToolTip('向 Google 試算表查詢全案總座數、已完成座數與各鄉鎮進度')
        cloud_stats_btn.clicked.connect(lambda: self.refresh_cloud_progress(force=True))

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
        for btn in (open_target, choose, cloud_cfg, cloud_stats_btn, cloud_export):
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_flow.addWidget(btn)

        source_layout.addLayout(mode_row)
        source_layout.addLayout(target_row)
        source_layout.addWidget(btn_host)
        source_layout.addWidget(self.list_status)
        self.list_source_buttons = {
            'open': open_target, 'choose': choose, 'cloud_cfg': cloud_cfg,
            'cloud_stats': cloud_stats_btn, 'cloud_export': cloud_export,
        }

        # 2. 最常用：本期資料寫入（置於最上方）
        self.list_buttons = {}
        step3, box3 = section('每日常用　本期資料寫入總表（寫入本機 Excel 或 Google 試算表）',
                              '核對、送出、寫入 ③ 檢測員意見並 ⑤ 比對資料輸出後按「同步目前開啟的橋」（勾選自動同步則於 ⑤ 輸出後自動執行）；'
                              '①②③ 都完成的橋會寫入「系統填寫完成」日期（Google 試算表橋名顯示黃底；本機 Excel 橋名顯示綠底）。'
                              '使用本機 Excel 時寫入前請先關閉檔案，使用 Google 試算表則不鎖檔。')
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
            '・顏色意義：Google 試算表填寫完成（含下橋路徑條件式格式）橋名顯示黃底；'
            '本機 Excel 橋名黃底＝已填下橋路徑、橋名綠底＝系統填寫完成（①②③皆完成，優先於黃底）；'
            '橘底＝基本資料與系統值不同（保留原值並加附註提醒，不覆寫）。\n'
            '・人工修改保護：程式寫入的前期與維修儲存格皆附帶「填報助手產生」註記與識別碼，人工改過的內容同步時不會覆寫；'
            '本期資料每次以最新掃描核對結果更新。若本期有前期缺失標記為「已維修」，Google 模式也會自動更新前期觀測劣化並追加至過去維修紀錄。\n'
            '・Google 試算表模式：由 Apps Script 透過 LockService 排隊並以單列批次寫入，多位同事同時編輯也不會鎖檔；'
            '需要交件時按「從 Google 試算表匯出正式排版 Excel…」即可輸出標準 38 欄不跑版 .xlsx。\n'
            '・資料夾位置：前期與基本資料存於 scan\\縣市政府\\表中鄉鎮市\\pre-brigdedata 與 pre-brigdeFEdata；'
            '本期資料、核對檔與單一完成檔存於 temp\\縣市政府\\表中鄉鎮市\\now-brigdedata、now-check、now-output。'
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

        # 1.5 批次建檔／比對／同步即時進度面板（平時隱藏，執行總表批次作業時自動顯示）
        batch_frame = QFrame()
        batch_frame.setStyleSheet('QFrame{background:#eff6ff; border:1px solid #93c5fd; border-radius:6px;}')
        bf_lay = QVBoxLayout(batch_frame)
        bf_lay.setContentsMargins(12, 9, 12, 9)
        bf_lay.setSpacing(5)
        bf_top = QHBoxLayout()
        bf_top.setSpacing(8)
        self.list_batch_title = QLabel('')
        self.list_batch_title.setStyleSheet('font-weight:bold; color:#1e3a8a; font-size:9.6pt; border:none;')
        self.list_batch_stop_btn = QPushButton('⏹ 停止')
        self.list_batch_stop_btn.setFixedHeight(26)
        theme.danger(self.list_batch_stop_btn)
        self.list_batch_stop_btn.clicked.connect(self._on_list_batch_action_clicked)
        bf_top.addWidget(self.list_batch_title, 1)
        bf_top.addWidget(self.list_batch_stop_btn)
        self.list_batch_bar = QProgressBar()
        self.list_batch_bar.setRange(0, 100)
        self.list_batch_bar.setValue(0)
        self.list_batch_bar.setFixedHeight(18)
        self.list_batch_bar.setTextVisible(True)
        self.list_batch_bar.setFormat('%v / %m 座 (%p%)')
        self.list_batch_meta = QLabel('')
        self.list_batch_meta.setStyleSheet('color:#334155; font-size:8.8pt; border:none;')
        self.list_batch_meta.setWordWrap(True)
        self.list_batch_detail = QLabel('')
        self.list_batch_detail.setStyleSheet('color:#475569; font-size:8.6pt; border:none;')
        self.list_batch_detail.setWordWrap(True)
        bf_lay.addLayout(bf_top)
        bf_lay.addWidget(self.list_batch_bar)
        bf_lay.addWidget(self.list_batch_meta)
        bf_lay.addWidget(self.list_batch_detail)
        batch_frame.hide()
        self.list_batch_frame = batch_frame

        layout = QVBoxLayout(page)
        layout.addWidget(source_box)
        layout.addWidget(batch_frame)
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

    def list_mode_changed(self):
        mode = 'google' if self.list_mode_google.isChecked() else 'local'
        self.remember_setting('list_mode', mode)
        self.refresh_list_status()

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

    def pick_list_file(self):
        start = str(self.list_path().parent if self.list_path() else SHEETS_DIR)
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
            if 'cloud_stats' in self.list_source_buttons:
                self.list_source_buttons['cloud_stats'].setVisible(is_cloud)
                self.list_source_buttons['cloud_stats'].setEnabled(bool(self.google_client()) and not self.busy)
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
            self.list_status.setText(self._format_cloud_status_text(client) if ready else '⚠ 尚未設定雲端網址與金鑰')
            for key in ('ids', 'prior', 'missing', 'rebuild'):
                self.list_buttons[key].setEnabled(False)
            self.list_buttons['many'].setEnabled(ready and not self.busy)
            self.list_buttons['many'].setText('批次同步完成檔到 Google…')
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
        self.list_buttons['many'].setText('批次同步已掃描的橋…')
        self.list_buttons['sync'].setEnabled(ready and bool(current) and not self.busy)
        self.list_buttons['sync'].setText(f'同步目前開啟的橋（{current}）' if current else '同步目前開啟的橋（尚未開啟橋梁）')

    def _format_cloud_status_text(self, client):
        """組合 Google 試算表狀態與快取的全案完成進度摘要（含同事手填與免檢／已拆除分類）。"""
        cache = self.__dict__.get('_cloud_stats_cache') or {}
        entry = cache.get(getattr(client, 'url', '')) if client else None
        if isinstance(entry, dict) and entry.get('total', 0) > 0:
            total = int(entry['total'])
            exempt = int(entry.get('exempt', 0))
            active_total = int(entry.get('active_total') if entry.get('active_total') is not None else max(total - exempt, 0))
            done = int(entry.get('done', 0))
            done_manual = int(entry.get('done_manual', 0))
            done_program = int(entry.get('done_program') if entry.get('done_program') is not None else max(done - done_manual, 0))
            wpath = int(entry.get('with_path', 0))
            denom = active_total or total
            pct = (done / denom * 100.0) if denom else 0.0
            ts = entry.get('at', '')
            by_sheet = entry.get('by_sheet') or []
            tip_lines = []
            for s in by_sheet:
                s_tot = int(s.get('total', 0))
                s_ex = int(s.get('exempt', 0))
                s_act = int(s.get('active_total') if s.get('active_total') is not None else max(s_tot - s_ex, 0))
                s_done = int(s.get('done', 0))
                s_man = int(s.get('done_manual', 0))
                s_prog = int(s.get('done_program') if s.get('done_program') is not None else max(s_done - s_man, 0))
                s_path = int(s.get('with_path', 0))
                if s_man > 0 or s_ex > 0:
                    extra = f'程式 {s_prog}＋同事 {s_man}' + (f'，免檢 {s_ex}' if s_ex else '') + f'，下橋路徑 {s_path}'
                    tip_lines.append(f"{s['sheet']}：已完成 {s_done}／{s_act} 座（{extra}）")
                else:
                    tip_lines.append(f"{s['sheet']}：已完成 {s_done}／{s_tot} 座（已填下橋路徑 {s_path} 座）")
            tip = '\n'.join(tip_lines)
            if tip and hasattr(self, 'list_status'):
                self.list_status.setToolTip(tip)
            detail = f'；程式 {done_program}＋同事手填 {done_manual}' if done_manual > 0 else ''
            ex_part = f'｜免檢／異動 {exempt} 座' if exempt > 0 else ''
            return (f'☁ 雲端進度：已完成 {done}／{denom} 座（{pct:.1f}%{detail}）{ex_part}｜已填下橋路徑 {wpath} 座'
                    + (f'（更新於 {ts}；滑鼠移上可看各鄉鎮進度）' if ts else ''))
        return '☁ 多人共用模式：直接更新 Google 試算表單列，不鎖檔、不破壞版型；按「更新雲端進度」可查看全案完成統計。'

    def refresh_cloud_progress(self, force=False):
        """查詢 Google 試算表全案完成進度並更新 Tab ⑥ 進度列（快取 5 分鐘，按按鈕可強制重抓）。"""
        client = self.google_client()
        if client is None:
            return None
        cache = self.__dict__.setdefault('_cloud_stats_cache', {})
        entry = cache.get(client.url)
        if not force and isinstance(entry, dict) and entry.get('_ts') and (datetime.now() - entry['_ts']).total_seconds() < 300:
            if hasattr(self, 'list_status'):
                self.list_status.setText(self._format_cloud_status_text(client))
            return entry
        if hasattr(self, 'list_status'):
            self.list_status.setText('☁ 正在背景查詢 Google 試算表全案進度…')
        try:
            stats = run_bg(client.get_stats)
        except GoogleSyncError as error:
            self.log(f'Google 試算表進度查詢失敗：{error}')
            if force:
                QMessageBox.warning(self, '更新雲端進度', f'無法取得雲端進度：\n{error}')
            return None
        saved = dict(stats, at=datetime.now().strftime('%H:%M'), _ts=datetime.now())
        cache[client.url] = saved
        if hasattr(self, 'list_status'):
            self.list_status.setText(self._format_cloud_status_text(client))
        if force:
            total = int(saved.get('total', 0))
            exempt = int(saved.get('exempt', 0))
            denom = int(saved.get('active_total') if saved.get('active_total') is not None else max(total - exempt, 0)) or total
            done = int(saved.get('done', 0))
            done_manual = int(saved.get('done_manual', 0))
            pct = (done / denom * 100.0) if denom else 0.0
            manual_note = f'（含同事手填 {done_manual} 座）' if done_manual > 0 else ''
            theme.show_toast(self, f'☁ 雲端進度：{done}／{denom} 座（{pct:.1f}%）{manual_note}', kind='info')
        return saved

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
        target, _ = QFileDialog.getSaveFileName(self, '儲存空白總表', str(EXPORTED_LISTS_DIR / f'{year}年度橋梁總表.xlsx'), 'Excel 檔 (*.xlsx)')
        if not target:
            return
        sheets = split_names(names) or ['橋梁總表']
        list_template.new_template(target, year, sheets)
        self.use_list_file(target)
        QMessageBox.information(self, '建立空白總表範本', f'已建立：{target}\n\n請用 Excel 開啟，依序填「序號」「橋梁名稱」'
                                '（二代系統ID 知道就填），存檔並關閉後，到步驟 2 按「比對橋梁ID與基本資料」。')

    def import_prior_list(self):
        """步驟 1：導入前期總表 → 轉成程式格式另存新檔；可選本期檢測橋梁清單，標示新增與解除管養。"""
        start = str(self.list_path().parent if self.list_path() else SHEETS_DIR)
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
        if repairs:
            self.save_repair_records(bridge, repairs)
        triggers = {}
        for record in repairs:
            if record.year is None or not before_year or record.year >= before_year or record.inspect_date in triggers:
                continue
            found = next((r for r in history if r.date == record.inspect_date and r.edit_url), None)
            if found is None:
                continue
            try:
                scan, message = self.cached_scan(found, bridge, repair_trigger=True)
            except (FetchError, PermissionError, ValueError) as error:
                self.log(f'橋梁總表：{record.year}年維修前的檢測 {found.date} 讀取失敗：{error}')
                continue
            self.log(f'橋梁總表：{record.year}年維修前的檢測 {found.date}：{message}')
            triggers[record.inspect_date] = defects_from_scan(scan, '維修前')
        return repairs, triggers

    def save_repair_records(self, bridge, repairs):
        """有維修紀錄的橋：把讀到的歷年維修紀錄存一份到 pre-brigdedata\\brigde-repair\\{日期}-{橋名}-維修紀錄.json（只存檔）。"""
        from dataclasses import asdict, is_dataclass
        from ..core.storage import PRIOR_FOLDER, REPAIR_FOLDER
        try:
            header = {'所在地': str(getattr(self, 'place', '') or '')}        # 不在總表內時用網站的所在鄉區
            folder = self.store_folder(PRIOR_FOLDER, getattr(self, 'login_agency', ''), header=header) / REPAIR_FOLDER
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime('%Y-%m-%d')
            rows = [asdict(r) if is_dataclass(r) else dict(getattr(r, '__dict__', {})) for r in repairs]
            atomic_write_json(folder / self.safe_name(f'{stamp}-{bridge}-維修紀錄.json'),
                              {'bridge': bridge, 'saved_at': stamp, 'repairs': rows}, indent=2, ensure_ascii=False, default=str)
        except (OSError, TypeError, ValueError) as error:
            self.log(f'維修紀錄存檔失敗：{error}')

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

    def check_script_version(self, client):
        """每次執行對同一個 Apps Script 網址只檢查一次 Code.gs 版本；太舊回傳 [提醒]，讀不到不影響同步。"""
        checked = self.__dict__.setdefault('_script_checked', set())
        key = getattr(client, 'url', '') or id(client)
        if key in checked or not hasattr(client, 'ping'):
            return []
        checked.add(key)
        try:
            warn = script_version_warning(client.ping(), 'Code.gs')
        except GoogleSyncError as error:
            self.log(f'Google 試算表：讀不到 Code.gs 版本（{error}）')
            return []
        if warn:
            self.log(f'⚠ {warn}')
        return [f'⚠ {warn}'] if warn else []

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
        bridge_list.take_problems()
        try:
            # Google 總表：前期已在導入的 Excel 中建好，只寫本期與基本資料核對（不重讀歷史、維修紀錄、更早的檢測）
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
            repairs, triggers = (None, {}) if is_cloud else self.repair_sources(self.inventory, name, history, prior_year)
            basic = parse_basic_data(self.fetcher.get(basic_urls(self.inventory)['basic'])).values   # 基本資料一律重讀核對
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
            sources.uninspected = bridge_list.uninspected_lines(getattr(self, 'prior_scan', None), prior_year)
            sources.special_note = self.access_note.text().strip() if hasattr(self, 'access_note') else ''
            sources.custom_values = self.export_custom_values_map() if hasattr(self, 'export_custom_values_map') else {}
            sources.current_only = is_cloud
            sources.deck = '' if is_cloud else self.read_deck(self.inventory, name)
            report = run_bg(client.sync_bridge, sources) if is_cloud else bridge_list.write(path, sources, BACKUP_DIR)
            if is_cloud:
                report[1:1] = self.check_script_version(client)
                for cache_name in ('_cloud_stats_cache', '_google_catalog_cache'):
                    cache = self.__dict__.get(cache_name)
                    if isinstance(cache, dict):
                        cache.pop(client.url, None)
            from ..core.list_fields import audit_before_sync
            for w in audit_before_sync(self.pairs, self.review, head, current_year=self.this_year(), planned=self.planned_values):
                report.append(f'⚠ 品質快檢提醒：{w}')
            report += [f'⚠ 套用規則修正敘述失敗，這筆用網站原本的敘述寫入：{p}' for p in bridge_list.take_problems()]
            changed = [line for line in report if '與系統' in line and '不同' in line]
            if changed:                                  # 基本資料有變動（例：護欄重建、橋長修正）：提醒人工確認
                report.insert(1, f'⚠ 基本資料有 {len(changed)} 欄與網站不同（已標橘底、加附註，未覆寫）：請確認後手動修改總表')
            pending = self.session_pending()
            if is_cloud:
                report.insert(1, '①②③ 都已完成：填入「系統填寫完成」日期，橋名顯示為黃色' if not pending else
                              '橋名尚未標記系統填寫完成（①②③ 都完成才會填入完成日期）：' + '；'.join(pending))
            else:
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

    def add_report_data(self, sources, name, prior_year):
        """判讀結果資料夾有這座橋本年度的比對 Excel（自己或其他人用 ⑤ 輸出的）：一併寫入本期資料——
        前期觀測劣化改為前期有、本期仍存在的，加上本期新增、已維修、本期淨高。"""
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

    def store_span_table(self, inventory, structures):
        """橋孔資料表（各孔跨距、全寬）補存到剛存的基本資料檔，供「建立前期資料(分跨)」離線輸出各跨全寬。"""
        path = getattr(self, '_last_basic_file', None)
        if not structures or not path or getattr(self, '_last_basic_inventory', '') != str(inventory):
            return
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                data['structures'] = structures
                atomic_write_json(path, data, indent=2, ensure_ascii=False)
        except (OSError, ValueError) as error:
            self.log(f'基本資料檔補存橋孔資料表失敗：{error}')

    def read_deck(self, inventory, name=''):
        """橋面板厚（橋梁總表）：構件 → 橋孔資料表 → 各孔橋面板明細（只讀）。讀不到回傳空白，不影響其他欄位。"""
        if not inventory:
            return ''
        try:
            found = deck_thickness(inventory, self.fetcher.get, self.fetcher.call)
        except (Stopped, SessionExpiredError):
            raise
        except Exception as error:                     # 讀不到橋面板厚不影響其他欄位
            self.log(f'橋梁總表：{name or inventory} 橋面板厚讀取失敗：{error}')
            return ''
        for problem in found['problems']:
            self.log(f'橋梁總表：{name or inventory} 橋面板厚：{problem}')
        self.store_span_table(inventory, found.get('structures') or [])
        values = set(found['spans'].values())
        if len(values) > 1:
            self.log(f"橋梁總表：{name or inventory} 各孔橋面板厚不同（" +
                     '、'.join(f'{k}={v}' for k, v in found['spans'].items()) + f"），總表填最多孔的 {found['value']} m")
        elif not found['value']:
            self.log(f'橋梁總表：{name or inventory} 網站橋面板明細沒有厚度，橋面板厚不填')
        return found['value']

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

