"""歷史紀錄選橋面板：左邊鄉鎮與完成進度、右邊橋梁清單，可搜尋、篩選、看近期檢測與最近開啟（取代層層展開的選單）。"""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import fill_done, recent_dates
from ..core.review import group_sessions_by_book, group_sessions_by_township
from ..core.scheduler import display_township
from ..core.sheet_colors import MEANING, TEXT
from . import theme
from .ui_constants import history_text

FILTERS = (('all', '全部'), ('open', '未完成'), ('need', '待補資料'), ('done', '已填寫'), ('dates', '近期檢測'), ('recent', '最近開啟'))
COLUMNS = ('序號', '橋梁ID', '橋名', '鄉鎮', '本期日期', '狀態', '填寫完成日期', '最後處理', '網站資料')
SERIAL_COL, NAME_COL, TOWN_COL, DATE_COL, STATE_COL, DONE_COL, LAST_COL, SITE_COL = 0, 2, 3, 4, 5, 6, 7, 8     # 選單一鄉鎮：顯示總表序號、隱藏鄉鎮；全部鄉鎮：顯示鄉鎮、隱藏序號
ALL_TOWNS = '全部鄉鎮'
ITEM = Qt.ItemDataRole.UserRole
SORT = Qt.ItemDataRole.UserRole + 1
# 狀態欄只用文字顏色；底色留給橋名欄（與總表的橋名顏色相同），同一個顏色不會有兩種意思
COLORS = {'exempt': '#6b7280', 'done': '#166534', 'todo': '#92400e', 'ready': '#1e40af', 'new': '#475569', 'unscanned': '#9a3412'}
ORDER = ('unscanned', 'new', 'todo', 'ready', 'done', 'exempt')            # 狀態欄排序


def natural(text):
    """自然排序：橋名裡的數字依大小排（2 號在 10 號前）。"""
    return [(0, int(p), '') if p.isdigit() else (1, 0, p) for p in re.split(r'(\d+)', str(text or '')) if p]


def state_of(item):
    """一筆紀錄的狀態（代碼, 顯示文字）；符號不同，不只靠顏色分辨。"""
    if item.get('exempt'):                                 # 總表標示免檢／異動（重複建檔、已拆除…）：不算進度
        return 'exempt', f"⊘ 免檢／異動（{item['exempt']}）"
    if item.get('superseded'):                             # 同一座橋同一份總表有更新的本期紀錄：這筆不算進度
        return 'exempt', f"↺ 較早紀錄（已有 {item['superseded']}）"
    late = '（未掃描）' if item.get('unscanned') else ''
    if item.get('fill_done') == fill_done.MANUAL:          # 工作進度算已填寫，但總表沒有程式填寫日期
        return 'done', '✓ 人工填寫完成' + late
    if item.get('fill_done'):
        return 'done', '✓ 已填寫' + late
    if late:
        return 'unscanned', '✕ 未掃描'
    pending = item.get('pending')
    shared = item.get('shared')                            # 核對紀錄共用：同事的核對結果，開啟時帶回
    if pending is None and shared:
        left = shared.get('left') or 0
        return ('todo' if left else 'ready', f"☁ {shared.get('last')} {shared.get('status')}")
    if pending is None:
        return 'new', '○ 未開始'
    return ('todo', f'● 待處理 {pending} 筆') if pending else ('ready', '◐ 已核對，未完成')


def needs_data(item):
    """本期資料還要補（意見空白、漏填、漏檢）；總表已填寫完成、免檢、較早紀錄的不算；未掃描的要快速檢查過才知道。"""
    return bool((item.get('site_gaps') or {}).get('need')) and not (item.get('fill_done') or skipped(item))


def site_text(item):
    """「網站資料」欄：(文字, 排序值)。總表已填寫完成的不再顯示掃描當時的漏填。"""
    gaps = item.get('site_gaps') or {}
    if not gaps or skipped(item) or (gaps['need'] and item.get('fill_done')):
        return '—', 9
    return gaps['text'], gaps['rank']


def counted(items):
    """算進度的筆數（不含總表標示免檢／異動的橋、同一座橋較早的本期紀錄）。"""
    return sum(1 for i in items if not skipped(i))


def skipped(item):
    return bool(item.get('exempt') or item.get('superseded'))


def mark_superseded(items):
    """同一份總表裡同一座橋（二代系統ID，沒有就鄉鎮＋橋名）有多筆本期紀錄（例：同年檢測兩次）：
    只有日期最新那筆算進度，較早的標 superseded＝最新日期（仍列在「全部」）。"""
    latest = {}
    items = [i for i in items if not i.get('unscanned')]
    for item in items:
        item.pop('superseded', None)
        ident = str(item.get('inventory_id') or '').strip() or f"{item.get('township', '')}|{item['bridge']}"
        if ident not in latest or str(item.get('date') or '') > str(latest[ident].get('date') or ''):
            latest[ident] = item
    for item in items:
        ident = str(item.get('inventory_id') or '').strip() or f"{item.get('township', '')}|{item['bridge']}"
        newest = latest[ident]
        if newest is not item and str(newest.get('date') or '') > str(item.get('date') or ''):
            item['superseded'] = newest.get('date')


class SortItem(QTableWidgetItem):
    def __lt__(self, other):
        return self.data(SORT) < other.data(SORT)


class TownDelegate(QStyledItemDelegate):
    """鄉鎮列：名稱、已填寫／總數，下方細進度條。"""

    def sizeHint(self, option, index):
        extra = option.fontMetrics.height() if index.data(ITEM)[3] else 0
        return QSize(150, option.fontMetrics.height() + 20 + extra)

    def paint(self, painter, option, index):
        name, done, total, unscanned = index.data(ITEM)
        t, box = theme.tokens(), option.rect.adjusted(2, 2, -2, -2)
        chosen = bool(option.state & option.state.State_Selected)
        painter.save()
        painter.setPen(QColor(t['accent'] if chosen else t['surface']))
        painter.setBrush(QColor(t['accent_soft'] if chosen else t['surface']))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor(t['accent_fg'] if chosen else t['text']))
        high = option.fontMetrics.height()
        line = QRect(box.left() + 8, box.top() + 3, box.width() - 16, high + 4)
        painter.drawText(line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{done}／{total}')
        if unscanned:
            painter.setPen(QColor(t['warn_bd']))
            painter.drawText(line.translated(0, high), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             f'尚未掃描 {unscanned} 座')
        bar = QRect(box.left() + 8, box.bottom() - 7, box.width() - 16, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t['border']))
        painter.drawRoundedRect(bar, 2, 2)
        if total and done:
            bar.setWidth(max(4, int(bar.width() * done / total)))
            painter.setBrush(QColor('#16a34a'))
            painter.drawRoundedRect(bar, 2, 2)
        painter.restore()


class HistoryPanel(QDialog):
    """on_open(紀錄)：開啟；on_clear([紀錄])／on_clear_dates()：清除（不給就不顯示清除按鈕）。"""

    def __init__(self, parent, on_open, on_clear=None, on_clear_dates=None, title='歷史紀錄', open_text='開啟'):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.on_open, self.open_text = on_open, open_text
        self.sessions, self.recent, self.shown, self.totals = [], [], [], {}
        self.book, self.town, self.mode = '', '', 'all'
        self.day_choice = recent_dates.LATEST             # 近期檢測看哪幾天
        self.sorts, self.save_sort = {}, None             # 使用者點欄標題選的排序：{'list'／'dates': (欄, 由大到小)}
        self.search = QLineEdit()
        self.search.setPlaceholderText('輸入橋名或二代系統ID（搜尋全部總表），按 Enter 開啟第一筆')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.fill)
        self.search.installEventFilter(self)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        self.filter_buttons, group = {}, QButtonGroup(self)
        for key, text in FILTERS:
            button = QPushButton(text)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            group.addButton(button)
            top.addWidget(button)
            self.filter_buttons[key] = button
        self.book_row = QHBoxLayout()
        self.book_group = QButtonGroup(self)
        self.towns = QListWidget()
        self.towns.setItemDelegate(TownDelegate(self.towns))
        self.towns.setFixedWidth(210)
        self.towns.currentItemChanged.connect(self._town_changed)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.table.fontMetrics().height() + 14)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(NAME_COL, QHeaderView.ResizeMode.Stretch)
        for col, width in enumerate((56, 76, 0, 110, 100, 170, 110, 105, 170)):
            if width:
                self.table.setColumnWidth(col, width)
        for col in (DATE_COL, DONE_COL, LAST_COL):         # 日期欄第一次點就是新的在前
            self.table.horizontalHeaderItem(col).setData(Qt.ItemDataRole.InitialSortOrderRole, Qt.SortOrder.DescendingOrder.value)
        head.setSortIndicator(NAME_COL, Qt.SortOrder.AscendingOrder)
        head.sectionClicked.connect(self._sort_clicked)
        self.table.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.installEventFilter(self)
        middle = QHBoxLayout()
        middle.addWidget(self.towns)
        right = QVBoxLayout()
        right.addWidget(self._build_day_row())
        right.addWidget(self.table, 1)
        middle.addLayout(right, 1)
        self.count = QLabel('')
        self.hint = QLabel('')
        self.hint.setWordWrap(True)
        self.open_button = QPushButton(open_text)
        theme.primary(self.open_button)
        self.open_button.clicked.connect(self.open_selected)
        close = QPushButton('關閉')
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.count)
        bottom.addStretch()
        self.clear_button = None
        if on_clear is not None:
            self.clear_button = QPushButton('清除選取的紀錄…')
            self.clear_button.setToolTip('可用 Ctrl／Shift 選多筆；只刪本機紀錄，不影響網站')
            theme.danger(self.clear_button)
            self.clear_button.clicked.connect(lambda: on_clear(self.clearable()))
            bottom.addWidget(self.clear_button)
        else:
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        if on_clear_dates is not None:
            by_date = QPushButton('依日期清除…')
            by_date.clicked.connect(lambda: on_clear_dates())
            bottom.addWidget(by_date)
        bottom.addWidget(close)
        bottom.addWidget(self.open_button)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)               # Enter 由搜尋框與清單處理，不誤觸其他按鈕
        layout = QVBoxLayout(self)
        self.head_row, self.foot_row = QHBoxLayout(), bottom    # add_list_tools 用
        layout.addLayout(self.head_row)
        layout.addLayout(top)
        layout.addLayout(self.book_row)
        layout.addLayout(middle, 1)
        layout.addWidget(self.hint)
        layout.addLayout(bottom)
        self.resize(1200, 640)

    def show_note(self, text, ok=True):
        """左下方按鈕旁的一句結果。"""
        note = self.list_tools['note']
        note.setText(text if len(text) <= 46 else text[:45] + '…')
        note.setToolTip(text)
        note.setStyleSheet(f"color:{COLORS['done' if ok else 'unscanned']};")

    def add_list_tools(self, on_colors, on_sync, on_open, on_check=None):
        """主視窗的歷史紀錄：搜尋欄上方放顏色說明，左下方放進度同步與開啟試算表。on_sync(總表名稱, 完成後呼叫的 finish(訊息, 是否成功))。"""
        colors, sync, sheet, check = (QPushButton(t) for t in ('？顏色說明', '進度同步', '開啟試算表', '快速檢查…'))
        check.setToolTip('每座橋只讀本期主頁面，先找出意見空白、只有淨高或構件漏檢的橋；檢查時可以繼續核對，再按一次停止')
        check.setVisible(on_check is not None)
        note = QLabel('')
        colors.setToolTip('總表各種底色的意義')
        sync.setToolTip('只讀總表一次，更新這裡的已填寫狀態、填寫完成日期與各鄉鎮座數；不查詢網站，也不重算工作進度')
        sheet.setToolTip('開啟目前的總表（Google 試算表或本機 Excel）')

        def finish(text, ok):
            sync.setEnabled(True)
            sync.setText('進度同步')
            self.show_note(text, ok)

        def start():
            sync.setEnabled(False)
            sync.setText('同步中…')
            note.clear()
            on_sync(self.book, finish)
        colors.clicked.connect(lambda: on_colors(self))
        sync.clicked.connect(start)
        sheet.clicked.connect(lambda: on_open())
        if on_check is not None:
            check.clicked.connect(lambda: on_check())
        self.head_row.addWidget(colors)
        self.head_row.addStretch()
        for n, widget in enumerate((sync, check, sheet, note)):
            self.foot_row.insertWidget(n, widget)
        for button in (colors, sync, sheet, check):
            button.setAutoDefault(False)
        self.list_tools = {'colors': colors, 'sync': sync, 'open': sheet, 'check': check, 'note': note}

    def _build_day_row(self):
        self.day_row = QWidget()
        self.day_box = QComboBox()
        self.day_box.setMinimumWidth(230)
        self.day_box.setMaxVisibleItems(20)
        self.day_box.setToolTip('依本期檢測日期；下面列出有檢測的每一天。還沒掃描的橋依總表的系統檢測完成日期')
        self.day_box.activated.connect(self._day_chosen)
        lay = QHBoxLayout(self.day_row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel('檢測日期'))
        lay.addWidget(self.day_box)
        lay.addStretch()
        self.day_row.hide()
        return self.day_row

    def _fill_days(self):
        """日期選單：固定範圍＋目前總表（鄉鎮）有檢測的每一天；選過的日期沒有資料時仍保留。"""
        days = [(day.isoformat(), f'{recent_dates.day_text(day)}　{counted(group)} 座')
                for day, group in recent_dates.by_day(self._scope_items())]
        if self.day_choice not in dict(days) and self.day_choice not in dict(recent_dates.RANGES):
            days.insert(0, (self.day_choice, f'{self.day_choice}　0 座'))
        self.day_box.clear()
        for key, text in (*recent_dates.RANGES, *days):
            self.day_box.addItem(text, key)
        self.day_box.insertSeparator(len(recent_dates.RANGES))
        self.day_box.setCurrentIndex(self.day_box.findData(self.day_choice))

    def _day_chosen(self, index):
        self.day_choice = self.day_box.itemData(index) or self.day_choice
        self.fill()

    # ── 排序 ──
    def keep_sort(self, saved, save):
        """主視窗的歷史紀錄：排序記到設定，下次開程式沿用。saved＝[欄, 由大到小]。"""
        if isinstance(saved, (list, tuple)) and len(saved) == 2 and saved[0] in range(len(COLUMNS)):
            self.sorts['list'] = (saved[0], bool(saved[1]))
        self.save_sort = save

    def _sort_kind(self):
        """正在看的是哪一種清單；最近開啟維持開啟順序，不排序。"""
        if self.search.text().strip():
            return 'list'
        return {'dates': 'dates', 'recent': ''}.get(self.mode, 'list')

    def _default_sort(self, kind):
        if kind == 'dates':
            return DATE_COL, True
        return (NAME_COL if self.table.isColumnHidden(SERIAL_COL) else SERIAL_COL), False     # 單一鄉鎮依序號、全部鄉鎮依橋名

    def _sort_of(self, kind):
        chosen = self.sorts.get(kind)
        return chosen if chosen and not self.table.isColumnHidden(chosen[0]) else self._default_sort(kind)

    def _sort_clicked(self, col):
        """記住點過的欄標題，換鄉鎮、換篩選都沿用；點回這個清單預設的排序就不再記。"""
        kind = self._sort_kind()
        if not kind:
            return
        picked = (col, self.table.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder)
        if picked == self._default_sort(kind):
            self.sorts.pop(kind, None)
        else:
            self.sorts[kind] = picked
        if kind == 'dates':
            self.fill()                                   # 分組清單自己排，標題列才會留在各組上方
        elif self.save_sort is not None:
            self.save_sort(list(picked) if kind in self.sorts else None)

    # ── 資料 ──
    def load(self, sessions, current_book='', recent=(), totals=None, unscanned=()):
        """換上最新紀錄；上次選的總表、鄉鎮、篩選都保留，連續處理同一鄉鎮不必重選。
        totals＝{總表: {鄉鎮(去序號): (總表橋數扣免檢, 尚未掃描)}}（工作進度計算後才有）：鄉鎮分母改用總表橋數。
        unscanned：總表有、還沒掃描的橋（fill_done.unscanned_items），一起列在清單、狀態寫「未掃描」。"""
        self.sessions, self.recent = list(sessions) + list(unscanned), [str(p) for p in recent]
        self.totals = dict(totals or {})
        self.books = dict(group_sessions_by_book(self.sessions, current_book))
        for items in self.books.values():
            mark_superseded(items)
        if self.book not in self.books:
            self.book, self.town = next(iter(self.books), ''), ''
        while self.book_row.count():
            widget = self.book_row.takeAt(0).widget()
            if widget is not None:
                self.book_group.removeButton(widget)
                widget.deleteLater()
        for name, items in self.books.items():
            button = QPushButton(f"{'★ ' if name == current_book else ''}{name}（{counted(items)}）")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setChecked(name == self.book)
            button.clicked.connect(lambda _=False, n=name: self.set_book(n))
            self.book_group.addButton(button)
            self.book_row.addWidget(button)
        self.book_row.addStretch()
        self._fill_towns()
        self.fill()

    def _fill_towns(self):
        self.towns.blockSignals(True)
        self.towns.clear()
        items = self.books.get(self.book, [])
        towns = self.totals.get(self.book) or {}
        rows = group_sessions_by_township(items)
        seen = {display_township(name) for name, _ in rows}
        rows += [(town, []) for town in towns if town and town not in seen]   # 總表有、還沒掃過任何一座的鄉鎮
        rows = [('', items)] + rows
        for name, group in rows:
            row = QListWidgetItem(name or ALL_TOWNS)
            active = [i for i in group if not skipped(i)]               # 免檢／異動、較早紀錄不算進度
            if name:
                total, unscanned = towns.get(display_township(name), (len(active), 0))
            elif towns:
                total, unscanned = (sum(v[n] for v in towns.values()) for n in (0, 1))
            else:
                total, unscanned = len(active), 0
            row.setData(ITEM, (name or ALL_TOWNS, sum(bool(i.get('fill_done')) for i in active), total, unscanned))
            if unscanned:
                row.setToolTip(f'總表 {total} 座（已扣免檢／異動），其中 {unscanned} 座還沒有掃描紀錄')
            self.towns.addItem(row)
            if name == self.town:
                self.towns.setCurrentItem(row)
        self.towns.blockSignals(False)

    def set_book(self, name):
        self.book, self.town = name, ''
        self._leave_search()
        self._fill_towns()
        self.fill()

    def set_mode(self, mode):
        if mode == 'dates' and self.mode != 'dates' and self.town:       # 近期檢測先看全部鄉鎮，再由左邊縮小
            self.town = ''
            self.towns.blockSignals(True)
            self.towns.setCurrentRow(0)
            self.towns.blockSignals(False)
        self.mode = mode
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.fill()

    def _leave_search(self):
        """選總表或鄉鎮：回到該處的清單（搜尋與「最近開啟」是跨總表的）。"""
        self.set_mode('all' if self.mode == 'recent' else self.mode)

    def _town_changed(self, row, _old=None):
        if row is not None:
            name = row.data(ITEM)[0]
            self.town = '' if name == ALL_TOWNS else name
            self._leave_search()

    def matching(self):
        text = self.search.text().strip().casefold()
        if text:
            return [i for i in self.sessions if text in i['bridge'].casefold() or text in str(i.get('inventory_id') or i.get('list_id') or '')]
        if self.mode == 'recent':
            order = {p: n for n, p in enumerate(self.recent)}
            return sorted((i for i in self.sessions if i['path'] and str(i['path']) in order), key=lambda i: order[str(i['path'])])
        items = self._scope_items()
        if self.mode == 'dates':
            return [i for _, group in self._day_groups() for i in group]
        if self.mode == 'need':
            return [i for i in items if needs_data(i)]
        if self.mode != 'all':
            items = [i for i in items if not skipped(i) and bool(i.get('fill_done')) == (self.mode == 'done')]
        return items

    def _scope_items(self):
        """目前總表、鄉鎮的全部紀錄。"""
        items = self.books.get(self.book, [])
        return dict(group_sessions_by_township(items)).get(self.town, []) if self.town else items

    def _day_groups(self):
        """近期檢測：[(日期, [紀錄…])]；組內照選的欄位排，沒選過就依鄉鎮、總表序號。"""
        groups = recent_dates.pick(self._scope_items(), self.day_choice, counts=lambda i: not skipped(i))
        col, down = self._sort_of('dates')
        groups = [(day, sorted(group, key=lambda i: (natural(i.get('township')), self._cells(i)[SERIAL_COL][1])))
                  for day, group in groups]
        if col == DATE_COL:
            return groups if down else groups[::-1]
        return [(day, sorted(group, key=lambda i: self._cells(i)[col][1], reverse=down)) for day, group in groups]

    def keep_place(self, reload):
        """背景更新清單：保留目前選取的橋與捲動位置。"""
        def key(item):
            return (item.get('path') or '', item.get('inventory_id') or '', item['bridge']) if item else None

        table = self.table
        bar, cell = table.verticalScrollBar(), table.item(table.currentRow(), NAME_COL)
        place, picked = bar.value(), key(cell.data(ITEM) if cell is not None else None)
        reload()
        for row in range(table.rowCount()):
            if picked and key(self._item_at(row)) == picked:
                table.selectRow(row)
                break
        bar.setValue(place)

    @staticmethod
    def _cells(item):
        """一筆紀錄各欄的（顯示文字, 排序值），順序同 COLUMNS。"""
        code, label = state_of(item)
        serial = str(item.get('serial') or '').strip()
        ident = str(item.get('inventory_id') or item.get('list_id') or '').strip()
        done = str(item.get('fill_done') or '')
        done = '' if done == fill_done.MANUAL else done          # 人工填寫：總表沒有日期
        updated = item.get('updated')
        return ((serial or '—', (natural(serial) if serial else [(2, 0, '')]) + natural(item['bridge'])),   # 沒序號排後面、依橋名
                (ident or '—', natural(ident)), (item['bridge'], natural(item['bridge'])),
                (item.get('township') or '—', natural(item.get('township'))),
                (item.get('date') or '—', str(item.get('date') or '')),
                (label, (ORDER.index(code), item.get('pending') or 0)),
                (done or '—', done), (f'{updated:%m/%d %H:%M}' if updated else '—', updated.timestamp() if updated else 0),
                site_text(item))

    def fill(self, *_):
        searching = bool(self.search.text().strip())
        dated = self.mode == 'dates' and not searching
        by_town = bool(self.town) and not searching and self.mode != 'recent'
        table = self.table
        table.setUpdatesEnabled(False)
        table.setSortingEnabled(False)
        table.setColumnHidden(SERIAL_COL, not by_town)       # 單一鄉鎮：左側已有鄉鎮，改顯示總表序號
        table.setColumnHidden(TOWN_COL, by_town)
        self.shown = self.matching()
        for key, button in self.filter_buttons.items():
            button.setChecked(key == self.mode and not searching)
        self.day_row.setVisible(dated)
        table.clearSpans()
        table.clearContents()
        if dated:
            self._fill_days()
            rows = [row for day, group in self._day_groups() for row in ((day, group), *group)]
        else:
            rows = self.shown
        table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            if isinstance(item, tuple):
                self._put_day(row, *item)
            else:
                self._put_item(row, item)
        kind = self._sort_kind()
        if kind:                                             # 最近開啟維持開啟順序
            col, down = self._sort_of(kind)
            head = table.horizontalHeader()
            head.setSortIndicator(col, Qt.SortOrder.DescendingOrder if down else Qt.SortOrder.AscendingOrder)
            if dated:
                head.setSortIndicatorShown(True)
            else:
                table.setSortingEnabled(True)
        table.setUpdatesEnabled(True)
        scope = '搜尋全部總表' if searching else '最近開啟' if self.mode == 'recent' else (self.town or ALL_TOWNS)
        if dated:
            scope = f'近期檢測（{scope}）'
        others = len(self.shown) - counted(self.shown)
        self.count.setText(f'{scope}：{counted(self.shown)} 座' + (f'（另 {others} 筆免檢／異動或較早紀錄）' if others else ''))
        if not self.sessions:
            hint = '還沒有掃描紀錄。輸入橋名按「開始掃描」，或用「排程掃描」。'
        elif not self.shown and self.town and not self.search.text().strip() and self.mode == 'all':
            hint = '這個鄉鎮還沒有掃描紀錄；可用「排程掃描」掃描本期。'
        elif not self.shown and dated:
            newest = recent_dates.pick(self._scope_items(), recent_dates.LATEST, counts=lambda i: not skipped(i))
            hint = '這段期間沒有檢測的橋' + (f'；最近一次檢測是 {recent_dates.day_text(newest[0][0])}。' if newest else '。')
        elif not self.shown:
            hint = '沒有符合的橋，請換個關鍵字、鄉鎮或篩選。'
        elif self.mode == 'need' and not searching:
            hint = '依掃描或快速檢查當時的網站內容判斷。同事之後才在網站填的、還沒掃描的橋，按「快速檢查」更新（缺失漏填要掃描才知道）。'
        elif not any(i.get('fill_done') for i in self.books.get(self.book, [])):
            hint = '「已填寫」依總表的「系統填寫完成」日期判斷；開啟程式時或按「進度同步」後更新。'
        else:
            hint = ''
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self._selection_changed()

    def _put_item(self, row, item):
        code = state_of(item)[0]
        for col, (text, key) in enumerate(self._cells(item)):
            cell = SortItem(text)
            cell.setData(SORT, key)
            cell.setToolTip(history_text(item))
            if col == NAME_COL:
                cell.setData(ITEM, item)
                self._paint_name(cell, item)
            if col == SERIAL_COL:
                cell.setToolTip('總表序號（做一次「進度同步」後才會顯示）')
            if col == DONE_COL:
                cell.setToolTip('總表「系統填寫完成」的日期（進度同步時讀取）；同事手填的沒有日期')
            if col == STATE_COL:
                cell.setForeground(QColor(COLORS[code]))
            if col == SITE_COL and text != '—':
                gaps = item['site_gaps']
                cell.setForeground(QColor(COLORS['unscanned' if gaps['need'] else 'exempt' if gaps['rank'] == 5 else 'done']))
                note = gaps.get('note')
                cell.setToolTip('依掃描或快速檢查當時的網站內容判斷；之後才在網站填的，再檢查一次就會更新' + (f'\n{note}' if note else ''))
            self.table.setItem(row, col, cell)

    def _put_day(self, row, day, group):
        """近期檢測每一天的標題列；不能選取，也不算一座橋。"""
        active = [i for i in group if not skipped(i)]
        left = sum(1 for i in active if not i.get('fill_done'))
        cell = QTableWidgetItem(f'{recent_dates.day_text(day)}　{len(active)} 座，' + (f'未完成 {left} 座' if left else '全部已填寫'))
        cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
        t = theme.tokens()
        cell.setBackground(QColor(t['accent_soft']))
        cell.setForeground(QColor(t['accent_fg']))
        font = cell.font()
        font.setBold(True)
        cell.setFont(font)
        first = next(c for c in range(len(COLUMNS)) if not self.table.isColumnHidden(c))
        self.table.setItem(row, first, cell)
        self.table.setSpan(row, first, 1, len(COLUMNS) - first)

    @staticmethod
    def _paint_name(cell, item):
        """橋名欄：與總表（Google 試算表）相同的底色；免檢／異動加刪除線。"""
        color = item.get('sheet_color') or ''
        if color:
            cell.setBackground(QColor(color))
            cell.setForeground(QColor(TEXT.get(color, '#1f2937')))
            cell.setToolTip(f"{history_text(item)}\n總表橋名顏色：{MEANING.get(color, '總表手動標示的顏色')}")
        if item.get('exempt'):
            font = cell.font()
            font.setStrikeOut(True)
            cell.setFont(font)

    # ── 操作 ──
    def selected(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [item for item in map(self._item_at, rows) if item]

    def _item_at(self, row):
        """這一列的紀錄；日期標題列＝None。"""
        cell = self.table.item(row, NAME_COL)
        return cell.data(ITEM) if cell is not None else None

    def _select_first(self):
        self.table.selectRow(next((r for r in range(self.table.rowCount()) if self._item_at(r)), 0))

    def clearable(self):
        """選取中有本機紀錄的（未掃描的橋沒有檔案可清）。"""
        return [i for i in self.selected() if not i.get('unscanned')]

    def _selection_changed(self):
        chosen = self.selected()
        self.open_button.setEnabled(len(chosen) == 1)
        self.open_button.setText('掃描這座橋' if len(chosen) == 1 and chosen[0].get('unscanned') else self.open_text)
        number = len(self.clearable())
        if self.clear_button is not None:
            self.clear_button.setEnabled(number > 0)
            self.clear_button.setText(f'清除選取的紀錄（{number}）…' if number > 1 else '清除選取的紀錄…')

    def open_selected(self):
        chosen = self.selected()
        if len(chosen) == 1:
            self.on_open(chosen[0])

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            if obj is self.search and self.table.rowCount():
                if enter:
                    self._select_first()
                    self.open_selected()
                    return True
                if event.key() == Qt.Key.Key_Down:
                    self.table.setFocus()
                    self._select_first()
                    return True
            if obj is self.table and enter:
                self.open_selected()
                return True
        return super().eventFilter(obj, event)


def remember_recent(paths, path, limit=20):
    """最近開啟清單：最新的排最前、不重複。"""
    path = str(Path(path))
    return [path] + [p for p in paths if p != path][:limit - 1]
