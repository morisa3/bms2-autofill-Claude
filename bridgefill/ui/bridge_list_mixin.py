"""⑥ 橋梁總表（本機 Excel 與 Google 試算表同步、前期建檔、跳過流程）Mixin。"""
import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .list_progress_mixin import ListProgressMixin
from .list_setup_mixin import ListSetupMixin
from ..core.errors import READ_ERRORS
from ..core import bridge_list, fill_done, list_template, opinion_state, prior_choice
from ..core.bridge_photos import parse_photo_list, photo_list_url, six_uploaded
from ..core.fill import FAILED, PENDING as FILL_PENDING, READY, REVIEW
from ..core.google_sync import GoogleSyncError, script_version_warning
from ..core.local_files import BACKUP_DIR, SCHEDULE_DIR, SHEETS_DIR, relocated_path
from ..core.matching import KIND_REPAIRED, audit_current_defects, defects_from_scan
from ..core.opinion import entries_from
from ..core.storage import atomic_write_json
from ..site.pages import parse_history, parse_inspection
from ..site.pages_basic import parse_basic_data, parse_repairs
from ..site.scan import Stopped, basic_urls, deck_thickness, history_url, repair_url
from . import theme, year_list
from .layout_widgets import menu_header
from .manual_fix import ManualFix
from .progress_dashboard import ProgressDashboardWidget
from .progress_ui import BusyProgressDialog
from .fetcher import SessionExpiredError
from .fetcher import FetchError
from .filler import OPINION_KEY
from .ui_constants import SKIP_TEXT, repaired_note, roc_year_of, run_bg

OPINION_PENDING = opinion_state.MISSING


class BridgeListMixin(ListProgressMixin, ListSetupMixin):
    def list_path(self):
        return relocated_path(self.layout_ratios().get('list_path', ''))   # 舊版程式資料夾的路徑不存在時改用這一版的

    def load_list_settings(self):
        self.card.set_auto_current(bool(self.layout_ratios().get('auto_current_photos', False)))   # 上次的照片設定
        self.card.set_photo_sides(tuple(self.layout_ratios().get('photo_sides') or ('current',)))
        self.list_auto.setChecked(self.layout_ratios().get('list_auto', True))
        self.list_auto.toggled.connect(self._on_list_auto_toggled)
        self.load_auto_refresh()
        self.refresh_list_status()

    def _on_list_auto_toggled(self, on):
        self.remember_setting('list_auto', bool(on))
        self._update_manual_sync_button()

    def _update_manual_sync_button(self):
        """⑤「輸出到總表」條件按鈕：勾選「同步輸出到總表」時停用，未勾選且有總表目標與開啟橋梁時可用。"""
        btn = self.buttons.get('list_sync')
        if btn is None:
            return
        auto_on = bool(getattr(self, 'list_auto', None) and self.list_auto.isChecked())
        is_cloud = self.list_is_google()
        ready = (self.google_client() is not None) if is_cloud else bool(self.list_path() and self.list_path().is_file())
        current = self.current_header.get('橋梁名稱', '') if getattr(self, 'pairs', None) else ''
        btn.setText('輸出到總表')
        if auto_on:
            btn.setEnabled(False)
            btn.setToolTip('已勾選「同步輸出到總表」，輸出 Excel 時將自動寫入總表（取消勾選即可改用手動輸出到總表）')
        else:
            btn.setEnabled(ready and bool(current) and not self.busy)
            target_txt = f'Google 試算表（{self.google_active()}）' if is_cloud else (self.list_path().name if self.list_path() else '尚未設定總表')
            btn.setToolTip(
                f'將「{current}」手動寫入目前總表目標：{target_txt}' if current
                else f'尚未開啟橋梁（目前總表目標：{target_txt}）'
            )

    def build_list_tab(self):
        """建置「工作進度」共用頁（主視窗頂部第 3 段滑軌：寫入總表設定＋雙軌進度條＋週橋孔預估＋年度建表入口）。"""
        dash = ProgressDashboardWidget(self)
        self.progress_dashboard = dash
        self.list_buttons = {}
        if 'list_sync' in self.buttons:
            self.list_buttons['sync'] = self.buttons['list_sync']
        self.list_label = dash.list_label
        self.list_status = dash.list_status
        self.list_mode_local = dash.list_mode_local
        self.list_mode_google = dash.list_mode_google
        self.list_mode_group = dash.list_mode_group
        self.google_pick = dash.google_pick
        self.cloud_stats_banner = dash.cloud_stats_banner
        self.list_source_buttons = {
            'open': dash.btn_open_target,
            'choose': dash.btn_choose_local,
            'cloud_cfg': dash.btn_cloud_cfg,
            'cloud_stats': dash.btn_calc_progress,
            'cloud_export': dash.btn_cloud_export,
            'scan_dates': dash.btn_scan_dates,
        }
        self.list_batch_frame = dash.list_batch_frame
        self.list_batch_title = dash.list_batch_title
        self.list_batch_stop_btn = dash.list_batch_stop_btn
        self.list_batch_bar = dash.list_batch_bar
        self.list_batch_meta = dash.list_batch_meta
        self.list_batch_detail = dash.list_batch_detail
        self.thermo_table = dash.town_table
        return dash

    def fill_list_tools(self, menu):
        """「工作進度 → 總表工具」：1. 年度總表建立、2. 目前總表修正（先單座、再整批）。"""
        actions = self.menu_actions
        menu_header(menu, '1. 年度總表建立', '#0067c0')
        actions['new_list_workflow'] = menu.addAction('建立新年度總表…', self.open_new_list_workflow_dialog)
        bold = actions['new_list_workflow'].font()
        bold.setBold(True)
        actions['new_list_workflow'].setFont(bold)
        actions['list_resume'] = menu.addAction('接續上次未完成的建立…', lambda: year_list.open_dialog(self, resume=True))
        steps = theme.round_menu(menu.addMenu('單獨執行某一步'))
        actions['custom_schema'] = steps.addAction('編輯縣市總表與自訂欄位…', self.custom_schema_dialog)
        actions['list_template'] = steps.addAction('建立空白總表範本…', self.create_list_template)
        actions['list_import'] = steps.addAction('導入前期總表資料…', self.import_prior_list)
        steps.addSeparator()
        actions['list_ids'] = steps.addAction('比對橋梁ID與基本資料…', lambda: self.batch_basic_ids())
        actions['list_missing'] = steps.addAction('列出缺 ID 的橋…', self.show_missing_ids)
        actions['list_prior'] = steps.addAction('建立前期劣化資料…', lambda: self.batch_prior_only())
        menu_header(menu, '2. 目前總表修正', '#8a4b00')
        actions['new_bridges'] = menu.addAction('新橋建置…', lambda: self.progress_dashboard.new_bridge_bar.open_dialog())
        actions['manual_fix'] = menu.addAction('人工填寫校正…\t比對網站本期資料', lambda: ManualFix(self).open())
        actions['list_rebuild'] = menu.addAction('單筆資料修正…\t重建一座橋的前期', lambda: self.rebuild_prior())
        menu.addSeparator()
        actions['batch_sync'] = menu.addAction('批次同步已掃描的橋…', lambda: self.batch_sync_sessions())
        actions['list_organize'] = menu.addAction('依總表歸類檢測資料…', lambda: self.organize_store())
        actions['excel_to_google'] = menu.addAction('本機 Excel 導入 Google 試算表…', self.import_excel_to_google_dialog)
        menu.aboutToShow.connect(self.refresh_list_tools)

    def refresh_list_tools(self):
        """打開總表工具前：更新待建置座數，以及有沒有可以接續的建立。"""
        waiting = len(self.progress_dashboard.new_bridge_bar.rows)
        self.menu_actions['new_bridges'].setText('新橋建置…\t' + (f'{waiting} 座待建置' if waiting else '選橋掃描基本資料'))
        text = year_list.resume_text(self)
        self.menu_actions['list_resume'].setVisible(bool(text))
        self.menu_actions['list_resume'].setText(f'接續上次未完成的建立…\t{text}')

    def _active_schedule_dir(self) -> Path:
        custom = getattr(self, 'schedule_dir', None)
        path = Path(custom) if custom else SCHEDULE_DIR
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _active_book_name(self) -> str:
        if self.list_is_google():
            return str(self.google_active() or '').strip() or 'Google總表'
        path = self.list_path()
        return path.stem if path else '未命名總表'

    def open_schedule_dir(self):
        """開啟 user_data\\schedule\\ 可遷移掃描進度快取資料夾。"""
        folder = self._active_schedule_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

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
        """更新 ⑥ 寫入總表設定狀態、工作進度快取顯示與 ⑤ 條件按鈕「輸出到總表」啟用狀態。"""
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
            ready_target = bool(self.google_client()) if is_cloud else bool(self.list_path() and self.list_path().is_file())
            if 'cloud_stats' in self.list_source_buttons:
                self.list_source_buttons['cloud_stats'].setVisible(True)
                self.list_source_buttons['cloud_stats'].setEnabled(ready_target and not self.busy)
            if 'scan_dates' in self.list_source_buttons:
                self.list_source_buttons['scan_dates'].setVisible(True)
                self.list_source_buttons['scan_dates'].setEnabled(ready_target and not self.busy)
            open_btn = self.list_source_buttons.get('open')
            if open_btn is not None:
                open_btn.setText('開啟試算表' if is_cloud else '開啟 Excel')
                open_btn.setEnabled(ready_target)
            for widget in (self.progress_dashboard.chk_auto_refresh, self.progress_dashboard.auto_minutes):
                widget.setVisible(is_cloud)
            names = list(self.google_profiles())
            self.google_pick.blockSignals(True)
            self.google_pick.clear()
            self.google_pick.addItems(names)
            self.google_pick.setCurrentText(self.google_active())
            self.google_pick.blockSignals(False)
            self.google_pick.setVisible(is_cloud and bool(names))
            self.list_label.setVisible(not (is_cloud and ready_target))      # 雲端已設定好：左邊的選單就是目前的試算表
        if is_cloud:
            client = self.google_client()
            ready = client is not None
            self.list_label.setText(f'Google 試算表：{self.google_active()}' if ready else '尚未設定 Google Apps Script 連線（請按「同步設定」）')
            self.list_status.setText(self._format_cloud_status_text(client) if ready else '⚠ 尚未設定雲端網址與金鑰')
            cache = self.__dict__.get('_cloud_stats_cache') or {}
            cached_entry = cache.get(getattr(client, 'url', '')) if client else None
            self.render_progress_thermometer(cached_entry, source_label=self.google_active() if ready else '')
            self._update_manual_sync_button()
            return
        path = self.list_path()
        self.list_label.setText(str(path) if path else '尚未選擇本機總表檔（請按「選擇本機 Excel…」，或從「總表工具」建立新總表）')
        counts = self.list_status_counts() if not self.busy else None
        ready = counts is not None
        if path and not ready and not self.busy:
            self.list_status.setText('⚠ 總表檔讀不到（被移動、刪除或正在 Excel 中開啟），請關閉 Excel 或重新選擇')
        elif ready:
            total, with_id, built = counts
            self.list_status.setText(f'共 {total} 座｜已有二代系統ID {with_id} 座｜前期已建檔（序號綠色）{built} 座（按「檢測進度計算」查看各鄉鎮進度）')
        else:
            self.list_status.setText('')
        local_cache = self.__dict__.get('_local_stats_cache') or {}
        cached_local = local_cache.get(str(path)) if path else None
        self.render_progress_thermometer(cached_local, source_label=path.stem if path else '')
        self._update_manual_sync_button()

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

    def chosen_prior(self, inventory, history, before=''):
        """建立新年度總表時替這座橋指定的前期紀錄；沒有指定回傳 None（用最新一期）。"""
        record = prior_choice.chosen(self._active_schedule_dir(), self.this_year(), inventory, history, before or self.this_year())
        if record is not None:
            self.log(f'前期使用指定的 {record.date}（ID {inventory}）')
        return record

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
        left = '' if 'opinion' in skipped else self.opinion_left()
        return pending + ([left] if left else [])

    def opinion_left(self):
        """③ 還沒完成的原因（空白＝完成）：網站沒有意見，或草稿改過／按過寫入但網站內容不同。"""
        entry = self.fill_log.get(OPINION_KEY) if self.fill_log else {}
        return opinion_state.opinion_left(self.current_header.get('檢測員意見', ''), entry, self.review.opinion)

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
        if step in skipped:
            self.maybe_finish_list_sync()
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

    def _current_list_target_desc(self):
        """目前選定的總表目標說明（用於錯誤警告明確指出現在指向哪張試算表／Excel）。"""
        if self.list_is_google():
            active = (self.google_active() if hasattr(self, 'google_active') else '') or 'Google 試算表'
            return f'Google 試算表「{active}」'
        path = self.list_path()
        return f'本機 Excel 總表「{path.name}」' if path is not None else '本機 Excel 總表'

    def _format_list_sync_error(self, error, bridge_name='', inv_id=''):
        """組裝總表寫入失敗的明確提醒：指出目前指向的目標總表；若找不到該橋，醒目提示是否忘了切換試算表。"""
        err_text = str(error or '').strip()
        target_desc = self._current_list_target_desc()
        bridge_desc = f'{bridge_name or "—"}（二代系統ID：{inv_id or "—"}）'
        lines = [
            f'目前寫入目標：{target_desc}',
            f'目前作業橋梁：{bridge_desc}',
            f'失敗原因：{err_text}',
        ]
        if '找不到這座橋' in err_text or '找不到' in err_text:
            lines.append('')
            lines.append('⚠ 可能是目前還停留在其他案子的試算表／總表而忘了切換！')
            lines.append('請先至「工作進度」切換回正確的 Google 試算表或本機總表後，再重新按「輸出 Excel」或「輸出到總表」。')
        return '\n'.join(lines)

    def sync_bridge_list(self, ask=True, warn_on_error=None):
        """把目前開啟的橋同步到清單（本期已建立；支援本機 Excel 與 Google 試算表）。"""
        if warn_on_error is None:
            warn_on_error = ask
        self._last_list_sync_error = ''
        is_cloud = self.list_is_google()
        client = self.google_client() if is_cloud else None
        path = None if is_cloud else self.list_ready(ask)
        if is_cloud and client is None:
            self._last_list_sync_error = '尚未設定 Google 試算表連線'
            if ask or warn_on_error:
                QMessageBox.information(self, 'Google 試算表', '尚未設定 Google Apps Script 網址與金鑰，請先按「同步設定」。')
            return False
        if (not is_cloud and path is None) or not self.pairs:
            return False
        head, name = self.current_header, self.current_header.get('橋梁名稱', '')
        self.set_busy(True)
        bridge_list.take_problems()
        target_label = 'Google 試算表' if is_cloud else '本機 Excel 總表'
        prog = BusyProgressDialog(
            self, f'同步至{target_label}', f'正在整理「{name}」前後期與基本資料…',
            total=3, detail='步驟 1/3：讀取網站最新基本資料與照片狀態',
        ).start()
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
                elif pair.prior is not None and entry is not None:
                    # 同一筆缺失本期 U 升欄（U=2→U=3 等）：也寫入本期新增劣化的對應欄，括號註明升級
                    note = bridge_list.u_upgrade_note(bridge_list.entry_of(pair.prior).u, entry.u)
                    if note:
                        new_items.append((entry, now_year, note))
                elif pair.current is None and pair.prior is not None and (pair.kind == KIND_REPAIRED or pair.prior.repaired):
                    line = bridge_list.member_lines([bridge_list.corrected(pair.prior, self.rules)])[0]
                    repaired_now.append((now_year, f'{line}（{now_year}年{repaired_note(pair.prior)}）'))
            current_scan = getattr(self, 'current_scan', None) or {}      # 目前開啟的本期掃描（護欄高度）
            repairs, triggers = (None, {}) if is_cloud else self.repair_sources(self.inventory, name, history, prior_year)
            prog.set_step(f'正在核對「{name}」網站基本資料…', 1, 3, detail='步驟 2/3：比對橋長、淨寬、護欄高度與基本照片')
            self.refresh_site_opinion()                  # ③ 未完成時先唯讀回讀網站意見（逾時後在網站手動貼上的也算完成）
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
                photos_done=photos, done=self.session_done())
            sources.access_path, sources.access_aux = self.access_texts()
            if not sources.railing and hasattr(self, 'guard_railing_fallback'):
                sources.guard_railing, rail_from = self.guard_railing_fallback()
                if sources.guard_railing:
                    self.log(f'{name}：本期掃描沒有護欄高度，護欄高度不足改用{rail_from}的 {sources.guard_railing}m 判讀')
            sources.uninspected = bridge_list.uninspected_lines(getattr(self, 'prior_scan', None), prior_year)
            sources.special_note = (self.access_note.text().strip() if hasattr(self, 'access_note') else '') \
                or bridge_list.SPECIAL_NONE                # 沒選特殊情況、沒寫補充備註：寫「無」（總表已有內容不覆寫）
            sources.custom_values = self.export_custom_values_map() if hasattr(self, 'export_custom_values_map') else {}
            if hasattr(self, 'slab_girder_zero'):
                sources.custom_values.update(self.slab_girder_zero())
            sources.current_only = is_cloud
            sources.deck = '' if is_cloud else self.read_deck(self.inventory, name)
            prog.set_step(f'正在將「{name}」寫入{target_label}…', 2, 3, detail='步驟 3/3：寫入資料並核對變動欄位，請勿關閉視窗')
            report = run_bg(client.sync_bridge, sources) if is_cloud else run_bg(bridge_list.write, path, sources, BACKUP_DIR)
            prog.set_step(f'已完成寫入{target_label}', 3, 3)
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
            report.insert(1, '①②③ 都已完成：填入「系統填寫完成」日期，橋名改為綠色' if not pending else
                          '橋名尚未改綠色（①②③ 都完成才會）：' + '；'.join(pending))
        except (FetchError, PermissionError, ValueError, bridge_list.ListError, Stopped) as error:
            prog.finish()
            self._last_list_sync_error = str(error)
            self.log(f'橋梁總表同步失敗（{self._current_list_target_desc()}）：{error}')
            if warn_on_error and not isinstance(error, Stopped):
                QMessageBox.warning(
                    self, '橋梁總表寫入失敗（請檢查目標總表）',
                    self._format_list_sync_error(error, name, self.inventory),
                )
            return False
        finally:
            prog.finish()
            self.set_busy(False)
        self.remember_list_sync(pending)
        self.show_list_report(report, ask)
        return True

    def refresh_site_opinion(self):
        """同步總表前：③ 檢測員意見仍判為未完成時，唯讀重新讀取本期主頁面的檢測員意見（不送出、不改網站）。
        網站已有意見（例：寫入逾時後在網站手動貼上）→ 更新目前資料，③ 改判完成，「系統填寫完成」才能填入日期。"""
        if not {OPINION_PENDING, opinion_state.UNSENT} & set(self.session_pending()) or not getattr(self, 'current_main', ''):
            return False
        try:
            html = self.fetcher.get(self.current_main)
        except SessionExpiredError:
            raise
        except READ_ERRORS as error:
            self.log(f'回讀網站檢測員意見失敗（沿用掃描時的內容）：{error}')
            return False
        live = parse_inspection(html).header
        name = self.current_header.get('橋梁名稱', '')
        if str(live.get('橋梁名稱') or '').strip() not in ('', str(name).strip()):
            return False                                 # 讀到的不是這座橋：不採用
        text = str(live.get('檢測員意見') or '').strip()
        if not text:
            return False
        self.current_header['檢測員意見'] = text
        if opinion_state.UNSENT in self.session_pending():
            self.log(f'{name}：網站上的檢測員意見和 ③ 的草稿不同，③ 還沒完成（請到 ③ 寫入網站，或按「認可已完成」）')
            return True
        self.log(f'{name}：網站上已有檢測員意見（回讀確認），③ 視為已完成')
        if hasattr(self, 'update_step_badges'):
            self.update_step_badges()
        return True

    def remember_list_sync(self, pending):
        """記下這次同步總表時還沒完成的步驟：之後 ①②③ 都完成時，可補寫「系統填寫完成」日期。"""
        review = getattr(self, 'review', None)
        if review is None or not hasattr(review, 'list_sync'):
            return
        review.list_sync = {'time': datetime.now().isoformat(timespec='seconds'), 'pending': list(pending or [])}
        if not pending:                                  # 剛填入系統填寫完成日期：歷史紀錄立即標示已填寫（綠色）
            fill_done.record_done(self._active_schedule_dir(), self._active_book_name(), getattr(self, 'inventory', ''),
                                  getattr(self, 'list_sheet', '') or self.current_header.get('總表鄉鎮', ''),
                                  self.current_header.get('橋梁名稱', ''), datetime.now().strftime('%Y-%m-%d'))
            if hasattr(self, '_auto_add') and self.list_is_google():      # 背景重讀一次總表：工作進度跟著更新，也帶回同事的進度
                self._auto_add([self.google_active()])
        if getattr(self, 'review_file', None) is not None:
            try:
                review.save(self.review_file)
            except OSError as error:
                self.log(f'審查紀錄存檔失敗：{error}')

    def maybe_finish_list_sync(self):
        """先前同步總表時 ①②③ 尚未完成、現在都完成了（例：重新送出成功、意見寫入、人工認可）：補寫「系統填寫完成」日期。
        勾選「同步輸出到總表」時自動重新同步（認可 ①② 的橋除外），否則詢問；選「否」之後不再詢問，可按「輸出到總表」手動同步。"""
        state = getattr(getattr(self, 'review', None), 'list_sync', None) or {}
        if not state.get('pending') or state.get('declined') or getattr(self, 'busy', False) or not self.pairs \
                or self.session_pending():
            return False
        name = self.current_header.get('橋梁名稱', '')
        skipped = getattr(self.review, 'skipped', {}) or {}
        if getattr(self, 'list_auto', None) is not None and self.list_auto.isChecked() and 'fix' not in skipped:
            self.log(f'{name}：①②③ 已全部完成（先前同步總表時尚未完成），自動重新同步總表、填入「系統填寫完成」日期')
            return self.sync_bridge_list(ask=False, warn_on_error=self.isVisible())
        answer = QMessageBox.question(
            self, '補寫系統填寫完成',
            f'「{name}」①②③ 已全部完成。\n先前同步總表時尚未完成（{"；".join(state["pending"])}），'
            '總表的「系統填寫完成」還沒有日期。\n\n要現在重新同步總表、填入日期嗎？')
        if answer == QMessageBox.StandardButton.Yes:
            return self.sync_bridge_list(ask=True)
        state['declined'] = datetime.now().isoformat(timespec='seconds')
        self.log(f'{name}：暫不補寫「系統填寫完成」日期（之後可按「輸出到總表」手動同步）')
        if getattr(self, 'review_file', None) is not None:
            try:
                self.review.save(self.review_file)
            except OSError as error:
                self.log(f'審查紀錄存檔失敗：{error}')
        return False

    def add_report_data(self, sources, name, prior_year):
        """判讀結果資料夾有這座橋本年度的比對 Excel（自己或其他人用 ⑤ 輸出的）：一併寫入本期資料——
        前期觀測劣化改為前期有、本期仍存在的，加上本期新增、已維修、本期淨高。"""
        report = next((r for r in map(bridge_list.read_report, bridge_list.report_files(self.output_dir, name))
                       if r is not None and r.current_date[:4] >= self.this_year()), None)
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

    def store_span_table(self, inventory, structures, deck='', bottom=''):
        """橋孔資料表（各孔跨距、全寬）與橋面板厚補存到剛存的基本資料檔，供「建立前期資料(分跨)」離線輸出各跨全寬，
        以及 ⑤ 淨高回推回讀橋面板厚。"""
        path = getattr(self, '_last_basic_file', None)
        if not (structures or deck or bottom) or not path or getattr(self, '_last_basic_inventory', '') != str(inventory):
            return
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                if structures:
                    data['structures'] = structures
                if deck:                                   # 與其他基本資料欄放同一層（掃描檔放 values 內）
                    target = data['values'] if isinstance(data.get('values'), dict) else data
                    target['橋面板厚(m)'] = str(deck)
                if bottom:                                 # 箱涵底板厚（底板(n) 明細）
                    target = data['values'] if isinstance(data.get('values'), dict) else data
                    target['底板厚(m)'] = str(bottom)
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
        except READ_ERRORS as error:                   # 讀不到橋面板厚不影響其他欄位
            self.log(f'橋梁總表：{name or inventory} 橋面板厚讀取失敗：{error}')
            return ''
        for problem in found['problems']:
            self.log(f'橋梁總表：{name or inventory} 橋面板厚：{problem}')
        self.store_span_table(inventory, found.get('structures') or [], found.get('value') or '', found.get('bottom') or '')
        if found.get('bottom'):
            self.log(f"橋梁總表：{name or inventory} 箱涵底板厚 {found['bottom']} m（存入基本資料檔）")
        values = set(found['spans'].values())
        if len(values) > 1:
            self.log(f"橋梁總表：{name or inventory} 各孔橋面板厚不同（" +
                     '、'.join(f'{k}={v}' for k, v in found['spans'].items()) + f"），總表填最多孔的 {found['value']} m")
        elif not found['value']:
            self.log(f'橋梁總表：{name or inventory} 網站橋面板明細沒有厚度，橋面板厚不填')
        return found['value']

    def show_list_report(self, report, ask):
        self.refresh_list_status()
        for line in report:
            self.log(f'橋梁總表：{line}')
        self.statusBar().showMessage('橋梁總表已同步：' + report[0], 10000)
        if ask:
            QMessageBox.information(self, '橋梁總表', '已同步：\n' + '\n'.join(f'・{line}' for line in report[:25]))

