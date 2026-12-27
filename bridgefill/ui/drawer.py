"""把對話視窗改成從右側滑出：貼齊主視窗右邊、與視窗同高；內容、按鈕與回傳值都不變。"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from .feedback import animated

SLIDE_MS, SLIDE_PX, MIN_LEFT = 170, 70, 60             # 左側至少留 60 px 看得到主視窗


class Drawer(QObject):
    dialog = host = None                               # 視窗回收途中仍可能收到事件，這時什麼都不做

    def __init__(self, dialog, width):
        super().__init__(dialog)
        self.dialog, self.width = dialog, width
        self.host = dialog.parentWidget().window()
        dialog.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        head = QFrame()
        head.setObjectName('DrawerHead')
        dialog.setProperty('drawer', True)                 # 左側邊線，外觀在 theme.py
        lay = QHBoxLayout(head)
        lay.setContentsMargins(14, 8, 8, 8)
        self.title = QLabel(f'<b>{dialog.windowTitle()}</b>')
        close = QPushButton('✕')
        close.setAutoDefault(False)
        close.setToolTip('關閉（Esc）')
        close.setAccessibleName('關閉')
        close.setFixedWidth(34)
        close.clicked.connect(dialog.reject)
        lay.addWidget(self.title, 1)
        lay.addWidget(close)
        dialog.layout().setMenuBar(head)
        self._anim = QPropertyAnimation(dialog, b'pos', self)
        self._anim.setDuration(SLIDE_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        dialog.installEventFilter(self)
        self.host.installEventFilter(self)

    def target(self) -> QRect:
        corner = self.host.mapToGlobal(QPoint(0, 0))
        width = max(min(self.width, self.host.width() - MIN_LEFT), self.dialog.minimumSizeHint().width())
        return QRect(corner.x() + self.host.width() - width, corner.y(), width, self.host.height())

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.dialog and kind == QEvent.Type.Show and not event.spontaneous():
            rect = self.target()
            self.dialog.setGeometry(rect)
            if animated():
                self._anim.stop()
                self._anim.setStartValue(rect.topLeft() + QPoint(SLIDE_PX, 0))
                self._anim.setEndValue(rect.topLeft())
                self._anim.start()
        elif obj is self.dialog and kind == QEvent.Type.WindowTitleChange:
            self.title.setText(f'<b>{self.dialog.windowTitle()}</b>')
        elif obj is self.host and kind in (QEvent.Type.Move, QEvent.Type.Resize) and self.dialog.isVisible():
            self._anim.stop()
            self.dialog.setGeometry(self.target())
        return False


def slide_from_right(dialog, width=560):
    """dialog 要有上層視窗與版面；呼叫後照常使用 show() 或 exec()。"""
    dialog._drawer = Drawer(dialog, width)
    return dialog
