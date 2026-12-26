"""⑥ 橋梁總表的 Google 試算表：多組連線設定、匯出 xlsx、本機 Excel 比對導入 Google Mixin。"""
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QRadioButton,
    QTableWidget, QVBoxLayout, QWidget,
)

from .google_import_actions import GoogleImportActionsMixin
from ..core.errors import FILE_ERRORS
from ..core.google_sync import GoogleSheetClient, GoogleSyncError, read_profiles, script_version_warning, write_profiles
from ..core.local_files import APP_DIR, EXPORTED_LISTS_DIR, KEYS_DIR
from . import theme
from .progress_ui import run_with_progress
from .ui_constants import roc_year_of


class GoogleListMixin(GoogleImportActionsMixin):
    def list_is_google(self):
        return self.layout_ratios().get('list_mode') == 'google'

    def list_book_name(self):
        """目前同步的總表名稱（存放資料夾的「總表」層）：Google 用連線名稱（預設為試算表名稱），本機用 Excel 檔名；沒設定回傳空白。"""
        try:
            if self.list_is_google():
                return self.google_active() if self.google_client() is not None else ''
            path = self.list_path()
            return path.stem if path else ''
        except FILE_ERRORS:                                   # 設定讀不到不影響存檔，只是不分總表
            return ''

    def google_profiles(self):
        """已存的 Google 試算表連線 {名稱: {url, token}}（可存多個，依試算表名稱命名）。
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
        status = QLabel('請先在 Google 試算表「擴充功能 → Apps Script」貼上 templates\\scripts\\Code.gs 並部署為網頁應用程式。\n'
                        '修改：選連線名稱後直接改網址或金鑰，按「儲存」；亦可將連線設定 .json 直接放入 user_data\\keys\\，開啟程式即自動讀取匹配。')
        status.setWordWrap(True)
        missing_vault = set(self.missing_vault_tokens()) if hasattr(self, 'missing_vault_tokens') else set()
        if active and f'Google 試算表「{active}」' in missing_vault and not token_box.text().strip():
            status.setText(f'⚠ 「{active}」的金鑰儲存於原電腦的 Windows 認證管理員，本機尚未建立。\n'
                           '若此程式資料夾是從其他電腦複製而來，請按「匯入…」載入團隊連線設定檔，或重新貼上金鑰後按「儲存」。')
            status.setStyleSheet('color:#b45309;')
        test_btn = QPushButton('測試連線')

        def run_test():
            client = GoogleSheetClient(url_box.text(), token_box.text())
            try:
                res = run_with_progress(
                    dialog, '測試 Google 試算表連線', '正在連線 Google Apps Script 驗證網址與金鑰…',
                    client.ping, detail='請稍候，連線成功後將自動帶入試算表名稱',
                )
                sheets = '、'.join(res.get('sheets') or [])
                warn = script_version_warning(res, 'Code.gs')
                status.setText(f"✅ 連線成功：{res.get('title', '')}（工作表：{sheets or '無'}）" + (f'\n⚠ {warn}' if warn else ''))
                status.setStyleSheet('color:#b45309;' if warn else 'color:#2e7d32;')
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
            """匯出連線設定（網址＋金鑰＋試算表檢視網址）給團隊：預設全部，可只匯出目前這一組。"""
            current = name_box.currentText().strip()
            if current and url_box.text().strip():
                entry = {'url': url_box.text().strip(), 'token': token_box.text().strip()}
                if sheet_url_box.text().strip():
                    entry['sheet_url'] = sheet_url_box.text().strip()
                elif (profiles.get(current) or {}).get('sheet_url'):
                    entry['sheet_url'] = profiles[current]['sheet_url']
                profiles[current] = entry
            if not profiles:
                QMessageBox.information(dialog, '匯出連線設定', '還沒有任何連線設定。')
                return
            box = QMessageBox(dialog)
            box.setWindowTitle('匯出連線設定')
            box.setText('要匯出哪些連線？\n（檔案含網址與金鑰，請只傳給團隊成員，不要公開分享）')
            every = box.addButton(f'全部（{len(profiles)} 組）', QMessageBox.ButtonRole.AcceptRole)
            one = box.addButton(f'只有「{current}」', QMessageBox.ButtonRole.AcceptRole) if current in profiles else None
            box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() not in (every, one):
                return
            chosen = profiles if box.clickedButton() is every else {current: profiles[current]}
            keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
            keys_folder.mkdir(parents=True, exist_ok=True)
            target, _ = QFileDialog.getSaveFileName(dialog, '匯出 Google 試算表連線設定',
                                                    str(keys_folder / 'Google試算表連線設定.json'), '連線設定 (*.json)')
            if not target:
                return
            write_profiles(target, chosen)
            status.setText(f'已匯出 {len(chosen)} 組連線：{target}')
            status.setStyleSheet('color:#2e7d32;')

        def import_profiles():
            """匯入團隊給的連線設定檔：同名的連線以檔案內容更新（換網址或金鑰時用），其餘新增。"""
            keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
            start_dir = keys_folder if keys_folder.is_dir() and any(keys_folder.glob('*.json')) else APP_DIR
            source, _ = QFileDialog.getOpenFileName(dialog, '匯入 Google 試算表連線設定', str(start_dir), '連線設定 (*.json)')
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
        keys_btn = QPushButton('金鑰資料夾')
        export_btn.setToolTip('把連線設定（網址與金鑰）存成 JSON 檔（預設存至 user_data\\keys\\），給團隊成員匯入或自動讀取')
        import_btn.setToolTip('匯入團隊給的連線設定檔；同名的連線會更新網址與金鑰（換金鑰時用）')
        keys_btn.setToolTip('開啟 user_data\\keys\\：將 Google 總表或規則表連線 .json 放進此資料夾，開啟程式就會自動讀取匹配')
        export_btn.clicked.connect(export_profiles)
        import_btn.clicked.connect(import_profiles)
        keys_btn.clicked.connect(self.open_keys_folder)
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
        names_row.addWidget(keys_btn)
        form.addLayout(names_row, 0, 2)
        form.addWidget(QLabel('網頁應用程式網址'), 1, 0)
        form.addWidget(url_box, 1, 1, 1, 2)             # 網址很長：佔滿整列，不被截斷
        form.addWidget(QLabel('連線金鑰 Token'), 2, 0)
        form.addWidget(token_box, 2, 1)
        form.addWidget(test_btn, 2, 2)
        form.addWidget(QLabel('試算表網址（檢核）'), 3, 0)
        form.addWidget(sheet_url_box, 3, 1, 1, 2)
        form.setColumnStretch(1, 1)
        layout = QVBoxLayout(dialog)
        layout.addLayout(form)
        layout.addWidget(status)
        layout.addWidget(buttons)
        dialog.resize(820, 260)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            name = name_box.currentText().strip() or 'Google 試算表'
            if url_box.text().strip():
                entry = {'url': url_box.text().strip(), 'token': token_box.text().strip()}
                if sheet_url_box.text().strip():
                    entry['sheet_url'] = sheet_url_box.text().strip()
                profiles[name] = entry
            gone = {*self.google_profiles(), *(self.layout_ratios().get('google_removed') or ())} - set(profiles)
            self.remember_setting('google_removed', sorted(gone))      # 按「刪除」的連線：下次啟動不要又從 keys 載入
            self.remember_setting('google_profiles', profiles)
            self.remember_setting('google_active', name if name in profiles else next(iter(profiles), ''))
            self.use_google_profile(self.google_active())
            self.list_mode_google.setChecked(True)
            self.remember_setting('list_mode', 'google')
            self.refresh_list_status()
        else:
            self.remember_setting('google_profiles', self.google_profiles())   # 取消：不變（含舊版轉換）

    def export_cloud_xlsx(self):
        client = self.google_client()
        if client is None:
            QMessageBox.information(self, '從雲端匯出 Excel', '請先按「設定雲端連線…」輸入 Google Apps Script 網址與金鑰。')
            return
        year = roc_year_of(f'{self.this_year()}-01-01')
        base = self.safe_name(self.google_active() or f'{year}年北雲林自檢橋梁總表')
        target, _ = QFileDialog.getSaveFileName(self, '匯出正式排版總表 Excel',
                                                str(EXPORTED_LISTS_DIR / f'{base}-正式排版.xlsx'), 'Excel 檔 (*.xlsx)')
        if not target:
            return
        self.set_busy(True)
        try:
            summary = run_with_progress(
                self, '從雲端匯出正式排版 Excel', '正在從 Google 試算表讀取全部工作表並套用標準版型…',
                client.export_to_xlsx, target, year=year,
                detail=f'目標檔案：{Path(target).name}',
            )
        except GoogleSyncError as error:
            self.log(f'雲端匯出失敗：{error}')
            QMessageBox.warning(self, '從雲端匯出 Excel', str(error))
            return
        finally:
            self.set_busy(False)
        self.log('雲端匯出正式排版 Excel：' + '；'.join(summary))
        QMessageBox.information(self, '從雲端匯出 Excel', f'已匯出正式排版總表：\n{target}\n\n' + '\n'.join(summary))

    def import_excel_to_google_dialog(self):
        """工作進度 → 總表工具 → 本機 Excel 比對導入 Google 試算表（v4.10）：
        將原本寫在本機 Excel 總表的已完成檢測橋梁資料，與雲端 Google 試算表逐橋逐欄比對差異，預覽確認後批次寫入雲端。"""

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
            return self._import_excel_to_google_dialog_item_key(d)

        def active_client():
            return self._import_excel_to_google_dialog_active_client(profile_combo=profile_combo, profiles=profiles)

        def update_counts():
            return self._import_excel_to_google_dialog_update_counts(
                btn_write=btn_write,
                count_lbl=count_lbl,
                item_key=item_key,
                state=state,
            )

        def show_details(row_idx):
            return self._import_excel_to_google_dialog_show_details(
                row_idx,
                bold_font=bold_font,
                detail_lbl=detail_lbl,
                detail_tbl=detail_tbl,
                state=state,
            )

        def rebuild_table():
            return self._import_excel_to_google_dialog_rebuild_table(
                bold_font=bold_font,
                detail_tbl=detail_tbl,
                item_key=item_key,
                only_diff_cb=only_diff_cb,
                only_done_cb=only_done_cb,
                sheet_combo=sheet_combo,
                show_details=show_details,
                state=state,
                table=table,
                update_counts=update_counts,
            )

        def recompute_diffs():
            return self._import_excel_to_google_dialog_recompute_diffs(
                dlg=dlg,
                excel_edit=excel_edit,
                item_key=item_key,
                rb_blank=rb_blank,
                rebuild_table=rebuild_table,
                sheet_combo=sheet_combo,
                state=state,
                status_lbl=status_lbl,
            )

        def run_compare():
            return self._import_excel_to_google_dialog_run_compare(
                active_client=active_client,
                dlg=dlg,
                excel_edit=excel_edit,
                recompute_diffs=recompute_diffs,
                state=state,
                status_lbl=status_lbl,
            )

        def pick_excel():
            return self._import_excel_to_google_dialog_pick_excel(dlg=dlg, excel_edit=excel_edit)

        def on_item_changed(item):
            return self._import_excel_to_google_dialog_on_item_changed(
                item,
                item_key=item_key,
                state=state,
                update_counts=update_counts,
            )

        def select_visible(on):
            return self._import_excel_to_google_dialog_select_visible(
                on,
                item_key=item_key,
                state=state,
                table=table,
                update_counts=update_counts,
            )

        def run_write():
            return self._import_excel_to_google_dialog_run_write(
                active_client=active_client,
                btn_compare=btn_compare,
                btn_write=btn_write,
                dlg=dlg,
                item_key=item_key,
                profile_combo=profile_combo,
                progress=progress,
                run_compare=run_compare,
                state=state,
                status_lbl=status_lbl,
            )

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
