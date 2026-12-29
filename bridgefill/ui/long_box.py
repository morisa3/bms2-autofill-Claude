"""內容可能很長的確認視窗：文字在中間捲動、按鈕固定在下方，視窗不會高過螢幕。

QMessageBox 會跟著文字長高又不能捲動，文字一長按鈕就掉到螢幕外；要列出意見、備註等長文字時改用這個。"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from . import theme

WIDTH, SCREEN_PART = 720, 0.8                          # 最高佔螢幕可用高度的比例

ACCEPT, REJECT = QDialogButtonBox.ButtonRole.AcceptRole, QDialogButtonBox.ButtonRole.RejectRole


class LongBox(QDialog):
    """intro：上方固定文字；body：可捲動的內容；question：按鈕上方固定文字。"""

    def __init__(self, parent, title, intro='', body='', question=''):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.clicked = None
        self.body = QPlainTextEdit(body)
        self.body.setReadOnly(True)
        self.body.setTabChangesFocus(True)
        self.buttons = QDialogButtonBox()
        self.buttons.clicked.connect(self._clicked)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)
        for text in (intro, None, question):
            if text is None:
                lay.addWidget(self.body, 1)
            elif text:
                label = QLabel(text)
                label.setWordWrap(True)
                lay.addWidget(label)
        lay.addWidget(self.buttons)

    def add(self, text, role=ACCEPT):
        """加一顆按鈕；第一顆「確定」類的按鈕是 Enter 的預設。"""
        first = role == ACCEPT and not any(self.buttons.buttonRole(b) == ACCEPT for b in self.buttons.buttons())
        button = self.buttons.addButton(text, role)
        button.setAutoDefault(False)
        if first:
            theme.primary(button)
            button.setDefault(True)
            button.setFocus()
        return button

    def _clicked(self, button):
        self.clicked = button
        self.done(int(self.buttons.buttonRole(button) == ACCEPT))

    def fit(self):
        """依內容決定高度：短的不留白，長的到螢幕八成為止、其餘捲動。"""
        room = (self.parentWidget() or self).screen().availableGeometry()
        width = min(WIDTH, int(room.width() * 0.9))
        self.resize(width, 200)
        self.layout().activate()
        inner = self.body.viewport().width() - 2 * int(self.body.document().documentMargin())
        metrics = self.body.fontMetrics()
        lines = sum(max(1, -(-metrics.horizontalAdvance(line) // max(1, inner - metrics.maxWidth())))
                    for line in self.body.toPlainText().split('\n'))
        text = (lines + 1) * metrics.lineSpacing() + 2 * self.body.frameWidth() + 10
        self.body.setMinimumHeight(min(text, 4 * metrics.lineSpacing()))
        rest = self.layout().totalHeightForWidth(width) if self.layout().hasHeightForWidth() else self.layout().sizeHint().height()
        height = rest - self.body.sizeHint().height() + text
        self.resize(width, min(height, int(room.height() * SCREEN_PART)))

    def run(self):
        """顯示並等使用者選擇；回傳按下的按鈕，按 Esc 或關閉視窗＝None。"""
        self.fit()
        self.exec()
        return self.clicked


def ask(parent, title, intro, body, question='確定？', ok='確定', cancel='取消'):
    """問一次；只有按下 ok 才是 True。"""
    box = LongBox(parent, title, intro, body, question)
    yes = box.add(ok)
    box.add(cancel, REJECT)
    return box.run() is yes


def tell(parent, title, body, intro=''):
    """只說明、按「關閉」。"""
    box = LongBox(parent, title, intro, body)
    box.add('關閉')
    box.run()
