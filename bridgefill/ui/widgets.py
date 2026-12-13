"""介面共用的小元件。"""
from __future__ import annotations

from PySide6.QtWidgets import QLabel


class AutoHideLabel(QLabel):
    """內容空白時自動隱藏，不在版面留下空白列。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setVisible(bool(str(text or '').strip()))

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(str(text or '').strip()))
