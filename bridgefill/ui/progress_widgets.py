"""工作進度溫度計的小元件：10 格升溫溫度計、表格內的進度條，以及共用常數。"""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme


# 10 格升溫色階（紅 → 橘 → 黃 → 綠）
THERMO_HEAT_COLORS = (
    '#ef4444', '#ef4444', '#ef4444',    # 1~3 格：低溫起跑（紅）
    '#f97316', '#f97316',               # 4~5 格：加溫推進（橘）
    '#facc15', '#facc15',               # 6~7 格：穩定衝刺（黃）
    '#22c55e', '#22c55e', '#16a34a',    # 8~10 格：接近／達成滿溫（綠）
)

WEEK_PAGE_SIZE = 6


class ThermometerBarWidget(QWidget):
    """10 格升溫色塊工作溫度計（🟥🟥🟥🟧🟧🟨🟨🟩🟩⬜ 90%），支援表格精巧版與 KPI 放大版。"""

    def __init__(self, pct: float = 0.0, *, hero: bool = False, show_pct: bool = True, parent=None):
        super().__init__(parent)
        self._pct = max(0.0, min(100.0, float(pct or 0.0)))
        self._hero = hero
        self._show_pct = show_pct
        self._block_size = 15 if hero else 9
        self._gap = 3 if hero else 2
        self._text_w = (50 if hero else 36) if show_pct else 0
        total_w = 10 * self._block_size + 9 * self._gap + (5 if show_pct else 0) + self._text_w + 4
        total_h = 24 if hero else 20
        self.setMinimumSize(total_w, total_h)
        self.setMaximumHeight(total_h + 2)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def pct(self) -> float:
        return self._pct

    def filled_blocks(self) -> int:
        if self._pct <= 0.0:
            return 0
        if self._pct >= 100.0:
            return 10
        return max(1, min(10, int(round(self._pct / 10.0))))

    def set_pct(self, pct: float, tooltip: str = ''):
        self._pct = max(0.0, min(100.0, float(pct or 0.0)))
        if tooltip:
            self.setToolTip(tooltip)
        self.update()

    def paintEvent(self, _event):
        dark = theme.is_dark()
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        filled = self.filled_blocks()
        bs = self._block_size
        gap = self._gap
        y0 = (self.height() - bs) / 2.0
        x = 2.0

        empty_bg = QColor('#1e293b' if dark else '#f1f5f9')
        empty_bd = QColor('#475569' if dark else '#94a3b8')
        fill_bd = QColor('#0f172a' if dark else '#334155')

        for i in range(10):
            rect = QRectF(x, y0, bs, bs)
            path = QPainterPath()
            path.addRoundedRect(rect, 2.5, 2.5)
            if i < filled:
                p.fillPath(path, QColor(THERMO_HEAT_COLORS[i]))
                p.setPen(QPen(fill_bd, 0.9))
            else:
                p.fillPath(path, empty_bg)
                p.setPen(QPen(empty_bd, 0.9))
            p.drawPath(path)
            x += bs + gap

        if self._show_pct:
            font = QFont(self.font())
            font.setPointSizeF(9.4 if self._hero else 8.4)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(t['text']))
            txt = f'{self._pct:.0f}%' if abs(self._pct - round(self._pct)) < 0.05 else f'{self._pct:.1f}%'
            text_rect = QRectF(x + 4, 0, self._text_w, self.height())
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        p.end()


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
            p.fillPath(fg_path, QColor('#0ea5e9' if dark else '#0284c7'))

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
