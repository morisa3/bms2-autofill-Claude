"""線條圖示：依文字顏色即時繪製（日間／夜間與選取狀態共用同一份圖形，不需要圖檔）。"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    'bridge': 'M3 7v11M21 7v11M3 14h18M3 7c4 9 14 9 18 0',
    'edit': 'M4 20h4L19 9l-4-4L4 16z',
    'compare': 'M4 4h6v16H4zM14 4h6v16h-6z',
    'chart': 'M4 20V10M10 20V4M16 20v-8M21 20H3',
    'image': 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4',
    'download': 'M12 4v11M7 11l5 5 5-5M4 20h16',
    'calendar': 'M4 6h16v14H4zM4 10h16M8 3v5M16 3v5',
    'gear': 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2',
    'user': 'M12 12a4 4 0 1 0 0-8a4 4 0 0 0 0 8 M4.5 20a7.5 7.5 0 0 1 15 0',
    'moon': 'M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z',
    'sun': 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6L19 19M5 19l1.4-1.4M17.6 6.4L19 5',
    'right': 'M9 5l7 7-7 7',
    'down': 'M5 9l7 7 7-7',
    'help': 'M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 17h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18',
}


@lru_cache(maxsize=64)
def _renderer(name, color):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.9" '
           f'stroke-linecap="round" stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>')
    return QSvgRenderer(QByteArray(svg.encode('utf-8')))


def draw(painter, name, rect: QRectF, color: str):
    """在 rect 內畫圖示（呼叫端已開啟反鋸齒）。"""
    _renderer(name, color).render(painter, rect)


def icon(name, color: str, size=16) -> QIcon:
    """按鈕用圖示；同時提供兩倍解析度，高 DPI 不模糊。"""
    result = QIcon()
    for ratio in (1, 2):
        pix = QPixmap(size * ratio, size * ratio)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        draw(painter, name, QRectF(0, 0, size * ratio, size * ratio), color)
        painter.end()
        pix.setDevicePixelRatio(ratio)
        result.addPixmap(pix)
    return result
