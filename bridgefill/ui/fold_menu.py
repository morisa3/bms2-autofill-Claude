"""可收合的選單：一條一條往下排，滑到分類標題才在原地展開該類功能（其他功能選單使用）。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QTimer, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QMenu

from . import icons, theme

WIDTH = 290                              # 固定寬度，展開時選單不會忽寬忽窄
DWELL_MS = 160                           # 停留多久才展開；只是經過標題時不展開，下面的項目不會跑掉


class Section:
    """一個分類；addAction／addSeparator 用法與 QMenu 相同，項目平時收起來。"""

    def __init__(self, menu, title):
        self.menu, self.title, self.items, self.is_open = menu, title, [], False
        self.head = menu.addAction(title)
        self.set_open(False)

    def _keep(self, action):
        action.setVisible(self.is_open)
        self.items.append(action)
        return action

    def addAction(self, text, slot=None):
        action = self._keep(self.menu.addAction('　' + text))
        if slot is not None:
            action.triggered.connect(lambda _checked=False: slot())
        return action

    def addMenu(self, text):
        child = QMenu('　' + text, self.menu)
        theme.round_menu(child)
        self._keep(self.menu.addMenu(child))
        return child

    def addSeparator(self):
        return self._keep(self.menu.addSeparator())

    def set_open(self, on):
        self.is_open = on
        for action in self.items:
            action.setVisible(on)


class FoldMenu(QMenu):
    def __init__(self, parent=None):
        super().__init__(parent)
        theme.round_menu(self)
        self.setToolTipsVisible(True)
        self.setMinimumWidth(WIDTH)
        self.sections = []
        self.waiting = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(DWELL_MS)
        self.timer.timeout.connect(self._dwell)
        self.hovered.connect(self._hover)
        self.aboutToShow.connect(self.fold_all)

    def section(self, title):
        result = Section(self, title)
        self.sections.append(result)
        return result

    def section_of(self, action):
        return next((s for s in self.sections if s.head is action), None)

    def fold_all(self):
        self.timer.stop()
        for section in self.sections:
            section.set_open(False)

    def unfold(self, section):
        """展開一類。下面的分類收起來；上面的只有放不下時才收，滑鼠指著的標題才不會移位。"""
        at = self.sections.index(section)
        for other in self.sections[at + 1:]:
            other.set_open(False)
        section.set_open(True)
        screen = self.screen().availableGeometry() if self.screen() else None
        for other in self.sections[:at]:
            if screen is None or self.y() + self.sizeHint().height() <= screen.bottom():
                break
            other.set_open(False)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for section in self.sections:
            row = self.actionGeometry(section.head)
            icons.draw(painter, 'down' if section.is_open else 'right',
                       QRectF(row.right() - 24, row.center().y() - 6, 14, 14), theme.tokens()['text_muted'])
        painter.end()

    def _hover(self, action):
        self.waiting = self.section_of(action)
        if self.waiting is not None and not self.waiting.is_open:
            self.timer.start()
        else:
            self.timer.stop()

    def _dwell(self):
        if self.isVisible() and self.waiting is not None:
            self.unfold(self.waiting)

    def _toggle(self, action):
        """按分類標題：展開或收合，選單不關閉。"""
        section = self.section_of(action)
        if section is None:
            return False
        self.timer.stop()
        if section.is_open:
            section.set_open(False)
        else:
            self.unfold(section)
        return True

    def mousePressEvent(self, event):
        if self.section_of(self.actionAt(event.position().toPoint())) is None:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if not self._toggle(self.actionAt(event.position().toPoint())):
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        keys = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right)
        if event.key() not in keys or not self._toggle(self.activeAction()):
            super().keyPressEvent(event)
