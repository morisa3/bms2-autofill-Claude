"""③ 檢測員意見：待選項目依「哪一條意見」分組，一次只顯示一條的選項。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPlainTextEdit, QSizePolicy, QSplitter, QToolButton, QWidget

from ..core.opinion import apply_choices, blanks, choices, unresolved


def groups_of(items, height_line: str) -> list[tuple[str, str]]:
    """[(標題, 原文)]：勾選中、含待選或待填的條目，加上梁下淨高。編號與意見全文相同。"""
    found = []
    for number, item in enumerate((i for i in items if i.checked), 1):
        if item.custom or not placeholders(item.text):
            continue
        name = item.note.partition('：')[0] if item.kind == 'standard' and item.note else apply_choices(item.text, {}).split('，')[0]
        name = name.partition('【')[0] or name.strip('【').partition('｜')[0]
        found.append((f'{number}. {name[:10]}{"…" if len(name) > 10 else ""}', item.text))
    return found + ([('梁下淨高', height_line)] if placeholders(height_line) else [])


def make_room(card, scroll):
    """待選卡片展開而高度不夠時，把同一個上下分割裡參考區多出來的高度讓給它；還是不夠就少顯示幾列，選項不會被切掉半列。"""
    editor = card.parentWidget()
    split = editor.parentWidget() if editor is not None else None
    if not isinstance(split, QSplitter) or split.count() != 2 or not card.isVisible():
        return
    layout = editor.layout()
    needed = layout.totalHeightForWidth(editor.width()) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
    others = [layout.itemAt(i).widget() for i in range(layout.count())]
    needed -= sum(max(0, w.sizeHint().height() - 70) for w in others if isinstance(w, QPlainTextEdit))   # 意見框保留約三行就好，內容可捲動
    top, bottom = split.sizes()
    give = max(0, min(needed - top, bottom - split.widget(1).minimumSizeHint().height()))
    if give:
        split.setSizes([top + give, bottom - give])
    short = needed - top - give
    if short > 0:
        scroll.configure_stepped_rows(row_step=scroll._row_step, total_rows=scroll._total_rows,
                                      max_visible=max(2, min(scroll._total_rows, scroll._max_visible) - -(-short // scroll._row_step)))


def placeholders(text: str) -> list[str]:
    return [*choices(text), *blanks(text)]


class ChoiceTabs(QWidget):
    """一列：◀ 目前這條意見（還有幾處沒填）▶。條目再多也只占一列；只有一條時不顯示。"""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.groups, self.current = [], 0
        self.box = QComboBox()
        self.box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.box.setMinimumContentsLength(8)
        self.box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.box.setToolTip('一次顯示一條意見的選項；✓ 是已經填完的')
        self.box.activated.connect(self.select)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.steps = []
        for text, step, tip in (('◀', -1, '上一條'), ('▶', 1, '下一條')):
            button = QToolButton()
            button.setText(text)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, n=step: self.select((self.current + n) % max(1, len(self.groups))))
            self.steps.append(button)
        for widget in (self.steps[0], self.box, self.steps[1]):
            row.addWidget(widget)
        self.hide()

    def set_groups(self, groups, values):
        """沿用目前那一條；新勾選的條目出現時切過去；第一次顯示時選第一條沒填完的。"""
        old, texts = [t for _n, t in self.groups], [t for _n, t in groups]
        now = old[self.current] if self.current < len(old) else None
        added = [i for i, t in enumerate(texts) if t not in old]
        if old and len(added) == 1:
            self.current = added[0]
        elif now in texts:
            self.current = texts.index(now)
        else:
            self.current = next((i for i, t in enumerate(texts) if unresolved(apply_choices(t, values))), 0)
        self.groups = list(groups)
        self.refresh(values)

    def refresh(self, values):
        titles = []
        for title, text in self.groups:
            left = len(unresolved(apply_choices(text, values)))
            titles.append(f'{title}（剩 {left}）' if left else f'✓ {title}')
        if self.box.count() != len(titles):
            self.box.clear()
            self.box.addItems(titles)
        for index, title in enumerate(titles):
            self.box.setItemText(index, title)
        self.box.setCurrentIndex(self.current if titles else -1)

    def select(self, index: int):
        self.current = index
        self.changed.emit()

    def shown(self) -> set[str]:
        """目前這一條的待選與待填項目。"""
        return set(placeholders(self.groups[self.current][1])) if self.groups else set()
