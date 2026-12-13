"""主視窗版面用的小元件：方案 B 網站隱藏窄邊、③ 待填區有段式捲動容器。"""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget

from . import theme


class SiteRail(QWidget):
    """方案 B：網站隱藏時工作區左側的窄邊（直排「▶ 🌐 顯示網站（已隱藏）」，字身不旋轉），點一下就展開網站。"""

    clicked = Signal()
    # 直排：每個字由上往下一字一格（括號用直排專用字形），空字串＝留一點間隔
    GLYPHS = ('▶', '', '🌐', '', '顯', '示', '網', '站', '', '︵', '已', '隱', '藏', '︶')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('網站已隱藏（背景仍保持登入）：點一下展開網站')
        self.label = ''.join(self.GLYPHS)

    def minimumSizeHint(self):
        return QSize(32, self._text_height() + 20)

    def _text_height(self):
        line = self.fontMetrics().height()
        return sum(line if g else line // 2 for g in self.GLYPHS)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event):
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.setPen(QColor(t['border']))
        p.setBrush(QColor(t['accent_soft'] if self.underMouse() else t['header_bg']))
        p.drawRoundedRect(rect, 6, 6)
        font = QFont(self.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t['accent_fg']))
        line = p.fontMetrics().height()
        y = 10.0
        for glyph in self.GLYPHS:
            if not glyph:
                y += line / 2
                continue
            p.drawText(QRectF(0, y, self.width(), line), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, glyph)
            y += line
        p.end()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


class _SteppedChoiceScrollArea(QScrollArea):
    """【…】待填區專屬有段式捲動容器：每滾動一格精準對齊一列，並依總列數自動貼合整列高度避免半列截斷。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._row_step = 34
        self._total_rows = 0
        self._max_visible = 4
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def configure_stepped_rows(self, *, row_step: int = 34, total_rows: int = 0, max_visible: int = 4):
        self._row_step = max(24, int(row_step))
        self._total_rows = max(0, int(total_rows))
        self._max_visible = max(1, int(max_visible))
        vis = max(1, min(self._total_rows, self._max_visible)) if self._total_rows else 1
        # 與 choice_box（row_count * row_step + 2）精準對齊，確保最底列完整顯示且不露出下一列半截
        exact_h = vis * self._row_step + 2
        self.setFixedHeight(exact_h)
        sb = self.verticalScrollBar()
        sb.setSingleStep(self._row_step)
        sb.setPageStep(self._row_step * vis)
        if self._total_rows <= self._max_visible:
            sb.setValue(0)

    def wheelEvent(self, event):
        sb = self.verticalScrollBar()
        if sb is None or sb.maximum() <= 0:
            super().wheelEvent(event)
            return
        dy = event.angleDelta().y()
        if dy == 0:
            super().wheelEvent(event)
            return
        steps = -1 if dy > 0 else 1
        cur_row = round(sb.value() / self._row_step)
        max_row = max(0, (sb.maximum() + self._row_step - 1) // self._row_step)
        target_row = max(0, min(max_row, cur_row + steps))
        sb.setValue(min(sb.maximum(), target_row * self._row_step))
        event.accept()
