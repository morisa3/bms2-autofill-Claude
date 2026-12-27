"""核對卡片與缺失清單的 U 值升降等提示（標題膠囊、狀態橫幅、U 欄外框、確認按鈕、清單短標）。

判斷在 core/u_change.py；這裡只負責顯示。改回前期只改卡片上的值，仍由「確認並下一筆」存檔。
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..core import u_change as uc
from . import theme
from .feedback import blink

TAG_ROLE = Qt.ItemDataRole.UserRole + 21
U_CHANGED, U_UP, U_DOWN = 'U值異動', '只看 U 升等', '只看 U 降等'
U_FILTERS = (U_CHANGED, U_UP, U_DOWN)


def colors(change):
    """(字色, 底色, 框線, 實心按鈕底色)。"""
    dark = theme.is_dark()
    if change.kind == uc.REVERTED:
        return ('#bae6fd', '#0c2a3e', '#38bdf8', '#0369a1') if dark else ('#0369a1', '#e0f2fe', '#0ea5e9', '#0369a1')
    if change.kind == uc.DOWN:
        return ('#ddd6fe', '#2e1065', '#a78bfa', '#6d28d9') if dark else ('#6d28d9', '#ede9fe', '#8b5cf6', '#6d28d9')
    return ('#fca5a5', '#451a1a', '#f87171', '#b91c1c') if dark else ('#c42b1c', '#fee2e2', '#ef4444', '#c42b1c')


def matches(chosen, change):
    return {U_CHANGED: change.changed, U_UP: change.kind == uc.UP, U_DOWN: change.kind == uc.DOWN}[chosen]


def warning_lines(changes, limit=6):
    """「確認全部」前列出 U 值異動的項目；changes：[(名稱, UChange)]。"""
    if not changes:
        return ''
    lines = [f'　{name}　{uc.tag(change)}' for name, change in changes[:limit]]
    if len(changes) > limit:
        lines.append(f'　…另有 {len(changes) - limit} 筆')
    return f'\n\n⚠ 其中 {len(changes)} 筆 U 值與前期不同，請先看過照片：\n' + '\n'.join(lines)


class UAlert:
    """掛在 ReviewCard 上：依卡片目前的 U 值更新各處提示。"""

    def __init__(self, card):
        self.card = card
        self.change = uc.NONE
        self.title_parts = None                   # (膠囊前, 膠囊後)
        self.pulsed = None                        # 已閃過的（缺失, 本期 U）；換筆或再改 U 才會再閃
        self.effect = None
        self.timer = QTimer(card)                 # 等版面排好再閃，位置才會對
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self.pulse)
        self.row_button = self._button('改回本期 U 值為前期的值；按「確認並下一筆」後才會存檔')
        self.row_button.setMinimumWidth(1)        # 工作區很窄時先縮這一顆（橫幅上有同樣的按鈕），不撐寬卡片
        self.banner_button = self._button(self.row_button.toolTip())

    def _button(self, tip):
        button = QPushButton()
        button.setToolTip(tip)
        button._skip_retheme = True
        button.clicked.connect(self.revert)
        button.hide()
        return button

    def revert(self):
        """U 改回前期，並打開修改欄讓使用者看到改了什麼。"""
        if self.change.changed:
            self.card.set_editing(True)
            self.card.deru[3].setCurrentText(str(self.change.prior))

    def pulse(self):
        """標題與提示列一起連閃三次。"""
        card = self.card
        self.stop_effect()
        if self.change.changed and card.pair is not None and card.fill_banner.isVisible():
            area = card.title.geometry().united(card.fill_banner.geometry()).adjusted(-4, -2, 4, 2)
            self.effect = blink(card, area.intersected(card.rect()), colors(self.change)[2])
            if self.effect is not None:
                self.effect.destroyed.connect(self._effect_gone)

    def _effect_gone(self, *_):
        self.effect = None

    def stop_effect(self):
        effect, self.effect = self.effect, None
        if effect is not None:
            effect.destroyed.disconnect(self._effect_gone)
            effect.hide()
            effect.deleteLater()

    def _schedule(self):
        """換到 U 異動的缺失、或在卡片上把 U 改成異動時，排一次閃爍。"""
        pair, change = self.card.pair, self.change
        state = (pair.key, change.kind, str(change.now)) if change.changed and pair is not None else None
        if state == self.pulsed:
            return
        self.pulsed = state
        self.timer.stop()
        self.stop_effect()
        if state is not None:
            self.timer.start()

    def set_title(self, before, after):
        self.title_parts = (before, after)
        self.update()

    def clear(self):
        self.title_parts = None
        self.change = uc.NONE
        self._paint_controls()
        self._schedule()

    def update(self):
        card = self.card
        self.change = uc.u_change(card.pair, card.deru[3].currentText())
        if self.title_parts:
            text = uc.title_text(self.change)
            pill = ''
            if text:
                fg, bg, _bd, solid = colors(self.change)
                fg, bg = ('#ffffff', solid) if self.change.severe else (fg, bg)
                pill = (f'　<span style="background:{bg}; color:{fg}; font-size:8.8pt; font-weight:bold;">'
                        f'&nbsp;{text}&nbsp;</span>')
            card.title.setText(pill.join(self.title_parts))
        self._paint_controls()
        card.render_banner()
        self._schedule()

    def _paint_controls(self):
        card, change = self.card, self.change
        on = change.changed
        fg, bg, bd, solid = colors(change)
        card.u_label.setText('U' + ({uc.UP: '▲', uc.DOWN: '▼'}.get(change.kind, '')))
        card.u_label._skip_retheme = True
        card.u_label.setStyleSheet(f'color:{fg}; font-weight:bold;' if on else '')
        if on:
            card.deru[3].setStyleSheet(
                f'QComboBox{{background:{bg}; color:{fg}; border:2px solid {bd}; border-radius:4px; font-weight:bold;}}')
        for button, text in ((self.row_button, f'↺ 改回前期 U={change.prior}'),
                             (self.banner_button, f'↺ 一鍵改回 U={change.prior}')):
            button.setText(text)
            button.setStyleSheet(f'QPushButton{{background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:4px;'
                                 ' padding:1px 8px; font-weight:bold; min-height:18px;}')
            button.setVisible(on)
        accept = card.accept_button
        accept.setText(uc.accept_text(change))
        accept._skip_retheme = on
        accept.setStyleSheet(f'QPushButton{{background:{solid}; color:#ffffff; border:1px solid {solid};}}' if on else '')
        card.head_note(on)


class UTagDelegate(QStyledItemDelegate):
    """缺失清單「編號」欄：U 值與前期不同時，在第二行畫紅／紫短標（文字內容不變，不加欄、不加高）。"""

    def paint(self, painter, option, index):
        change = index.data(TAG_ROLE)
        if not isinstance(change, uc.UChange):
            super().paint(painter, option, index)
            return
        view = QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        text, view.text = view.text, ''
        view.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, view, painter, view.widget)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = option.rect.adjusted(5, 3, -3, -3)
        half = area.height() // 2
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.setFont(view.font)
        painter.setPen(option.palette.highlightedText().color() if selected else view.palette.text().color())
        metrics = painter.fontMetrics()
        painter.drawText(QRect(area.left(), area.top(), area.width(), half), Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(text.replace('\n', ' '), Qt.TextElideMode.ElideRight, area.width()))
        fg, bg, bd, solid = colors(change)
        if change.severe:
            fg, bg, bd = '#ffffff', solid, solid
        font = QFont(view.font)
        font.setBold(True)
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        painter.setFont(font)
        words = uc.tag(change)
        width = min(area.width(), painter.fontMetrics().horizontalAdvance(words) + 10)
        badge = QRect(area.left(), area.top() + half, width, area.height() - half)
        painter.setPen(QColor(bd))
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(QColor(fg))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, words)
        painter.restore()
