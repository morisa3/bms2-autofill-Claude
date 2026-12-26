"""頂部滑軌「資料下載」：左邊保留網站，右邊選橋、選內容與合併順序、輸出 Word／PDF／Excel。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import fe_store
from ..core.errors import FILE_ERRORS
from ..core.prior_sheet_pdf import start_batch
from ..core.prior_sheet import PHOTO_GOOD, PHOTO_UNABLE
from ..core.fe_docs import ITEMS_NEW, ITEMS_PRIOR, MERGE_MODES, export_files, plan_files
from ..core.local_files import FE_OUTPUT_DIR, relocated_path, stored_path
from ..core.picture_cache import human_size
from ..site.session import LOGIN_URL
from . import theme
from .fe_prior_options import PriorOptions
from .fe_prior_table import HEADS, PATH_COL, PriorTable, list_info
from .fe_runner import DONE, FAILED, GOING, NONE, PART, WAIT, FeJob, FeRunner
from .ui_constants import is_bridge_id, run_bg

FE_MODE = 4
SITE_LEAST = 480                                     # 加寬這一頁時，左邊網站至少保留的寬度
OPTIONS_KEY = 'fe_options'
STATE_TEXT = {WAIT: '○ 等待', GOING: '● 下載中', DONE: '✓ 完成', PART: '△ 部分完成', FAILED: '✕ 失敗', NONE: '— 沒有資料'}
SHORT = {'basic': '基本資料', 'basic_photo': '基本照片', 'member': '構件資料', 'inspect': '檢測資料', 'defect_photo': '缺失照片'}
FORMATS = (('docx', 'Word'), ('pdf', 'PDF'), ('xlsx', 'Excel'))
PHOTO_KEYS = (1, 2, 3, 4, PHOTO_GOOD, PHOTO_UNABLE)                 # 缺失照片：U 值，另可輸出良好 D=1／無法檢測 E=0
PRIOR_GUIDE = ('下橋路徑與輔助設備會自動取自總表；要改用前期總表時，表格第一列需有：\n\n'
               '・「二代系統ID」「橋梁編號」「橋梁名稱」至少一欄（依這個順序比對，同名橋請填二代系統ID）\n'
               '・「下橋路徑」與「輔助設備」\n\n橋梁總表可以直接使用，不必另外整理。')
PHOTO_TEXT = {PHOTO_GOOD: 'D=1', PHOTO_UNABLE: 'E=0'}


def state_colors() -> dict:
    dark = theme.is_dark()
    return {DONE: '#4ade80' if dark else '#15803d', FAILED: '#f87171' if dark else '#c42b1c',
            PART: '#fbbf24' if dark else '#92400e', GOING: '#93c5fd' if dark else '#00549e'}


class FeDownloadPage(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.jobs: list[FeJob] = []
        self.source = 'new'
        self.running = False
        self.orders = {'new': [[k, True] for k, _n in ITEMS_NEW], 'prior': [['inspect', True], ['defect_photo', False]]}
        self.photo_u = {2, 3, 4}
        self.mode, self.merge, self.formats = 'flat', 'bridge', {'docx', 'pdf'}
        self.each = True                                   # 每座下載完就先輸出，再下載下一座
        self.out_dir = str(FE_OUTPUT_DIR)
        self.open_after = False
        self._loaded = False
        self._missing, self._room_timer = 0, QTimer(self)
        self._room_timer.setSingleShot(True)               # 版面排好後再調整，避免在縮放途中改分隔位置
        self._room_timer.timeout.connect(self._make_room)
        self._room = None                                  # 前期清單加寬前後的分隔位置
        self.prior, self.prior_table = PriorOptions(win), PriorTable(self)
        self._build()
        self._draw_all()

    # ---------------------------------------------------------------- 設定
    def _load_options(self):
        saved = self.win.layout_ratios().get(OPTIONS_KEY)
        saved = saved if isinstance(saved, dict) else {}
        for source, pool in (('new', ITEMS_NEW), ('prior', ITEMS_PRIOR)):
            known, rows = dict(pool), []
            for entry in (saved.get('orders') or {}).get(source) or []:
                if isinstance(entry, list) and len(entry) == 2 and entry[0] in known and entry[0] not in [r[0] for r in rows]:
                    rows.append([entry[0], bool(entry[1])])
            if rows:                                          # 新版新增的項目補在最後
                self.orders[source] = rows + [r for r in self.orders[source] if r[0] not in [x[0] for x in rows]]
        if isinstance(saved.get('u'), list):
            self.photo_u = {u for u in saved['u'] if u in PHOTO_KEYS}
        self.mode = 'span' if saved.get('mode') == 'span' else 'flat'
        self.merge = saved.get('merge') if saved.get('merge') in dict(MERGE_MODES) else 'bridge'
        if isinstance(saved.get('formats'), list):
            self.formats = {f for f in saved['formats'] if f in dict(FORMATS)} or {'docx', 'pdf'}
            if not saved.get('pdf_default'):                  # PDF 列入預設之前存的設定：補勾一次，之後依使用者選擇
                self.formats.add('pdf')
        self.each = bool(saved.get('each', True))
        # 存相對於程式資料夾的位置（@app/…）；舊版存的絕對路徑若是另一版程式的 output（搬 layout.json 過來），改用這一版的
        self.out_dir = str(relocated_path(saved.get('out_dir'), prefer_current=True) or FE_OUTPUT_DIR)
        self.open_after = bool(saved.get('open_after', False))
        self.prior.restore(saved.get('prior'))

    def _save_options(self):
        if self._loaded:
            self.win.remember_setting(OPTIONS_KEY, {
                'orders': self.orders, 'u': sorted(self.photo_u, key=str), 'mode': self.mode, 'merge': self.merge,
                'formats': sorted(self.formats), 'out_dir': stored_path(self.out_dir), 'open_after': self.open_after,
                'each': self.each, 'pdf_default': True, 'prior': self.prior.values()})

    def keep_days(self) -> int:
        try:
            return max(0, int(self.win.layout_ratios().get(fe_store.SETTING_KEY, fe_store.DEFAULT_KEEP_DAYS)))
        except (TypeError, ValueError):
            return fe_store.DEFAULT_KEEP_DAYS

    def _keep_changed(self, days):
        if self._loaded:
            self.win.remember_setting(fe_store.SETTING_KEY, int(days))

    def root(self) -> Path:
        return fe_store.fe_root(self.win.store_dir)

    def activate(self):
        """切到這一頁：第一次讀回上次的選項；更新照片用量。"""
        if not self._loaded:
            self._load_options()
            self.keep_box.setValue(self.keep_days())
            self._loaded = True
            self._draw_all()
        self._draw_storage()

    # ---------------------------------------------------------------- 版面
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 0, 0, 0)
        outer.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(QLabel('<b>從車行橋梁管理系統下載</b>'))
        self.source_buttons = {}
        group = QButtonGroup(self)
        for key, text, tip in (('new', '橋梁所有資料(最新)', '橋梁基本資料、六張基本照片、最新一期檢測資料與缺失照片'),
                               ('prior', '現場檢測資料(前期)', '帶到現場核對用的前期檢測資料與缺失照片；本機已建檔的直接沿用，不重新掃描')):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, k=key: self.set_source(k))
            group.addButton(button)
            self.source_buttons[key] = button
            head.addWidget(button)
        head.addStretch(1)
        outer.addLayout(head)

        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(8)
        lay.addWidget(self._build_bridges(), 1)
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(8)
        self.columns.addWidget(self._build_items(), 1)
        self.columns.addWidget(self._build_output(), 1)
        lay.addLayout(self.columns)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self._build_bottom())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = self.width() >= 790                             # 網站佔較寬時，內容與輸出改為上下排列
        self.columns.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        self._fit_name_column()

    def _build_bridges(self):
        box = QGroupBox('① 從網站即時下載')
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText('輸入橋名或二代系統ID，一行一座；也可直接貼上 Excel 的整欄')
        self.input.setAccessibleName('橋名或二代系統ID')
        self.input.setTabChangesFocus(True)
        self.input.setFixedHeight(64)
        row.addWidget(self.input, 1)
        self.add_btn = QPushButton('加入')
        self.add_btn.clicked.connect(self.add_typed)
        row.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(row)
        more = QHBoxLayout()
        self.excel_btn = QPushButton('匯入橋梁 Excel…')
        self.excel_btn.setToolTip('讀取「二代系統ID」或「橋梁名稱」欄；沒有標題時讀每個工作表的第一欄（格式見「格式說明」）')
        self.excel_btn.clicked.connect(self.add_excel)
        self.guide_btn = QPushButton('格式說明…')
        self.guide_btn.setToolTip('匯入 Excel 的欄位格式；可另存一份範本自己填')
        self.guide_btn.clicked.connect(self.show_import_guide)
        self.list_btn = QPushButton('從試算表選橋…')
        self.list_btn.setToolTip('從橋梁總表勾選要下載的橋，視窗內可切換試算表；只把橋加入清單，按「下載」才讀取網站')
        self.list_btn.clicked.connect(self.add_from_list)
        self.count_label = QLabel('')
        self.count_label.setWordWrap(True)
        self.scheduled_btn = QPushButton('帶入排程中的橋')
        self.scheduled_btn.setToolTip('加入排程掃描與監看清單內的橋')
        self.scheduled_btn.clicked.connect(self.add_scheduled)
        self.all_mode_btn = QPushButton('')
        self.all_mode_btn.setToolTip('一次切換清單內所有多跨橋；單跨橋固定用不分跨')
        self.all_mode_btn.clicked.connect(self.prior_table.switch_all)
        for widget in (self.guide_btn, self.excel_btn, self.list_btn, self.scheduled_btn, self.all_mode_btn):
            more.addWidget(widget)
        more.addWidget(self.count_label, 1)
        lay.addLayout(more)
        self.table = QTableWidget(0, 0)
        self.table.setMinimumHeight(150)
        self.table.setWordWrap(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        lay.addWidget(self.table, 1)
        self.prior_guide_btn = QPushButton('格式說明…')
        self.prior_guide_btn.setToolTip('導入的 Excel 需要哪些欄位')
        self.prior_guide_btn.clicked.connect(self.show_import_guide)
        self.prior.source_row.layout().addWidget(self.prior_guide_btn)
        lay.addWidget(self.prior.source_row)
        foot = QHBoxLayout()
        self.remove_btn = QPushButton('移除選取的橋')
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton('清空清單')
        self.clear_btn.clicked.connect(self.clear_jobs)
        self.retry_btn = QPushButton('重試失敗的橋')
        self.retry_btn.clicked.connect(self.retry_failed)
        self.again_btn = QPushButton('全部重新下載')
        self.again_btn.setToolTip('已完成的項目平常會沿用；網站資料有更新時用這個重新讀取')
        self.again_btn.clicked.connect(self.download_again)
        foot.addWidget(self.remove_btn)
        foot.addWidget(self.clear_btn)
        foot.addStretch(1)
        foot.addWidget(self.again_btn)
        foot.addWidget(self.retry_btn)
        lay.addLayout(foot)
        return box

    def _build_items(self):
        box = QGroupBox('② 內容與合併順序')
        lay = QVBoxLayout(box)
        self.items_box = QWidget()
        self.items_grid = QGridLayout(self.items_box)
        self.items_grid.setContentsMargins(0, 0, 0, 0)
        self.items_grid.setColumnStretch(0, 1)
        self.items_grid.setVerticalSpacing(3)
        lay.addWidget(self.items_box)
        self.mode_row = QWidget()                             # 前期改在清單內逐橋切換
        row = QHBoxLayout(self.mode_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel('檢測資料'))
        self.mode_buttons = {}
        group = QButtonGroup(self)
        for key, text in (('flat', '不分跨'), ('span', '分跨')):
            button = QPushButton(text)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            group.addButton(button)
            self.mode_buttons[key] = button
            row.addWidget(button)
        self.mode_buttons['span'].setToolTip('單跨橋沒有分跨版面，會自動用不分跨')
        row.addStretch(1)
        lay.addWidget(self.mode_row)
        row = QHBoxLayout()
        row.addWidget(QLabel('缺失照片'))
        self.u_buttons = {}
        for u in PHOTO_KEYS:
            button = QPushButton(PHOTO_TEXT.get(u, f'U={u}'))
            button.setCheckable(True)
            if u in PHOTO_TEXT:
                button.setToolTip('良好（D=1）那筆的照片紀錄' if u == PHOTO_GOOD else '無法檢測（E=0）那筆的照片')
            button.clicked.connect(lambda _=False, v=u: self.toggle_u(v))
            self.u_buttons[u] = button
            row.addWidget(button)
        row.addStretch(1)
        lay.addLayout(row)
        self.prior.changed.connect(self._changed)
        lay.addWidget(self.prior)
        lay.addStretch(1)
        return box

    def _build_output(self):
        box = QGroupBox('③ 輸出')
        lay = QVBoxLayout(box)
        row = QHBoxLayout()
        row.addWidget(QLabel('格式'))
        self.format_boxes = {}
        for key, text in FORMATS:
            check = QCheckBox(text)
            check.clicked.connect(lambda _=False: self._formats_changed())
            self.format_boxes[key] = check
            row.addWidget(check)
        row.addStretch(1)
        lay.addLayout(row)
        self.merge_buttons = {}
        for key, text in MERGE_MODES:
            radio = QRadioButton(text)
            radio.clicked.connect(lambda _=False, k=key: self.set_merge(k))
            self.merge_buttons[key] = radio
            lay.addWidget(radio)
        self.name_label = QLabel('')
        self.name_label.setWordWrap(True)
        lay.addWidget(self.name_label)
        row = QHBoxLayout()
        self.out_btn = QPushButton('變更輸出資料夾…')
        self.out_btn.clicked.connect(self.pick_out_dir)
        self.open_btn = QPushButton('📂 開啟輸出資料夾')
        self.open_btn.setToolTip('在檔案總管開啟輸出資料夾')
        self.open_btn.clicked.connect(lambda: self._open(Path(self.out_dir)))
        row.addWidget(self.out_btn)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.each_box = QCheckBox('每座橋下載完就先輸出，再下載下一座')
        self.each_box.setToolTip('中途停止或登入逾時，已下載的橋也已經有輸出檔；「全部橋合併成一份」時會等全部下載完才輸出')
        self.each_box.toggled.connect(self._toggle_each)
        lay.addWidget(self.each_box)
        self.open_after_box = QCheckBox('輸出完成後自動開啟輸出資料夾')
        self.open_after_box.toggled.connect(self._toggle_open_after)
        lay.addWidget(self.open_after_box)
        lay.addStretch(1)
        return box

    def _build_bottom(self):
        box = QFrame()
        box.setObjectName('BasicBar')
        lay = QVBoxLayout(box)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(5)
        row = QHBoxLayout()
        self.storage_label = QLabel('')
        self.data_btn = QPushButton('開啟下載資料夾')
        self.data_btn.clicked.connect(lambda: self._open(self.root()))
        self.clean_btn = QPushButton('立即清理照片')
        self.clean_btn.setToolTip('只清理下載的照片（basicPic、brigdePic），基本資料、檢測資料與已輸出的檔案都保留')
        self.clean_btn.clicked.connect(self.clean_now)
        self.keep_box = QSpinBox()
        self.keep_box.setRange(0, 365)
        self.keep_box.setValue(fe_store.DEFAULT_KEEP_DAYS)
        self.keep_box.setPrefix('保留 ')
        self.keep_box.setSuffix(' 天')
        self.keep_box.setSpecialValueText('不自動清理')
        self.keep_box.setToolTip('每次開啟程式時，清理超過這個天數沒有用到的下載照片；0＝不自動清理')
        self.keep_box.setAccessibleName('下載照片保留天數')
        self.keep_box.valueChanged.connect(self._keep_changed)
        row.addWidget(self.storage_label, 1)
        row.addWidget(self.keep_box)
        row.addWidget(self.data_btn)
        row.addWidget(self.clean_btn)
        lay.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        self.message = QLabel('')
        self.message.setWordWrap(True)
        self.only_btn = QPushButton('只下載')
        self.only_btn.setToolTip('下載到 FE_data，先不產生輸出檔')
        self.only_btn.clicked.connect(lambda: self.start(export=False))
        self.go_btn = QPushButton('下載並輸出')
        theme.primary(self.go_btn)
        self.go_btn.clicked.connect(lambda: self.start(export=True))
        self.stop_btn = QPushButton('■ 停止')
        theme.danger(self.stop_btn)
        self.stop_btn.clicked.connect(self.win.stop)
        row.addWidget(self.message, 1)
        row.addWidget(self.stop_btn)
        row.addWidget(self.only_btn)
        row.addWidget(self.go_btn)
        lay.addLayout(row)
        return box

    # ---------------------------------------------------------------- 顯示
    def names(self):
        return dict(ITEMS_NEW if self.source == 'new' else ITEMS_PRIOR)

    def chosen(self) -> list[str]:
        return [key for key, on in self.orders[self.source] if on]

    def _draw_all(self):
        for key, button in self.source_buttons.items():
            button.setChecked(key == self.source)
        prior = self.source == 'prior'
        for widget in (self.prior, self.prior.source_row, self.scheduled_btn):
            widget.setVisible(prior)
        for widget in (self.guide_btn, self.excel_btn, self.mode_row):
            widget.setVisible(not prior)
        for key, button in self.mode_buttons.items():
            button.setChecked(key == self.mode)
        for u, button in self.u_buttons.items():
            button.setChecked(u in self.photo_u)
        for key, check in self.format_boxes.items():
            check.setChecked(key in self.formats)
        for key, radio in self.merge_buttons.items():
            radio.setChecked(key == self.merge)
        self.open_after_box.blockSignals(True)
        self.open_after_box.setChecked(self.open_after)
        self.open_after_box.blockSignals(False)
        self.each_box.blockSignals(True)
        self.each_box.setChecked(self.each)
        self.each_box.blockSignals(False)
        self.each_box.setEnabled(self.merge != 'all')
        self._draw_items()
        self._draw_table()
        self._draw_state()

    def _draw_items(self):
        while self.items_grid.count():
            widget = self.items_grid.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        rows, names = self.orders[self.source], self.names()
        for n, (key, on) in enumerate(rows):
            check = QCheckBox(names[key])
            check.setChecked(on)
            check.clicked.connect(lambda state, k=n: self._toggle_item(k, state))
            self.items_grid.addWidget(check, n, 0)
            for col, (text, step, where) in enumerate((('↑', -1, '往前'), ('↓', 1, '往後')), 1):
                button = QPushButton(text)
                button.setFixedWidth(34)
                button.setAccessibleName(f'{names[key]}{where}')
                button.setToolTip(f'合併時{where}移一個位置')
                button.setEnabled(0 <= n + step < len(rows))
                button.clicked.connect(lambda _=False, k=n, s=step: self.move_item(k, s))
                self.items_grid.addWidget(button, n, col)

    def _draw_table(self):
        prior = self.source == 'prior'
        heads = list(HEADS) if prior else ['二代ID', '橋名', '編號', '檢測日期'] + [SHORT[i] for i in self.chosen()]
        self.table.clearContents()                         # 換來源時清掉前期的切換鈕
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        self.table.setRowCount(len(self.jobs))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setMinimumSectionSize(40 if prior else 64)
        for y in range(len(self.jobs)):
            self._draw_row(y)
        self._fit_name_column()
        self.draw_all_mode()

    def draw_all_mode(self):
        """「多跨橋全部改為…」：前期清單有多跨橋時才顯示。"""
        self.all_mode_btn.setVisible(self.source == 'prior' and bool(self.jobs) and bool(self.prior_table.switchable()))
        self.all_mode_btn.setText(self.prior_table.switch_text())

    def _fit_name_column(self):
        """只有一欄會伸縮（最新：橋名；前期：下橋路徑），其他欄依內容完整顯示；太窄時改用水平捲動。"""
        header = self.table.horizontalHeader()
        flex, least = (PATH_COL, 72) if self.source == 'prior' else (1, 104)
        others = sum(header.sectionSizeHint(c) if not self.jobs else max(header.sectionSizeHint(c), self.table.sizeHintForColumn(c))
                     for c in range(self.table.columnCount()) if c != flex)
        if self.source == 'prior' and self.jobs:
            self._missing = others + 140 - self.table.viewport().width()
            self._room_timer.start()
        roomy = self.table.viewport().width() - others >= least
        header.setSectionResizeMode(flex, QHeaderView.ResizeMode.Stretch if roomy else QHeaderView.ResizeMode.Interactive)
        if not roomy:
            self.table.setColumnWidth(flex, least)

    def _make_room(self):
        """前期清單欄位較多：這一頁暫時加寬（左邊網站至少留 SITE_LEAST），離開或換來源時還原；使用者自己拖過就不動。"""
        splitter, missing = getattr(self.win, 'splitter', None), self._missing
        if self.source != 'prior' or missing <= 0 or splitter is None or not self.isVisible():
            return
        sizes = splitter.sizes()
        give = min(missing, sizes[0] - SITE_LEAST)
        if give <= 0 or (self._room and abs(sizes[0] - self._room[1][0]) > 2 and sum(sizes) == sum(self._room[1])):
            return
        before = self._room[0] if self._room else sizes
        self._room = (before, [sizes[0] - give, sizes[1] + give])
        splitter.setSizes(self._room[1])
        self._room = (before, splitter.sizes())

    def _give_back(self):
        room, self._room = self._room, None
        if not room:
            return
        before, after = room
        sizes = self.win.splitter.sizes()
        share = lambda s: s[0] / max(sum(s), 1)
        if abs(share(sizes) - share(after)) < 0.02:           # 視窗大小改變時依比例還原；自己拖過分隔線就不動
            left = round(sum(sizes) * share(before))
            self.win.splitter.setSizes([left, sum(sizes) - left])

    def hideEvent(self, event):
        self._give_back()
        super().hideEvent(event)

    def _draw_row(self, y):
        if self.source == 'prior':
            self.prior_table.draw_row(y)
            return
        job, colors = self.jobs[y], state_colors()
        texts = [job.inventory_id or '待查詢', job.name or '待查詢', job.code, job.dates.get(self.source, '')]
        for x, value in enumerate(texts):
            self.table.setItem(y, x, QTableWidgetItem(value))
        for x, item in enumerate(self.chosen(), len(texts)):
            state = job.state(self.source, item)
            cell = QTableWidgetItem(STATE_TEXT[state])
            cell.setToolTip(job.notes.get((self.source, item), ''))
            if state in colors:
                cell.setForeground(QColor(colors[state]))
            self.table.setItem(y, x, cell)

    def _bad_jobs(self):
        return [j for j in self.jobs if any(j.state(self.source, i) in (FAILED, PART) for i in self.chosen())]

    def _draw_state(self):
        items, bad, idle = self.chosen(), len(self._bad_jobs()), not self.running
        self.count_label.setText(f'共 {len(self.jobs)} 座' + (f'，{bad} 座有項目沒下載完整' if bad else ''))
        ready = idle and bool(self.jobs) and bool(items)
        self.only_btn.setEnabled(ready)
        self.go_btn.setEnabled(ready and bool(self.formats))
        self.stop_btn.setVisible(self.running)
        self.retry_btn.setVisible(bool(bad) and idle)
        finished = any(j.state(self.source, i) in (DONE, PART, NONE) for j in self.jobs for i in items)
        self.again_btn.setVisible(finished and idle)
        has = bool(self.jobs) and idle
        self.remove_btn.setEnabled(has)
        self.clear_btn.setEnabled(has)
        for widget in (self.input, self.add_btn, self.excel_btn, self.list_btn, self.items_box, self.clean_btn, self.out_btn,
                       self.scheduled_btn, self.prior, self.prior.source_row, self.all_mode_btn, *self.source_buttons.values(), *self.mode_buttons.values(),
                       *self.u_buttons.values(), *self.format_boxes.values(), *self.merge_buttons.values()):
            widget.setEnabled(idle)
        kinds = '／'.join(text for key, text in FORMATS if key in self.formats) or '請至少選一種格式'
        sample = self.jobs[0].label(self.source) if self.jobs and self.jobs[0].bridge else '橋梁編號 橋梁名稱 檢測日期'
        if self.merge == 'all':
            sample = f'{datetime.now():%Y-%m-%d}-資料彙整-{len(self.jobs)}座'
        elif self.merge == 'item' and items:
            sample += f'-{self.names()[items[0]]}'
        self.name_label.setText(f'檔名：{sample}（{kinds}）')
        self.name_label.setToolTip(self.out_dir)
        self.out_btn.setToolTip(f'目前輸出到：{self.out_dir}')
        self.open_btn.setToolTip(f'在檔案總管開啟：{self.out_dir}')

    def _draw_storage(self):
        count, size = fe_store.photo_stats(self.root())
        self.storage_label.setText(f'下載的照片 {count} 張、{human_size(size)}')

    # ---------------------------------------------------------------- 選橋
    def add_entries(self, entries) -> tuple[int, int]:
        """加入清單（去重複）。entries：[{'id', 'name', 'sheet', 'row'（總表那一列，可省略）}]；回傳 (加入, 略過)。"""
        ids = {j.inventory_id for j in self.jobs if j.inventory_id}
        names = {(j.name, j.sheet) for j in self.jobs if j.name}
        added = skipped = 0
        for entry in entries:
            ident, name, sheet = (str(entry.get(k) or '').strip() for k in ('id', 'name', 'sheet'))
            if not ident and not name:
                continue
            info = list_info(entry['row']) if entry.get('row') else {}
            if (ident and ident in ids) or (not ident and (name, sheet) in names):
                skipped += 1
                for job in self.jobs:                      # 重複的橋：補上這次選的總表資料
                    if info and (job.inventory_id == ident if ident else (job.name, job.sheet) == (name, sheet)):
                        job.info.update(info)
                continue
            ids.add(ident)
            names.add((name, sheet))
            self.jobs.append(FeJob(inventory_id=ident, name=name, sheet=sheet, info=info))
            added += 1
        self.message.setText(f'加入 {added} 座' + (f'，略過重複 {skipped} 座' if skipped else ''))
        self._draw_table()
        self._draw_state()
        self._fill_prior()
        return added, skipped

    def _fill_prior(self):
        """前期：補上總表與本機已建檔的資料後重畫清單。"""
        if self.source == 'prior' and self.jobs:
            self.prior_table.fill_info()
            self._draw_table()
            self._draw_state()

    def add_typed(self):
        tokens = fe_store.parse_tokens(self.input.toPlainText())
        if not tokens:
            self.message.setText('請先輸入橋名或二代系統ID')
            self.input.setFocus()
            return
        self.add_entries([{'id': t} if is_bridge_id(t) else {'name': t} for t in tokens])
        self.input.clear()

    def add_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, '匯入橋梁清單', '', 'Excel 檔 (*.xlsx *.xlsm)')
        if not path:
            return
        try:
            found, notes = run_bg(fe_store.read_bridge_excel_report, path)
        except PermissionError:
            QMessageBox.warning(self, '匯入 Excel', '無法讀取檔案。若正在 Excel 中開啟，請先關閉再匯入。')
            return
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '匯入 Excel', f'無法讀取這個檔案：{error}')
            return
        if not found:
            box = QMessageBox(QMessageBox.Icon.Information, '匯入 Excel',
                              '檔案內沒有找到橋梁。請確認有「二代系統ID」或「橋梁名稱」欄。', parent=self)
            guide = box.addButton('看格式說明…', QMessageBox.ButtonRole.HelpRole)
            box.addButton('關閉', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is guide:
                self.show_import_guide()
            return
        self.add_entries(found)
        for note in notes:
            self.win.log(f'資料下載：匯入 Excel：{note}')
        self.message.setText(f'匯入 {len(found)} 座：' + '；'.join(notes))

    def show_import_guide(self):
        """匯入 Excel 格式說明；可另存範本（橋梁清單＋格式說明兩個工作表）。前期：下橋路徑 Excel 的欄位。"""
        if self.source == 'prior':
            QMessageBox.information(self, '格式說明', PRIOR_GUIDE)
            return
        box = QMessageBox(QMessageBox.Icon.Information, '匯入 Excel 格式說明', '\n'.join(fe_store.IMPORT_GUIDE[1:]), parent=self)
        save = box.addButton('另存範本…', QMessageBox.ButtonRole.ActionRole)
        box.addButton('關閉', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not save:
            return
        path, _ = QFileDialog.getSaveFileName(self, '另存匯入範本', str(Path.home() / '資料下載橋梁清單範本.xlsx'), 'Excel 檔 (*.xlsx)')
        if not path:
            return
        try:
            fe_store.write_import_template(path)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '匯入 Excel', f'範本存檔失敗：{error}')
            return
        self.message.setText(f'已存範本：{path}')

    def add_from_list(self):
        picked = self.win.pick_from_bridge_list(self, title='從橋梁總表選擇要下載的橋', keep_list=True)
        if picked:
            self.add_entries([{'id': e.get('inventory_id'), 'name': e.get('name'), 'sheet': e.get('sheet'), 'row': e}
                              for e in picked])

    def add_scheduled(self):
        rows = self.win.get_scheduled_bridges()
        if not rows:
            self.message.setText('目前排程掃描與監看清單內沒有橋')
            return
        self.add_entries([{'id': r['inventory_id'], 'name': r['name'], 'sheet': r['sheet']} for r in rows])

    def remove_selected(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        if not rows:
            self.message.setText('請先在清單點選要移除的橋')
            return
        self.jobs = [j for n, j in enumerate(self.jobs) if n not in rows]
        self._draw_table()
        self._draw_state()

    def clear_jobs(self):
        self.jobs = []
        self.bar.setValue(0)
        self.message.setText('')
        self._draw_table()
        self._draw_state()

    # ---------------------------------------------------------------- 選項
    def _changed(self):
        self._save_options()
        self._draw_all()

    def set_source(self, source):
        self.source = source
        if source != 'prior':
            self._give_back()
        self._changed()
        self._fill_prior()

    def set_mode(self, mode):
        self.mode = mode
        self._changed()

    def set_merge(self, merge):
        self.merge = merge
        self.each_box.setEnabled(merge != 'all')
        self._changed()

    def toggle_u(self, u):
        self.photo_u ^= {u}
        for job in self.jobs:                              # U 值改變：照片要重新核對（已下載的檔案會沿用）
            job.reset(items={'defect_photo'})
        self._changed()

    def _formats_changed(self):
        self.formats = {key for key, check in self.format_boxes.items() if check.isChecked()}
        self._changed()

    def _toggle_item(self, n, on):
        self.orders[self.source][n][1] = bool(on)
        self._changed()

    def move_item(self, n, step):
        rows = self.orders[self.source]
        if 0 <= n + step < len(rows):
            rows[n], rows[n + step] = rows[n + step], rows[n]
            self._changed()

    def _toggle_each(self, on):
        self.each = bool(on)
        self._save_options()

    def each_export(self):
        """這次是否逐座輸出（全部合併成一份時不行）。"""
        return self.each and self.merge != 'all'

    def _toggle_open_after(self, on):
        self.open_after = bool(on)
        self._save_options()

    def pick_out_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, '選擇輸出資料夾', self.out_dir)
        if chosen:
            self.out_dir = chosen
            self._changed()

    @staticmethod
    def _open(path: Path):
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def clean_now(self):
        count, size = fe_store.photo_stats(self.root())
        if not count:
            self.message.setText('目前沒有下載的照片')
            return
        if QMessageBox.question(self, '立即清理照片', f'刪除下載的 {count} 張照片（{human_size(size)}）？\n'
                                '基本資料、檢測資料與已輸出的檔案都保留；需要時可以再下載。') != QMessageBox.StandardButton.Yes:
            return
        removed, freed = fe_store.clean_photos(self.root())
        self.win.log(f'資料下載：清理照片 {removed} 張（釋放 {human_size(freed)}）')
        self.message.setText(f'已清理 {removed} 張照片')
        self._draw_storage()

    # ---------------------------------------------------------------- 執行
    def retry_failed(self):
        for job in self._bad_jobs():
            job.reset(self.source, {i for i in self.chosen() if job.state(self.source, i) in (FAILED, PART)})
        self.start(export=False)

    def download_again(self):
        for job in self.jobs:
            job.reset(self.source)
            job.bridge = job.local = None
            job.info['local'] = False                  # 歷史紀錄也重新讀，才會抓到新的一期
            job.scans.pop(self.source, None)
            job.sheets, job.photos = [], []
        self.start(export=False)

    def start(self, export: bool):
        if self.running:
            return
        if self.win.busy:
            QMessageBox.information(self, '資料下載', '目前正在執行其他作業，請等它完成後再下載。')
            return
        items = self.chosen()
        if 'defect_photo' in items and not self.photo_u:
            self.message.setText('請至少選一個 U 值（或 D=1／E=0），或取消勾選缺失照片')
            return
        jobs = list(self.jobs)
        self.bar.setRange(0, max(len(jobs) * len(items), 1))

        def changed(job, _item):
            if job in self.jobs:
                self._draw_row(self.jobs.index(job))
            self.bar.setValue(sum(j.state(self.source, i) not in (WAIT, GOING) for j in jobs for i in items))

        runner = FeRunner(self.win, self.source, items, self.photo_u, 'span' if self.source == 'prior' else self.mode,
                          include_mark=self.source == 'new' or self.prior.value('include_mark'), options=self.prior,
                          changed=changed, say=self.message.setText)
        each = export and self.each_export()
        self._each = {'created': [], 'problems': [], 'stamp': f'{datetime.now():%Y-%m-%d}'}
        start_batch()
        self.running = True
        self.win.stop_requested = False
        self.win.set_busy(True)
        self._draw_state()
        try:
            if self.source == 'prior':
                self.prior.prepare()                       # 帶入目前總表的下橋路徑與輔助設備
            finished = runner.run(jobs, after=(lambda job: self._export_one(runner, job, items)) if each else None)
            done = len(self._each['created'])
            if finished and export and not each:
                self._export(runner, jobs, items)
            elif finished and each:
                self._finish_each()
            elif finished:
                self.message.setText('下載完成' + self._missing_text())
            elif runner.expired:
                self.message.setText('網站登入已逾時，請在左邊重新登入後再按一次；已完成的都保留'
                                     + (f'（已輸出 {done} 個檔案）' if done else ''))
                self.win.show_site(True)
                self.win.view.open(LOGIN_URL)
            else:
                self.message.setText('已停止；已完成的都保留，再按一次會接著下載' + (f'（已輸出 {done} 個檔案）' if done else ''))
        finally:
            self.running = False
            self.win.set_busy(False)
            self._draw_all()
            self._draw_storage()

    def _write(self, bundles, items, stamp):
        """依目前格式與合併方式輸出；回傳 (產生的檔案, PDF 問題)。錯誤往上丟。"""
        return run_bg(export_files, bundles, items, self.merge, set(self.formats), Path(self.out_dir), stamp, self.names(),
                      self.source == 'new' or self.prior.value('include_mark'))

    def _export_one(self, runner, job, items):
        """每座下載完就先輸出這一座（失敗只記下來，繼續下載下一座）。"""
        bundle = runner.bundle(job)
        if not plan_files([bundle], items, self.merge, self._each['stamp'], self.names()):
            return
        self.message.setText(f'{job.name or job.inventory_id}：下載完成，正在輸出…')
        try:
            created, problem = self._write([bundle], items, self._each['stamp'])
        except PermissionError as error:
            self._each['problems'].append(f'{job.name}：輸出檔正在其他程式中開啟（{Path(error.filename or "").name}）')
            return
        except FILE_ERRORS as error:
            self._each['problems'].append(f'{job.name}：輸出失敗：{error}')
            return
        self._each['created'].extend(created)
        if problem:
            self._each['problems'].append(f'{job.name}：PDF 沒有產生：{problem}')
        self.win.log(f'資料下載：{job.name or job.inventory_id} 輸出 {len(created)} 個檔案到 {self.out_dir}')

    def _finish_each(self):
        created, problems = self._each['created'], self._each['problems']
        for line in problems:
            self.win.log(f'資料下載：{line}')
        if not created and not problems:
            self.message.setText('沒有可以輸出的內容' + self._missing_text())
            return
        self.message.setText(f'已逐座輸出 {len(created)} 個檔案' + (f'；{len(problems)} 個問題（見紀錄）：{problems[0]}' if problems else '')
                             + self._missing_text())
        theme.show_toast(self.win, f'已輸出 {len(created)} 個檔案', kind='warn' if problems else 'success')
        if created and self.open_after:
            self._open(Path(self.out_dir))

    def _missing_text(self):
        bad = len(self._bad_jobs())
        return f'；{bad} 座有項目沒下載完整，滑鼠停在狀態上可看原因' if bad else ''

    def _export(self, runner, jobs, items):
        stamp = f'{datetime.now():%Y-%m-%d}'
        bundles = [runner.bundle(job) for job in jobs]
        if not plan_files(bundles, items, self.merge, stamp, self.names()):
            self.message.setText('沒有可以輸出的內容' + self._missing_text())
            return
        self.message.setText('下載完成，正在產生輸出檔…')
        out = Path(self.out_dir)
        try:
            created, problem = self._write(bundles, items, stamp)
        except PermissionError as error:
            name = Path(error.filename or '').name
            self.message.setText(f'輸出檔正在其他程式中開啟，請關閉後再按一次「下載並輸出」（{name}）')
            return
        except FILE_ERRORS as error:
            self.win.log(f'資料下載：輸出失敗：{error}')
            self.message.setText(f'輸出失敗：{error}（下載的資料都保留，可再按一次）')
            return
        self.win.log(f'資料下載：輸出 {len(created)} 個檔案到 {out}')
        self.message.setText(f'已輸出 {len(created)} 個檔案' + (f'；PDF 沒有產生：{problem}' if problem else '') + self._missing_text())
        theme.show_toast(self.win, f'已輸出 {len(created)} 個檔案', kind='warn' if problem else 'success')
        if created and self.open_after:
            self._open(out)
