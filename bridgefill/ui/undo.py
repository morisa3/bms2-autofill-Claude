"""核對缺失的「復原」：確認後幾秒內可以取消。

只復原還沒送出的本機核對結果；已寫入網站或總表的不在範圍內。確認時要寫到雲端規則表的新劣化
由 rule_writer 等 8 秒才寫入，比復原時間長；按了復原就從等待中收回，不寫入。
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from . import theme

WINDOW_MS = 6000
PARTS = ('decisions', 'edits', 'manual', 'kept')          # Review 中以配對鍵值存放的內容


class UndoBar(QFrame):
    def __init__(self, window, on_undo, on_close):
        super().__init__(window)
        self.setObjectName('UndoBar')
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 8, 6)
        lay.setSpacing(10)
        self.label = QLabel()
        self.button = QPushButton('復原')
        self.button.clicked.connect(on_undo)
        close = QPushButton('✕')
        close.setToolTip('關閉提示（確認結果保留）')
        close.setAccessibleName('關閉復原提示')
        close.clicked.connect(on_close)
        for widget in (self.label, self.button, close):
            lay.addWidget(widget)
        for button in (self.button, close):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)          # 不搶走輸入位置，快捷鍵照常可用
        self._skip_retheme = True
        self.hide()

    def popup(self, text):
        self.setStyleSheet('QFrame#UndoBar{background:#1f2937; border:1px solid #475569; border-radius:8px;}'
                           'QLabel{color:#ffffff; font-size:9.5pt; border:none; background:transparent;}'
                           'QPushButton{background:transparent; color:#93c5fd; border:none; font-weight:bold; padding:4px 8px;}'
                           'QPushButton:hover{background:#374151; border-radius:4px;}')
        self.label.setText(text)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()

    def place(self):
        host = self.parentWidget()
        self.move(22, max(8, host.height() - self.height() - 44))          # 左下角：不遮住右側的編輯欄


class Undo:
    """window：主視窗。用法：begin(pairs) → 變更 → offer(文字)。"""

    def __init__(self, window):
        self.win = window
        self.state = None
        self.bar = UndoBar(window, self.undo, self.flush)
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.flush)

    def begin(self, pairs):
        self.flush()
        review = self.win.review
        keys = [p.key for p in pairs]
        self.state = {'review': review, 'index': self.win.index, 'file': self.win.review_file,
                      'values': {part: {k: copy.deepcopy(getattr(review, part)[k]) for k in keys if k in getattr(review, part)}
                                 for part in PARTS}, 'keys': keys, 'pairs': list(pairs)}

    def offer(self, text):
        if self.state is not None:
            self.bar.popup(text)
            self.timer.start(WINDOW_MS)

    def flush(self):
        """放棄復原：確認結果保留。"""
        self.timer.stop()
        self.bar.hide()
        self.state = None

    def undo(self):
        win, state = self.win, self.state
        if state is None:
            return False
        if state['review'] is not win.review or state['file'] != win.review_file or win.busy or win.sending:
            self.flush()                                      # 已換橋或正在送出：保留確認結果
            theme.show_toast(win, '正在執行作業或已換橋，無法復原', kind='warn')
            return False
        win.save_pending_edit()                               # 目前這一筆還沒存的修改先存起來
        self.timer.stop()
        self.bar.hide()
        self.state = None
        for part, values in state['values'].items():
            kept = getattr(win.review, part)
            for key in state['keys']:
                kept.pop(key, None)
            kept.update(values)
        withdrawn = win.rule_writer.forget(state['pairs'])     # 還沒寫入雲端的新規則收回
        if withdrawn:
            win.apply_merged_rules(rebuild_plan=False)
        win.review.save(win.review_file)
        win.build_fill_plan()
        if withdrawn:                                         # 其他已確認的項目（含復原後仍是已確認的）還需要這條規則時補回
            again = [*win.rule_writer.confirmed, *(p for p in state['pairs'] if win.confirmed(p))]
            if again and win.record_confirmed_rules(again):
                win.build_fill_plan()
        win.index = state['index']
        if 0 <= win.index < len(win.pairs):
            win.show_card()
        win.log(f'已復原 {len(state["keys"])} 筆確認')
        theme.show_toast(win, '已復原', kind='info')
        return True
