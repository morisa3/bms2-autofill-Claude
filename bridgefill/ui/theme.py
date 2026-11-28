"""介面外觀：方案 A「Windows 11 辦公風」v4.7 響應式 UX 升級版。

- 支援 FlowLayout 自動換行響應式工具列（1080p 零切字）。
- 三級圓角按鈕（主作業藍 primary、寫入網站綠 send、停止/清除危險紅 danger、規則樣態藍框 rule）。
- 現代化卡片容器、表格斑馬紋、非干擾式浮動提示氣泡（Toast）。
"""
from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication, QLabel, QLayout, QStyle, QStyledItemDelegate, QStyleOptionViewItem

FONT = '"Microsoft JhengHei UI", "Microsoft JhengHei", "Noto Sans CJK TC", sans-serif'
ACCENT = '#0067c0'
SEND_BG = '#107c10'
DANGER_FG = '#c42b1c'

STYLE = f"""
* {{ font-family: {FONT}; font-size: 9.5pt; }}
QMainWindow, QDialog {{ background: #f3f5f8; }}
QWidget {{ color: #1b1b1b; }}
QPushButton {{
    background: #ffffff; border: 1px solid #cfd6df; border-radius: 6px;
    padding: 4px 12px; min-height: 22px; font-size: 9.5pt;
}}
QPushButton:hover {{ background: #f0f6ff; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #e2eeff; }}
QPushButton:checked {{ background: #e5efff; border-color: {ACCENT}; color: #00549e; }}
QPushButton:disabled {{ color: #a0a0a0; background: #f7f7f7; border-color: #e0e0e0; }}
QPushButton[primary="true"] {{
    background: {ACCENT}; color: #ffffff; border: 1px solid #00549e;
    font-weight: bold; font-size: 9.5pt; padding: 4px 14px; min-height: 22px;
}}
QPushButton[primary="true"]:hover {{ background: #1975c5; }}
QPushButton[primary="true"]:pressed {{ background: #00549e; }}
QPushButton[primary="true"]:disabled {{ background: #9fc3e6; border-color: #9fc3e6; color: #ffffff; }}
QPushButton[role="send"] {{
    background: {SEND_BG}; color: #ffffff; border: 1px solid #0c620c;
    font-weight: bold; font-size: 9.5pt; padding: 4px 14px; min-height: 22px;
}}
QPushButton[role="send"]:hover {{ background: #148a14; }}
QPushButton[role="send"]:pressed {{ background: #0c620c; }}
QPushButton[role="send"]:disabled {{ background: #a3cfa3; border-color: #a3cfa3; color: #ffffff; }}
QPushButton[role="danger"] {{
    background: #fff5f5; color: {DANGER_FG}; border: 1px solid {DANGER_FG};
    font-weight: bold; font-size: 9.5pt; padding: 4px 12px; min-height: 22px;
}}
QPushButton[role="danger"]:hover {{ background: #fde7e7; border-color: #a42215; }}
QPushButton[role="danger"]:pressed {{ background: #f8d2d2; }}
QPushButton[role="danger"]:disabled {{ color: #c9a0a0; background: #f7f7f7; border-color: #e0d0d0; }}
QPushButton[role="rule"] {{
    background: #eef5ff; color: #00549e; border: 1px solid #5b9bd5;
    font-weight: bold; font-size: 9.5pt; padding: 4px 12px; min-height: 22px;
}}
QPushButton[role="rule"]:hover {{ background: #dcecff; border-color: {ACCENT}; }}
QPushButton[role="rule"]:disabled {{ color: #9aa7b5; background: #f5f7fa; border-color: #d5dce6; }}
QLineEdit, QComboBox, QTimeEdit, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: #ffffff; border: 1px solid #cfd6df;
    border-radius: 5px; padding: 3px 7px; selection-background-color: #cce4f7; selection-color: #000000;
}}
QComboBox {{ min-height: 22px; }}
QLineEdit:focus, QComboBox:focus, QTimeEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1.5px solid {ACCENT};
}}
QComboBox QAbstractItemView {{ background: #ffffff; selection-background-color: #cce4f7; selection-color: #000000; }}
QTabWidget::pane {{ border: 1px solid #dce2ea; border-radius: 8px; background: #ffffff; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 6px 9px; margin-right: 1px; border: none; color: #555555; font-size: 9.5pt; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 3px solid {ACCENT}; font-weight: bold; }}
QTabBar::tab:hover {{ color: {ACCENT}; }}
QGroupBox {{
    font-weight: bold; border: 1px solid #dce2ea; border-radius: 8px;
    margin-top: 10px; padding: 12px 10px 10px 10px; background: #ffffff;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #1f4e78; }}
QTableWidget, QListWidget {{
    background: #ffffff; alternate-background-color: #fafbfd; gridline-color: #ececec;
    border: 1px solid #dce2ea; border-radius: 6px;
}}
QHeaderView::section {{
    background: #f3f6fa; border: none; border-bottom: 1px solid #d5dce6; border-right: 1px solid #ececec;
    padding: 5px 6px; font-weight: bold; color: #333333;
}}
QTableWidget::item:selected, QListWidget::item:selected {{ background: #cce4f7; color: #000000; }}
QScrollArea {{ border: none; background: transparent; }}
QSplitter::handle {{ background: #e3e8ef; }}
QStatusBar {{ background: #f3f5f8; color: #555555; }}
QToolButton {{ border: 1px solid transparent; padding: 4px 10px; min-height: 22px; border-radius: 6px; font-size: 9.5pt; }}
QToolButton:hover {{ background: #e8eef6; border-color: #cfd6df; }}
QMenu {{ background: #ffffff; border: 1px solid #cfd6df; border-radius: 6px; padding: 4px 0; }}
QMenu::item {{ padding: 5px 16px; }}
QMenu::item:selected {{ background: #cce4f7; color: #000000; }}
QCheckBox {{ spacing: 5px; }}
QProgressBar {{ border: 1px solid #cfd6df; border-radius: 6px; background: #ffffff; text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}
QFrame#WelcomeCard {{ background: #f8fbff; border: 1.5px solid #cfe0f5; border-radius: 10px; }}
QFrame#NextBanner {{ background: #e7f6ea; border: 1.5px solid #2e7d32; border-radius: 8px; }}
QFrame#WarnBanner {{ background: #fff8e6; border: 1.5px solid #e69500; border-radius: 8px; }}
QFrame#AnchorCard {{ background: #eef5ff; border: 1.5px solid #5b9bd5; border-radius: 8px; }}
QFrame#BasicBar {{ background: #f7f9fc; border: 1px solid #dce2ea; border-radius: 6px; }}
QFrame#ChoiceCard {{ background: #fff8ed; border: 1.5px solid #e69500; border-radius: 8px; }}
QFrame#ExportCard {{ background: #f8fbff; border: 1.5px solid #cfe0f5; border-radius: 8px; }}
QFrame#ToolbarGroup {{ background: #f5f8fc; border: 1px solid #d5dce6; border-radius: 7px; }}
"""


class FlowLayout(QLayout):
    """自動換行響應式排版：寬螢幕維持單行，1080p 或窄視窗自動折成兩行，按鈕絕不切字。"""

    def __init__(self, parent=None, margin=0, hspacing=5, vspacing=4):
        super().__init__(parent)
        self._items = []
        self._hs, self._vs = hspacing, vspacing
        self.setContentsMargins(margin, margin, margin, margin)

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

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        lines, cur_line = [], []
        x, line_h = eff.x(), 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            sz = item.sizeHint()
            next_x = x + sz.width() + self._hs
            if next_x - self._hs > eff.right() and cur_line:
                lines.append((cur_line, line_h))
                cur_line = []
                x, line_h = eff.x(), 0
                next_x = x + sz.width() + self._hs
            cur_line.append((item, x, sz))
            x = next_x
            line_h = max(line_h, sz.height())
        if cur_line:
            lines.append((cur_line, line_h))

        y = eff.y()
        for row_items, row_h in lines:
            if not test_only:
                for item, ix, sz in row_items:
                    iy = y + max(0, (row_h - sz.height()) // 2)   # 同行元件一律垂直置中（修正勾選框／標籤偏上）
                    item.setGeometry(QRect(QPoint(ix, iy), sz))
            y += row_h + self._vs
        total_h = (y - self._vs - rect.y() + m.bottom()) if lines else (m.top() + m.bottom())
        return total_h


HTML_ROLE = Qt.ItemDataRole.UserRole + 10


class HtmlDiffDelegate(QStyledItemDelegate):
    """表格儲存格富文字渲染器：用於 ② 回填網站逐行高對比顯示「【欄位】原值 ➜ 新值」。"""

    def _doc(self, option, index):
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        doc.setDocumentMargin(4)
        html = index.data(HTML_ROLE)
        if html:
            doc.setHtml(str(html))
        else:
            doc.setPlainText(str(index.data(Qt.ItemDataRole.DisplayRole) or ''))
        width = option.rect.width()
        if width > 40:
            doc.setTextWidth(width - 4)
        return doc

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ''
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        doc = self._doc(opt, index)
        painter.save()
        painter.translate(opt.rect.left() + 2, opt.rect.top() + max(0, (opt.rect.height() - doc.size().height()) / 2))
        clip = QRect(0, 0, opt.rect.width() - 4, opt.rect.height())
        ctx = QAbstractTextDocumentLayout.PaintContext()
        if opt.state & QStyle.StateFlag.State_Selected:
            ctx.palette.setColor(QPalette.ColorRole.Text, opt.palette.color(QPalette.ColorRole.HighlightedText))
        doc.documentLayout().draw(painter, ctx)
        painter.restore()

    def sizeHint(self, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        doc = self._doc(opt, index)
        return QSize(int(doc.idealWidth()) + 12, max(28, int(doc.size().height()) + 6))


def _repolish(button):
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()


def apply(app):
    """套用到整個程式（含對話框）。"""
    if app is not None:
        app.setStyleSheet(STYLE)


def primary(*buttons):
    """標示主要作業按鈕（醒目藍色實心）。"""
    for button in buttons:
        if button is None:
            continue
        button.setProperty('primary', True)
        button.setProperty('role', 'primary')
        _repolish(button)


def send(*buttons):
    """標示寫入網站／正式執行按鈕（醒目綠色實心）。"""
    for button in buttons:
        if button is None:
            continue
        button.setProperty('primary', False)
        button.setProperty('role', 'send')
        _repolish(button)


def danger(*buttons):
    """標示停止／清除／危險動作按鈕（醒目紅色外框）。"""
    for button in buttons:
        if button is None:
            continue
        button.setProperty('primary', False)
        button.setProperty('role', 'danger')
        _repolish(button)


def rule(*buttons):
    """標示套用樣態／Excel 規則按鈕（淺藍底藍框）。"""
    for button in buttons:
        if button is None:
            continue
        button.setProperty('primary', False)
        button.setProperty('role', 'rule')
        _repolish(button)


def show_toast(parent, text, kind='success', ms=2600):
    """在主視窗右下角顯示自動消失的非干擾式提示氣泡（不阻擋滑鼠點擊）。"""
    if parent is None or not text:
        return None
    toast = getattr(parent, '_toast_label', None)
    if toast is None:
        toast = QLabel(parent)
        toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toast.hide()
        timer = QTimer(parent)
        timer.setSingleShot(True)
        timer.timeout.connect(toast.hide)
        parent._toast_label = toast
        parent._toast_timer = timer
    colors = {
        'success': ('#1b5e20', '#ffffff'),
        'info': ('#00549e', '#ffffff'),
        'warn': ('#9a4d00', '#ffffff'),
    }
    bg, fg = colors.get(kind, colors['success'])
    toast.setStyleSheet(
        f'QLabel {{ background: {bg}; color: {fg}; border-radius: 15px; '
        f'padding: 6px 14px; font-weight: bold; font-size: 9.5pt; }}'
    )
    toast.setText(text)
    toast.adjustSize()
    margin_x, margin_y = 22, 36
    x = max(12, parent.width() - toast.width() - margin_x)
    y = max(12, parent.height() - toast.height() - margin_y)
    toast.move(x, y)
    toast.raise_()
    toast.show()
    parent._toast_timer.start(ms)
    return toast
