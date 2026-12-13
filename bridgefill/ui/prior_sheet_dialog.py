"""建立前期資料（分跨／不分跨）輸出視窗：選橋、匹配下橋路徑、輸出 Word／PDF／Excel 與前期缺失照片檔。

視窗本身是 PriorSheetDialog（狀態放在屬性、每段介面與每個動作各一個方法）；
主視窗的 prior_sheet_dialog(mode) 只負責開啟它（見 PriorSheetMixin.prior_sheet_dialog）。
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..core.errors import FILE_ERRORS
from ..core.prior_sheet import (
    PRIOR_DOC_DIR, PdfConvertError, build_prior_plan, check_mode_compatibility, detect_multi_span, export_prior_docx,
    export_prior_pdf, export_prior_pdfs, export_prior_photo_docx, export_prior_photo_pdf, export_prior_xlsx,
    load_access_lookup_from_excel, load_access_lookup_from_google, lookup_access_for_scan, lookup_meta_for_scan,
)
from ..core.scheduler import display_township
from ..site.pages import previous_inspection
from ..site.scan import Stopped
from . import theme
from .fetcher import FetchError
from .prior_sheet_text import _extract_clean_township, _short_access_preview
from .progress_ui import BusyProgressDialog, InlineProgressBanner
from .ui_constants import run_bg

DESC_FLAT = (
    '<b>模式：建立前期資料（不分跨）</b> — 純黑白標題加粗排版（<b>不輸出檢測人員與開始／結束照片</b>，基本資料下方含下橋路徑與輔助設備）<br>'
    '・<b>適用範圍</b>：<b>單跨與多跨橋梁皆可輸出不分跨格式</b>，統一依「<b>一、上構部分</b>（含 1.1 特殊橋構件）→ <b>二、下構部分</b>」排列。'
)
DESC_SPAN = (
    '<b>模式：建立前期資料（分跨）</b> — 純黑白標題加粗排版（<b>不輸出檢測人員與開始／結束照片</b>，基本資料下方含下橋路徑與輔助設備）<br>'
    '・<b>防呆規則</b>：<b>僅限多跨橋梁（2 跨以上）勾選輸出</b>；單跨橋梁已自動鎖定不可勾選，請改用「建立前期資料(不分跨)」。<br>'
    '・依「<b>一、上構部分（橋頭側 → 橋尾側 → 整體構件 → 第 1 跨～第 n 跨上構／吊索構件）→ 二、下構部分（橋頭側 → 第 1 跨～第 n 跨（含長度／寬度與漏水伸縮縫）→ 橋尾側）</b>」排列。'
)
NO_LOOKUP_TEXT = '尚未匯入前期總表（可匯入 Excel 或從目前總表帶入下橋路徑與輔助設備）'
MUTED = '#94a3b8'


class PriorSheetDialog(QDialog):
    """建立前期資料視窗。win：主視窗（提供掃描、查橋、紀錄等功能）；mode：'flat' 不分跨／'span' 分跨。"""

    def __init__(self, win, mode: str = 'flat'):
        super().__init__(win)
        self.win = win
        self.mode = 'span' if mode == 'span' else 'flat'
        self.mode_name = '分跨' if self.mode == 'span' else '不分跨'
        self.lookup = None                       # 匯入的前期總表（下橋路徑／輔助設備對照）
        self.entries: list[dict] = []            # 清單中的橋梁
        self.visible_entries: list[dict] = []    # 篩選後顯示的橋梁（與表格列順序相同）
        self.checked_keys: set[str] = set()      # 已勾選（以 entry['path'] 字串為鍵）
        self.scheduled_keys: set[str] = set()    # 排程／總表選橋帶入的橋
        self.cur_bridge = getattr(getattr(win, 'review', None), 'bridge', '') or ''
        self.bold_font = QFont()
        self.bold_font.setBold(True)

        self.setWindowTitle(f'建立前期資料（{self.mode_name}）')
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.addWidget(self._build_banner())
        layout.addWidget(self._build_access_row())
        self.lookup_progress = InlineProgressBanner(self, compact=True)
        layout.addWidget(self.lookup_progress)
        layout.addLayout(self._build_filter_row())
        layout.addWidget(self._build_table(), 1)
        self.status_lbl = QLabel('⏳ 正在載入本機前期資料索引…')
        self.status_lbl.setStyleSheet('color:#475569; font-size:9pt;')
        layout.addWidget(self.status_lbl)
        layout.addWidget(self._build_options())
        layout.addLayout(self._build_buttons())
        # 開啟後立即於背景建立／同步本機前期檔案索引，完成後再套入目前總表基本資料（不阻塞主視窗）
        QTimer.singleShot(20, self._initial_load)
        self.resize(960, 640)

    # ───────────────────────────── 介面 ─────────────────────────────
    def _build_banner(self):
        """頂部說明卡片。"""
        banner = QFrame()
        banner.setObjectName('ExportCard')
        lay = QVBoxLayout(banner)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(4)
        desc = QLabel(DESC_SPAN if self.mode == 'span' else DESC_FLAT)
        desc.setWordWrap(True)
        desc.setStyleSheet('color:#1e3a5f; font-size:9pt;')
        lay.addWidget(desc)
        return banner

    def _build_access_row(self):
        """前期總表匯入列（自動匹配下橋路徑與輔助設備）。"""
        card = QFrame()
        card.setObjectName('BasicBar')
        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(6)
        btn_import = QPushButton('📂 匯入前期總表 Excel 匹配下橋路徑…')
        btn_import.setToolTip('選擇前期或現行橋梁總表 Excel（.xlsx），自動依 二代系統ID／橋梁編號／橋梁名稱 匹配「下橋路徑」與「輔助設備」')
        theme.rule(btn_import)
        btn_current = QPushButton('從目前總表帶入')
        btn_current.setToolTip('直接從「⑥ 橋梁總表」已設定的本機 Excel 或 Google 試算表讀取下橋路徑與輔助設備')
        self.btn_clear_access = QPushButton('清除匯入')
        self.btn_clear_access.setEnabled(False)
        self.access_status = QLabel(NO_LOOKUP_TEXT)
        self.access_status.setStyleSheet('color:#475569; font-size:9pt;')
        lay.addWidget(btn_import)
        lay.addWidget(btn_current)
        lay.addWidget(self.btn_clear_access)
        lay.addWidget(self.access_status, 1)
        btn_import.clicked.connect(self.import_prior_excel)
        btn_current.clicked.connect(lambda: self.load_from_current_list(silent=False))
        self.btn_clear_access.clicked.connect(lambda: self.apply_lookup(None))
        return card

    def _build_filter_row(self):
        """篩選與來源操作列（背景增量索引載入，500+ 座前期檔亦不卡死視窗）。"""
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('篩選鄉鎮、橋名或來源…')
        self.search_edit.setClearButtonEnabled(True)
        self.cb_only_fit = QCheckBox('只顯示多跨橋梁')
        self.cb_only_fit.setChecked(self.mode == 'span')
        self.cb_only_fit.setVisible(self.mode == 'span')
        self.cb_only_fit.setToolTip('防呆篩選：僅顯示符合分跨模式之多跨橋梁（單跨橋梁無法使用分跨）')
        btn_all = QPushButton('全選適用' if self.mode == 'span' else '全選顯示')
        btn_none = QPushButton('全不選')
        btn_pick_list = QPushButton('📋 從總表選橋…')
        btn_pick_list.setToolTip('從本機 Excel 或 Google 橋梁總表勾選橋梁加入清單；尚未掃描前期者於輸出時自動唯讀掃描並產出')
        theme.rule(btn_pick_list)
        btn_sched = QPushButton('★ 優先選取排程橋梁')
        btn_sched.setToolTip('自動帶入目前已加入「排程掃描／監看佇列」的橋梁並優先勾選；尚未掃描者於輸出時自動掃描前期並產出')
        btn_online = QPushButton('從網站即時讀取單座橋…')
        btn_online.setToolTip('已登入 BMS2 時，輸入橋名或二代系統ID 唯讀讀取前期資料並加入清單')
        bar.addWidget(QLabel('篩選：'))
        bar.addWidget(self.search_edit, 1)
        for widget in (self.cb_only_fit, btn_all, btn_none, btn_pick_list, btn_sched, btn_online):
            bar.addWidget(widget)
        self.search_edit.textChanged.connect(lambda _: self.populate_table())
        self.cb_only_fit.toggled.connect(lambda _: self.populate_table())
        btn_all.clicked.connect(lambda: self.select_visible(True))
        btn_none.clicked.connect(lambda: self.select_visible(False))
        btn_pick_list.clicked.connect(self.pick_from_list_bridges)
        btn_sched.clicked.connect(self.pick_scheduled_bridges)
        btn_online.clicked.connect(self.fetch_online_bridge)
        return bar

    def _build_table(self):
        """橋梁清單表格（鄉鎮在前、中間附跨數與下橋路徑匹配狀態）。"""
        table = QTableWidget(0, 8)
        table.setHorizontalHeaderLabels(['選取', '鄉鎮', '橋梁名稱', '跨數', '下橋路徑', '前期日期', '缺失數', '來源位置'])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        header = table.horizontalHeader()
        for col in range(8):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch if col in (2, 4) else QHeaderView.ResizeMode.Fixed)
        for col, width in ((0, 46), (1, 82), (3, 114), (5, 92), (6, 64), (7, 130)):
            table.setColumnWidth(col, width)
        table.itemChanged.connect(self.on_item_changed)
        table.cellDoubleClicked.connect(self.on_double_click)
        self.table = table
        return table

    def _build_options(self):
        """輸出格式、排版選項、前期缺失照片與輸出資料夾。"""
        card = QFrame()
        card.setObjectName('BasicBar')
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        self.cb_docx = QCheckBox('輸出 Word 檔 (.docx)')
        self.cb_docx.setChecked(True)
        self.cb_pdf = QCheckBox('輸出 PDF 檔 (.pdf)')
        self.cb_pdf.setToolTip('由 Word 檔轉成 PDF（需要電腦有 Microsoft Word 或 LibreOffice；多座批次會共用單一 Word 行程加速）')
        self.cb_xlsx = QCheckBox('輸出 Excel 檔 (.xlsx)')
        self.cb_xlsx.setToolTip('純黑白標題加粗版 Excel 檔，方便平板篩選或二次彙整')
        self.cb_merge = QCheckBox('多座橋合併為單一檔案（每座自動換頁）')
        lay.addLayout(self._row(self.cb_docx, self.cb_pdf, self.cb_xlsx, self.cb_merge))

        self.cb_defects_only = QCheckBox('僅輸出有缺失項目（隱藏良好 D=1／無法檢測 E=0）')
        self.cb_check_col = QCheckBox('附加「現場核對」手寫欄（□維持 □異動）')
        self.cb_open_dir = QCheckBox('產出後自動開啟資料夾')
        self.cb_open_dir.setChecked(True)
        lay.addLayout(self._row(self.cb_defects_only, self.cb_check_col, self.cb_open_dir))

        # 另存前期缺失照片檔（依 U 值勾選；與文字前期資料分開輸出，依同一區段順序排列，不放位置表與檢測日期）
        self.cb_photos = QCheckBox('另存前期缺失照片檔：')
        self.cb_photos.setToolTip('另外輸出一份「前期缺失照片」檔（與文字前期資料分開；依分跨／不分跨同一順序排列）。'
                                  '需要左側網站已登入；照片暫存在 workspace\\picture，期間內直接沿用（預設 3 天未使用自動清除）。')
        self.cb_photo_u = {u: QCheckBox(f'U={u}') for u in (1, 2, 3, 4)}
        for u, box in self.cb_photo_u.items():
            box.setChecked(u >= 2)
            box.setEnabled(False)
        self.cb_mark = QCheckBox('含示意圖')
        self.cb_mark.setChecked(True)
        self.cb_mark.setEnabled(False)
        self.cb_mark.setToolTip('網站每筆缺失的第一張多半是構件示意圖（標出位置），多跨橋現場對位用')
        self.cb_photos.toggled.connect(lambda on: [b.setEnabled(on) for b in (*self.cb_photo_u.values(), self.cb_mark)])
        btn_pictures = QPushButton('照片暫存…')
        btn_pictures.setToolTip('下載的前期缺失照片暫存在 workspace\\picture；可查看用量、設定自動清除天數（預設 3 天）或立即清除')
        btn_pictures.clicked.connect(self.win.picture_cache_dialog)
        photo_row = self._row(self.cb_photos, *self.cb_photo_u.values(), self.cb_mark)
        photo_row.addWidget(btn_pictures)
        lay.addLayout(photo_row)

        self.out_dir_edit = QLineEdit(str(PRIOR_DOC_DIR))
        btn_pick_dir = QPushButton('變更資料夾…')
        btn_open_dir = QPushButton('開啟資料夾')
        btn_pick_dir.clicked.connect(self.pick_dir)
        btn_open_dir.clicked.connect(self.open_dir)
        out_row = QHBoxLayout()
        out_row.addWidget(QLabel('輸出資料夾：'))
        out_row.addWidget(self.out_dir_edit, 1)
        out_row.addWidget(btn_pick_dir)
        out_row.addWidget(btn_open_dir)
        lay.addLayout(out_row)
        return card

    @staticmethod
    def _row(*widgets):
        row = QHBoxLayout()
        for widget in widgets:
            row.addWidget(widget)
        row.addStretch()
        return row

    def _build_buttons(self):
        """底部按鈕列。"""
        row = QHBoxLayout()
        row.addStretch()
        btn_cancel = QPushButton('關閉')
        btn_run = QPushButton(f'▶ 產生前期資料（{self.mode_name}）')
        theme.primary(btn_run)
        btn_cancel.clicked.connect(self.reject)
        btn_run.clicked.connect(self.do_export)
        row.addWidget(btn_cancel)
        row.addWidget(btn_run)
        return row

    # ───────────────────────────── 清單狀態 ─────────────────────────────
    @staticmethod
    def _is_unscanned(entry) -> bool:
        return bool(entry.get('scheduled') and not entry.get('has_file') and entry.get('scan') is None)

    @staticmethod
    def _lookup_stub(entry) -> dict:
        if entry.get('scan') is not None:
            return entry['scan']
        inv = str(entry.get('inventory_id') or '').strip()
        return {
            'header': {'橋梁名稱': entry['bridge'], '橋梁編號': entry.get('code', '')},
            'rows': [{'keys': {'inventory_id': inv}}] if inv else [],
        }

    def is_entry_allowed(self, entry) -> bool:
        if self.mode == 'span':
            return bool(entry['is_multi'])
        return True

    def resolve_entry_access(self, entry) -> tuple[str, str]:
        """優先取已匯入總表的下橋路徑／輔助設備，無則沿用本機暫存。"""
        if self.lookup is not None:
            ap, ax = lookup_access_for_scan(self.lookup, self._lookup_stub(entry), entry.get('basic'))
            if ap or ax:
                return ap, ax
        return entry.get('access_path', ''), entry.get('access_aux', '')

    def _find_entry(self, inventory_id, name, strict_str=False):
        def same_id(e):
            value = str(e.get('inventory_id') or '') if strict_str else e.get('inventory_id')
            return inventory_id and value == inventory_id
        return next((e for e in self.entries if same_id(e) or (name and e['bridge'] == name)), None)

    def _new_pending_entry(self, key, name, inventory_id, township, spans, source, sheet):
        """尚未掃描前期的橋（排程或總表選橋帶入；輸出時自動唯讀掃描）。"""
        is_multi = (spans >= 2) if spans else (self.mode == 'span')
        ap, ax = self.win._local_saved_access(name, '')
        return {
            'path': key, 'township': township, 'bridge': name or inventory_id, 'date': '',
            'inventory_id': inventory_id, 'span_count': spans, 'is_multi': is_multi,
            'defects': 0, 'source': source,
            'scan': None, 'basic': {}, 'access_path': ap, 'access_aux': ax,
            'scheduled': True, 'sheet': sheet,
        }

    def inject_scheduled_bridges(self, precheck=True):
        """將目前已進入排程掃描（模式 A／模式 B）的橋梁置頂於清單；本機尚未建檔者標示「★ 排程中（輸出時自動掃描）」。"""
        win = self.win
        sched = win.get_scheduled_bridges() if hasattr(win, 'get_scheduled_bridges') else []
        added_cnt = 0
        for sb in reversed(sched):
            sname = str(sb.get('name') or '').strip()
            sinv = str(sb.get('inventory_id') or '').strip()
            stown = str(sb.get('township') or '').strip()
            sspans = int(sb['spans']) if str(sb.get('spans') or '').isdigit() else 0
            if not sname and not sinv:
                continue
            existing = self._find_entry(sinv, sname, strict_str=True)
            if existing is not None:
                existing['scheduled'] = True
                if sinv and not existing.get('inventory_id'):
                    existing['inventory_id'] = sinv
                if stown and not existing.get('township'):
                    existing['township'] = stown
                if not existing['source'].startswith('★ 排程'):
                    existing['source'] = f"★ 排程・{existing['source']}"
                self.entries.remove(existing)
                self.entries.insert(0, existing)
                key = str(existing['path'])
                self.scheduled_keys.add(key)
                if precheck and self.is_entry_allowed(existing):
                    self.checked_keys.add(key)
            else:
                vkey = f'sched::{sinv or sname}'
                if any(str(e['path']) == vkey for e in self.entries):
                    continue
                entry = self._new_pending_entry(vkey, sname, sinv, stown, sspans,
                                                f"★ {sb.get('source') or '排程'}（輸出時自動掃描）", sb.get('sheet', ''))
                self.entries.insert(0, entry)
                self.scheduled_keys.add(vkey)
                if precheck and self.is_entry_allowed(entry):
                    self.checked_keys.add(vkey)
                added_cnt += 1
        return len(sched), added_cnt

    def update_count(self):
        matched_cnt = sum(1 for e in self.entries if any(self.resolve_entry_access(e)))
        tail = f'目前顯示 {len(self.visible_entries)} 座，已勾選 {len(self.checked_keys)} 座。'
        if self.mode == 'span':
            fit_cnt = sum(1 for e in self.entries if e['is_multi'])
            self.status_lbl.setText(
                f'共 {len(self.entries)} 筆已建檔前期資料（適用分跨之多跨 {fit_cnt} 座｜已匹配下橋路徑 {matched_cnt} 座），{tail}')
        else:
            self.status_lbl.setText(
                f'共 {len(self.entries)} 筆已建檔前期資料（單跨、多跨皆適用｜已匹配下橋路徑 {matched_cnt} 座），{tail}')

    def populate_table(self):
        kw = self.search_edit.text().strip().lower()
        only_fit = self.cb_only_fit.isChecked()
        filtered = []
        for e in self.entries:
            if self.mode == 'span' and only_fit and not e['is_multi']:
                continue
            if kw and kw not in f"{e['township']} {e['bridge']} {e['date']} {e['source']}".lower():
                continue
            filtered.append(e)
        self.visible_entries[:] = filtered
        table = self.table
        table.setUpdatesEnabled(False)
        table.blockSignals(True)
        table.setRowCount(len(filtered))
        for r, e in enumerate(filtered):
            self._fill_row(r, e)
        table.blockSignals(False)
        table.setUpdatesEnabled(True)
        self.update_count()

    def _fill_row(self, r, e):
        """表格第 r 列：選取、鄉鎮、橋名、跨數、下橋路徑、前期日期、缺失數、來源。"""
        table = self.table
        key = str(e['path'])
        allowed = self.is_entry_allowed(e)
        unscanned = self._is_unscanned(e)
        is_current = bool(self.cur_bridge and e['bridge'] == self.cur_bridge)

        chk_item = QTableWidgetItem('')
        chk_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if allowed:
            chk_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Checked if key in self.checked_keys else Qt.CheckState.Unchecked)
        else:
            self.checked_keys.discard(key)
            chk_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Unchecked)
            chk_item.setToolTip('防呆限制：單跨橋梁僅適用「建立前期資料(不分跨)」，不可選擇分跨')
        chk_item.setData(Qt.ItemDataRole.UserRole, key)
        table.setItem(r, 0, chk_item)

        it_town = QTableWidgetItem(e['township'] or '—')
        it_town.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if not allowed:
            it_town.setForeground(QColor(MUTED))
        table.setItem(r, 1, it_town)

        it_name = QTableWidgetItem(e['bridge'] + (' ★目前開啟' if is_current else ''))
        it_name.setFont(self.bold_font)
        if not allowed:
            it_name.setForeground(QColor(MUTED))
        elif is_current:
            it_name.setForeground(QColor('#00549e'))
        table.setItem(r, 2, it_name)

        if e['span_count']:
            span_txt = (f"{e['span_count']} 跨（僅不分跨）" if not allowed
                        else f"{e['span_count']} 跨（{'多跨' if e['is_multi'] else '單跨'}）")
        else:
            span_txt = '待掃描' if unscanned else '—'
        it_span = QTableWidgetItem(span_txt)
        it_span.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if not allowed:
            it_span.setForeground(QColor('#b91c1c'))
        elif unscanned:
            it_span.setForeground(QColor('#9a4d00'))
        else:
            it_span.setForeground(QColor('#0f4c81') if e['is_multi'] else QColor('#1b5e20'))
        table.setItem(r, 3, it_span)

        ap, ax = self.resolve_entry_access(e)
        it_acc = QTableWidgetItem(_short_access_preview(ap, ax))
        if not allowed:
            it_acc.setForeground(QColor(MUTED))
        elif ap or ax:
            it_acc.setForeground(QColor('#1b5e20'))
            tips = ([f'【下橋路徑】\n{ap}'] if ap else []) + ([f'【輔助設備】\n{ax}'] if ax else [])
            it_acc.setToolTip('\n\n'.join(tips))
        else:
            it_acc.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_acc.setForeground(QColor(MUTED))
        table.setItem(r, 4, it_acc)

        for col, text in ((5, e['date'] or ('待掃描' if unscanned else '—')),
                          (6, '待掃描' if unscanned else f"{e['defects']} 筆")):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if not allowed:
                item.setForeground(QColor(MUTED))
            table.setItem(r, col, item)

        it_src = QTableWidgetItem(e['source'])
        if not allowed:
            it_src.setForeground(QColor(MUTED))
        table.setItem(r, 7, it_src)

        if key in self.checked_keys:
            self._paint_row(r, True)

    def _paint_row(self, r, checked):
        """勾選列整列淡藍底、橋名藍字；取消勾選恢復一般樣式。"""
        table = self.table
        bg = QColor(theme.adapt_bg('#dbeafe')) if checked else QColor(0, 0, 0, 0)
        for col in range(table.columnCount()):
            cell = table.item(r, col)
            if cell is not None:
                cell.setBackground(bg)
        if table.item(r, 2) is not None:
            table.item(r, 2).setForeground(QColor(theme.adapt_fg('#00549e') if checked else theme.tokens()['text']))

    # ───────────────────────────── 前期總表（下橋路徑） ─────────────────────────────
    def apply_lookup(self, lookup_dict):
        self.lookup = lookup_dict
        self.btn_clear_access.setEnabled(lookup_dict is not None)
        if lookup_dict is None:
            self.access_status.setText(NO_LOOKUP_TEXT)
            self.access_status.setStyleSheet('color:#475569; font-size:9pt;')
        else:
            hit = sum(1 for e in self.entries
                      if any(lookup_access_for_scan(lookup_dict, self._lookup_stub(e), e.get('basic'))))
            self.access_status.setText(
                f"✓ 已載入《{lookup_dict['source']}》（含 {lookup_dict['with_access']} 筆下橋路徑，已匹配本清單 {hit}／{len(self.entries)} 座）"
            )
            self.access_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:9pt;')
        self.populate_table()

    def import_prior_excel(self):
        start = str(getattr(self.win, 'output_dir', PRIOR_DOC_DIR).parent)
        chosen, _ = QFileDialog.getOpenFileName(self, '匯入前期總表 Excel（匹配下橋路徑與輔助設備）', start, 'Excel 檔 (*.xlsx)')
        if not chosen:
            return
        try:
            lk = load_access_lookup_from_excel(chosen)
        except PermissionError:
            QMessageBox.warning(self, '無法讀取 Excel', '檔案目前正在 Excel 中開啟，請先關閉 Excel 後再匯入。')
            return
        except FILE_ERRORS as err:
            QMessageBox.warning(self, '匯入失敗', f'無法解析前期總表 Excel：{err}')
            return
        if lk['with_access'] == 0:
            QMessageBox.information(self, '匯入前期總表', f'已讀取《{lk["source"]}》，但表中「下橋路徑／輔助設備」皆為空白。')
        self.apply_lookup(lk)

    def load_from_current_list(self, silent: bool = False):
        win = self.win
        use_cloud = getattr(win, 'list_mode_google', None) is not None and win.list_mode_google.isChecked()
        try:
            if use_cloud:
                client = win.google_client()
                if client is None:
                    if not silent:
                        QMessageBox.information(self, '目前總表', '尚未設定 Google 試算表連線，請先到「⑥ 橋梁總表」設定。')
                    return
                cache = win.__dict__.setdefault('_prior_google_lookup_cache', {})
                cached = cache.get(client.url)
                if silent and cached and (datetime.now() - cached[0]).total_seconds() < 300:
                    self.apply_lookup(cached[1])
                    return
                self.access_status.setText('☁ 正在背景讀取 Google 試算表基本資料與下橋路徑…')
                self.lookup_progress.start('☁ 正在背景讀取 Google 試算表基本資料與下橋路徑（期間仍可勾選橋梁）…')
                try:
                    lk = run_bg(load_access_lookup_from_google, client)
                finally:
                    self.lookup_progress.finish()
                cache[client.url] = (datetime.now(), lk)
            else:
                lpath = win.list_path() if hasattr(win, 'list_path') else None
                if not lpath or not Path(lpath).is_file():
                    if not silent:
                        QMessageBox.information(self, '目前總表', '尚未選擇本機總表 Excel，請先使用左側「匯入前期總表 Excel」挑選檔案。')
                    return
                self.lookup_progress.start(f'正在讀取本機總表「{Path(lpath).name}」下橋路徑…')
                try:
                    lk = run_bg(load_access_lookup_from_excel, lpath)
                finally:
                    self.lookup_progress.finish()
        except FILE_ERRORS as err:
            if not silent:
                QMessageBox.warning(self, '讀取失敗', f'無法從目前總表讀取下橋路徑：{err}')
            else:
                self.access_status.setText('尚未自動帶入總表基本資料（可手動點「從目前總表帶入」重試）')
            return
        self.apply_lookup(lk)

    # ───────────────────────────── 勾選 ─────────────────────────────
    def on_item_changed(self, item):
        if item.column() != 0:
            return
        r = item.row()
        if not (0 <= r < len(self.visible_entries)):
            return
        if not self.is_entry_allowed(self.visible_entries[r]):
            self.table.blockSignals(True)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.table.blockSignals(False)
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        is_chk = item.checkState() == Qt.CheckState.Checked
        if is_chk:
            self.checked_keys.add(key)
        else:
            self.checked_keys.discard(key)
        self.table.blockSignals(True)
        self._paint_row(r, is_chk)
        self.table.blockSignals(False)
        self.update_count()

    def on_double_click(self, row, _col):
        if not (0 <= row < len(self.visible_entries)):
            return
        entry = self.visible_entries[row]
        if not self.is_entry_allowed(entry):
            QMessageBox.information(
                self, '跨數防呆提醒',
                f'「{entry["bridge"]}」為單跨橋梁（{entry["span_count"] or 1} 跨），\n'
                '依防呆規則僅適用「建立前期資料(不分跨)」，不可於分跨模式輸出。',
            )
            return
        it = self.table.item(row, 0)
        if it is not None:
            it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)

    def select_visible(self, flag: bool):
        for e in self.visible_entries:
            if flag and not self.is_entry_allowed(e):
                continue
            key = str(e['path'])
            if flag:
                self.checked_keys.add(key)
            else:
                self.checked_keys.discard(key)
        self.populate_table()

    # ───────────────────────────── 加入橋梁 ─────────────────────────────
    def pick_from_list_bridges(self):
        """從本機 Excel 或 Google 橋梁總表多選橋梁加入並優先勾選；本機無快取者於輸出時自動唯讀掃描。"""
        win = self.win
        if not hasattr(win, 'pick_from_bridge_list'):
            QMessageBox.information(self, '從總表選橋', '目前環境未載入橋梁總表選橋模組。')
            return
        picked = win.pick_from_bridge_list(parent=self, single=False,
                                           title=f'從橋梁總表勾選橋梁 — 建立前期資料（{self.mode_name}）')
        if not picked:
            return
        added_checked = 0
        skipped_single = []
        for pb in picked:
            sname = str(pb.get('name') or '').strip()
            sinv = str(pb.get('inventory_id') or pb.get('id') or '').strip()
            ssheet = str(pb.get('sheet') or '').strip()
            m_sp = re.search(r'\d+', str(pb.get('spans') or ''))
            sspans = int(m_sp.group(0)) if m_sp else 0
            if not sname and not sinv:
                continue
            existing = self._find_entry(sinv, sname)
            if existing is not None:
                target, key = existing, str(existing['path'])
            else:
                key = f'list::{sinv or sname}'
                if any(str(e['path']) == key for e in self.entries):
                    continue
                target = self._new_pending_entry(key, sname, sinv, display_township(ssheet), sspans,
                                                 '📋 總表選橋（輸出時自動掃描）', ssheet)
                self.entries.insert(0, target)
            self.scheduled_keys.add(key)
            if self.is_entry_allowed(target):
                self.checked_keys.add(key)
                added_checked += 1
            else:
                skipped_single.append(target['bridge'])
        self.populate_table()
        if skipped_single:
            QMessageBox.information(
                self, '已從總表帶入橋梁（含跨數防呆提醒）',
                f'已勾選 {added_checked} 座適用橋梁。\n\n'
                f'以下 {len(skipped_single)} 座為單跨橋梁，依防呆規則已略過分跨勾選（請改用不分跨）：\n・'
                + '\n・'.join(skipped_single[:15]),
            )
        elif added_checked:
            theme.show_toast(win, f'✓ 已從總表勾選 {added_checked} 座橋梁', kind='info')

    def pick_scheduled_bridges(self):
        """重新從排程掃描／監看佇列載入橋梁，優先置頂並只勾選排程內的橋梁。"""
        self.checked_keys.clear()
        total_sched, _ = self.inject_scheduled_bridges(precheck=True)
        if total_sched == 0:
            QMessageBox.information(
                self, '排程橋梁清單',
                '目前「排程掃描／監看佇列」內沒有橋梁。\n'
                '請先至頂部「總表／排程掃描」挑選橋梁（模式 A 或模式 B），即可於此一鍵帶入並優先選取。',
            )
            return
        self.populate_table()
        QMessageBox.information(
            self, '已優先選取排程橋梁',
            f'已帶入並優先勾選 {len(self.checked_keys)} 座排程內橋梁（共偵測到 {total_sched} 座排程橋梁）。\n'
            '尚未掃描前期資料的橋梁，會在按下「開始建立前期資料」時自動唯讀掃描後輸出。',
        )

    def _scan_prior(self, bridge):
        """唯讀查歷史並掃描這座橋的前期；沒有前期紀錄回傳 None，否則 (前期紀錄, 掃描資料, 基本資料, 訊息)。"""
        win = self.win
        history = win.history_records(bridge.inventory_id)
        latest = history[0] if history else None
        prior_record = (previous_inspection(history, latest.inspect_id, latest.date)
                        if latest and latest.date.startswith(win.this_year()) else latest)
        if prior_record is None:
            return None
        scan_data, msg = win.cached_scan(prior_record, bridge.name)
        basic = win.fetch_basic_values(bridge.inventory_id, bridge.name, getattr(bridge, 'agency', ''), date=prior_record.date)
        return prior_record, scan_data, basic, msg

    def fetch_online_bridge(self):
        win = self.win
        if getattr(win, 'busy', False):
            QMessageBox.information(self, '忙碌中', '目前正在執行其他掃描任務，請稍候再試。')
            return
        keyword, ok = QInputDialog.getText(
            self, '從網站即時讀取前期資料',
            '輸入橋名或二代系統ID（需已於左側登入 BMS2，全程唯讀）：',
            text=win.bridge_name.text().strip() if hasattr(win, 'bridge_name') else '',
        )
        if not ok or not keyword.strip():
            return
        win.set_busy(True)
        win.stop_requested = False
        prog = BusyProgressDialog(self, '從網站即時讀取前期資料', f'正在查詢「{keyword.strip()}」…', detail='全程唯讀，請稍候',
                                  on_cancel=lambda: setattr(win, 'stop_requested', True)).start()
        try:
            bridge = win.find_bridge(keyword.strip())
            if bridge is None:
                return
            prog.set_step(f'正在讀取「{bridge.name}」歷史檢測紀錄與前期資料…')
            found = self._scan_prior(bridge)
            if found is None:
                prog.finish()
                QMessageBox.information(self, '無前期資料', f'{bridge.name} 目前在系統中沒有前期定期檢測紀錄。')
                return
            prior_record, scan_data, basic, msg = found
            win.log(f'建立前期資料（{self.mode_name}）：{bridge.name} — {msg}')
            is_multi, span_cnt = detect_multi_span(scan_data, basic)
            ap, ax = win._local_saved_access(bridge.name, prior_record.date)
            defects = sum(
                len([d for d in (r.get('defects') or []) if d.get('status') == '缺失' or d.get('deterioration')])
                for r in (scan_data.get('rows') or [])
            )
            virtual_key = f'online::{bridge.inventory_id}::{prior_record.date}'
            self.entries[:] = [e for e in self.entries if str(e['path']) != virtual_key]
            self.entries.insert(0, {
                'path': virtual_key, 'township': _extract_clean_township(scan_data.get('header') or {}, ()),
                'bridge': bridge.name, 'date': prior_record.date, 'span_count': span_cnt, 'is_multi': is_multi,
                'defects': defects, 'source': '網站即時讀取',
                'scan': scan_data, 'basic': basic, 'access_path': ap, 'access_aux': ax,
            })
            prog.finish()
            if self.mode == 'span' and not is_multi:
                QMessageBox.warning(
                    self, '跨數防呆提醒',
                    f'「{bridge.name}」為單跨橋梁（{span_cnt or 1} 跨），已讀取並存檔，\n'
                    '但依防呆規則僅適用「建立前期資料(不分跨)」，請改由不分跨功能輸出。',
                )
            else:
                self.checked_keys.add(virtual_key)
            self.populate_table()
        except (FetchError, PermissionError, ValueError, Stopped) as err:
            prog.finish()
            QMessageBox.warning(self, '讀取失敗', str(err))
        finally:
            prog.finish()
            win.set_busy(False)

    def _initial_load(self):
        if not self.isVisible():
            return
        self.lookup_progress.start('⏳ 正在透過增量索引載入本機前期資料清單…')
        try:
            loaded = run_bg(self.win._discover_prior_entries)
        finally:
            self.lookup_progress.finish()
        if not self.isVisible():
            return
        self.entries[:] = loaded
        self.inject_scheduled_bridges(precheck=True)
        if self.cur_bridge and not self.checked_keys:
            for e in self.entries:
                if e['bridge'] == self.cur_bridge and self.is_entry_allowed(e):
                    ok_strict, _ = check_mode_compatibility(e['is_multi'], self.mode)
                    if ok_strict:
                        self.checked_keys.add(str(e['path']))
                    break
        self.populate_table()
        self.load_from_current_list(silent=True)

    # ───────────────────────────── 輸出資料夾 ─────────────────────────────
    def out_dir(self) -> Path:
        return Path(self.out_dir_edit.text().strip() or str(PRIOR_DOC_DIR))

    def pick_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, '選擇輸出資料夾', self.out_dir_edit.text() or str(PRIOR_DOC_DIR))
        if chosen:
            self.out_dir_edit.setText(chosen)

    def open_dir(self):
        target = self.out_dir()
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ───────────────────────────── 輸出 ─────────────────────────────
    def do_export(self):
        """按「產生前期資料」：檢查 → 補掃描 → 排版計畫 → 照片 → 寫檔 → 回報。"""
        selected = self._checked_for_export()
        if not selected:
            return
        out_dir = self.out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        merge_all = self.cb_merge.isChecked() and len(selected) > 1   # 依勾選數決定（補掃描失敗的橋不影響）
        # 先延遲載入被勾選且本機已有前期檔的全文 JSON（未勾選的 500 座完全不讀磁碟）
        for e in selected:
            if e.get('has_file') and (e.get('scan') is None or e.get('basic') is None):
                self.win._load_entry_full_data(e)
        if any(e.get('scan') is None for e in selected):
            selected = self._scan_missing(selected)
            if not selected:
                return
        plans = self._build_plans(selected)
        photo_opts = self._collect_photos(selected, plans)
        if photo_opts is None:
            return
        created = self._write_files(plans, photo_opts, out_dir, merge_all)
        if created is None:
            return
        self._report_done(created, plans, out_dir)

    def _checked_for_export(self) -> list[dict]:
        """已勾選的橋；不符合模式或沒有選輸出格式時提示並回傳空清單。"""
        title = f'建立前期資料（{self.mode_name}）'
        selected = [e for e in self.entries if str(e['path']) in self.checked_keys]
        if not selected:
            QMessageBox.information(self, title, '請至少勾選一座適用本模式的橋梁，或點上方匯入／即時讀取。')
            return []
        if self.mode == 'span':
            invalid_single = [e['bridge'] for e in selected if not e['is_multi']]
            if invalid_single:
                QMessageBox.warning(
                    self, '跨數防呆攔截',
                    '單跨橋梁不可使用「建立前期資料(分跨)」，請改用「建立前期資料(不分跨)」：\n・' + '\n・'.join(invalid_single),
                )
                return []
        if not self.cb_docx.isChecked() and not self.cb_pdf.isChecked() and not self.cb_xlsx.isChecked():
            QMessageBox.information(self, title, '請至少勾選一種輸出格式（Word、PDF 或 Excel）。')
            return []
        return selected

    def _scan_missing(self, selected: list[dict]) -> list[dict]:
        """勾選的排程橋梁本機還沒有前期掃描檔：先唯讀掃描前期；回傳可以輸出的橋（掃不到的略過並提示）。"""
        win = self.win
        unscanned = [e for e in selected if e.get('scan') is None]
        if getattr(win, 'busy', False):
            QMessageBox.information(self, '忙碌中', '目前正在執行其他掃描任務，請稍候再試。')
            return []
        win.set_busy(True)
        win.stop_requested = False
        scan_failed = []
        scan_prog = BusyProgressDialog(
            self, f'自動唯讀掃描前期資料（{self.mode_name}）', f'準備掃描 {len(unscanned)} 座尚未快取的橋梁…',
            total=len(unscanned), detail='全程唯讀，完成後自動進入排版輸出',
            on_cancel=lambda: setattr(win, 'stop_requested', True),
        ).start()
        try:
            for idx_u, e in enumerate(unscanned, 1):
                if win.stop_requested:
                    scan_failed.append(f"{e['bridge']}（使用者停止）")
                    continue
                if hasattr(win, 'statusBar'):
                    win.statusBar().showMessage(f"建立前期資料自動掃描 {idx_u}／{len(unscanned)}：{e['bridge']}")
                scan_prog.set_step(f"正在掃描第 {idx_u}／{len(unscanned)} 座：{e['bridge']}", idx_u - 1, len(unscanned),
                                   detail='查詢歷史定期檢測與唯讀讀取前期資料…')
                try:
                    bridge = win.find_bridge(e['bridge'], unattended=True, inventory_id=e.get('inventory_id', ''),
                                             township=e.get('sheet') or e.get('township', ''))
                    if bridge is None:
                        scan_failed.append(f"{e['bridge']}（查無橋梁）")
                        continue
                    found = self._scan_prior(bridge)
                    if found is None:
                        scan_failed.append(f"{e['bridge']}（系統無前期檢測紀錄）")
                        continue
                    prior_record, scan_data, basic, msg = found
                    e['scan'] = scan_data
                    e['basic'] = basic
                    e['inventory_id'] = bridge.inventory_id
                    e['date'] = prior_record.date
                    e['is_multi'], e['span_count'] = detect_multi_span(scan_data, basic)
                    e['township'] = e.get('township') or _extract_clean_township(scan_data.get('header') or {}, ())
                    win.log(f'建立前期資料（{self.mode_name}・排程自動掃描）：{bridge.name} — {msg}')
                    scan_prog.set_step(f"已完成第 {idx_u}／{len(unscanned)} 座：{bridge.name}", idx_u, len(unscanned))
                except (FetchError, PermissionError, ValueError, Stopped) as err:
                    scan_failed.append(f"{e['bridge']}（{err}）")
                    win.log(f"建立前期資料自動掃描失敗（{e['bridge']}）：{err}")
        finally:
            scan_prog.finish()
            win.set_busy(False)
        self.populate_table()
        selected = [e for e in selected if e.get('scan') is not None]
        if self.mode == 'span':
            invalid_after = [e['bridge'] for e in selected if not e['is_multi']]
            if invalid_after:
                selected = [e for e in selected if e['is_multi']]
                scan_failed.extend(f'{b}（單跨僅適用不分跨）' for b in invalid_after)
        if scan_failed:
            QMessageBox.warning(self, '部分排程橋梁略過', '以下橋梁未能產出：\n・' + '\n・'.join(scan_failed))
        return selected

    def _build_plans(self, selected: list[dict]):
        defects_only = self.cb_defects_only.isChecked()
        plans = []
        for e in selected:
            ap, ax = self.resolve_entry_access(e)
            lmeta = lookup_meta_for_scan(self.lookup, e['scan'], e['basic']) if self.lookup else {}
            plans.append(build_prior_plan(
                e['scan'], e['basic'], mode=self.mode, defects_only=defects_only, access_path=ap, access_aux=ax,
                list_meta=lmeta, fallback_township=e.get('township', ''), inventory_id=e.get('inventory_id', ''),
            ))
        return plans

    def _collect_photos(self, selected, plans):
        """另存前期缺失照片：下載照片並回傳輸出參數；沒勾就回傳空 dict，沒勾任何 U 值回傳 None（中止）。"""
        if not self.cb_photos.isChecked():
            return {}
        u_set = {u for u, box in self.cb_photo_u.items() if box.isChecked()}
        if not u_set:
            QMessageBox.information(self, '前期缺失照片', '請至少勾選一個 U 值。')
            return None
        files, notes = self.win.collect_prior_photos(selected, plans, u_set, self)
        if notes:
            QMessageBox.warning(self, '部分照片未取得', '\n'.join(notes[:15]) + ('\n…' if len(notes) > 15 else '')
                                + '\n\n其餘照片照常輸出；缺的照片格會註明。')
        return {'photo_u': u_set, 'photo_files': files, 'include_mark': self.cb_mark.isChecked()}

    def _write_files(self, plans, photo_opts, out_dir: Path, merge_all: bool):
        """輸出 Word／Excel／PDF（合併或逐座）與前期缺失照片檔；回傳產出的檔案，失敗且無檔案時回傳 None。"""
        win, mode_name = self.win, self.mode_name
        check_col = self.cb_check_col.isChecked()
        want_docx, want_xlsx, want_pdf = self.cb_docx.isChecked(), self.cb_xlsx.isChecked(), self.cb_pdf.isChecked()
        created: list[Path] = []
        safe = win.safe_name if hasattr(win, 'safe_name') else (lambda s: str(s).replace('/', '_'))
        stamp = datetime.now().strftime('%Y-%m-%d')
        total_steps = (1 if merge_all else len(plans)) + (1 if want_pdf else 0) + (1 if photo_opts else 0)
        out_prog = BusyProgressDialog(self, f'正在建立前期資料（{mode_name}）', f'準備排版輸出 {len(plans)} 座橋梁…',
                                      total=total_steps, detail='正在產生 Word / Excel / PDF 檔案，請稍候').start()
        step_done = 0
        try:
            if merge_all:
                base_name = safe(f'{stamp}-前期資料彙整-{len(plans)}座({mode_name})')
                out_prog.set_step(f'正在排版彙整檔（{len(plans)} 座橋）…', step_done, total_steps)
                if want_docx:
                    created.append(run_bg(export_prior_docx, plans, out_dir / f'{base_name}.docx', include_check_col=check_col))
                if want_xlsx:
                    created.append(run_bg(export_prior_xlsx, plans, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                step_done += 1
                out_prog.set_step('Word／Excel 排版完成', step_done, total_steps)
                if want_pdf:
                    out_prog.set_step('正在轉換為 PDF 檔案…', step_done, total_steps, detail='呼叫 Word／LibreOffice 轉檔中，請稍候')
                    created.append(run_bg(export_prior_pdf, plans, out_dir / f'{base_name}.pdf', include_check_col=check_col))
                    step_done += 1
                    out_prog.set_step('PDF 轉換完成', step_done, total_steps)
            else:
                pdf_jobs = []
                for idx_p, plan in enumerate(plans, 1):
                    prefix = f'{plan.prior_date}-' if plan.prior_date else ''
                    base_name = safe(f'{prefix}{plan.bridge_name}-前期資料({mode_name})')
                    out_prog.set_step(f'正在排版第 {idx_p}／{len(plans)} 座：{plan.bridge_name}', step_done, total_steps,
                                      detail=f'輸出檔案：{base_name}')
                    if want_docx:
                        created.append(run_bg(export_prior_docx, plan, out_dir / f'{base_name}.docx', include_check_col=check_col))
                    if want_xlsx:
                        created.append(run_bg(export_prior_xlsx, plan, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                    if want_pdf:
                        pdf_jobs.append((plan, out_dir / f'{base_name}.pdf'))
                    step_done += 1
                    out_prog.set_step(f'已完成排版：{plan.bridge_name}', step_done, total_steps)
                if pdf_jobs:
                    out_prog.set_step(f'正在批次轉換 {len(pdf_jobs)} 份 PDF 檔案…', step_done, total_steps,
                                      detail='Word／LibreOffice 轉檔中，完成後將自動提示')
                    created.extend(run_bg(export_prior_pdfs, pdf_jobs, include_check_col=check_col))
                    step_done += 1
                    out_prog.set_step('PDF 批次轉換完成', step_done, total_steps)
            if photo_opts:                                   # 缺失照片另存一份（與文字前期資料分開）
                out_prog.set_step('正在輸出前期缺失照片檔…', step_done, total_steps, detail='照片縮小後放入 Word，請稍候')
                if merge_all:
                    photo_jobs = [(plans, safe(f'{stamp}-前期缺失照片彙整-{len(plans)}座({mode_name})'))]
                else:
                    photo_jobs = [(p, safe(f"{(p.prior_date + '-') if p.prior_date else ''}{p.bridge_name}-前期缺失照片({mode_name})"))
                                  for p in plans]
                for target, name in photo_jobs:
                    if want_docx or not want_pdf:              # 只勾 Excel 時照片仍輸出 Word
                        made = run_bg(export_prior_photo_docx, target, out_dir / f'{name}.docx', **photo_opts)
                        if made:
                            created.append(made)
                    if want_pdf:
                        made = run_bg(export_prior_photo_pdf, target, out_dir / f'{name}.pdf', **photo_opts)
                        if made:
                            created.append(made)
                step_done += 1
                out_prog.set_step('前期缺失照片檔完成', step_done, total_steps)
        except PdfConvertError as err:
            out_prog.finish()
            if not created:
                QMessageBox.warning(self, '無法輸出 PDF', str(err))
                return None
            QMessageBox.warning(self, '部分檔案未轉成 PDF', f'{err}\n\n已產出的檔案仍保留。')
        except OSError as err:
            out_prog.finish()
            QMessageBox.warning(self, '輸出失敗', f'無法寫入檔案（請確認檔案未被 Word 或 PDF 閱讀器開啟）：\n{err}')
            return None
        finally:
            out_prog.finish()
        return created

    def _report_done(self, created, plans, out_dir: Path):
        win, mode_name = self.win, self.mode_name
        win.log(f'建立前期資料（{mode_name}）：已產出 {len(created)} 個檔案至 {out_dir}')
        theme.show_toast(win, f'已產出 {len(created)} 份前期資料（{mode_name}）', 'success')
        if self.cb_open_dir.isChecked():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))
        preview = '\n'.join(f'・{p.name}' for p in created[:15])
        if len(created) > 15:
            preview += f'\n…等共 {len(created)} 個檔案'
        QMessageBox.information(
            self, f'建立前期資料（{mode_name}）完成',
            f'已產出 {len(created)} 個檔案（共 {len(plans)} 座橋）：\n\n{preview}\n\n儲存位置：{out_dir}',
        )
