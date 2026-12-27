"""頂部滑軌「工作月報」：依縣市與月份檢視、修改逐日內容，產出月報表與附件。

人工修改先留在畫面，停止輸入一段時間、切換月份或離開頁面時寫回年度報表（workspace\\report）。"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import monthly_attach, monthly_book, monthly_dispatch, monthly_rail, monthly_tags, paper_records
from ..core.errors import FILE_ERRORS
from ..core.fe_store import fe_root
from ..core.fill_done import index_path
from ..core.local_files import MONTHLY_BOOK_DIR, MONTHLY_DIR, MONTHLY_OUTPUT_DIR, PAPER_DIR
from ..core.monthly_calc import HOURS, SUMMARY, MonthReport, bridge_total, checks, month_reports, percent, walk_total
from ..core.monthly_details import load_details
from ..core.monthly_profile import (
    COUNT, COUNTIES, SAME, contract_begin, contract_end, full_town, government_name, load_profile, missing_settings, profile_path, roc_text, save_profile,
)
from ..core.picture_cache import monthly_photo_root, touch
from ..core.prior_sheet_pdf import convert_many_docx_to_pdf, start_batch
from ..core.storage import safe_segment, temp_root_of
from . import theme
from .drawer import slide_from_right
from .feedback import mark
from .fetcher import FetchError, SessionExpiredError
from .monthly_contracts import ContractBox
from .monthly_grid import DIRECTIONS, DOWN, KEY_ROLE, PARTS_ROLE, ReportTable, TagPopup
from .monthly_photos import MonthlyPhotoStore
from .monthly_settings import MonthlySettingsDialog
from .ui_constants import SCAN_DIR, run_bg

MONTHLY_MODE = 5
COUNTY_KEY, PDF_KEY, ENTER_KEY, CONTRACT_KEY = 'monthly_county', 'monthly_pdf', 'monthly_enter', 'monthly_contract_'
WEEKDAYS = '一二三四五六日'
COLUMNS = (('day', '日期', 62), ('am', '上午\n人數', 46), ('pm', '下午\n人數', 46), ('hours', '時數', 52), ('cal', '累計日\n曆天數', 54),
           ('work', '主要工作項目', 300), ('abnormal', '異常狀況', 74), ('action', '因應對策', 74), ('plan', '預定\n進度', 62),
           ('actual', '實際\n進度', 62), ('remark', '備註', 150))
NUMBERS, TEXTS = ('am', 'pm', 'cal'), ('work', 'abnormal', 'action', 'remark')
SAVE_DELAY = 8000                                          # 停止修改多久後寫回年度報表（毫秒）
RESTORE = object()                                         # 改回程式計算值
TONES = {'light': {'auto': '#eef6fe', 'manual': '#fff4cf', 'off': '#eceff4', 'red': '#b42318', 'warn': '#8a5300', 'ok': '#166534'},
         'dark': {'auto': '#1b3047', 'manual': '#4a3d12', 'off': '#263244', 'red': '#fca5a5', 'warn': '#fcd34d', 'ok': '#86efac'}}


def is_percent(name: str) -> bool:
    return name in ('plan', 'actual', 'base') or monthly_dispatch.is_progress(name)


def parse_cell(name: str, text: str):
    """畫面文字 → 儲存值；進度可寫 35.5 或 35.5%。"""
    text = str(text or '').strip()
    if not text:
        return None
    if is_percent(name):
        value = float(text.rstrip('%％ '))
        if not 0 <= value <= 100:
            raise ValueError
        return round(value / 100, 6)
    if name in NUMBERS:
        value = int(text)
        if value < 0:
            raise ValueError
        return value
    return text


class MonthlyPage(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        real, base = Path(win.scan_dir) == SCAN_DIR, Path(win.scan_dir).parent
        self.folders = {'paper': PAPER_DIR if real else base / 'paper', 'book': MONTHLY_BOOK_DIR if real else base / 'report',
                        'output': MONTHLY_OUTPUT_DIR if real else base / 'monthly', 'profile': MONTHLY_DIR if real else base / 'profile'}
        today = date.today()
        self.county, self.year, self.month, self.doc = COUNTIES[0], today.year, today.month, 0
        self.contract = ''                                 # 這個縣市的第幾份合約；空白是第一份
        self.profile, self.data, self.disk, self.pending = {}, {'records': []}, {}, {}
        self.reports: dict[int, MonthReport] = {}
        self.outdated = False                              # 這份合約的年度報表還沒建立，或是舊版面
        self.known_years: tuple = ()
        self.message, self._details = '', {}
        self._drawing = self._loaded = False
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.flush)
        self._build()

    # ---------------------------------------------------------------- 版面
    def _button(self, text, slot, tip=''):
        button = QPushButton(text)
        button.setToolTip(tip)
        button.clicked.connect(lambda _=False: slot())
        return button

    def _panel(self, title):
        frame = QFrame()
        frame.setObjectName('ToolbarCard')
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        label = QLabel(f'<b>{title}</b>')
        lay.addWidget(label)
        return frame, lay, label

    def _build(self):
        bar = theme.FlowLayout(None, hspacing=6, vspacing=5)
        self.county_group, self.county_buttons = QButtonGroup(self), {}
        for county in COUNTIES:
            button = QPushButton(county)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, c=county: self.set_county(c))
            self.county_group.addButton(button)
            self.county_buttons[county] = button
            bar.addWidget(button)
        self.contract_box = ContractBox(self)
        self.contract_box.picked.connect(self.set_contract)
        bar.addWidget(self.contract_box)
        self.month_label = QLabel()
        self.month_label.setMinimumWidth(100)
        self.month_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scan_button = self._button('更新檢測進度', self.scan, '掃描網站檢測日期與檢測人員、讀取總表的系統填寫完成日期，\n自動帶入人數與主要工作項目；清空的格子會重新帶入，有填內容的不會覆蓋')
        self.settings_button = self._button('合約設定…', self.open_settings)
        self.import_button = self._button('匯入舊月報…', self.import_old, '讀取以前手工做的 .xlsx 月報：帶入工程名稱等表頭，以及這個年度各月的內容')
        self.book_button = self._button('開啟年度報表', self.open_book, '用 Excel 開啟整年度報表；在 Excel 改的內容，回到這一頁會讀進來')
        self.pdf_check = QCheckBox('Word 附件另存 PDF')
        self.output_button = self._button('產出本月文件', self.export, '輸出這個月的月報表與附件到 output\\monthly')
        theme.primary(self.output_button)
        for widget in (self._button('◀', lambda: self.move_month(-1), '上個月'), self.month_label,
                       self._button('▶', lambda: self.move_month(1), '下個月'), self.scan_button, self.settings_button,
                       self.import_button, self.book_button, self.pdf_check, self.output_button):
            bar.addWidget(widget)
        head = QWidget()
        head.setLayout(bar)
        self.status = QLabel()
        self.status.setWordWrap(True)

        documents, doc_lay, _title = self._panel('本月文件')
        self.doc_buttons = []
        for index in range(1 + max(map(len, monthly_attach.ATTACHMENTS.values()))):
            button = QPushButton()
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, i=index: self.set_doc(i))
            doc_lay.addWidget(button)
            self.doc_buttons.append(button)
        self.numbers = QLabel()
        self.numbers.setWordWrap(True)
        doc_lay.addWidget(self.numbers)
        self.photos = MonthlyPhotoStore(self.win)

        middle, middle_lay, self.table_title = self._panel('工作月報表')
        self.legend = QLabel()
        self.enter_box = QComboBox()
        self.enter_box.setToolTip('在表格按 Enter 或點快速標籤之後，跳到哪一格（Shift＋Enter 往回）')
        for value, text in DIRECTIONS:
            self.enter_box.addItem('Enter：' + text, value)
        row = QHBoxLayout()
        row.addWidget(self.legend, 1)
        self.mode_box = QComboBox()
        self.mode_box.setToolTip('同預定：實際進度直接等於預定進度\n依完成座數：基本進度＋（已上傳座數 × 占比＋系統填寫完成座數 × 占比）÷ 應檢座數（車行＋人行）× 檢測占比，在「合約設定」調整')
        for value, text in ((SAME, '同預定進度'), (COUNT, '依完成座數')):
            self.mode_box.addItem('實際進度：' + text, value)
        self.mode_box.activated.connect(self._mode_changed)
        row.addWidget(self.mode_box)
        row.addWidget(self.enter_box)
        middle_lay.addLayout(row)
        self.table = ReportTable([c[0] for c in COLUMNS])
        self.table.verticalHeader().hide()
        self.table.setWordWrap(True)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.itemChanged.connect(self._cell_changed)
        self.table.cleared.connect(self.clear_selected)
        self.tags = TagPopup(self)
        self.tags.picked.connect(self.pick_tag)
        self.table.entered.connect(self.show_tags)
        self.table.left.connect(self.tags.hide)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        middle_lay.addWidget(self.table, 1)
        self.summary_box = QWidget()
        box = QVBoxLayout(self.summary_box)
        box.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.summary_title = QLabel()
        self.summary_restore = self._button('改回自動內容', lambda: self.set_value(self._first(), SUMMARY, RESTORE))
        row.addWidget(self.summary_title, 1)
        row.addWidget(self.summary_restore)
        self.summary_edit = QPlainTextEdit()
        self.summary_edit.setMaximumHeight(92)
        self.summary_edit.textChanged.connect(self._summary_changed)
        box.addLayout(row)
        box.addWidget(self.summary_edit)
        middle_lay.addWidget(self.summary_box)

        checks, check_lay, _title = self._panel('產出前檢查')
        self.check_label = QLabel()
        self.check_label.setWordWrap(True)
        self.check_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.check_label)
        check_lay.addWidget(scroll, 1)

        side = QWidget()                                   # 右側由上往下：檢查 → 文件 → 照片暫存
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(6)
        side_lay.addWidget(checks, 1)
        side_lay.addWidget(documents)
        side_lay.addWidget(self.photos)

        parts = QSplitter(Qt.Orientation.Horizontal)
        for widget in (middle, side):
            parts.addWidget(widget)
        parts.setStretchFactor(0, 1)
        parts.setSizes([1090, 280])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(6)
        lay.addWidget(head)
        lay.addWidget(self.status)
        lay.addWidget(parts, 1)

    # ---------------------------------------------------------------- 讀取與計算
    def _first(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def report(self) -> MonthReport:
        return self.reports[self.month]

    @property
    def government(self) -> str:
        return government_name(self.county)

    def book_file(self, year=None) -> Path:
        return monthly_book.book_path(self.folders['book'], self.county, year or self.year)

    def books(self) -> tuple[list[str], list[str]]:
        """（可用的總表, 採用的總表）"""
        names = paper_records.books_of(self.folders['paper'], self.win._active_schedule_dir(), self.government)
        chosen = [n for n in self.profile['books'] if n in names]
        return names, chosen or paper_records.default_books(names, contract_begin(self.profile))

    def activate(self):
        if not self._loaded:
            saved = self.win.layout_ratios()
            self.county = saved.get(COUNTY_KEY) if saved.get(COUNTY_KEY) in COUNTIES else self.county
            self.contract = self._saved_contract()
            self.pdf_check.setChecked(bool(saved.get(PDF_KEY, False)))
            self.pdf_check.toggled.connect(lambda on: self.win.remember_setting(PDF_KEY, bool(on)))
            self.enter_box.setCurrentIndex(max(0, self.enter_box.findData(saved.get(ENTER_KEY, DOWN))))
            self.table.direction = self.enter_box.currentData()
            self.enter_box.currentIndexChanged.connect(self._direction_changed)
            self._loaded = True
        self.reload()

    def reload(self):
        self.photos.refresh()
        self.message, self._details = '', {}
        self.profile = load_profile(self.folders['profile'], self.county, self.contract)
        self.contract_box.refresh(self.contract)
        self.data = paper_records.load_county(self.folders['paper'], self.win._active_schedule_dir(), self.government, self.books()[1])
        try:
            self._read_disk()
        except FILE_ERRORS as error:
            self.disk = {}
            self.message = f'讀不到年度報表：{error}'
        self.recalc()
        if self.doc:
            self._show()
        if not self.message and not missing_settings(self.profile) and self._stale():
            self.flush(force=True)

    def _read_disk(self):
        begin = contract_begin(self.profile)
        first = min(begin.year, self.year) if begin else self.year
        self.disk, known = {}, []
        for year in range(max(first, self.year - 5), self.year + 1):
            path = self.book_file(year)
            saved = monthly_book.read_book(path, self.profile)
            if saved.renamed or saved.added:
                self._adopt_columns(saved)
                saved = monthly_book.read_book(path, self.profile)
            if saved.found:
                self.disk.update(saved.manual)
                known.append(year)
            if year == self.year:
                self.outdated = not saved.found or not saved.current
        self.known_years = tuple(known)

    def _adopt_columns(self, saved):
        """在 Excel 改過派工標題或插入派工欄：合約設定跟著改，新的派工用手動進度。"""
        for name, title in saved.renamed.items():
            monthly_dispatch.rename(self.profile, name, title)
        for title, after, first in reversed(saved.added):
            monthly_dispatch.add(self.profile, title, after, start=roc_text(first))
        save_profile(self.folders['profile'], self.profile)
        self.win.log('[工作月報] 依年度報表更新派工欄位：' + '、'.join([*saved.renamed.values(), *(a[0] for a in saved.added)]))

    def _stale(self) -> bool:
        """年度報表還沒建立，或之後資料、設定、日期有變，需要更新。"""
        begin, path = contract_begin(self.profile), self.book_file()
        if begin is None or self.year < begin.year:         # 往前翻到合約開始前的年度，不建立檔案
            return False
        if self.outdated or not path.is_file():
            return True
        written = path.stat().st_mtime
        sources = [profile_path(self.folders['profile'], self.county, self.contract), *(self.folders['paper'] / safe_segment(self.government)).glob('*.json'),
                   *(index_path(self.win._active_schedule_dir(), book) for book in self.books()[1])]
        return date.fromtimestamp(written) != date.today() or any(p.is_file() and p.stat().st_mtime > written for p in sources)

    def manual(self) -> dict:
        merged = dict(self.disk)
        for key, value in self.pending.items():
            if value is RESTORE:
                merged.pop(key, None)
            else:
                merged[key] = value
        return merged

    def recalc(self):
        self.reports = month_reports(self.profile, self.data, self.manual(), self.year, date.today(), self.known_years)
        self.draw()

    # ---------------------------------------------------------------- 修改與存檔
    def set_value(self, day: date, name: str, value):
        self.pending[day, name] = value
        self.save_timer.start(SAVE_DELAY)
        self.recalc()

    def flush(self, force=False) -> bool:
        """寫回年度報表。先重新讀取檔案，在 Excel 改過的內容一併保留。"""
        self.save_timer.stop()
        if not (self.pending or force) or not self.profile:
            return True
        if missing_settings(self.profile) and not self.pending:
            return True
        try:
            self._read_disk()
            merged = self.manual()
            reports = month_reports(self.profile, self.data, merged, self.year, date.today(), {*self.known_years, self.year})
            monthly_book.write_year(self.book_file(), self.profile, self.data, reports)
        except FILE_ERRORS as error:
            self.message = f'還沒寫回年度報表：{error}'
            self.draw_status()
            return False
        self.pending.clear()
        self.message = ''
        self._read_disk()
        self.recalc()
        return True

    def hideEvent(self, event):
        super().hideEvent(event)
        if self.pending and not event.spontaneous():
            self.flush()

    def _leave(self) -> bool:
        """切換縣市、年度前先存檔；存不了時留在原處，修改不會遺失。"""
        if self.pending and not self.flush():
            QMessageBox.warning(self, '工作月報', self.message)
            return False
        return True

    def set_county(self, county):
        if county != self.county and self._leave():
            self.county, self.doc = county, 0
            self.contract = self._saved_contract()
            self.win.remember_setting(COUNTY_KEY, county)
            self.reload()
        self.county_buttons[self.county].setChecked(True)

    def _saved_contract(self) -> str:
        saved = str(self.win.layout_ratios().get(CONTRACT_KEY + self.county) or '')
        return saved if saved and profile_path(self.folders['profile'], self.county, saved).is_file() else ''

    def set_contract(self, contract, fresh=False):
        self.contract, self.doc = contract, 0
        self.win.remember_setting(CONTRACT_KEY + self.county, contract)
        self.reload()
        if fresh:
            self.open_settings()

    def move_month(self, step):
        month = self.month + step
        if 1 <= month <= 12:
            self.month = month
            self._show()
        elif self._leave():
            self.year, self.month = self.year + step, 12 if step < 0 else 1
            self.reload()
        self.tags.hide()

    def set_doc(self, index):
        self.doc = index
        self.tags.hide()
        self._show()

    def _cell_changed(self, item):
        if self._drawing or item.data(KEY_ROLE) is None:
            return
        day, name = item.data(KEY_ROLE)
        day = date.fromisoformat(day)
        row = self.report.days[item.row()]
        try:
            if name == 'actual' and row.share is not None:  # 只改基本進度，檢測進度照完成座數算
                self._set_base(row, parse_cell('base', item.text()))
                return
            value = parse_cell(name, item.text())
        except ValueError:
            self.table.rejected = True
            QMessageBox.information(self, '工作月報', '人數與天數請填整數，進度請填 0～100（例：35.5），檢測進度加基本進度不能超過 100。')
            self.draw()
            return
        self.set_value(day, name, value)

    def _set_base(self, row, value):
        if value is not None and row.share + value > 1 + 1e-6:
            raise ValueError
        self.pending[row.day, 'actual'] = RESTORE           # 以前直接改總數的，改用檢測＋基本
        self.set_value(row.day, 'base', RESTORE if value is None else value)

    def _names(self, name) -> tuple:
        """一格對應的欄位：實際進度依完成座數計算時，連同基本進度。"""
        return ('actual', 'base') if name == 'actual' else (name,)

    # ---------------------------------------------------------------- 快速標籤與換格
    def _direction_changed(self, _index=0):
        self.table.direction = self.enter_box.currentData()
        self.win.remember_setting(ENTER_KEY, self.table.direction)

    def _mode_changed(self, _index=0):
        """實際進度的算法，每個縣市各自記住；已經改過的格子不變。"""
        mode = self.mode_box.currentData()
        if mode != self.profile['actual_mode']:
            self.profile['actual_mode'] = mode
            save_profile(self.folders['profile'], self.profile)
            self.recalc()
            if not missing_settings(self.profile):
                self.flush(force=True)

    def columns(self) -> list[tuple]:
        """這個縣市、這個月的欄位；派工格式（臺中）把預定、實際進度換成各次派工。"""
        if not monthly_dispatch.by_dispatch(self.profile):
            return list(COLUMNS)
        shown = monthly_dispatch.in_month(self.profile, self.report.days[-1].day)
        return [c for c in COLUMNS if c[0] not in ('plan', 'actual', 'remark')] + [
            (n, monthly_dispatch.title(self.profile, n).replace('工作進度', '\n工作進度'), 66) for n in shown] + [('remark', '備註', 90)]

    def _current(self):
        """目前儲存格的（那一天, 欄位）；不是可輸入的格子時回傳 (None, '')。"""
        row, name = self.table.currentRow(), self.table.name_at(self.table.currentRow(), self.table.currentColumn())
        return (self.report.days[row], name) if name and not self.doc and self.reports else (None, '')

    def show_tags(self):
        if self._drawing:
            return
        day, name = self._current()
        tags = monthly_tags.tags_for(name, self.profile, self.report.days, day, self.manual()) if day else []
        if not tags:
            self.tags.hide()
            return
        self.tags.show_tags(tags, monthly_tags.lines_of(day.value[name], self._numbered(name)), self.table)

    def _numbered(self, name) -> bool:
        return name == 'work' and monthly_dispatch.by_dispatch(self.profile)

    def pick_tag(self, tag):
        day, name = self._current()
        if day is None:
            return
        self.table.setFocus()                              # 正在輸入的內容先存入
        if tag.ask:
            tag = self._with_company(tag)
            if tag is None:
                return
        day = self.report.days[self.table.currentRow()]
        if name in NUMBERS:
            self.set_value(day.day, name, parse_cell(name, tag.text))
            self.table.rejected = False
            self.table.advance()
            return
        plain = name == 'work' and name not in day.manual and not day.done and not day.fills    # 還是預設文字
        value = monthly_tags.toggle(day.value[name], tag.text, plain, self._numbered(name))
        self.set_value(day.day, name, value)
        if tag.cursor >= 0 and tag.text in monthly_tags.lines_of(value, self._numbered(name)):
            self._type_at(value.rfind(tag.text) + tag.cursor)
        else:
            self.show_tags()

    def _with_company(self, tag):
        """第一次用本公司發文字號：問一次並記住（各縣市共用）；取消時回傳 None。"""
        text, ok = QInputDialog.getText(self, '本公司發文字號', '公文號「字第」前面的字（例：測字第1150001號 輸入「測」）：')
        word = monthly_tags.clean_word(text) if ok else ''
        if not word:
            return None
        self.profile['doc_word'] = word
        save_profile(self.folders['profile'], self.profile)
        day, name = self._current()
        renewed = monthly_tags.tags_for(name, self.profile, self.report.days, day, self.manual())
        return next((t for t in renewed if t.text == tag.text.replace('字第', word, 1)), None)

    def _type_at(self, position):
        """標籤裡要補的文號：直接開啟輸入，游標停在該處。"""
        self.table.editItem(self.table.currentItem())
        editor = self.table.editor
        if isinstance(editor, QPlainTextEdit):
            cursor = editor.textCursor()
            cursor.setPosition(position)
            editor.setTextCursor(cursor)

    def clear_selected(self):
        keys = [i.data(KEY_ROLE) for i in self.table.selectedItems() if i.data(KEY_ROLE)]
        for day, name in keys:
            row = self.report.days[date.fromisoformat(day).day - 1]
            for field in self._names(name):
                self.pending[row.day, field] = RESTORE if name == 'actual' and row.share is not None or field == 'base' else None
        if keys:
            self.save_timer.start(SAVE_DELAY)
            self.recalc()
            self.show_tags()

    def _summary_changed(self):
        if not self._drawing and self.reports:
            text = self.summary_edit.toPlainText().strip()
            self.pending[self._first(), SUMMARY] = text
            self.report.summary = text
            self.save_timer.start(SAVE_DELAY)
            self.draw_side()

    def restore_selected(self):
        keys = [i.data(KEY_ROLE) for i in self.table.selectedItems() if i.data(KEY_ROLE)]
        for day, name in keys:
            for field in self._names(name):
                self.pending[date.fromisoformat(day), field] = RESTORE
        if keys:
            self.save_timer.start(SAVE_DELAY)
            self.recalc()

    def _table_menu(self, point):
        if self.doc or not self.table.selectedItems():
            return
        menu = QMenu(self)
        menu.addAction('改回程式計算的內容', self.restore_selected)
        menu.exec(self.table.viewport().mapToGlobal(point))

    # ---------------------------------------------------------------- 畫面
    def tone(self, name) -> QColor:
        return QColor(TONES['dark' if theme.is_dark() else 'light'][name])

    def draw(self):
        if not self.reports:
            return
        self._drawing = True
        self.county_buttons[self.county].setChecked(True)
        self.month_label.setText(f'<b>{self.year - 1911} 年 {self.month} 月</b>')
        titles = ['工作月報表', *(a.title for a in self.attachments)]
        self.doc = self.doc if self.doc < len(titles) else 0
        self.mode_box.setVisible(not self.doc and not monthly_dispatch.by_dispatch(self.profile))
        self.mode_box.setCurrentIndex(self.mode_box.findData(self.profile['actual_mode']))
        self.enter_box.setVisible(not self.doc)
        for index, button in enumerate(self.doc_buttons):
            button.setVisible(index < len(titles))
            button.setText(titles[index] if index < len(titles) else '')
            button.setChecked(index == self.doc)
        self.table_title.setText(f'<b>{titles[self.doc]}</b>')
        self.legend.setText(self.attachments[self.doc - 1].note if self.doc else
                            f'<span style="background:{self.tone("auto").name()}">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;</span> 程式帶入　'
                            f'<span style="background:{self.tone("manual").name()}">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;</span> 人工內容（資料更新不會覆蓋，按右鍵可改回）　'
                            f'<span style="background:{self.tone("off").name()}">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;</span> 休假日')
        self.summary_box.setVisible(not self.doc)
        scroll = self.table.verticalScrollBar().value()
        self._draw_attachment() if self.doc else self._draw_days()
        self.table.verticalScrollBar().setValue(scroll)
        if self.summary_edit.toPlainText().strip() != self.report.summary:
            self.summary_edit.setPlainText(self.report.summary)
        self._drawing = False
        self.draw_side()

    def _headers(self, titles, widths):
        self.table.setColumnCount(len(titles))
        self.table.setHorizontalHeaderLabels(titles)
        for column, width in enumerate(widths):
            self.table.setColumnWidth(column, width)

    def _put(self, row, column, text, color=None, key=None, left=False):
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter))
        if color is not None:
            item.setBackground(color)
        if key:
            item.setData(KEY_ROLE, key)
        if not key:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, column, item)

    def _draw_days(self):
        days, columns = self.report.days, self.columns()
        self.table.names = tuple(c[0] for c in columns)
        self._headers([c[1] for c in columns], [c[2] for c in columns])
        header = self.table.horizontalHeader()
        dispatch = monthly_dispatch.by_dispatch(self.profile)      # 派工格式：工作項目不撐滿，剩下的寬度給備註
        for column, (name, _title, _width) in enumerate(columns):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch if name == ('remark' if dispatch else 'work')
                                        else QHeaderView.ResizeMode.Interactive)
        self.table.capped = self.table.names.index('work') if dispatch else -1
        header.setMinimumSectionSize(40)
        self.table.setRowCount(len(days) + 2)
        for row, day in enumerate(days):
            for column, (name, _title, _width) in enumerate(columns):
                base = self.tone('off') if day.off else self.tone('auto')
                if name == 'day':
                    self._put(row, column, f'{day.day.day}（{WEEKDAYS[day.day.weekday()]}）', base)
                elif name == 'hours':
                    both = [day.value[n] for n in ('am', 'pm')]
                    self._put(row, column, '／'.join(str(n * HOURS) if isinstance(n, int) else '' for n in both) if any(
                        n is not None for n in both) else '', base)
                else:
                    value = day.value[name]
                    text = percent(value, self.profile['decimals']) if is_percent(name) else '' if value is None else value
                    self._put(row, column, text, self.tone('manual') if day.manual.intersection(self._names(name)) else base, (day.day.isoformat(), name),
                              left=name in TEXTS)
                    if name == 'actual' and day.share is not None and value is not None:
                        level = day.value['base'] if 'actual' not in day.manual else max(0, value - day.share)
                        parts = percent(day.share, self.profile['decimals']), percent(level, 4).rstrip('%')
                        item = self.table.item(row, column)
                        item.setData(PARTS_ROLE, parts)
                        item.setToolTip(f'檢測進度 {parts[0]}＋基本進度 {parts[1]}%\n修改時只改基本進度，並從這一天起沿用')
        for offset, (title, people) in enumerate((('本頁合計', self.report.people), ('彙計', self.report.people_total))):
            values = {'day': title, 'am': people[0], 'pm': people[1], 'hours': f'{people[0] * HOURS}／{people[1] * HOURS}'}
            for column, (name, _title, _width) in enumerate(columns):
                self._put(len(days) + offset, column, values.get(name, ''))
        self.table.fit()
        self.table.resizeRowsToContents()

    def _draw_attachment(self):
        attach = self.attachments[self.doc - 1]
        self.table.capped = -1
        rows = attach.rows(self.profile, self.data, self.report, self.details())
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._headers(attach.columns, attach.widths)
        header.setSectionResizeMode(len(attach.columns) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self._put(row, column, value, left=attach.columns[column] == '檢測員意見')
        self.table.resizeRowsToContents()

    # ---------------------------------------------------------------- 附件要用的橋梁資料（臺中）
    @property
    def attachments(self) -> tuple:
        return monthly_attach.ATTACHMENTS.get(self.county, ())

    def details(self) -> dict:
        return self._details.get((self.county, self.year, self.month), {})

    def _need_details(self, exporting=False):
        """讀這台電腦的掃描檔；同一個月只讀一次，重新載入頁面時才再讀。"""
        key = (self.county, self.year, self.month)
        wanted = self.attachments if exporting else self.attachments[self.doc - 1:self.doc] if self.doc else ()
        if key in self._details or not self.reports or not any(a.needs_details for a in wanted):
            return
        store = Path(getattr(self.win, 'store_dir', self.win.scan_dir))
        roots = (temp_root_of(self.win.scan_dir), store, fe_root(store))
        self._details[key] = run_bg(load_details, list(self.report.records), roots, getattr(self.win, 'review_dir', ''))

    def _show(self):
        self._need_details()
        self.draw()

    def draw_side(self):
        report, walk = self.report, walk_total(self.profile, self.data)
        self.numbers.setText(f'車行橋<br>本月完成 <b>{report.done}</b> 座<br>累計完成 <b>{report.total_done}</b> 座<br>'
                             f'應檢 <b>{bridge_total(self.profile, self.data)}</b> 座' + (
                                 f'<br><br>人行橋 <b>{report.walk_done}</b>／<b>{walk}</b> 座<br>（併入進度，附件只列車行橋）' if walk or report.walk_done else ''))
        self.summary_title.setText(f'<b>{"備註說明" if monthly_dispatch.by_dispatch(self.profile) else "當月成果說明"}</b>　' + ('人工內容' if report.summary_manual else '程式帶入，可直接修改'))
        self.summary_restore.setVisible(report.summary_manual)
        marks, lines = {'red': '✕', 'warn': '△', 'ok': '✓'}, []
        for level, text in self.checks():
            lines.append(f'<p style="margin:0 0 9px 0; color:{self.tone(level).name()}">{marks[level]} {text}</p>')
        self.check_label.setText(''.join(lines) or '沒有需要注意的地方')
        self.draw_status()

    def draw_status(self):
        chosen = self.books()[1]
        parts = ['總表：' + ('、'.join(chosen) or '尚無這個縣市的檢測資料'), f'檢測資料到 {self.data.get("scanned_to") or "—"}']
        if self.message:
            parts.append('⚠ ' + self.message)
        elif self.pending:
            parts.append('● 修改尚未存檔（離開頁面時自動存）')
        elif self.book_file().is_file():
            parts.append(f'✓ 已存入 {self.book_file().name}')
        self.status.setText('　｜　'.join(parts))
        self.status.setStyleSheet(f'color:{self.tone("red").name()};' if self.message else '')

    def checks(self):
        found = checks(self.profile, self.data, self.report, date.today(), self.known_years)
        details = self.details()
        lost = [r.get('name', '') for r in self.report.records if details and details.get(str(r.get('key')), {}).get('opinion') is None]
        if lost:
            found.append(('warn', f'{len(lost)} 座在這台電腦沒有本期掃描，附件的檢測員意見與 U≧3 會空白：' + '、'.join(lost[:8])
                          + ('…' if len(lost) > 8 else '')))
        doubt = monthly_attach.rail_unknown(self.profile, self.report, details) if any(a.optional for a in self.attachments) else []
        if doubt:
            found.append(('warn', f'{len(doubt)} 座護欄低於 1.1 公尺，但沒有「緣石或人行道」、檢測員意見也沒寫，沒有列入護欄文件；有人行道的請在 ③ 選「有(地面劃線)」並寫入網站：'
                          + '、'.join(doubt[:8]) + ('…' if len(doubt) > 8 else '')))
        return found

    def _wanted(self) -> list:
        """這次要產出的附件；選擇性附件沒有內容時不產出。"""
        return [a for a in self.attachments if not a.optional or a.rows(self.profile, self.data, self.report, self.details())]

    def _need_photos(self) -> list[str]:
        """下載護欄文件要用的照片（唯讀）到照片暫存，已有的沿用；回傳沒有取得的橋名。"""
        found = monthly_rail.pick([(r, self.details().get(str(r.get('key')), {})) for r in self.report.records]) if any(
            a.optional for a in self.attachments) else []
        root = monthly_photo_root(getattr(self.win, 'store_dir', self.win.scan_dir))
        lost, tried = [], True
        for record, detail in found:
            rail = detail['rail']
            rail['files'] = []
            for url in rail['urls']:
                folder = safe_segment(f'{record.get("inspect_date", "")[:10]}-{record.get("inventory_id") or record.get("name")}')
                file = root / folder / (safe_segment(url.partition('?')[0].rstrip('/').rsplit('/', 1)[-1]) or 'photo.jpg')
                if not (file.is_file() and file.stat().st_size) and tried:
                    try:
                        self.win.fetcher.download_file(url, file)
                    except SessionExpiredError as error:
                        tried = False                      # 登入逾時：其餘不再嘗試
                        self.win.log(f'[工作月報] 護欄照片下載中止：{error}')
                    except (FetchError, *FILE_ERRORS) as error:
                        self.win.log(f'[工作月報] {record.get("name", "")} 護欄照片沒有下載：{error}')
                if file.is_file() and file.stat().st_size:
                    touch(file)
                    rail['files'].append(file)
            if not rail['files']:
                lost.append(record.get('name', ''))
        return lost

    # ---------------------------------------------------------------- 按鈕
    def scan(self):
        if not self._leave():
            return
        self.win.scan_site_inspect_dates(paper_job=paper_records.scan_job(
            self.folders['paper'], self.win._active_schedule_dir(), self.government, self.books()[1], contract_begin(self.profile)))
        self.reload()
        self.refill_blanks()

    def refill_blanks(self):
        """清空的格子重新採用程式內容；有填內容的人工格子不動。"""
        blanks = [key for key, value in self.manual().items() if value in (None, '') and key[0].year == self.year]
        if blanks:
            self.pending.update(dict.fromkeys(blanks, RESTORE))
            self.recalc()
            self.flush()

    def open_settings(self):
        if not self._leave():
            return
        names, chosen = self.books()
        totals = {}
        for sheet, count in (self.data.get('townships') or {}).items():
            town = full_town(self.county, sheet)
            totals[town] = totals.get(town, 0) + count
        people = {name for r in self.data['records'] for name in paper_records.people_of(r.get('inspectors', ''))}
        dialog = MonthlySettingsDialog(self, self.profile, names, chosen, totals, people)
        if slide_from_right(dialog, dialog.width()).exec() == QDialog.DialogCode.Accepted:
            save_profile(self.folders['profile'], dialog.profile)
            self.reload()

    def import_old(self):
        if not self._leave():
            return
        path, _kind = QFileDialog.getOpenFileName(self, f'匯入{self.county} {self.year - 1911} 年度舊月報', '', 'Excel 活頁簿 (*.xlsx *.xls)')
        if path:
            self.import_file(path)

    def import_file(self, path):
        try:
            header, values, months = monthly_book.read_old_report(path, self.year, self.profile)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '匯入舊月報', str(error))
            return
        if not months:
            QMessageBox.information(self, '匯入舊月報', f'檔案裡沒有找到 {self.year - 1911} 年的月報（依每頁右上角「中華民國：○年○月份」判斷）。')
            return
        for title, after in header.pop('dispatch', []):    # 舊月報有、設定裡沒有的派工先設成手動
            if monthly_dispatch.by_dispatch(self.profile):
                monthly_dispatch.add(self.profile, title, after)
        for key, value in header.items():
            if value and (not self.profile[key] or key == 'sign_label'):
                self.profile[key] = value
        save_profile(self.folders['profile'], self.profile)
        if not contract_begin(self.profile) or missing_settings(self.profile):
            QMessageBox.information(self, '匯入舊月報', '表頭已帶入，請先補齊合約設定（日曆天起算日），再匯入各月內容。')
            self.open_settings()
            if missing_settings(self.profile):
                self.reload()
                return
        self.recalc()
        begin, today = contract_begin(self.profile), date.today()
        base = month_reports(self.profile, self.data, {}, self.year, today, self.known_years)
        kept = monthly_book.differences(base, values, begin, today, [
            name for name, plan in monthly_dispatch.used(self.profile).items() if plan['mode'] == monthly_dispatch.BY_HAND])
        first = begin.month if begin.year == self.year else 1
        until = min(today, contract_end(self.profile) or today)          # 合約已結束的月份本來就沒有月報
        last = until.month if self.year == until.year else 12
        lost = [m for m in range(first, last + 1) if m not in months]
        text = f'找到 {"、".join(map(str, months))} 月。與程式計算不同的內容會以人工內容保留，同一格先前的修改會被取代；累計日曆天改由起算日計算。'
        if lost:
            text += f'\n\n沒有找到 {"、".join(map(str, lost))} 月，請檢查那幾頁右上角的年月是否寫對。'
        if QMessageBox.question(self, '匯入舊月報', text + '\n\n要匯入嗎？') != QMessageBox.StandardButton.Yes:
            return
        self.pending.update(kept)
        self.recalc()
        if self.flush():
            theme.show_toast(self, f'已匯入 {len(months)} 個月')

    def open_book(self):
        if not self.flush(force=not self.book_file().is_file()) or not self.book_file().is_file():
            QMessageBox.information(self, '年度報表', self.message or '請先填好合約設定，程式才會建立年度報表。')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.book_file())))

    def output_files(self) -> list[Path]:
        folder = self.folders['output'] / safe_segment(self.government) / f'{self.year - 1911}年{self.month:02d}月'
        mark = f'({safe_segment(self.profile["contract_name"])})' if self.contract else ''
        head = f'{self.year - 1911}年{self.month}月{mark}'
        files = [folder / f'{head}工作月報表.xlsx']
        return files + [folder / f'{head}{a.file}' for a in self._wanted()]

    def export(self):
        if getattr(self.win, 'busy', False):
            QMessageBox.information(self, '工作月報', '目前正在執行其他作業，請等它完成後再產出。')
            return
        if missing_settings(self.profile):
            QMessageBox.information(self, '工作月報', '請先填好合約設定：' + '、'.join(missing_settings(self.profile)))
            return
        self._need_details(exporting=True)
        self.draw_side()
        files = self.output_files()
        old = [p.name for p in files if p.is_file()]
        bad = [text for level, text in self.checks() if level == 'red']
        notes = (['下列項目有問題：\n' + '\n'.join(f'・{t}' for t in bad)] if bad else []) + (
            ['會覆蓋先前產出的檔案（在檔案裡補的內容會不見）：\n' + '\n'.join(f'・{n}' for n in old)] if old else [])
        if notes and QMessageBox.question(self, '產出本月文件', '\n\n'.join(notes) + '\n\n仍要產出嗎？') != QMessageBox.StandardButton.Yes:
            return
        self.flush()
        self.photos.setEnabled(False)                      # 產出途中不能清理正要放進附件的照片
        try:
            monthly_book.write_month(files[0], self.profile, self.data, self.report)
            lost = self._need_photos()
            for path, attach in zip(files[1:], self._wanted()):
                attach.write(path, self.profile, self.data, self.report, self.details())
        except FILE_ERRORS as error:
            mark(self.output_button, 'failed')
            QMessageBox.warning(self, '產出本月文件', f'沒有產出：{error}\n\n檔案若正在 Excel 或 Word 開啟，請先關閉。')
            return
        finally:
            self.photos.setEnabled(True)
            self.photos.refresh()
        words = [p for p in files if p.suffix == '.docx']
        if words and self.pdf_check.isChecked():
            start_batch()
            self.win.set_busy(True)
            try:
                run_bg(convert_many_docx_to_pdf, [(p, p.with_suffix('.pdf')) for p in words])
            except FILE_ERRORS as error:
                QMessageBox.warning(self, '產出本月文件', f'Word 已產出，但 PDF 沒有轉成：{error}')
            finally:
                self.win.set_busy(False)
        if lost:
            QMessageBox.information(self, '產出本月文件', f'{len(lost)} 座的護欄照片沒有取得，文件裡留了空格，請自行補上：' + '、'.join(lost[:12])
                                    + ('…' if len(lost) > 12 else '') + '\n\n照片取自「護欄高度不足」那筆缺失；登入網站後重新產出會再下載一次。')
        self.win.log(f'[工作月報] 已產出 {self.government} {self.year - 1911} 年 {self.month} 月：{files[0].parent}')
        mark(self.output_button, 'done')
        theme.show_toast(self, f'已產出 {len(files)} 份文件')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(files[0].parent)))
