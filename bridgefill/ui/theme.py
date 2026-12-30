"""介面外觀：色票、按鈕層級、表格與提示氣泡。

- 鎖定 Qt Fusion 樣式與完整 QPalette（Active／Inactive／Disabled），Windows 設成深色模式時文字與底色也不會錯亂。
- FlowLayout 自動換行的工具列（1080p 不切字）、三級按鈕、浮動提示氣泡（Toast）。
"""
from PySide6.QtCore import QPoint, QRect, QSize, QTimer, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QPalette, QTextDocument
from PySide6.QtWidgets import QApplication, QLabel, QLayout, QStyle, QStyledItemDelegate, QStyleOptionViewItem

FONT = '"Microsoft JhengHei UI", "Microsoft JhengHei", "Noto Sans CJK TC", sans-serif'
ACCENT = '#0067c0'
SEND_BG = '#107c10'
DANGER_FG = '#c42b1c'

TOKENS = {
    'bg': '#f3f5f8',
    'topbar': '#e8f1f9',
    'topbar_bd': '#bcd6ee',
    'nav_track': '#d3e4f4',
    'surface': '#ffffff',
    'surface_alt': '#fafbfd',
    'surface_subtle': '#f5f8fc',
    'surface_hover': '#f0f6ff',
    'surface_pressed': '#e2eeff',
    'border': '#d5dce6',
    'border_strong': '#b8c4d4',
    'gridline': '#eceff4',
    'text': '#1b1f24',
    'text_muted': '#57606a',
    'text_disabled': '#94a3b8',
    'accent': '#0067c0',
    'accent_hover': '#1474c9',
    'accent_pressed': '#00549e',
    'accent_soft': '#e5efff',
    'accent_fg': '#00549e',
    'accent_disabled': '#9fc3e6',
    'send': '#107c10',
    'send_border': '#0c620c',
    'send_hover': '#148a14',
    'send_pressed': '#0c620c',
    'send_disabled': '#a3cfa3',
    'danger': '#c42b1c',
    'danger_bg': '#fff5f5',
    'danger_hover': '#fde7e7',
    'danger_pressed': '#f8d2d2',
    'danger_disabled': '#c9a0a0',
    'rule_bg': '#eef5ff',
    'rule_fg': '#00549e',
    'rule_border': '#5b9bd5',
    'rule_hover': '#dcecff',
    'sel_bg': '#cce4f7',
    'sel_fg': '#0f172a',
    'header_bg': '#f3f6fa',
    'header_fg': '#1f2937',
    'group_title': '#1f4e78',
    'tab_fg': '#4b5563',
    'welcome_bg': '#f8fbff',
    'welcome_bd': '#cfe0f5',
    'next_bg': '#e7f6ea',
    'next_bd': '#2e7d32',
    'warn_bg': '#fff8e6',
    'warn_bd': '#e69500',
    'anchor_bg': '#eef5ff',
    'anchor_bd': '#5b9bd5',
    'basic_bg': '#f7f9fc',
    'choice_bg': '#fff8ed',
    'choice_bd': '#e69500',
    'export_bg': '#f8fbff',
    'export_bd': '#cfe0f5',
    'toolbar_bg': '#f5f8fc',
    'splitter': '#dde3ec',
    'scroll_track': '#f1f5f9',
    'scroll_thumb': '#cbd5e1',
    'scroll_thumb_hover': '#94a3b8',
    'tooltip_bg': '#ffffff',
    'tooltip_fg': '#0f172a',
    'disabled_bg': '#f7f8fa',
    'disabled_bd': '#e2e8f0',
}


def tokens() -> dict:
    """介面色票。"""
    return TOKENS


def build_palette() -> QPalette:
    """建立完整的 QPalette，徹底隔絕 Windows 系統深色／淺色主題滲漏導致文字轉黑。"""
    t = TOKENS
    pal = QPalette()
    bg = QColor(t['bg'])
    surface = QColor(t['surface'])
    alt = QColor(t['surface_alt'])
    text = QColor(t['text'])
    muted = QColor(t['text_muted'])
    disabled = QColor(t['text_disabled'])
    sel_bg = QColor(t['sel_bg'])
    sel_fg = QColor(t['sel_fg'])
    accent = QColor(t['accent'])
    border = QColor(t['border'])
    border_strong = QColor('#8fa0b5')
    light_bevel = QColor('#ffffff')
    shadow = QColor('#475569')

    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        pal.setColor(group, QPalette.ColorRole.Window, bg)
        pal.setColor(group, QPalette.ColorRole.WindowText, text)
        pal.setColor(group, QPalette.ColorRole.Base, surface)
        pal.setColor(group, QPalette.ColorRole.AlternateBase, alt)
        pal.setColor(group, QPalette.ColorRole.Text, text)
        pal.setColor(group, QPalette.ColorRole.Button, surface)
        pal.setColor(group, QPalette.ColorRole.ButtonText, text)
        pal.setColor(group, QPalette.ColorRole.BrightText, QColor('#ffffff'))
        pal.setColor(group, QPalette.ColorRole.Light, light_bevel)
        pal.setColor(group, QPalette.ColorRole.Midlight, border)
        pal.setColor(group, QPalette.ColorRole.Mid, border_strong)
        pal.setColor(group, QPalette.ColorRole.Dark, border_strong)
        pal.setColor(group, QPalette.ColorRole.Shadow, shadow)
        pal.setColor(group, QPalette.ColorRole.Highlight, sel_bg)
        pal.setColor(group, QPalette.ColorRole.HighlightedText, sel_fg)
        pal.setColor(group, QPalette.ColorRole.Link, accent)
        pal.setColor(group, QPalette.ColorRole.LinkVisited, accent)
        pal.setColor(group, QPalette.ColorRole.ToolTipBase, QColor(t['tooltip_bg']))
        pal.setColor(group, QPalette.ColorRole.ToolTipText, QColor(t['tooltip_fg']))
        pal.setColor(group, QPalette.ColorRole.PlaceholderText, muted)

    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Window, bg)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, disabled)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, QColor(t['disabled_bg']))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, disabled)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor(t['disabled_bg']))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, disabled)
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Mid, QColor(t['disabled_bd']))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Dark, QColor(t['disabled_bd']))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.PlaceholderText, disabled)
    return pal


def build_stylesheet() -> str:
    t = TOKENS
    return f"""
* {{ font-family: {FONT}; font-size: 9.5pt; }}
QMainWindow, QDialog, QMessageBox {{ background: {t['bg']}; color: {t['text']}; }}
QWidget {{ color: {t['text']}; }}
QLabel {{ color: {t['text']}; background: transparent; }}
QCheckBox, QRadioButton {{ color: {t['text']}; spacing: 6px; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: {t['text_disabled']}; }}
QPushButton {{
    background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px;
    padding: 4px 12px; min-height: 22px; font-size: 9.5pt;
}}
QPushButton:hover {{ background: {t['surface_hover']}; border-color: {t['accent']}; }}
QPushButton:pressed {{ background: {t['surface_pressed']}; }}
QPushButton:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; color: {t['accent_fg']}; }}
QPushButton:disabled {{ color: {t['text_disabled']}; background: {t['disabled_bg']}; border-color: {t['disabled_bd']}; }}
QPushButton#ModeCell {{ padding: 1px 4px; min-height: 18px; border-radius: 3px; }}
QPushButton#ModeCell:checked {{ background: {t['accent']}; border-color: {t['accent']}; color: #ffffff; font-weight: bold; }}
QPushButton#ModeCell:checked:disabled {{ background: {t['disabled_bg']}; border-color: {t['disabled_bd']}; color: {t['text_disabled']}; }}
QPushButton[primary="true"] {{
    background: {t['accent']}; color: #ffffff; border: 1px solid {t['accent_pressed']};
    font-weight: bold; font-size: 9.5pt; padding: 4px 14px; min-height: 22px;
}}
QPushButton[primary="true"]:hover {{ background: {t['accent_hover']}; }}
QPushButton[primary="true"]:pressed {{ background: {t['accent_pressed']}; }}
QPushButton[primary="true"]:disabled {{ background: {t['accent_disabled']}; border-color: {t['accent_disabled']}; color: #ffffff; }}
QPushButton[role="send"] {{
    background: {t['send']}; color: #ffffff; border: 1px solid {t['send_border']};
    font-weight: bold; font-size: 9.5pt; padding: 4px 14px; min-height: 22px;
}}
QPushButton[role="send"]:hover {{ background: {t['send_hover']}; }}
QPushButton[role="send"]:pressed {{ background: {t['send_pressed']}; }}
QPushButton[role="send"]:disabled {{ background: {t['send_disabled']}; border-color: {t['send_disabled']}; color: #e2e8f0; }}
QPushButton[role="danger"] {{
    background: {t['danger_bg']}; color: {t['danger']}; border: 1px solid {t['danger']};
    font-weight: bold; font-size: 9.5pt; padding: 4px 12px; min-height: 22px;
}}
QPushButton[role="danger"]:hover {{ background: {t['danger_hover']}; }}
QPushButton[role="danger"]:pressed {{ background: {t['danger_pressed']}; }}
QPushButton[role="danger"]:disabled {{ color: {t['danger_disabled']}; background: {t['disabled_bg']}; border-color: {t['disabled_bd']}; }}
QPushButton[role="rule"] {{
    background: {t['rule_bg']}; color: {t['rule_fg']}; border: 1px solid {t['rule_border']};
    font-weight: bold; font-size: 9.5pt; padding: 4px 12px; min-height: 22px;
}}
QPushButton[role="rule"]:hover {{ background: {t['rule_hover']}; border-color: {t['accent']}; }}
QPushButton[role="rule"]:disabled {{ color: {t['text_disabled']}; background: {t['disabled_bg']}; border-color: {t['disabled_bd']}; }}
QLineEdit, QComboBox, QTimeEdit, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
    border-radius: 5px; padding: 3px 7px; selection-background-color: {t['sel_bg']}; selection-color: {t['sel_fg']};
}}
QLineEdit:disabled, QComboBox:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {{
    background: {t['disabled_bg']}; color: {t['text_disabled']}; border-color: {t['disabled_bd']};
}}
QComboBox {{ min-height: 22px; }}
QLineEdit:focus, QComboBox:focus, QTimeEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1.5px solid {t['accent']};
}}
QComboBox QAbstractItemView {{
    background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border_strong']};
    selection-background-color: {t['sel_bg']}; selection-color: {t['sel_fg']};
}}
QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 8px; background: {t['surface']}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 6px 9px; margin-right: 1px; border: none; color: {t['tab_fg']}; font-size: 9.5pt; }}
QTabBar::tab:selected {{ color: {t['accent']}; border-bottom: 3px solid {t['accent']}; font-weight: bold; }}
QTabBar::tab:hover {{ color: {t['accent_hover']}; }}
QGroupBox {{
    font-weight: bold; border: 1px solid {t['border']}; border-radius: 8px;
    margin-top: 10px; padding: 12px 10px 10px 10px; background: {t['surface']}; color: {t['text']};
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {t['group_title']}; }}
QTableWidget, QListWidget {{
    background: {t['surface']}; color: {t['text']}; alternate-background-color: {t['surface_alt']};
    gridline-color: {t['gridline']}; border: 1px solid {t['border']}; border-radius: 6px;
}}
QHeaderView::section {{
    background: {t['header_bg']}; color: {t['header_fg']}; border: none;
    border-bottom: 1px solid {t['border']}; border-right: 1px solid {t['gridline']};
    padding: 5px 6px; font-weight: bold;
}}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {t['sel_bg']}; color: {t['sel_fg']}; }}
QScrollArea {{ border: none; background: transparent; }}
QSplitter::handle {{ background: {t['splitter']}; }}
QStatusBar {{ background: {t['surface']}; color: {t['text_muted']}; border-top: 1px solid {t['border']}; }}
QStatusBar::item {{ border: none; }}
QToolButton {{ color: {t['text']}; border: 1px solid transparent; padding: 4px 10px; min-height: 22px; border-radius: 6px; font-size: 9.5pt; }}
QToolButton:hover {{ background: {t['surface_hover']}; border-color: {t['border']}; }}
QToolButton::menu-indicator, QPushButton::menu-indicator {{ subcontrol-origin: padding; subcontrol-position: right center; right: 4px; }}
QMenu {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border_strong']}; border-radius: 9px; padding: 5px; }}
QMenu::item {{ padding: 7px 26px 7px 12px; color: {t['text']}; border-radius: 6px; }}
QMenu::item:selected {{ background: {t['surface_hover']}; color: {t['accent_fg']}; }}
QMenu::item:disabled {{ color: {t['text_disabled']}; background: transparent; }}
QMenu::item:checked {{ color: {t['accent_fg']}; font-weight: bold; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px; }}
QToolTip, QWidget QToolTip {{ background: {t['tooltip_bg']}; color: {t['tooltip_fg']}; border: 1px solid {t['border_strong']}; padding: 6px 9px; border-radius: 5px; font-size: 9pt; }}
QProgressBar {{ border: 1px solid {t['border']}; border-radius: 6px; background: {t['surface']}; color: {t['text']}; text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 5px; }}
QScrollBar:vertical {{ background: {t['scroll_track']}; width: 10px; border-radius: 5px; }}
QScrollBar::handle:vertical {{ background: {t['scroll_thumb']}; min-height: 24px; border-radius: 5px; }}
QScrollBar::handle:vertical:hover {{ background: {t['scroll_thumb_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {t['scroll_track']}; height: 10px; border-radius: 5px; }}
QScrollBar::handle:horizontal {{ background: {t['scroll_thumb']}; min-width: 24px; border-radius: 5px; }}
QScrollBar::handle:horizontal:hover {{ background: {t['scroll_thumb_hover']}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QFrame#WelcomeCard {{ background: {t['welcome_bg']}; border: 1.5px solid {t['welcome_bd']}; border-radius: 10px; }}
QFrame#NextBanner {{ background: {t['next_bg']}; border: 1.5px solid {t['next_bd']}; border-radius: 8px; }}
QFrame#WarnBanner {{ background: {t['warn_bg']}; border: 1.5px solid {t['warn_bd']}; border-radius: 8px; }}
QFrame#AnchorCard {{ background: {t['anchor_bg']}; border: 1.5px solid {t['anchor_bd']}; border-radius: 8px; }}
QFrame#BasicBar {{ background: {t['basic_bg']}; border: 1px solid {t['border']}; border-radius: 6px; }}
QFrame#ChoiceCard {{ background: {t['choice_bg']}; border: 1.5px solid {t['choice_bd']}; border-radius: 8px; }}
QFrame#ExportCard {{ background: {t['export_bg']}; border: 1.5px solid {t['export_bd']}; border-radius: 8px; }}
QFrame#ToolbarGroup {{ background: {t['toolbar_bg']}; border: none; border-radius: 6px; }}
QFrame#TopBar {{ background: {t['topbar']}; border: none; border-bottom: 1px solid {t['topbar_bd']}; }}
QFrame#TopBar QPushButton, QFrame#TopBar QToolButton {{ background: {t['nav_track']}; border: 1px solid {t['topbar_bd']}; border-radius: 7px; padding: 0 10px; min-height: 0; font-size: 8.8pt; }}
QFrame#TopBar QToolButton {{ padding-right: 20px; }}
QFrame#TopBar QPushButton:hover, QFrame#TopBar QToolButton:hover {{ background: {t['surface']}; border-color: {t['accent']}; }}
QFrame#TopBar QPushButton:pressed, QFrame#TopBar QToolButton:pressed {{ background: {t['surface_pressed']}; }}
QFrame#DrawerHead {{ background: {t['topbar']}; border: none; border-left: 3px solid {t['accent']}; border-bottom: 1px solid {t['topbar_bd']}; }}
QDialog[drawer="true"] {{ border: 1px solid {t['border_strong']}; border-left: 3px solid {t['accent']}; }}
QFrame#BridgeBar {{ background: {t['surface']}; border: none; border-bottom: 1px solid {t['border']}; }}
QLabel#AppTitle {{ color: {t['accent_fg']}; font-weight: bold; font-size: 11pt; }}
QFrame#InfoStrip {{ background: {t['accent_soft']}; border: 1px solid {t['topbar_bd']}; border-radius: 6px; }}
QFrame#ToolbarCard {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 8px; }}
QTabWidget#StepTabs::pane {{ border: none; background: transparent; }}
"""


STYLE = build_stylesheet()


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
            text_color = tokens()['text']
            doc.setDefaultStyleSheet(f'body, div, span {{ color: {text_color}; }}')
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
        ctx = QAbstractTextDocumentLayout.PaintContext()
        if opt.state & QStyle.StateFlag.State_Selected:
            ctx.palette.setColor(QPalette.ColorRole.Text, opt.palette.color(QPalette.ColorRole.HighlightedText))
        else:
            ctx.palette.setColor(QPalette.ColorRole.Text, QColor(tokens()['text']))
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


_TRANSLATOR = None


def install_translations(app):
    """載入 Qt 內建繁體中文翻譯：標準按鈕（Close／OK／Cancel／Yes／No）與檔案對話框改顯示中文；找不到翻譯檔時照舊。"""
    global _TRANSLATOR
    if app is None or _TRANSLATOR is not None:
        return
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    translator = QTranslator(app)
    if translator.load(QLocale(QLocale.Language.Chinese, QLocale.Country.Taiwan), 'qtbase', '_',
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
        _TRANSLATOR = translator


def apply(app):
    """套用外觀到整個程式（Fusion 樣式、完整 QPalette 與 QSS，不受 Windows 深色模式影響）。"""
    if app is not None:
        install_translations(app)
        app.setStyle('Fusion')
        app.setPalette(build_palette())
        app.setStyleSheet(build_stylesheet())


def round_menu(menu):
    """選單四角透明，圓角外不露出方形底色（要在第一次顯示前呼叫）。"""
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    return menu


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
