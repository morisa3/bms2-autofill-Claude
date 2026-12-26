"""資料下載頁：從本機已建檔的前期選橋（取代舊「建立前期資料」視窗的清單；讀本機索引，不連網站）。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from . import theme

HEADS = ('鄉鎮', '橋梁名稱', '二代系統ID', '跨數', '前期日期', '缺失數')


class LocalPriorDialog(QDialog):
    def __init__(self, parent, entries):
        super().__init__(parent)
        self.setWindowTitle('本機已建檔的前期')
        self.resize(760, 560)
        self.entries, self.shown = list(entries), []
        self.picked: set[int] = set()                          # 已選的橋（entries 的位置）；換篩選條件仍保留
        lay = QVBoxLayout(self)
        note = QLabel('這些橋的前期資料已在這台電腦，輸出檢測資料時不必登入網站。')
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('篩選鄉鎮、橋名或二代系統ID')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self.fill())
        self.multi = QCheckBox('只列多跨橋')
        self.multi.toggled.connect(lambda _on: self.fill())
        every, none = QPushButton('全選顯示'), QPushButton('全不選')
        every.clicked.connect(lambda: self.pick_shown(True))
        none.clicked.connect(lambda: self.pick_shown(False))
        row.addWidget(self.search, 1)
        for widget in (self.multi, every, none):
            row.addWidget(widget)
        lay.addLayout(row)
        self.table = QTableWidget(0, len(HEADS))
        self.table.setHorizontalHeaderLabels(HEADS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        head = self.table.horizontalHeader()
        for col, width in enumerate((110, 0, 110, 70, 110, 70)):
            if width:
                self.table.setColumnWidth(col, width)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._checked)
        lay.addWidget(self.table, 1)
        foot = QHBoxLayout()
        self.count = QLabel('')
        cancel, self.ok = QPushButton('取消'), QPushButton('加入清單')
        theme.primary(self.ok)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        foot.addWidget(self.count, 1)
        foot.addWidget(cancel)
        foot.addWidget(self.ok)
        lay.addLayout(foot)
        self.fill()

    def fill(self):
        word = self.search.text().strip().lower()
        self.shown = [n for n, e in enumerate(self.entries)
                      if (not self.multi.isChecked() or e.get('is_multi'))
                      and word in f"{e.get('township')} {e.get('bridge')} {e.get('inventory_id')}".lower()]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.shown))
        for y, n in enumerate(self.shown):
            e = self.entries[n]
            for x, value in enumerate((e.get('township'), e.get('bridge'), e.get('inventory_id'), e.get('span_count') or '',
                                       e.get('date'), e.get('defects'))):
                item = QTableWidgetItem(str('' if value is None else value) or '—')
                if x == 0:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if n in self.picked else Qt.CheckState.Unchecked)
                self.table.setItem(y, x, item)
        self.table.blockSignals(False)
        self._count()

    def _checked(self, item):
        if item.column() == 0:
            (self.picked.add if item.checkState() == Qt.CheckState.Checked else self.picked.discard)(self.shown[item.row()])
            self._count()

    def pick_shown(self, on):
        (self.picked.update if on else self.picked.difference_update)(self.shown)
        self.fill()

    def _count(self):
        self.count.setText(f'共 {len(self.entries)} 座，顯示 {len(self.shown)} 座，已選 {len(self.picked)} 座')
        self.ok.setEnabled(bool(self.picked))

    def chosen(self):
        return [self.entries[n] for n in sorted(self.picked)]
