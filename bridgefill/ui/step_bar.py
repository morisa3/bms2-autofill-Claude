"""填報作業的步驟進度列（①～⑤）與狀態數字卡。

步驟文字仍由主視窗以 setTabText 更新（例：「① 核對缺失 (9)」「④ 基本照片 (2/6)」），這裡只負責換成
「名稱＋剩餘數量」的顯示方式；切換分頁、快捷鍵與其他程式的用法不變。
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, QRectF, QSize, Qt, Property, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QLayout, QPushButton, QSizePolicy, QTabWidget, QWidget

from . import theme

SLIDE_MS = 160
PLAIN, WAIT, GO, DONE, BAD = 'plain', 'wait', 'go', 'done', 'bad'
WAIT_WORDS = ('筆待確認', '筆可送出')                     # ①、② 括號內數字的意思
SHORT = {'下橋路徑／匯出': '路徑／匯出'}                     # 工作區較窄時的簡稱


def split_step(index: int, text: str) -> tuple[str, str, str]:
    """分頁文字 → （名稱, 進度說明, 狀態）。例：'① 核對缺失 (9)' → ('核對缺失', '9 筆待確認', 'wait')。"""
    body = re.sub(r'^[①②③④⑤]\s*', '', text).strip()
    found = re.match(r'^(.*?)\s*(\((?:⚠?\d+(?:/\d+)?|未送)\)|✓認可|✓)?$', body)
    name, mark = found[1], found[2] or ''
    if mark == '✓':
        return name, '已完成', DONE
    if mark == '✓認可':
        return name, '已認可完成', DONE
    if mark == '(未送)':
        return name, '尚未送出', WAIT
    if mark.startswith('(⚠'):
        return name, f'{mark[2:-1]} 筆送出異常', BAD
    if '/' in mark:
        done, total = mark[1:-1].split('/')
        return name, f'已上傳 {done}／{total}', WAIT
    if mark:
        return name, f'{mark[1:-1]} {WAIT_WORDS[index] if index < len(WAIT_WORDS) else "項待處理"}', GO if index == 1 else WAIT
    return name, '', PLAIN


class StepTabs(QTabWidget):
    """分頁內容照舊，原本的分頁列改由 StepBar 顯示。"""

    textChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabBar().hide()

    def setTabText(self, index, text):
        super().setTabText(index, text)
        self.textChanged.emit()

    def tabInserted(self, index):
        super().tabInserted(index)
        self.textChanged.emit()


class StepBar(QWidget):
    HEIGHT = 46

    def __init__(self, tabs: StepTabs, parent=None):
        super().__init__(parent)
        self.tabs = tabs
        self._offset, self._hover = 0.0, -1
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(1)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName('作業步驟')
        self._anim = QPropertyAnimation(self, b'offset', self)
        self._anim.setDuration(SLIDE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        tabs.textChanged.connect(self._refresh)
        tabs.currentChanged.connect(self._slide)
        self._refresh()

    def get_offset(self):
        return self._offset

    def set_offset(self, value):
        self._offset = float(value)
        self.update()

    offset = Property(float, get_offset, set_offset)

    def _refresh(self):
        parts = [split_step(i, self.tabs.tabText(i)) for i in range(self.tabs.count())]
        self.setAccessibleDescription('、'.join(f'{name} {note}'.strip() for name, note, _ in parts))
        self.update()

    def _slide(self, index):
        self._anim.stop()
        if index >= 0 and self.isVisible():
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(float(index))
            self._anim.start()
        else:
            self.set_offset(max(0, index))

    def _index_at(self, x):
        count = self.tabs.count()
        return max(0, min(count - 1, int(x * count / max(1, self.width())))) if count else -1

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.tabs.setCurrentIndex(self._index_at(event.position().x()))

    def mouseMoveEvent(self, event):
        index = self._index_at(event.position().x())
        if index != self._hover:
            self._hover = index
            name, note, _ = split_step(index, self.tabs.tabText(index))
            self.setToolTip(f'{index + 1}. {name}' + (f'：{note}' if note else ''))
            self.update()

    def leaveEvent(self, event):
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        self.tabs.setCurrentIndex(max(0, min(self.tabs.count() - 1, self.tabs.currentIndex() + step)))

    def paintEvent(self, _event):
        count = self.tabs.count()
        if not count:
            return
        t = theme.tokens()
        notes = {PLAIN: t['text_muted'], WAIT: theme.adapt_fg('#8a4500'), GO: t['accent_fg'],
                 DONE: theme.adapt_fg('#1b5e20'), BAD: theme.adapt_fg('#c42b1c')}
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        wide, bottom = self.width() / count, self.height() - 2
        p.fillRect(QRectF(0, bottom + 1, self.width(), 1), QColor(t['border_strong']))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t['accent_soft']))
        p.drawRoundedRect(QRectF(self._offset * wide, 0, wide, bottom), 6, 6)
        p.fillRect(QRectF(self._offset * wide, bottom - 1, wide, 3), QColor(t['accent']))
        base = QFont(self.font())
        for i in range(count):
            name, note, state = split_step(i, self.tabs.tabText(i))
            on, x = self.tabs.currentIndex() == i, i * wide
            if self._hover == i and not on:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t['surface_hover']))
                p.drawRoundedRect(QRectF(x, 0, wide, bottom - 2), 6, 6)
            circle = QRectF(x + 7, 5, 18, 18)
            p.setPen(QColor(t['accent'] if on else t['border_strong']))
            p.setBrush(QColor(t['accent'] if on else t['surface']))
            p.drawEllipse(circle)
            font = QFont(base)
            font.setPointSizeF(8.5)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor('#ffffff' if on else t['text_muted']))
            p.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(i + 1))
            font = QFont(base)
            font.setPointSizeF(9.8)
            font.setBold(on)
            p.setFont(font)
            p.setPen(QColor(t['accent_fg'] if on else t['text']))
            area = QRectF(x + 30, 3, wide - 33, 22)
            metrics = p.fontMetrics()
            if metrics.horizontalAdvance(name) > area.width():
                name = SHORT.get(name, name)
            p.drawText(area, Qt.AlignmentFlag.AlignVCenter, metrics.elidedText(name, Qt.TextElideMode.ElideRight, int(area.width())))
            if note:
                font = QFont(base)
                font.setPointSizeF(8.5)
                p.setFont(font)
                p.setPen(QColor(notes[state]))
                area = QRectF(x + 30, 23, wide - 33, 18)
                p.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, int(area.width())))
        if self.hasFocus():
            p.setPen(QColor(t['accent']))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.tabs.currentIndex() * wide + 1.5, 1.5, wide - 3, bottom - 3), 5, 5)
        p.end()


class StatusCard(QPushButton):
    """狀態篩選的數字卡：text() 仍是「名稱 筆數」，寬的時候上名稱下數字，窄的時候同一行。"""

    TALL, FLAT, MIN_WIDTH = 44, 24, 86
    optional = False                     # 0 筆時可以收起（畫面窄、排不進兩列時）

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._skip_retheme = True
        self.setStyleSheet('min-height:0; padding:0; border:none;')     # 外觀自行繪製，不受一般按鈕最小高度影響
        self._number_color = None

    def show_count(self, label, number, color):
        """color：有筆數時數字的顏色（日間色，夜間自動換）。"""
        self._number_color = color if number else None
        self.setText(f'{label} {number}')
        self.update()

    def empty(self):
        return self.text().endswith(' 0')

    def label_width(self):
        """一行顯示（名稱與筆數並排）需要的寬度。"""
        return self.fontMetrics().horizontalAdvance(self.text()) + 26

    def sizeHint(self):
        return QSize(max(self.MIN_WIDTH, self.label_width()), self.TALL)

    def minimumSizeHint(self):
        return QSize(40, self.FLAT)

    def paintEvent(self, _event):
        t = theme.tokens()
        label, _, number = self.text().rpartition(' ')
        on = self.isChecked()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        edge = 2.0 if on else 1.0
        pen = p.pen()
        pen.setColor(QColor(t['accent'] if on or self.underMouse() or self.hasFocus() else t['border']))
        pen.setWidthF(edge)
        p.setPen(pen)
        p.setBrush(QColor(t['surface_pressed'] if self.isDown() else t['accent_soft'] if on else
                          t['surface_hover'] if self.underMouse() else t['surface']))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(edge / 2, edge / 2, -edge / 2, -edge / 2), 7, 7)
        color = QColor(theme.adapt_fg(self._number_color) if self._number_color else t['text_muted'])
        tall = self.height() >= self.TALL - 4
        area = QRectF(self.rect()).adjusted(8, 2, -8, -2)
        font = QFont(self.font())
        font.setPointSizeF(8.8)
        value = QFont(font)
        value.setBold(True)
        value.setPointSizeF(13 if tall else 10.5)
        p.setFont(value)
        need = p.fontMetrics().horizontalAdvance(number) + 6
        p.setPen(color)
        if tall:
            p.drawText(QRectF(area.x(), area.y() + 16, area.width(), area.height() - 16),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, number)
            words = QRectF(area.x(), area.y(), area.width(), 18)
        else:
            p.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, number)
            words = area.adjusted(0, 0, -need, 0)
        p.setFont(font)
        p.setPen(QColor(t['accent_fg'] if on else t['text']))
        p.drawText(words, Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(words.width())))
        p.end()


class CardGrid(QLayout):
    """數字卡排版：放得下就全部一列（上下兩行的大卡）；放不下改成每列等寬的小卡，分兩列或三列。
    兩列放不下時，先收起 0 筆的次要狀態（optional），少佔一列。"""

    GAP = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def plan(self, width):
        """（要顯示的卡片, 欄數, 卡片高度）。"""
        cards = self._shown()
        columns, height = self._fit(cards, width)
        if cards and -(-len(cards) // columns) > 2:
            cards = [c for c in cards if not (c.optional and c.empty() and not c.isChecked())]
            columns, height = self._fit(cards, width)
        return cards, columns, height

    def _fit(self, cards, width):
        if not cards:
            return 1, 0
        if sum(max(StatusCard.MIN_WIDTH, c.fontMetrics().horizontalAdvance(c.text().rpartition(' ')[0]) + 20) + self.GAP
               for c in cards) - self.GAP <= width:
            return len(cards), StatusCard.TALL
        need = max(c.label_width() for c in cards) + self.GAP
        rows = next((r for r in (2, 3, 4) if -(-len(cards) // r) * need - self.GAP <= width), 5)
        return max(1, -(-len(cards) // rows)), StatusCard.FLAT

    def _shown(self):
        return [i.widget() for i in self._items if i.widget() is not None and not i.widget().isHidden()]

    def heightForWidth(self, width):
        cards, columns, height = self.plan(width)
        rows = -(-len(cards) // columns)
        return rows * height + max(0, rows - 1) * self.GAP

    def minimumSize(self):
        return QSize(200, StatusCard.FLAT if self._shown() else 0)

    def sizeHint(self):
        return QSize(600, StatusCard.TALL)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        cards, columns, height = self.plan(rect.width())
        for card in self._shown():                            # 收起的移到看不到的地方，也不能用鍵盤選到
            card.setFocusPolicy(Qt.FocusPolicy.StrongFocus if card in cards else Qt.FocusPolicy.NoFocus)
            if card not in cards:
                card.setGeometry(QRect(-500, 0, 100, StatusCard.FLAT))
        if not cards:
            return
        spare = rect.width() - self.GAP * (columns - 1)
        if height == StatusCard.TALL:                         # 一列時依名稱長短分配寬度，長名稱不會被省略
            needs = [max(StatusCard.MIN_WIDTH, c.fontMetrics().horizontalAdvance(c.text().rpartition(' ')[0]) + 20) for c in cards]
            extra = max(0, spare - sum(needs)) / len(cards)
            widths = [n + extra for n in needs]
        else:
            widths = [spare / columns] * columns
        for i, card in enumerate(cards):
            row, column = divmod(i, columns)
            left = rect.x() + sum(widths[:column]) + self.GAP * column
            card.setGeometry(QRect(round(left), rect.y() + row * (height + self.GAP), round(widths[column]), height))
