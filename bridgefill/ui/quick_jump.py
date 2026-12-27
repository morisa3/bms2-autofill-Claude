"""快速跳轉（Ctrl+K）：輸入幾個字，直接到頁面、步驟、缺失或其他橋。"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from . import theme
from .ui_constants import component_label
from .step_bar import split_step

LIMIT, WIDTH = 40, 560


@dataclass
class Target:
    group: str
    text: str
    go: Callable
    extra: str = ''                                    # 也拿來搜尋、但不顯示的文字

    @property
    def hay(self):
        return f'{self.group} {self.text} {self.extra}'.casefold()


def find(targets, query):
    """每個空白分開的詞都要符合；開頭就符合的排前面，其餘照原順序。"""
    words = query.casefold().split()
    hits = [t for t in targets if all(w in t.hay for w in words)]
    if words:
        hits.sort(key=lambda t: not t.text.casefold().startswith(words[0]))
    return hits[:LIMIT]


def window_targets(win):
    """頁面、步驟與目前這座橋的缺失。"""
    switch = win.mode_switch
    result = [Target('頁面', switch._labels[i], lambda i=i: win.set_workspace_mode(i)) for i in switch._visible_order()]

    def step(i):
        win.set_workspace_mode(0)
        win.tabs.setCurrentIndex(i)

    def defect(pair):
        step(0)
        if pair in win.pairs:
            win.save_pending_edit()
            win.index = win.pairs.index(pair)
            if pair not in win.visible:
                win.set_overall_filter('全部')
            win.show_card()
    result += [Target('步驟', split_step(i, win.tabs.tabText(i))[0], lambda i=i: step(i)) for i in range(win.tabs.count())]
    for pair in win.pairs:
        side = pair.current or pair.prior
        remark = ' '.join(str(side.remark or '').split())
        result.append(Target('缺失', f'{component_label(pair)} {pair.code or ""}　{remark[:40]}'.strip(), lambda p=pair: defect(p), remark))
    return result


def bridge_targets(win):
    """已掃描過的橋；同一座橋只列最近一次。"""
    sessions, _current = win.history_sessions()
    result, seen = [], set()
    for item in sorted(sessions, key=lambda s: str(s.get('date') or ''), reverse=True):
        number = str(item.get('inventory_id') or '')
        key = number or item['bridge']
        if key not in seen:
            seen.add(key)
            result.append(Target('橋梁', f'{item["bridge"]}　{item.get("date") or ""}', lambda s=item: win.open_scanned_bridge(s),
                                 f'{number} {item.get("township") or ""}'))
    return result


class QuickJump(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.win, self.targets, self.bridges = win, [], None
        self.setObjectName('QuickJump')
        self.setAccessibleName('快速跳轉')
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('跳到頁面、步驟、缺失或已掃描的橋（輸入橋名、ID、構件或備註）')
        self.edit.textChanged.connect(self.refill)
        self.edit.installEventFilter(self)
        self.listing = QListWidget()
        self.listing.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.listing.itemClicked.connect(self.go)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addWidget(self.edit)
        lay.addWidget(self.listing)

    def popup(self):
        t = theme.tokens()
        self.setStyleSheet(f'QDialog#QuickJump{{background:{t["surface"]}; border:1px solid {t["border_strong"]};}}'
                           'QListWidget::item{padding:6px 4px;}')
        self.targets, self.bridges = window_targets(self.win), None
        self.edit.clear()
        self.refill()
        width = min(WIDTH, self.win.width() - 40)
        self.setFixedSize(width, 400)
        self.move(self.win.mapToGlobal(QPoint((self.win.width() - width) // 2, 90)))
        self.show()
        self.edit.setFocus()

    def refill(self):
        query = self.edit.text().strip()
        if query and self.bridges is None:             # 開始輸入才讀歷史紀錄，打開時不用等
            self.bridges = bridge_targets(self.win)
        self.listing.clear()
        for target in find(self.targets + (self.bridges or []), query):
            item = QListWidgetItem(f'{target.group}　{target.text}')
            item.setData(Qt.ItemDataRole.UserRole, target)
            self.listing.addItem(item)
        self.listing.setCurrentRow(0)

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate:      # 點到別的地方就收起來
            self.hide()
        return super().event(event)

    def eventFilter(self, obj, event):
        if obj is self.edit and event.type() == QEvent.Type.KeyPress:
            step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
            if step is not None and self.listing.count():
                self.listing.setCurrentRow((self.listing.currentRow() + step) % self.listing.count())
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.go(self.listing.currentItem())
                return True
        return super().eventFilter(obj, event)

    def go(self, item):
        if item is None:
            return
        target = item.data(Qt.ItemDataRole.UserRole)
        self.hide()
        target.go()
