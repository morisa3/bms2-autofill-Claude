"""「★ 套用樣態／Excel 規則」的選擇視窗：固定大小、可捲動、可搜尋。
規則一多時選單會自動分成好幾欄、蓋住整個畫面，所以不用選單。
點樣態＝依備註尺寸自動挑單位與單價；點樣態底下的一條規則＝指定工法、單位與單價。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout)

from . import theme

WIDTH, HEIGHT = 640, 460
ROLE = Qt.ItemDataRole.UserRole


def grouped(rules, query=''):
    """[(樣態, [規則…], 要不要展開)]，照原本的相似度順序。每個空白分開的詞都要符合；
    樣態本身就符合時列出它全部的規則，否則只列工法、單位、單價符合的那幾條並展開。"""
    words, groups = query.casefold().split(), {}
    units = {str(r['unit']).casefold() for r in rules}

    def fits(word, r):                                 # 打的是單位（處、式）就只比單位，不會找到工法裡的「處理」
        return word == r['unit'].casefold() if word in units else word in f"{r['pattern']} {r['method']} {r['price']}".casefold()

    for rule in rules:
        groups.setdefault(rule['pattern'], []).append(rule)
    result = []
    for pattern, items in groups.items():
        if all(w in pattern.casefold() for w in words):
            result.append((pattern, items, False))
            continue
        hits = [r for r in items if all(fits(w, r) for w in words)]
        if hits:
            result.append((pattern, hits, True))
    if words and len(result) <= 3:
        result = [(pattern, items, True) for pattern, items, _open in result]
    return result


class RulePicker(QDialog):
    """on_pattern(樣態)、on_rule(規則)：點選後先收起視窗再呼叫。"""

    def __init__(self, anchor, on_pattern, on_rule):
        super().__init__(anchor, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.anchor, self.on_pattern, self.on_rule, self.rules = anchor, on_pattern, on_rule, []
        self.setObjectName('RulePicker')
        self.setAccessibleName('套用樣態／Excel 規則')
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('搜尋樣態、工法、單位或單價（例：剝落 處）')
        self.edit.setClearButtonEnabled(True)
        self.edit.textChanged.connect(self.refill)
        self.edit.installEventFilter(self)
        self.expand = QCheckBox('全部展開')
        self.expand.setToolTip('列出每個樣態底下的工法、單位與單價')
        self.expand.toggled.connect(self.refill)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['樣態／工法', '單位', '單價'])
        self.tree.setIndentation(24)
        self.tree.setUniformRowHeights(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 150), (2, 80)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(column, width)
        self.tree.itemClicked.connect(self.choose)
        top = QHBoxLayout()
        top.addWidget(self.edit, 1)
        top.addWidget(self.expand)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.addLayout(top)
        lay.addWidget(self.hint)
        lay.addWidget(self.tree, 1)

    def set_rules(self, rules, kind=''):
        self.rules, self.kind = list(rules), kind
        if self.isVisible():
            self.refill()

    def popup(self):
        t = theme.tokens()
        self.setStyleSheet(f'QDialog#RulePicker{{background:{t["surface"]}; border:1px solid {t["border_strong"]};}}')
        self.hint.setStyleSheet(f'color:{t["text_muted"]};')
        self.edit.clear()
        self.refill()
        self.place()
        self.show()
        self.activateWindow()
        self.edit.setFocus()

    def place(self):
        """放在按鈕下方；下面放不下就放上方，並且不超出螢幕。"""
        area = self.anchor.screen().availableGeometry()
        width, height = min(WIDTH, area.width() - 16), min(HEIGHT, area.height() - 16)
        self.setFixedSize(width, height)
        spot = self.anchor.mapToGlobal(QPoint(0, self.anchor.height() + 2))
        if spot.y() + height > area.bottom():
            above = self.anchor.mapToGlobal(QPoint(0, 0)).y() - height - 2
            spot.setY(above if above >= area.top() else area.bottom() - height - 8)
        spot.setX(max(area.left() + 8, min(spot.x(), area.right() - width - 8)))
        self.move(spot)

    def refill(self, *_):
        found = grouped(self.rules, self.edit.text())
        self.tree.clear()
        for pattern, rules, opened in found:
            units = '／'.join(dict.fromkeys(r['unit'] for r in rules))
            top = QTreeWidgetItem([pattern, units, '自動'])
            top.setData(0, ROLE, pattern)
            top.setToolTip(0, f'{pattern}：依備註尺寸自動挑單位與單價')
            top.setToolTip(1, units)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            for rule in rules:
                child = QTreeWidgetItem([rule['method'], rule['unit'], str(rule['price'])])
                child.setData(0, ROLE, rule)
                child.setToolTip(0, f"指定：{rule['method']}｜{rule['unit']}｜{rule['price']}")
                top.addChild(child)
            top.setSizeHint(0, QSize(0, 28))
            self.tree.addTopLevelItem(top)
            top.setExpanded(opened or self.expand.isChecked())
        kind = getattr(self, 'kind', '') or '全部'
        self.hint.setText(f'劣化類型：{kind}。點樣態會自動挑單位與單價；按左邊箭頭展開，可指定工法、單位與單價。'
                          if found else '沒有符合的規則，請換個字搜尋。')
        self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def choose(self, item, _column=0):
        if item is None:
            return
        value = item.data(0, ROLE)
        self.hide()
        (self.on_pattern if isinstance(value, str) else self.on_rule)(value)

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate:      # 點到別的地方就收起來
            self.hide()
        return super().event(event)

    def eventFilter(self, obj, event):
        if obj is self.edit and event.type() == QEvent.Type.KeyPress:
            item, key = self.tree.currentItem(), event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and item is not None:
                other = self.tree.itemBelow(item) if key == Qt.Key.Key_Down else self.tree.itemAbove(item)
                self.tree.setCurrentItem(other or item)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.choose(item)
                return True
        return super().eventFilter(obj, event)
