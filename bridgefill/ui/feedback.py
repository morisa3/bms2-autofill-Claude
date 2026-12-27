"""操作回饋：按鈕完成／失敗的短暫標示，以及列、卡片的淡出提示。都不改變版面，也不擋滑鼠。"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Property, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QStyle, QWidget

from . import theme

FLASH_MS, BLINK_MS, MARK_MS = 700, 600, 1600        # 閃爍每次 0.6 秒，每秒不到 3 次
MARKS = {'done': '✓ 完成', 'failed': '✕ 失敗'}


def animated() -> bool:
    """Windows 關閉視窗動畫時不做淡出。"""
    return QApplication.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0


class Flash(QWidget):
    """蓋在元件某一塊上的色塊，淡出後自動消失。"""

    def __init__(self, parent, rect, color):
        super().__init__(parent)
        self._color, self._level = QColor(color), 0.45
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(rect)
        self._anim = QPropertyAnimation(self, b'level', self)
        self._anim.setDuration(FLASH_MS)
        self._anim.setStartValue(0.45)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InQuad)
        self._anim.finished.connect(self.deleteLater)
        self.show()
        self.raise_()
        self._anim.start()

    def get_level(self):
        return self._level

    def set_level(self, value):
        self._level = float(value)
        self.update()

    level = Property(float, get_level, set_level)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setOpacity(self._level)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawRoundedRect(self.rect(), 6, 6)
        p.end()


class Blink(Flash):
    """粗框加色塊連閃數次，用在一定要看到的提示。"""

    def __init__(self, parent, rect, color, times):
        self._ring = QColor(color)
        super().__init__(parent, rect, color)
        self._anim.stop()
        self._anim.setDuration(BLINK_MS * times)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)
        self._anim.setStartValue(0.0)
        for i in range(times):
            self._anim.setKeyValueAt((i + 0.35) / times, 1.0)
            if i:
                self._anim.setKeyValueAt(i / times, 0.0)
        self._anim.start()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setOpacity(self._level)
        fill = QColor(self._ring)
        fill.setAlphaF(0.4)
        p.setPen(QPen(self._ring, 4))
        p.setBrush(fill)
        p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 7, 7)
        p.end()


def blink(host, rect, color, times=3):
    """在 host 的一塊區域上連閃數次（Windows 關閉動畫時不做，靠原本的紅底提示）。"""
    if not host.isVisible() or rect.isEmpty() or not animated():
        return None
    return Blink(host, rect, color, times)


def flash(widget, color=None):
    """讓一個元件閃一下（看不到的元件不處理）。"""
    if widget is None or not widget.isVisible() or not animated():
        return None
    return Flash(widget, widget.rect(), color or theme.tokens()['accent'])


def flash_row(table, row, color=None):
    """讓表格的一列閃一下。"""
    if not table.isVisible() or not 0 <= row < table.rowCount() or not animated():
        return None
    rect = table.visualRect(table.model().index(row, 0))
    if not rect.isValid() or rect.bottom() < 0 or rect.top() > table.viewport().height():
        return None
    rect.setLeft(0)
    rect.setWidth(table.viewport().width())
    return Flash(table.viewport(), rect, color or theme.tokens()['accent'])


def mark(button, state):
    """按鈕短暫顯示「✓ 完成」或「✕ 失敗」後恢復原文字；寬度固定，旁邊的按鈕不會移動。"""
    if button is None or not button.isVisible():
        return
    timer = getattr(button, '_mark_timer', None)
    if timer is None:
        timer = button._mark_timer = QTimer(button)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: _restore(button))
    elif timer.isActive():
        _restore(button)
    button._mark_saved = (button.text(), button.minimumWidth(), button.maximumWidth())
    button.setFixedWidth(max(button.width(), button.fontMetrics().horizontalAdvance(MARKS[state]) + 20))
    button.setText(MARKS[state])
    timer.start(MARK_MS)


def _restore(button):
    button._mark_timer.stop()
    text, low, high = button._mark_saved
    if button.text() in MARKS.values():                 # 期間程式已改成別的文字就不蓋回去
        button.setText(text)
    button.setMinimumWidth(low)
    button.setMaximumWidth(high)
