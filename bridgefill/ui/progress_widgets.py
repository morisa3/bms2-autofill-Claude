"""工作進度的小元件：平滑進度條、鄉鎮列、「開啟」欄、落差膠囊、表格內的橋孔數比例條，以及共用常數。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QLabel, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget,
    QWidget,
)

from . import theme


WEEK_PAGE_SIZE = 6


ITEM_ROLE = Qt.ItemDataRole.UserRole + 32       # 清單第 0 欄：這一列的橋梁資料
TONES = {'blue': ('#0067c0', '#38bdf8'), 'green': ('#107c10', '#4ade80')}      # （日間, 夜間）
TRACK = ('#e2e8f0', '#334155')
GAP_ROLE = Qt.ItemDataRole.UserRole + 31        # 「落差」欄：可點的座數（值為鄉鎮工作表名稱，合計列為空字串）
GOOD_PCT, FAIR_PCT = 80.0, 60.0                 # 填寫進度：≥80% 綠、≥60% 橘、其餘紅


class SmoothBar(QWidget):
    """平滑進度條。tone：blue（檢測）、green（填寫）、status（填寫，依比例綠／橘／紅）、red（落差）。"""

    def __init__(self, pct: float = 0.0, *, tone: str = 'blue', show_pct: bool = False, parent=None):
        super().__init__(parent)
        self._pct, self._tone, self._show_pct = 0.0, tone, show_pct
        self.set_pct(pct)
        self.setMinimumSize(96 if show_pct else 40, 20 if show_pct else 8)
        self.setMaximumHeight(22 if show_pct else 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def pct(self) -> float:
        return self._pct

    def set_pct(self, pct: float, tooltip: str = ''):
        self._pct = max(0.0, min(100.0, float(pct or 0.0)))
        if tooltip:
            self.setToolTip(tooltip)
        self.update()

    def color(self) -> str:
        dark = theme.is_dark()
        if self._tone in TONES:
            return TONES[self._tone][dark]
        if self._tone == 'status' and self._pct >= GOOD_PCT:
            return '#4ade80' if dark else '#16a34a'
        if self._tone == 'status' and self._pct >= FAIR_PCT:
            return '#fbbf24' if dark else '#d97706'
        return '#f87171' if dark else '#dc2626'

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        text_w = 50.0 if self._show_pct else 0.0
        w, h = max(10.0, self.width() - text_w), 8.0
        y = (self.height() - h) / 2.0
        p.setBrush(QColor(TRACK[theme.is_dark()]))
        p.drawRoundedRect(QRectF(0, y, w, h), h / 2, h / 2)
        if self._pct > 0:
            p.setBrush(QColor(self.color()))
            p.drawRoundedRect(QRectF(0, y, max(h, w * self._pct / 100.0), h), h / 2, h / 2)
        if self._show_pct:
            font = QFont(self.font())
            font.setPointSizeF(8.6)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(theme.tokens()['text']))
            txt = f'{self._pct:.0f}%' if abs(self._pct - round(self._pct)) < 0.05 else f'{self._pct:.1f}%'
            p.drawText(QRectF(w, 0, text_w, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, txt)
        p.end()


class TownRow(QAbstractButton):
    """各鄉鎮一列：名稱、檢測／填寫座數與兩條進度；點一下右邊只看這個鄉鎮。"""
    HEIGHT = 52

    def __init__(self, sheet, text, inspected_pct, filled_pct, tooltip='', parent=None):
        super().__init__(parent)
        self.sheet, self.note = sheet, text
        self.pcts = (inspected_pct, filled_pct)
        self.setText(sheet)
        self.setToolTip(tooltip)
        self.setAccessibleName(f'{sheet}　{text}')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.HEIGHT)

    def sizeHint(self):
        return QSize(240, self.HEIGHT)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isChecked() or self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t['accent_soft'] if self.isChecked() else t['surface_hover']))
            p.drawRoundedRect(area, 6, 6)
        if self.hasFocus():
            p.setPen(QPen(QColor(t['accent']), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(area, 6, 6)
        line = area.adjusted(7, 4, -7, 0)
        line.setHeight(20)
        font = QFont(self.font())
        font.setPointSizeF(9)
        p.setFont(font)
        p.setPen(QColor(t['text_muted']))
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.note)
        room = line.width() - p.fontMetrics().horizontalAdvance(self.note) - 8
        font.setPointSizeF(10)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t['accent_fg'] if self.isChecked() else t['text']))
        p.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.sheet, Qt.TextElideMode.ElideRight, max(20, int(room))))
        p.setPen(Qt.PenStyle.NoPen)
        for i, (pct, tone) in enumerate(zip(self.pcts, ('blue', 'green'))):
            track = QRectF(line.left(), line.bottom() + 4 + i * 9, line.width(), 6)
            p.setBrush(QColor(TRACK[theme.is_dark()]))
            p.drawRoundedRect(track, 3, 3)
            if pct > 0:
                track.setWidth(max(6.0, track.width() * min(100.0, pct) / 100))
                p.setBrush(QColor(TONES[tone][theme.is_dark()]))
                p.drawRoundedRect(track, 3, 3)
        p.end()


class TownScroll(QScrollArea):
    """各鄉鎮的捲動區：高度由版面剩多少決定，不因鄉鎮多而把整頁撐高。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(TownRow.HEIGHT * 2)
        self.setStyleSheet('QScrollArea, QWidget#TownHost{background:transparent; border:none;}')

    def sizeHint(self):
        return QSize(240, TownRow.HEIGHT * 2)


class OpenDelegate(QStyledItemDelegate):
    """清單最後一欄的「開啟」：畫成小按鈕（不逐列建立元件，幾百座橋也不會變慢）。"""

    def paint(self, painter, option, index):
        view = QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        text, view.text = view.text, ''
        view.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, view.widget)
        t = theme.tokens()
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = QRectF(option.rect).adjusted(6, 4.5, -8, -5.5)
        painter.setPen(QPen(QColor(t['accent'] if hover else t['border_strong']), 1))
        painter.setBrush(QColor(t['surface_hover'] if hover else t['surface']))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor(t['accent_fg'] if hover else t['text']))
        painter.setFont(view.font)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class ElidedLabel(QLabel):
    """一行文字：放不下時以「…」省略，完整內容看滑鼠提示；不撐寬版面。text() 仍是完整文字。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.contentsRect(), self.alignment(),
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width()))


class NoticeLabel(QLabel):
    """總表狀態文字：有統計資料時（quiet）下方卡片已寫同樣的數字，只留「⚠」提醒；其餘文字放在滑鼠提示。"""

    def __init__(self, parent=None):
        super().__init__('', parent)
        self.setWordWrap(True)
        self.quiet = False
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.refresh()

    def set_quiet(self, quiet: bool):
        self.quiet = bool(quiet)
        self.refresh()

    def refresh(self):
        text = self.text().strip()
        self.setVisible(bool(text) and (text.startswith('⚠') or not self.quiet))


class BarTable(QTableWidget):
    """鄉鎮進度表：進度條欄平分剩餘寬度，但不窄於 BAR_MIN（視窗太窄時改用左右捲動，百分比不會被切掉）。"""
    BAR_MIN = 118

    def __init__(self, *args):
        super().__init__(*args)
        self.bar_columns = ()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_bars()

    def fit_bars(self):
        if not self.bar_columns or not self.rowCount():
            return
        others = sum(self.columnWidth(c) for c in range(self.columnCount()) if c not in self.bar_columns)
        room = (self.viewport().width() - others) // len(self.bar_columns)
        for col in self.bar_columns:
            self.setColumnWidth(col, max(self.BAR_MIN, room))


class GapDelegate(QStyledItemDelegate):
    """鄉鎮表「落差」欄：有落差時畫成紅色膠囊（點一下看該鄉鎮的待填清單）。"""

    def paint(self, painter, option, index):
        if index.data(GAP_ROLE) is None:
            super().paint(painter, option, index)
            return
        view = QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        text, view.text = view.text, ''
        view.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, view.widget)
        dark = theme.is_dark()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        font = QFont(view.font)
        font.setBold(True)
        painter.setFont(font)
        width = min(option.rect.width() - 4, painter.fontMetrics().horizontalAdvance(text) + 16)
        pill = QRectF(option.rect.center().x() - width / 2, option.rect.top() + 4, width, option.rect.height() - 8)
        painter.setPen(QPen(QColor('#f87171' if dark else '#ef4444'), 1))
        painter.setBrush(QColor('#451a1a' if dark else '#fee2e2'))
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.setPen(QColor('#fca5a5' if dark else '#b91c1c'))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class _SpanBarCell(QWidget):
    """週／月橋孔數橫向比例條儲存格。"""

    def __init__(self, spans: int, max_spans: int, parent=None):
        super().__init__(parent)
        self._spans = max(0, int(spans))
        self._ratio = (self._spans / max_spans) if max_spans > 0 else 0.0
        self.setMinimumHeight(22)

    def paintEvent(self, _event):
        dark = theme.is_dark()
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pad_x, pad_y = 6.0, 4.0
        w = max(10.0, self.width() - pad_x * 2 - 46.0)
        h = max(10.0, self.height() - pad_y * 2)
        bg_rect = QRectF(pad_x, pad_y, w, h)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(bg_rect, 4.0, 4.0)
        p.fillPath(bg_path, QColor('#1e293b' if dark else '#e2e8f0'))

        if self._ratio > 0:
            fw = max(6.0, w * min(1.0, self._ratio))
            fg_path = QPainterPath()
            fg_path.addRoundedRect(QRectF(pad_x, pad_y, fw, h), 4.0, 4.0)
            p.fillPath(fg_path, QColor(TONES['blue'][dark]))

        font = QFont(self.font())
        font.setPointSizeF(8.6)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(t['text']))
        p.drawText(
            QRectF(pad_x + w + 6, 0, 42, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f'{self._spans} 孔',
        )
        p.end()
