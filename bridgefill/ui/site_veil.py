"""換橋時蓋在網站上的遮罩：網站真的換到新的橋之前，不讓使用者看到（並誤認）上一座橋的網頁。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QPushButton, QVBoxLayout

from . import theme

SLOW_MS = 8000          # 超過這個時間還沒載完：說明是網站回應慢，並提供重新載入


class SiteVeil(QFrame):
    """begin() 開始遮住並開啟新網址；新頁面載入成功後自動消失（登入頁也算，才能登入）。on_change：狀態改變時通知標題條。"""

    def __init__(self, view, parent, on_change=None):
        super().__init__(parent)
        self.view, self.on_change = view, on_change
        self.pending, self.name, self.url, self._started = False, '', '', False
        self.setObjectName('SiteVeil')
        self.title, self.note = QLabel(''), QLabel('')
        for label in (self.title, self.note):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(240, 8)
        self.retry = QPushButton('重新載入')
        self.retry.clicked.connect(lambda: self.begin(self.name, self.url))
        self.close_btn = QPushButton('直接看網站')
        self.close_btn.setToolTip('先不等載入完成；畫面可能還是上一座橋')
        self.close_btn.clicked.connect(self.finish)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 12, 24, 12)
        box.addStretch()
        for label in (self.title, self.note):          # 文字撐滿寬度（置中、自動換行）：依內容寬度置中會在換橋時被截斷
            box.addWidget(label)
        for widget in (self.bar, self.retry, self.close_btn):
            box.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        box.addStretch()
        self.slow = QTimer(self)
        self.slow.setSingleShot(True)
        self.slow.timeout.connect(lambda: self._waiting('網站回應較慢，程式仍在等待，不是當機。'))
        view.installEventFilter(self)
        view.loadStarted.connect(self._load_started)
        view.loadProgress.connect(self.bar.setValue)
        view.loadFinished.connect(self._load_finished)
        self.hide()

    def begin(self, name, url):
        self.pending, self.name, self.url, self._started = True, name, url, False
        t = theme.tokens()
        self._skip_retheme = True
        self.setStyleSheet(f"QFrame#SiteVeil{{background:{t['surface']};}} QLabel{{color:{t['text']};}}")
        self.title.setText(f'<b style="font-size:13pt;">正在開啟「{name}」</b>')
        self.note.setText('網站載入中，完成後會自動顯示。')
        self.retry.hide()
        self.close_btn.hide()
        self.bar.setValue(0)
        self.setGeometry(self.view.geometry())
        self.show()
        self.raise_()
        self.slow.start(SLOW_MS)
        self.view.open(url)
        self._changed()

    def finish(self):
        self.pending = False
        self.slow.stop()
        self.hide()
        self._changed()

    def _waiting(self, text):
        if self.pending:
            self.note.setText(text)
            self.retry.show()
            self.close_btn.show()

    def _load_started(self):
        self._started = self.pending

    def _load_finished(self, ok):
        if not self.pending or not self._started:       # 上一座橋的頁面這時才載完：不算
            return
        if ok:
            self.finish()
        else:
            self.slow.stop()
            self._waiting('網站沒有載入成功，請確認網路後按「重新載入」。')

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self.setGeometry(self.view.geometry())
        return False
