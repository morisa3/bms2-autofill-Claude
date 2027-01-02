"""主視窗版面用的小元件：方案 B 網站隱藏窄邊、③ 待填區有段式捲動容器。"""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFrame, QLabel, QMenu, QScrollArea, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QWidget,
    QWidgetAction,
)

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


def make_photo_options_button(photo_checks, parent=None):
    """將 5 個照片核取方塊收成一個精簡下拉選單按鈕，按鈕文字即時顯示目前勾選摘要（例：「本期 ▾」「前後期·自動 ▾」）。"""
    btn = QToolButton(parent)
    btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    btn.setToolTip('設定開啟缺失照片的期別與顯示方式（本期／前期／自動開啟／只看照片／彈窗顯示）')
    menu = QMenu(btn)
    for key in ('current', 'prior', 'auto', 'photos_only', 'popup'):
        cb = photo_checks[key]
        cb.setStyleSheet('QCheckBox{padding:4px 10px;}')
        act = QWidgetAction(menu)
        act.setDefaultWidget(cb)
        menu.addAction(act)
    btn.setMenu(menu)

    def _refresh_label(*_):
        cur = photo_checks['current'].isChecked()
        pri = photo_checks['prior'].isChecked()
        side = '前後期' if (cur and pri) else ('本期' if cur else ('前期' if pri else '未選'))
        tags = [side]
        if photo_checks['auto'].isChecked():
            tags.append('自動')
        if photo_checks['popup'].isChecked():
            tags.append('彈窗')
        elif photo_checks['photos_only'].isChecked():
            tags.append('僅圖')
        btn.setText('·'.join(tags))

    for cb in photo_checks.values():
        cb.toggled.connect(_refresh_label)
    _refresh_label()
    return btn


STRIPE_ROLE = Qt.ItemDataRole.UserRole + 22


class StripeDelegate(QStyledItemDelegate):
    """清單第一欄：左邊畫狀態色條（選取時仍看得到），其餘照一般儲存格。"""

    WIDTH = 4

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.data(STRIPE_ROLE):
            option.font.setBold(True)

    def paint(self, painter, option, index):
        color = index.data(STRIPE_ROLE)
        if not color:
            super().paint(painter, option, index)
            return
        inner = QStyleOptionViewItem(option)
        inner.rect = option.rect.adjusted(self.WIDTH, 0, 0, 0)
        super().paint(painter, inner, index)
        painter.fillRect(option.rect.x(), option.rect.y(), self.WIDTH, option.rect.height(), QColor(color))


class KindBadgeDelegate(QStyledItemDelegate):
    """① 缺失清單「判定」欄膠囊徽章繪製：保留原始純文字資料，繪製時以圓角徽章提升掃描速度。"""

    def _badge_colors(self, text):
        if any(k in text for k in ('已維修', '沿用', '無需')):
            return '#dbeafe', '#1d4ed8'
        if any(k in text for k in ('疑似漏建', '確實漏建', '錯誤')):
            return '#fee2e2', '#b91c1c'
        if any(k in text for k in ('新增', '加大', '縮小', '變更', '合併')):
            return '#fef3c7', '#92400e'
        t = theme.tokens()
        return t['surface_alt'], t['text']

    def sizeHint(self, option, index):
        sz = super().sizeHint(option, index)
        model = index.model()
        hdr = model.headerData(index.column(), Qt.Orientation.Horizontal) if model is not None else ''
        if hdr == '判定':
            return QSize(sz.width() + 26, sz.height())
        return sz

    def paint(self, painter, option, index):
        model = index.model()
        hdr = model.headerData(index.column(), Qt.Orientation.Horizontal) if model is not None else ''
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or '').strip()
        if hdr != '判定' or not text:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # 先畫背景（選中或原本列底色）
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        else:
            bg = index.data(Qt.ItemDataRole.BackgroundRole)
            if bg is not None:
                painter.fillRect(option.rect, bg)
        pill_bg, pill_fg = self._badge_colors(text)
        font = QFont(option.font)
        font.setBold(True)
        font.setPointSizeF(max(8.0, font.pointSizeF() - 0.5))
        painter.setFont(font)
        fm = painter.fontMetrics()
        pad_x, pad_y = 8, 3
        max_w = max(24, option.rect.width() - 10)
        elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(16, max_w - pad_x * 2))
        pill_w = min(max_w, fm.horizontalAdvance(elided) + pad_x * 2)
        pill_h = min(option.rect.height() - 6, fm.height() + pad_y * 2)
        x = option.rect.left() + 5
        y = option.rect.top() + (option.rect.height() - pill_h) / 2.0
        pill_rect = QRectF(x, y, pill_w, pill_h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pill_bg))
        painter.drawRoundedRect(pill_rect, pill_h / 2.0, pill_h / 2.0)
        painter.setPen(QColor(pill_fg))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, elided)
        painter.restore()


def menu_header(menu, text, color):
    """選單的分區標題：整列色塊，不能點。"""
    label = QLabel(text)
    label.setStyleSheet(f'background:{color}; color:#ffffff; font-weight:bold; padding:7px 12px; border-radius:5px; margin:2px 0;')
    act = QWidgetAction(menu)
    act.setText(text)
    act.setDefaultWidget(label)
    act.setEnabled(False)
    menu.addAction(act)
    return act
