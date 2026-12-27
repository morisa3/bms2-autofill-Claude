"""照片核對「照片資料夾關聯」視窗：先選縣市，再加入這個縣市的資料夾，並標記本期／前期。只記錄路徑，不動資料夾內容。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout,
)

from ..core import own_photos
from ..core.county import COUNTIES

ROOT, PERIOD, COUNTY = (Qt.ItemDataRole.UserRole + i for i in range(3))
SHARED = '各縣市共用'


def period_tag(period):
    return f'【{period}】' if period else '【不分期】'


class RootsDialog(QDialog):
    def __init__(self, roots, parent=None, periods=None, counties=None, county=''):
        super().__init__(parent)
        self.setWindowTitle('照片核對：照片資料夾關聯')
        self.resize(760, 420)
        lay = QVBoxLayout(self)
        tip = QLabel('先選縣市，再加入這個縣市存放委外掃描檔／拍攝照片的資料夾（可多個）。開啟橋梁或切換帳號時，只會列出該縣市的資料夾。'
                     '把資料夾標為「本期」或「前期」，並在名稱寫上年度（例：115年、113年、111年），會依年度由新到舊排列。'
                     '程式只讀取，不會修改或刪除裡面的檔案。')
        tip.setWordWrap(True)
        lay.addWidget(tip)
        top = QHBoxLayout()
        top.addWidget(QLabel('縣市'))
        self.county_box = QComboBox()
        top.addWidget(self.county_box)
        top.addStretch(1)
        lay.addLayout(top)
        self.listing = QListWidget()
        periods, self._chosen = own_photos.clean_periods(periods, roots), own_photos.clean_counties(counties, roots)
        for r in own_photos.clean_roots(roots):
            self._append(r, periods.get(r, ''), own_photos.county_of_root(r, self._chosen))
        lay.addWidget(self.listing, 1)
        row = QHBoxLayout()
        for text, slot in (('＋ 新增資料夾…', self._add), ('移除選取', self._remove), ('設為本期', lambda: self._mark('本期')),
                           ('設為前期', lambda: self._mark('前期')), ('不分期', lambda: self._mark('')),
                           ('設定縣市…', self._ask_county), ('上移', lambda: self._move(-1)), ('下移', lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            if text in ('上移', '下移'):
                b.setToolTip('同縣市、同期別、同年度的資料夾才能調整先後')
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self._sort()
        self._fill_counties(county if county in COUNTIES else None)
        self.county_box.currentIndexChanged.connect(self._filter)
        self._filter()

    # ── 清單 ──
    def _append(self, root, period='', county=''):
        item = QListWidgetItem()
        for role, value in ((ROOT, root), (PERIOD, period), (COUNTY, county)):
            item.setData(role, value)
        self._show(item)
        self.listing.addItem(item)
        return item

    @staticmethod
    def _show(item):
        year = own_photos.year_of(item.data(ROOT))
        item.setText(f"{period_tag(item.data(PERIOD))} {item.data(COUNTY) or SHARED}{f' {year}年' if year > 0 else ''}　{item.data(ROOT)}")

    def _items(self):
        return [self.listing.item(i) for i in range(self.listing.count())]

    @staticmethod
    def _order(item):
        return own_photos.root_order(item.data(ROOT), item.data(PERIOD), item.data(COUNTY))

    def _sort(self):
        now = self.listing.currentItem()
        items = sorted(self._items(), key=self._order)
        while self.listing.count():
            self.listing.takeItem(0)
        for item in items:
            self.listing.addItem(item)
        if now is not None:
            self.listing.setCurrentItem(now)

    def _fill_counties(self, chosen):
        """chosen：None＝全部、''＝共用、其他＝縣市。"""
        counts = {}
        for item in self._items():
            counts[item.data(COUNTY)] = counts.get(item.data(COUNTY), 0) + 1
        self.county_box.blockSignals(True)
        self.county_box.clear()
        self.county_box.addItem(f'全部（{self.listing.count()}）', None)
        for value in (*COUNTIES, ''):
            count = counts.get(value, 0)
            self.county_box.addItem((value or SHARED) + (f'（{count}）' if count else ''), value)
        at = next((i for i in range(self.county_box.count()) if self.county_box.itemData(i) == chosen), 0)
        self.county_box.setCurrentIndex(at)
        self.county_box.blockSignals(False)

    def _filter(self, _index=0):
        wanted = self.county_box.currentData()
        for item in self._items():
            item.setHidden(wanted is not None and item.data(COUNTY) != wanted)
        now = self.listing.currentItem()
        if now is not None and now.isHidden():
            self.listing.setCurrentRow(-1)

    def _changed(self):
        self._sort()
        self._fill_counties(self.county_box.currentData())
        self._filter()

    # ── 結果 ──
    def roots(self) -> list[str]:
        return own_photos.clean_roots(item.data(ROOT) for item in self._items())

    def periods(self) -> dict:
        return own_photos.clean_periods({item.data(ROOT): item.data(PERIOD) for item in self._items()})

    def counties(self) -> dict:
        """和路徑判斷結果不同，或使用者指定過的才記錄。"""
        return {root: county for item in self._items() for root, county in ((item.data(ROOT), item.data(COUNTY)),)
                if root in self._chosen or county != own_photos.county_of_root(root)}

    # ── 按鈕 ──
    def _mark(self, period):
        item = self.listing.currentItem()
        if item is not None:
            item.setData(PERIOD, period)
            self._show(item)
            self._changed()

    def _set_county(self, item, county):
        item.setData(COUNTY, county)
        self._chosen[item.data(ROOT)] = county
        self._show(item)
        self._changed()

    def _ask_county(self):
        item = self.listing.currentItem()
        if item is None:
            return
        choices = [*COUNTIES, SHARED]
        now = choices.index(item.data(COUNTY) or SHARED)
        text, ok = QInputDialog.getItem(self, '設定縣市', '這個資料夾屬於：', choices, now, False)
        if ok:
            self._set_county(item, '' if text == SHARED else text)

    def _add(self):
        start = self.listing.currentItem().data(ROOT) if self.listing.currentItem() else ''
        folder = QFileDialog.getExistingDirectory(self, '選擇照片資料夾關聯', start)
        folder = str(Path(folder)) if folder else ''
        if not folder or folder in self.roots():
            return
        chosen = self.county_box.currentData()                 # 選「全部」時依路徑判斷縣市
        item = self._append(folder, '', own_photos.county_of_root(folder))
        self.listing.setCurrentItem(item)
        if chosen is not None:
            self._set_county(item, chosen)
        else:
            self._changed()

    def _remove(self):
        row = self.listing.currentRow()
        if row >= 0:
            self._chosen.pop(self.listing.takeItem(row).data(ROOT), None)
            self._changed()

    def _move(self, step):
        row = self.listing.currentRow()
        to = row + step
        if row < 0 or not (0 <= to < self.listing.count()) or self._order(self.listing.item(row)) != self._order(self.listing.item(to)):
            return
        item = self.listing.takeItem(row)
        self.listing.insertItem(to, item)
        self.listing.setCurrentRow(to)
