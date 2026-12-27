"""① 核對缺失的版面配合：清單不用左右捲動、一筆盡量一行；編輯區自動分到需要的高度（獨立元件，不是 Mixin）。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics

from ..core.u_change import UChange
from .u_alert import TAG_ROLE

RAW = Qt.ItemDataRole.UserRole + 77          # 備註原本的分行（位置／樣態尺寸）；一行放得下時合成一行顯示
FLEX = ('前期備註', '本期備註', '處理方式', '網站上的紀錄', '備註')      # 分掉剩餘寬度的欄；其他欄依內容
LIMIT, BADGE_LIMIT, FLEX_MIN, PAD = 130, 190, 90, 14


def share(needs, room):
    """把 room 分給各欄：先滿足需要較少的，剩下的平均分。"""
    out, left = [0] * len(needs), room
    order = sorted(range(len(needs)), key=lambda i: needs[i])
    for n, i in enumerate(order):
        out[i] = max(FLEX_MIN, min(needs[i], left // (len(order) - n)))
        left -= out[i]
    for i in order:
        out[i] += max(0, left) // len(order)
    return out


class DefectColumns(QObject):
    """缺失清單欄寬與列高：寬度變動時重新分配。"""

    def __init__(self, table):
        super().__init__(table)
        self.table, self.names, self._width = table, (), 0
        table.horizontalHeader().setStretchLastSection(False)
        table.horizontalHeader().setMinimumSectionSize(30)     # 預設最小寬度會讓總寬多出幾點，出現左右捲動
        table.horizontalHeader().setFixedHeight(28)
        table.viewport().installEventFilter(self)

    def eventFilter(self, _obj, event):
        if event.type() == QEvent.Type.Resize and event.size().width() != self._width:
            self.fit()
        return False

    def set_names(self, names):
        self.names = tuple(names)
        self.table.setColumnCount(len(self.names))
        self.table.setHorizontalHeaderLabels(self.names)

    def _fixed_width(self, col, metrics, bold):
        """依最寬的內容；單行超過上限的折成兩行。"""
        table, name = self.table, self.names[col]
        limit, need = (BADGE_LIMIT if name == '判定' else LIMIT), metrics.horizontalAdvance(name) + PAD
        for row in range(table.rowCount()):
            item = table.item(row, col)
            if item is None:
                continue
            if name == '判定':                                  # 膠囊：粗體加左右留白
                need = max(need, bold.horizontalAdvance(item.text()) + 26)
                continue
            if isinstance(item.data(TAG_ROLE), UChange):       # U 值升降短標
                need = max(need, metrics.horizontalAdvance('▲U 1→2') + 26)
            lines = item.text().split('\n')
            width = max(metrics.horizontalAdvance(line) for line in lines)
            if len(lines) == 1 and width + PAD > limit:
                width = (width + 1) // 2 + metrics.horizontalAdvance('字')
            need = max(need, width + PAD)
        return min(need, limit)

    def fit(self):
        table = self.table
        self._width = table.viewport().width()
        if not self.names:
            return
        metrics, font = table.fontMetrics(), QFont(table.font())
        font.setBold(True)
        bold, rows = QFontMetrics(font), range(table.rowCount())
        flex = [c for c, name in enumerate(self.names) if name in FLEX]
        widths = {c: self._fixed_width(c, metrics, bold) for c in range(len(self.names)) if c not in flex}
        single = {}                                            # 備註合成一行時的寬度
        for col in flex:
            for row in rows:
                item = table.item(row, col)
                if item.data(RAW) is None:
                    item.setData(RAW, item.text())
                single[row, col] = metrics.horizontalAdvance(item.data(RAW).replace('\n', ' ')) + PAD
        needs = [max([metrics.horizontalAdvance(self.names[c]) + PAD, *(single[r, c] for r in rows)]) for c in flex]
        widths.update(zip(flex, share(needs, self._width - sum(widths.values()))))
        for col, width in widths.items():
            table.setColumnWidth(col, width)
        line = metrics.lineSpacing()
        for row in rows:
            one = all(single[row, c] <= widths[c] for c in flex) and all(
                not isinstance(table.item(row, c).data(TAG_ROLE), UChange)
                and '\n' not in table.item(row, c).text()
                and (self.names[c] == '判定' or metrics.horizontalAdvance(table.item(row, c).text()) + 8 <= widths[c])
                for c in widths if c not in flex)
            for col in flex:
                item = table.item(row, col)
                raw = item.data(RAW)
                text = raw.replace('\n', ' ') if single[row, col] <= widths[col] else raw
                if item.text() != text:
                    item.setText(text)
            table.setRowHeight(row, line + 12 if one else line * 2 + 6)


class CardFitter(QObject):
    """清單與編輯區上下排列時：編輯區分到剛好不用捲的高度，其餘給清單；自己拖過分隔線後不再自動調整。"""
    LIST_MIN = 110                          # 清單至少的高度

    def __init__(self, parts, scroll, card, table):
        super().__init__(parts)
        self.parts, self.scroll, self.card, self.table = parts, scroll, card, table
        self.moved, self.need = False, {}       # need：檢視／修改時編輯區各自最高用到多少（換筆時分隔線不來回跳）
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.fit)
        parts.splitterMoved.connect(self._dragged)
        parts.installEventFilter(self)
        card.installEventFilter(self)

    def _dragged(self, *_):
        self.moved = True

    def reset(self):
        """換了排列方式：重新自動調整。"""
        self.moved, self.need = False, {}
        self.timer.start(0)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize and obj is self.parts:
            self.need = {}
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize):
            self.timer.start(0)
        return False

    def fit(self):
        sizes = self.parts.sizes()
        if self.moved or self.parts.orientation() != Qt.Orientation.Vertical or not all(sizes):
            return
        editing = self.card.edit_toggle.isChecked()
        need = self.card.layout().totalHeightForWidth(self.scroll.viewport().width()) + 2
        need = self.need[editing] = max(self.need.get(editing, 0), need)
        table = self.table
        rows = sum(table.rowHeight(r) for r in range(table.rowCount())) + table.horizontalHeader().height() + 6
        room = max(self.LIST_MIN, min(max(rows, self.LIST_MIN), sum(sizes) - need))
        if abs(sizes[0] - room) > 1:
            self.parts.setSizes([room, sum(sizes) - room])
