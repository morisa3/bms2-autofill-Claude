"""⑥ 橋梁總表批次作業：只整理前期、重新建檔、依總表歸類、已拆除警告、手動配對與批次同步 Mixin。"""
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


class ListBatchMixin:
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

    def basic_only_sources(self, inventory, name):
        """只比對 ID 與基本資料：讀基本資料頁（一頁，唯讀），核對系統資料欄位。"""
        basic = self.fetch_basic_values(inventory, name)
        sources = bridge_list.Sources(str(inventory), {'橋梁名稱': basic.get('bridge_name', '') or name}, basic,
                                      only_basic=True)
        sources.deck = self.read_deck(inventory, name)
        return sources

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
