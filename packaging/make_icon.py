"""程式圖示產生器（QPainter 向量繪製，不需外部圖檔）。

  python packaging/make_icon.py preview <輸出資料夾>     # 三種樣式比較圖
  python packaging/make_icon.py build A                  # 產生 packaging/app.ico 與 bridgefill/ui/app_icon.png（目前採用樣式 A）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

ROOT = Path(__file__).resolve().parent.parent
SIZES = (16, 24, 32, 48, 64, 128, 256)


def _bridge(p, color, *, deck=150, arch_top=86, left=34, right=222, width=11, hangers=True, water=None):
    """拱橋：橋面、拱圈、吊桿、橋墩（設計座標 256×256）。"""
    pen = QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    arch = QPainterPath(QPointF(left + 12, deck + 26))
    arch.quadTo(QPointF(128, arch_top - (deck + 26 - arch_top) * 0.55), QPointF(right - 12, deck + 26))
    p.drawPath(arch)
    p.drawLine(QPointF(left, deck), QPointF(right, deck))
    if hangers:
        thin = QPen(pen)
        thin.setWidthF(width * 0.55)
        p.setPen(thin)
        for x in (78, 103, 128, 153, 178):
            t = (x - (left + 12)) / ((right - 12) - (left + 12))
            y = (1 - t) ** 2 * (deck + 26) + 2 * (1 - t) * t * (arch_top - (deck + 26 - arch_top) * 0.55) + t ** 2 * (deck + 26)
            if y < deck - 6:
                p.drawLine(QPointF(x, y + width * 0.4), QPointF(x, deck))
        p.setPen(pen)
    for x in (left + 12, right - 12):
        p.drawLine(QPointF(x, deck), QPointF(x, deck + 40))
    if water:
        wp = QPen(QColor(water), width * 0.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(wp)
        for y, x0, x1 in ((204, 60, 196), (222, 88, 168)):
            path = QPainterPath(QPointF(x0, y))
            x = x0
            while x < x1:
                path.quadTo(QPointF(x + 8, y - 6), QPointF(x + 16, y))
                path.quadTo(QPointF(x + 24, y + 6), QPointF(x + 32, y))
                x += 32
            p.drawPath(path)


def _round(p, rect, radius, brush, pen=None):
    p.setPen(pen or Qt.PenStyle.NoPen)
    p.setBrush(brush)
    p.drawRoundedRect(rect, radius, radius)


def _check(p, cx, cy, r, fill, mark='#ffffff', ring='#ffffff'):
    p.setPen(QPen(QColor(ring), r * 0.22))
    p.setBrush(QColor(fill))
    p.drawEllipse(QPointF(cx, cy), r, r)
    pen = QPen(QColor(mark), r * 0.30, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(cx - r * 0.45, cy + r * 0.02))
    path.lineTo(QPointF(cx - r * 0.1, cy + r * 0.38))
    path.lineTo(QPointF(cx + r * 0.5, cy - r * 0.35))
    p.drawPath(path)


def draw(p: QPainter, style: str):
    """在 256×256 設計座標繪製。"""
    full = QRectF(8, 8, 240, 240)
    if style == 'A':                        # 藍色漸層底＋白色拱橋＋水波
        g = QLinearGradient(0, 8, 0, 248)
        g.setColorAt(0, QColor('#3b82f6'))
        g.setColorAt(1, QColor('#1e40af'))
        _round(p, full, 52, QBrush(g))
        _bridge(p, '#ffffff', deck=132, arch_top=72, water='#93c5fd')
    elif style == 'B':                      # 白底藍框＋藍色拱橋＋綠色勾勾（檢核完成）
        _round(p, QRectF(12, 12, 232, 232), 50, QColor('#ffffff'), QPen(QColor('#1d4ed8'), 14))
        _bridge(p, '#1d4ed8', deck=140, arch_top=76, left=36, right=220, water='#60a5fa')
        _check(p, 196, 64, 38, '#16a34a')
    else:                                   # 深藍底＋白色拱橋＋橘色勾勾徽章
        g = QLinearGradient(8, 8, 248, 248)
        g.setColorAt(0, QColor('#1e3a8a'))
        g.setColorAt(1, QColor('#0f172a'))
        _round(p, full, 52, QBrush(g))
        _bridge(p, '#ffffff', deck=146, arch_top=84, water='#38bdf8')
        _check(p, 194, 62, 36, '#f97316', ring='#1e3a8a')


def render(style: str, size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256, size / 256)
    draw(p, style)
    p.end()
    return img


def preview(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    w, h = 1180, 560
    sheet = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    sheet.fill(QColor('#f1f5f9'))
    p = QPainter(sheet)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont()
    font.setPointSize(16)
    font.setBold(True)
    for i, style in enumerate('ABC'):
        x0 = 30 + i * 385
        p.setPen(QColor('#0f172a'))
        p.setFont(font)
        p.drawText(QRectF(x0, 14, 360, 30), Qt.AlignmentFlag.AlignLeft,
                   {'A': '樣式 A：藍底白橋', 'B': '樣式 B：白底藍橋＋綠勾', 'C': '樣式 C：深藍底＋橘勾'}[style])
        p.drawImage(QPointF(x0, 56), render(style, 256))
        # 小尺寸（工作列／標題列實際大小）：淺色與深色底
        for j, bg in enumerate(('#ffffff', '#1f2937')):
            y = 336 + j * 104
            p.fillRect(QRectF(x0, y, 350, 92), QColor(bg))
            x = x0 + 12
            for s in (16, 24, 32, 48, 64):
                p.drawImage(QPointF(x, y + (92 - s) / 2), render(style, s))
                x += s + 16
            small = QFont()
            small.setPointSize(9)
            p.setFont(small)
            p.setPen(QColor('#64748b' if j == 0 else '#cbd5e1'))
            p.drawText(QRectF(x0 + 250, y + 70, 96, 18), Qt.AlignmentFlag.AlignRight, '16～64 px')
    p.end()
    sheet.save(str(out / '圖示樣式比較.png'))
    for style in 'ABC':
        render(style, 256).save(str(out / f'樣式{style}_256.png'))


def build(style: str):
    from PIL import Image                      # Pillow：寫出含多種尺寸的 .ico
    tmp = ROOT / 'packaging' / '_icon_tmp.png'
    render(style, 256).save(str(tmp))
    big = Image.open(tmp).convert('RGBA')
    big.save(ROOT / 'packaging' / 'app.ico', sizes=[(s, s) for s in SIZES])
    tmp.unlink()
    render(style, 256).save(str(ROOT / 'bridgefill' / 'ui' / 'app_icon.png'))
    print('已產生 packaging/app.ico、bridgefill/ui/app_icon.png（樣式', style, '）')


if __name__ == '__main__':
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    if len(sys.argv) >= 3 and sys.argv[1] == 'build':
        build(sys.argv[2].upper())
    else:
        preview(Path(sys.argv[2]) if len(sys.argv) >= 3 else ROOT / 'style' / '2026-12-程式圖示')
