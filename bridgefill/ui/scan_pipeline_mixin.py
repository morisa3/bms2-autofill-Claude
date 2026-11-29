"""掃描流程、暫存／前期資料存放與審查載入 Mixin（掃描→比對→載入核對）。"""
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
from .browser import PROFILE_DIR, SHORTCUTS, SiteView, make_profile, set_lite
from .fetcher import FetchError, PageFetcher
from .filler import FillError, OPINION_KEY, SiteFiller
from .photo_panel import PhotoPanel
from .review_card import FitView, OneLineLabel, ReviewCard, SiteWindow, WheelSafeCombo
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


class ScanPipelineMixin:
    def current_html(self):
        box = {}
        self.view.page().toHtml(lambda html: box.setdefault('html', html))
        if not self.fetcher.wait_until(lambda: 'html' in box, timeout=10000, interval=100):
            raise FetchError('讀取目前頁面逾時')
        return box['html']

    def save_json(self, header, kind, data):
        date = str(header.get('檢測日期') or '').strip() or datetime.now().strftime('%Y-%m-%d')
        bridge = str(header.get('橋梁名稱') or '').strip()
        if kind == '前期':
            folder = self.store_folder(PRIOR_FOLDER, header.get('管理機關', ''), header=header)
            fname = f'{date}-{bridge}-前期.json'
        elif kind == '基本資料':
            values = data.get('values', {}) if isinstance(data, dict) else {}
            merged_head = dict(header)
            if values.get('county') and not merged_head.get('所在縣市'):
                merged_head['所在縣市'] = values.get('county')
            folder = self.store_folder(BASIC_FOLDER, header.get('管理機關') or header.get('所在地') or values.get('county', ''), header=merged_head)
            fname = f'{date}-{bridge}-基本資料.json'
        elif kind in ('檢測', '本期'):
            if isinstance(data, dict) and isinstance(data.get('header'), dict) and self.list_sheet and not data['header'].get('總表鄉鎮'):
                data['header']['總表鄉鎮'] = self.list_sheet
            folder = self.temp_folder(NOW_DATA_FOLDER, header.get('管理機關', ''), header=header)
            fname = f'{date}-{bridge}-本期.json'
        else:
            folder = self.temp_folder(NOW_DATA_FOLDER, header.get('管理機關', ''), header=header)
            fname = f'{date}-{bridge}-{kind}.json'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in fname)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
        return path

    def scan_and_match(self):
        """掃描左側網站目前開著的本期檢測缺失主頁面。"""
        if self.busy:
            return
        try:
            html = self.current_html()
        except FetchError as error:
            self.log(str(error))
            return
        self.run_pipeline(html)

    def run_by_name(self, name=None):
        """輸入橋名即完成：查詢 → 確認橋梁 → 本期／前期 → 掃描 → 配對。"""
        name = (name if name is not None else self.bridge_name.text()).strip()
        if self.busy:
            return
        if not name:
            QMessageBox.information(self, '開始', '請先輸入橋名。')
            return
        names = split_names(name)
        if len(names) > 1:                       # 多座橋（以、或逗號分隔）：依序掃描，完成後再逐座審查
            self.run_batch(names)
            return
        saved = [item for item in saved_sessions(self.scan_dir, self.review_dir) if item['bridge'] == name]
        if saved and not is_bridge_id(name):
            answer = self.ask_resume(saved[0])
            if answer is None:
                return
            if answer == 'continue':
                self.resume(saved[0]['path'])
                return
        self.stop_requested = False
        self.set_busy(True)
        try:
            self.log(f"查詢{'二代系統ID' if is_bridge_id(name) else '橋名'}：{name}")
            bridges = self.bridges_for(name)
            if not bridges:
                raise ValueError(f'查無「{name}」的定期檢測資料，請確認橋名（或二代系統ID）或改用部分名稱')
            bridge = bridges[0] if not self.needs_pick(bridges, name) else self.choose_bridge(name, bridges)
            if bridge is None:
                self.log('已取消')
                return
            by_exact_id = is_bridge_id(name) and not is_demolished(bridge.name)
            if by_exact_id:
                self.log(f'依二代系統ID {name} 直接開始掃描：{bridge.name}（不需再次確認橋名）')
            else:
                self.log(f'橋梁：{bridge.name}（橋梁系統ID {bridge.inventory_id}），請在左側基本資料確認')
        except (FetchError, PermissionError, ValueError) as error:
            self.log(f'中斷：{error}')
            QMessageBox.warning(self, '開始', str(error))
            return
        finally:
            self.set_busy(False)
        if by_exact_id:
            self.agency, self.place = bridge.agency or '', bridge.place or ''
            self.process_bridge(bridge)
        else:
            self.ask_bridge(bridge)

    def ask_bridge(self, bridge):
        """左側開啟基本資料，上方黃色提示列請使用者確認後才掃描（可捲動網站核對）。"""
        self.pending_bridge = bridge
        self.agency, self.place = bridge.agency or '', bridge.place or ''
        self.show_site(True)
        self.view.open(basic_urls(bridge.inventory_id)['basic'])
        latest = bridge.latest.date if bridge.latest else '—'
        note = ''
        if latest == '—' or not latest.startswith(self.this_year()):
            note = (f'\n※ 網站上還沒有 {self.this_year()} 年的檢測紀錄：確認後會先把最新一期（{latest}）當作前期掃描建檔，'
                    '再重新讀取歷史紀錄；有本年度紀錄才掃描本期，沒有就先停在這裡。')
        self.confirm_text.setText(f'請確認左側基本資料是否為要處理的橋：{bridge.name}｜橋梁系統ID {bridge.inventory_id}｜'
                                  f'{bridge.agency}｜{bridge.place}｜最新檢測 {latest}' + note)
        self.confirm_bar.show()
        self.start_button.setEnabled(False)

    def confirm_bridge(self, accepted):
        bridge, self.pending_bridge = self.pending_bridge, None
        self.confirm_bar.hide()
        self.start_button.setEnabled(True)
        if bridge is None:
            return
        if not accepted:
            self.log('已取消：不是這座橋')
            return
        self.process_bridge(bridge)

    def sheet_of(self, bridge):
        """這座橋在橋梁總表的工作表（鄉鎮資料夾用）：依二代系統ID 找，沒有 ID 時用橋名（只有一座同名才算）。
        總表沒設定或讀不到回傳空白（改用網站的所在鄉區）。總表目錄快取 10 分鐘，本機 Excel 存檔後重讀。"""
        inventory = str(getattr(bridge, 'inventory_id', '') or '').strip()
        name = str(getattr(bridge, 'name', '') or '').strip()
        try:
            cloud = self.list_is_google()
            client = self.google_client() if cloud else None
            path = None if cloud else self.list_path()
            if (cloud and client is None) or (not cloud and (path is None or not path.is_file())):
                return ''
            key = ('google', client.url) if cloud else ('excel', str(path), path.stat().st_mtime)
            cached = getattr(self, '_sheet_catalog', None)
            if not cached or cached[0] != key or (datetime.now() - cached[1]).total_seconds() > 600:
                catalog = load_list_bridges(local_path=path, google_client=client)
                self._sheet_catalog = cached = (key, datetime.now(), catalog.get('bridges') or [])
        except Exception as error:                         # 總表讀不到不影響掃描，只是改用網站的所在鄉區
            self.log(f'總表讀不到，鄉鎮資料夾改用網站的所在鄉區：{error}')
            return ''
        rows = cached[2]
        by_id = [r for r in rows if inventory and str(r.get('inventory_id') or '').strip() == inventory]
        by_name = [r for r in rows if name and str(r.get('name') or '').strip() == name]
        found = by_id or (by_name if len(by_name) == 1 else [])
        return str(found[0].get('sheet') or '').strip() if found else ''

    def process_bridge(self, bridge, show=True, sheet=None):
        """確認後處理一座橋：歷史紀錄 → 本期（沒有本年度紀錄時先建檔前期）→ 掃描並配對。
        show=False（多橋、排程掃描）：不跳對話框、不載入畫面，只存掃描檔。回傳 'scanned'／'prebuilt'／'failed'。
        sheet：這座橋在總表的工作表（依總表掃描時已知）；None 時依二代系統ID 到總表查，不沿用上一座橋的工作表。"""
        self.list_sheet = sheet if sheet is not None else self.sheet_of(bridge)
        self.stop_requested = False
        self.set_busy(True)
        try:
            history = parse_history(self.fetcher.get(history_url(bridge.inventory_id))) or bridge.records
            current = history[0]
            if not current.date.startswith(self.this_year()):
                current = self.prebuild_prior(bridge, history)
                if current is None:
                    self.log(f'仍沒有 {self.this_year()} 年的檢測紀錄：前期已建檔，本期先不掃描')
                    self.summary.setText(NO_CURRENT_TIP.format(bridge=bridge.name, year=self.this_year(), date=history[0].date))
                    if show:
                        QMessageBox.information(self, '前期已建檔', NO_CURRENT_TIP.format(
                            bridge=bridge.name, year=self.this_year(), date=history[0].date))
                    return 'prebuilt'
                self.log(f'已有本年度紀錄 {current.date}，開始掃描本期')
            if not current.edit_url:
                raise ValueError(f'最新一期 {current.date} 沒有「修改」連結，無法讀取（可能不是本公司的檢測）')
            self.log(f'本期：{current.date}（檢測系統ID {current.inspect_id}）')
            html = self.fetcher.get(current.edit_url)
            if show:
                self.view.open(current.edit_url)          # 左側同步顯示本期缺失主頁面
        except (FetchError, PermissionError, ValueError) as error:
            self.log(f'中斷：{bridge.name}：{error}')
            if show:
                QMessageBox.warning(self, '開始', str(error))
            return 'failed'
        except Stopped as error:
            self.log(str(error))
            return 'failed'
        finally:
            self.set_busy(False)
        return 'scanned' if self.run_pipeline(html, show) else 'failed'

    def resume(self, path):
        """接續之前的掃描：讀掃描檔與審查檔，不重新掃描；左側開回本期缺失主頁面。
        送出期間也可以開啟其他已掃描的橋（送出在背景繼續）。"""
        if self.busy and not self.sending:
            message = ('正在掃描、上傳照片或寫入意見，完成（或按「停止」）後才能開啟其他紀錄；'
                       '「② 送出資料」期間則可以開啟')
            self.statusBar().showMessage(message, 8000)
            self.log(message)
            return
        self.load_saved(path)
        county = county_of(self.current_header)
        if county:
            self.log(f"已開啟：{self.current_header.get('橋梁名稱', '')}（{county}），請確認左側網站登入的是這個縣市的帳號")
        if self.current_main:
            self.view.open(self.current_main)
            self.show_site(True)

    def ask_resume(self, item):
        """同一座橋已有掃描紀錄：接續（不重新掃描）或重新掃描。回傳 'continue'／'rescan'／None。"""
        box = QMessageBox(self)
        box.setWindowTitle('已有掃描紀錄')
        box.setText(f'「{item["bridge"]}」已在 {item["updated"]:%m/%d %H:%M} 掃描過：\n{history_text(item)}\n\n'
                    '要接續上次的審查與修改，還是重新掃描？（網站資料有變動時才需要重新掃描）')
        keep = box.addButton('接續上次', QMessageBox.ButtonRole.AcceptRole)
        again = box.addButton('重新掃描', QMessageBox.ButtonRole.DestructiveRole)
        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.exec()
        return {keep: 'continue', again: 'rescan'}.get(box.clickedButton())

    def run_pipeline(self, html, show=True):
        """本期主頁面 HTML → 掃描本期、前期、基本資料 → 配對。show=False：只存掃描檔（多橋、排程）。回傳是否成功。"""
        page = parse_inspection(html)
        if not page.rows or not page.header.get('檢測日期'):
            if show:
                QMessageBox.information(self, '掃描並配對', '目前頁面不是「檢測缺失主頁面」。\n'
                                        '請在上方輸入橋名按「開始」，或在左側網站開到本期的檢測缺失主頁面。')
            else:
                self.log('本期主頁面讀不到缺失或檢測日期，略過')
            return False
        header = page.header
        if getattr(self, 'agency', ''):
            header['管理機關'] = self.agency                # 查詢結果的管理機關（單位主管自動帶入用）
        if getattr(self, 'place', ''):
            header['所在地'] = self.place                   # 查詢結果的所在縣市＋鄉區（歷史紀錄顯示縣市）
        self.stop_requested = False
        self.set_busy(True)
        started = datetime.now()
        options = dict(progress=self.progress, stopped=lambda: self.stop_requested)
        try:
            self.log(f"掃描本期：{header['橋梁名稱']} {header['檢測日期']}")
            current = scan_inspection(html, self.fetcher, **options)
            for key in ('管理機關', '所在地'):
                if header.get(key):
                    current.header[key] = header[key]
            self.save_json(header, '檢測', current.to_dict())
            try:
                record = find_prior(html, self.fetcher)
            except ValueError as error:
                if '沒有更早的檢測' not in str(error):
                    raise
                record = None                         # 第一次檢測（新建橋梁）：沒有前期，仍依規則修正本期
            prior = self.first_inspection_prior(header) if record is None else \
                self.prebuilt_prior(record, header.get('橋梁名稱', ''))
            if record is None:
                self.log('沒有前期檢測紀錄（第一次檢測）：本期缺失全部視為本期新增，依 Excel 規則修正')
            elif prior is not None:
                self.log(f'前期：{record.date}（{record.inspectors}）沿用之前建檔的掃描，不重新掃描')
            else:
                self.log('由歷史紀錄找出前期並掃描')
                prior = scan_record(record, self.fetcher, **options).to_dict()
                for key in ('管理機關', '所在地'):            # 前期掃描沒有管理機關：沿用本期（存放到同一縣市資料夾）
                    if header.get(key) and not prior['header'].get(key):
                        prior['header'][key] = header[key]
                self.save_json(prior['header'], '前期', prior)
                self.log(f'前期：{record.date}（{record.inspectors}）')
            inventory = inventory_id(page)
            basic = scan_basic(inventory, self.fetcher, self.fetcher.call,
                               expected_spans=int(header.get('總橋孔數') or 0) or None) if inventory else {}
            if basic:
                self.save_json(header, '基本資料', basic)
                for problem in basic.get('problems', []):
                    self.log(f'基本資料問題：{problem}')
        except Stopped as error:
            self.log(str(error))
            return False
        except (FetchError, PermissionError, ValueError) as error:
            self.log(f'中斷：{error}')
            if show:
                QMessageBox.warning(self, '掃描並配對', f'掃描中斷：{error}')
            return False
        finally:
            self.set_busy(False)
        failed = [r for r in current.rows if not r.ok] + [r for r in prior.get('rows', []) if not r.get('ok', True)]
        for row in failed:
            row = row if isinstance(row, dict) else row.__dict__
            self.log(f"核對異常：{row.get('component')} {row.get('label')}：{row.get('check')}")
        self.log(f'掃描完成（{(datetime.now() - started).total_seconds():.0f} 秒），核對異常 {len(failed)} 列')
        if show:
            self.load_pairs(prior, current.to_dict())
        return True

    def prebuilt_path(self, date, bridge):
        name = f'{date}-{bridge}-前期.json'
        return self.scan_dir / ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in name)

    def prebuilt_prior(self, record, bridge):
        """已掃描過的前期（同橋、同日期）：前期資料不會再改動，初次建檔後就沿用，不重新掃描
        （2026-11-20 使用者需求；之前只沿用「沒有本年度紀錄」時建檔的前期）。沒有回傳 None。"""
        name = self.prebuilt_path(record.date, bridge).name
        for path in [self.prebuilt_path(record.date, bridge)] + self.stored_files(name, getattr(record, 'agency', '')):
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get('rows'), list) and data.get('header'):
                return data
        return None

    def store_folder(self, kind, agency='', header=None, sheet=''):
        """scan 存放資料夾：scan\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\{pre-brigdedata|pre-brigdeFEdata}。"""
        county = resolve_county(agency, header, fallback=self.login_agency)
        if county != '未分縣市':
            self.login_agency = county
        township = resolve_township_folder(sheet or self.list_sheet, header)
        return scan_bucket(self.store_dir, county, township, kind)

    def temp_folder(self, kind, agency='', header=None, sheet=''):
        """temp 存放資料夾：temp\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\{now-brigdedata|now-check|now-output}。"""
        county = resolve_county(agency, header, fallback=self.login_agency)
        if county != '未分縣市':
            self.login_agency = county
        township = resolve_township_folder(sheet or self.list_sheet, header)
        return temp_bucket(self.temp_dir, county, township, kind)

    def stored_files(self, pattern, agency=''):
        """存放資料夾中符合 pattern 的檔案：只找目前登入縣市（管理機關）的資料夾；不知道縣市時找全部。舊位置（temp\\scan）另計。"""
        agency = government(agency) or self.login_agency
        base = self.store_dir / self.safe_name(agency) if agency else self.store_dir
        found = sorted(base.rglob(pattern), key=lambda p: p.name) if base.is_dir() else []
        if not found and base != self.store_dir and self.store_dir.is_dir():   # 縣市資料夾沒有：找全部（含「未分縣市」）
            found = sorted(self.store_dir.rglob(pattern), key=lambda p: p.name)
        return found

    def prior_files(self, bridge):
        """這座橋的前期掃描檔（舊位置 temp\\scan 與新的存放資料夾），依檔名（日期）排序。"""
        pattern = f'*-{self.safe_name(bridge)}-前期.json'
        found = {p.name: p for p in sorted(self.scan_dir.glob(pattern)) if self.scan_dir.is_dir()}
        for path in self.stored_files(pattern):
            found[path.name] = path
        return [found[k] for k in sorted(found)]

    def fetch_basic_values(self, inventory, name='', agency='', date=''):
        """讀基本資料頁（唯讀）並存一份到 scan\\{縣市政府}\\{表中鄉鎮市}\\pre-brigdeFEdata\\{日期}-{橋名}-基本資料.json。"""
        values = parse_basic_data(self.fetcher.get(basic_urls(inventory)['basic'])).values
        folder = self.store_folder(BASIC_FOLDER, agency or values.get('county', ''), header={'所在縣市': values.get('county', '')})
        try:
            folder.mkdir(parents=True, exist_ok=True)
            stamp = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
            label = self.safe_name(f"{stamp}-{values.get('bridge_name') or name}-基本資料.json")
            (folder / label).write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding='utf-8')
        except OSError as error:
            self.log(f'基本資料存檔失敗：{error}')
        return values

    def first_inspection_prior(self, header):
        """第一次檢測（歷史紀錄沒有更早的檢測）：空白前期（沒有缺失），存在 temp\\scan（只供這次操作），
        不放進 scan\\縣市政府 的前期資料（2026-11-26 使用者需求：仍可依規則修正，不跳錯誤）。"""
        prior = {'header': {'橋梁名稱': header.get('橋梁名稱', ''), '檢測日期': '', '管理機關': header.get('管理機關', ''),
                            '所在地': header.get('所在地', ''), '首次檢測': '是'}, 'rows': [], 'first_inspection': True}
        self.scan_dir.mkdir(parents=True, exist_ok=True)
        path = self.scan_dir / self.safe_name(f"0000-00-00-{header.get('橋梁名稱', '')}-前期.json")   # 接續時找得到前期檔
        path.write_text(json.dumps(prior, ensure_ascii=False, indent=2), encoding='utf-8')
        return prior

    def cached_scan(self, record, bridge):
        """一期檢測的唯讀掃描：已建檔過就沿用（前期資料不會再改動），否則掃描並存檔。回傳 (掃描 dict, 說明)。"""
        saved = self.prebuilt_prior(record, bridge)
        if saved is not None:
            return saved, f'前期 {record.date} 已建檔，不重新掃描'
        scan = scan_record(record, self.fetcher, progress=self.progress, stopped=lambda: self.stop_requested).to_dict()
        scan['prebuilt'] = True
        for key, value in (('管理機關', getattr(record, 'agency', '')), ('所在地', getattr(record, 'place', ''))):
            if value and not scan['header'].get(key):
                scan['header'][key] = value                       # 歷史紀錄的管理機關：存放到正確的縣市資料夾
        self.save_json(scan['header'], '前期', scan)
        return scan, f"前期 {record.date} 建檔完成（缺失 {sum(len(r.get('defects', [])) for r in scan.get('rows', []))} 筆）"

    def this_year(self):
        return str(datetime.now().year)

    def prebuild_prior(self, bridge, history):
        """最新一期不是本年度：把最新一期當作前期先掃描建檔，再重新讀取歷史紀錄看有沒有本年度紀錄。
        回傳本年度紀錄（有的話），沒有回傳 None。"""
        latest = history[0]
        year = self.this_year()
        self.log(f'找不到 {year} 年的檢測紀錄：先以最新一期 {latest.date}（{latest.unit}）作為前期掃描建檔')
        self.summary.setText(f'{bridge.name}：網站上還沒有 {year} 年的定期檢測紀錄。先把最新一期 {latest.date} 當作前期掃描建檔，'
                             '之後建立本年度紀錄時不必再掃描前期。')
        options = dict(progress=self.progress, stopped=lambda: self.stop_requested)
        if self.prebuilt_prior(latest, bridge.name) is not None:
            self.log(f'前期 {latest.date} 已建檔過，不重新掃描')
        else:
            prior = scan_record(latest, self.fetcher, **options).to_dict()
            prior['prebuilt'] = True
            for key, value in (('管理機關', getattr(latest, 'agency', '')), ('所在地', getattr(latest, 'place', ''))):
                if value and not prior['header'].get(key):
                    prior['header'][key] = value
            self.save_json(prior['header'], '前期', prior)
            self.log(f"前期建檔完成：{latest.date}，缺失 {sum(len(r.get('defects', [])) for r in prior.get('rows', []))} 筆")
        self.log('重新讀取歷史定期檢測紀錄，確認是否已有本年度紀錄')
        history = parse_history(self.fetcher.get(history_url(bridge.inventory_id)))
        return next((r for r in history if r.date.startswith(year)), None)

    def progress(self, index, total, label):
        self.statusBar().showMessage(f'掃描中 {index}／{total}：{label}')

    def open_saved(self):
        start = str(self.temp_dir if self.temp_dir.exists() else APP_DIR)
        path, _ = QFileDialog.getOpenFileName(self, '選擇本期掃描檔', start, '本期掃描檔 (*-本期.json *-檢測.json)')
        if path:
            self.load_saved(path)

    def load_saved(self, current_path):
        current_path = Path(current_path)
        current = json.loads(current_path.read_text(encoding='utf-8'))
        head = current.get('header', {})
        if current_path.parent.name == NOW_DATA_FOLDER and not head.get('總表鄉鎮'):
            head['總表鄉鎮'] = current_path.parent.parent.name
        bridge = head.get('橋梁名稱', '')
        priors = sorted(list(current_path.parent.glob(f'*-{bridge}-前期.json')) + self.prior_files(bridge),
                        key=lambda p: p.name)
        if not priors:
            QMessageBox.information(self, '開啟掃描檔', f'找不到 {bridge} 的前期掃描檔（*-{bridge}-前期.json）。')
            return
        prior = json.loads(priors[-1].read_text(encoding='utf-8'))
        self.log(f'開啟掃描檔：{current_path.name}、{priors[-1].name}')
        self.load_pairs(prior, current)

    def load_pairs(self, prior_scan, current_scan):
        self.prior_scan, self.current_scan = prior_scan, current_scan
        result = match_scans(prior_scan, current_scan)
        self.good_unable_rows = [
            dict(r) for r in current_scan.get('rows', [])
            if str(r.get('status', '') or '') in ('良好', '無法檢測')
        ]
        self.order = {(r['keys'].get('component_form'), r['keys'].get('component_id')): i
                      for i, r in enumerate(current_scan.get('rows', []))}
        self.auto_pairs = result.pairs
        self.current_header = dict(current_scan.get('header', {}))
        width = str(self.basic_values_saved().get('width_min', '') or '').strip()
        for pair in result.pairs:                # 引道路堤 AC 缺尺寸時以 最小淨寬 × 5m 估算（fill.shape_remark）
            if pair.current is not None and width:
                pair.current.context['_最小淨寬'] = width
        keys = next((r['keys'] for r in prior_scan.get('rows', []) if r['keys'].get('inspect_id')), {})
        current_keys = next((r['keys'] for r in current_scan.get('rows', []) if r['keys'].get('inspect_id')), {})
        self.current_main = (f"https://bms2.iot.gov.tw/bms3/inspect/inspect/der_content/inspect_id,"
                             f"{current_keys['inspect_id']}/inventory_id,{current_keys.get('inventory_id', '')}/from,result/"
                             ) if current_keys else ''
        self.prior_main = (f"https://bms2.iot.gov.tw/bms3/inspect/inspect/der_content/inspect_id,{keys['inspect_id']}/"
                           f"inventory_id,{keys.get('inventory_id', '')}/from,result/") if keys else ''
        head = current_scan.get('header', {})
        self.list_sheet = head.get('總表鄉鎮', '')      # 開啟的橋沒有記錄工作表時不沿用上一座的
        self.current_header, self.prior_header = dict(head), dict(prior_scan.get('header', {}))
        self.current_header.update(self.written_opinion(self.current_header))   # 已寫入網站的意見為準
        self.opinion_items = []
        self.inventory = current_keys.get('inventory_id', '')
        self.load_photo_plan(head)
        county = resolve_county(head.get('管理機關', ''), head, fallback=self.login_agency)
        township = resolve_township_folder(self.list_sheet, head)
        new_check = check_file_path(self.temp_dir, county, township, head.get('檢測日期', ''), head.get('橋梁名稱', ''))
        legacy_check = review_path(self.review_dir, head.get('橋梁名稱', ''), head.get('檢測日期', ''))
        self.review_file = new_check
        if new_check.exists():
            self.review = Review.load(new_check)
        elif legacy_check.exists():
            self.review = Review.load(legacy_check)
        else:
            self.review = Review(head.get('橋梁名稱', ''), head.get('檢測日期', ''), prior_scan.get('header', {}).get('檢測日期', ''))
        self.apply_review()
        self.log('配對：' + '、'.join(f'{k} {v}' for k, v in result.summary.items()))
        self.fill_items = []
        self.build_fill_plan()                 # 填寫清單同時產生，總表與填寫分頁的狀態一致
        self.overall_filter = TODO if any(self.overall(p)[0] == TODO for p in self.pairs) else '全部'
        self.index = -1
        self.refresh_table()
        self.update_summary()
        self.buttons['export'].setEnabled(True)
        self.refresh_list_status()
        self.load_access()
        self.tabs.setCurrentWidget(self.check_page)
        if self.visible:
            self.open_card(0)                      # 直接從第一筆待處理開始
