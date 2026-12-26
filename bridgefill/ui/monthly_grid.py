"""工作月報的表格輸入：比照 Excel 點選後直接輸入、Enter 換格方向，以及點選儲存格時出現的快速標籤。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRegularExpression, Qt, QTimer, Signal
from PySide6.QtGui import QRegularExpressionValidator, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QApplication, QFrame, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QStyledItemDelegate,
    QTableWidget, QVBoxLayout, QWidget,
)

from . import theme

DOWN, RIGHT, PEOPLE = 'down', 'right', 'people'
DIRECTIONS = ((DOWN, '往下（同 Excel）'), (RIGHT, '往右'), (PEOPLE, '先填人數（上午→下午→隔天）'))
MANUAL = ('am', 'pm', 'work', 'abnormal', 'action', 'remark')   # 往右填寫時停留的欄；其餘由程式換算
KEY_ROLE = Qt.ItemDataRole.UserRole                         # (日期, 欄位)：有這個資料的格子可以輸入
PARTS_ROLE = KEY_ROLE + 1                                    # (檢測進度, 基本進度) 文字：實際進度只改後面的基本進度
ARROWS = {Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0), Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1)}
ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
TEXT_WIDTH, GAP = 430, 4


class CellDelegate(QStyledItemDelegate):
    """數字欄單行、文字欄多行（Alt+Enter 換行）；Enter 存入並換到下一格。"""

    def createEditor(self, parent, option, index):
        name = self.parent().name_at(index.row(), index.column())
        if name in ('work', 'abnormal', 'action', 'remark'):
            editor = QPlainTextEdit(parent)
            editor.setTabChangesFocus(True)
            self.parent().editor = editor
            return editor
        editor = QLineEdit(parent)
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rule = r'\d{0,3}(\.\d{0,4})?\s?%?' if name in ('plan', 'actual') or name[:1] == 'p' and name[1:].isdigit() else r'\d{0,5}'
        editor.setValidator(QRegularExpressionValidator(QRegularExpression(rule), editor))
        self.parent().editor = editor
        parts = index.data(PARTS_ROLE)
        if parts:                                          # 前面固定顯示檢測進度，只輸入後面
            label = QLabel(f'檢測 {parts[0]} ＋ 基本', editor)
            label.move(5, 0)
            label.setFixedSize(label.sizeHint().width(), option.rect.height())
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            editor.setTextMargins(label.width() + 6, 0, 0, 0)
            editor.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            editor.setMinimumWidth(label.width() + 90)
        return editor

    @staticmethod
    def _text(index) -> str:
        parts = index.data(PARTS_ROLE)
        return parts[1] if parts else str(index.data(Qt.ItemDataRole.EditRole) or '')

    def setEditorData(self, editor, index):
        text = self._text(index)
        if isinstance(editor, QPlainTextEdit):
            editor.setPlainText(text)
            if self.parent().typing:                       # 直接打字：取代原內容；雙擊或 F2：接在後面修改
                editor.selectAll()
            else:
                editor.moveCursor(QTextCursor.MoveOperation.End)
        else:
            editor.setText(text)

    def setModelData(self, editor, model, index):
        text = editor.toPlainText() if isinstance(editor, QPlainTextEdit) else editor.text()
        if index.data(PARTS_ROLE):
            text = text.rstrip('% ')
        if text != self._text(index):
            model.setData(index, text, Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(self, editor, option, index):
        rect = option.rect
        if index.data(PARTS_ROLE):
            right = rect.right()
            rect.setWidth(max(rect.width(), editor.minimumWidth()))
            rect.moveRight(right)
        if isinstance(editor, QPlainTextEdit):
            rect.setWidth(max(rect.width(), 220))
            rect.setHeight(max(rect.height(), 58))
            space = self.parent().viewport().rect()
            rect.moveRight(min(rect.right(), max(space.right(), rect.width() - 1)))
            rect.moveBottom(min(rect.bottom(), max(space.bottom(), rect.height() - 1)))
        editor.setGeometry(rect)

    def _finish(self, editor):
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def eventFilter(self, editor, event):
        if event.type() == QEvent.Type.KeyPress:
            table, key = self.parent(), event.key()
            back = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if key in ENTER:
                if event.modifiers() & Qt.KeyboardModifier.AltModifier and isinstance(editor, QPlainTextEdit):
                    editor.insertPlainText('\n')
                    return True
                self._finish(editor)
                table.advance(back)
                return True
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self._finish(editor)
                table.move(0, -1 if back or key == Qt.Key.Key_Backtab else 1)
                return True
            if key in ARROWS and isinstance(editor, QLineEdit) and (table.typing or key in (Qt.Key.Key_Up, Qt.Key.Key_Down)):
                self._finish(editor)
                table.move(*ARROWS[key])
                return True
        return super().eventFilter(editor, event)


class ReportTable(QTableWidget):
    cleared = Signal()                                     # 按 Delete：清空選取的儲存格
    entered = Signal()                                     # 目前儲存格改變或再點一次：更新快速標籤
    left = Signal()                                        # 捲動、離開表格：收起快速標籤

    def __init__(self, names, parent=None):
        super().__init__(0, len(names), parent)
        self.names, self.direction, self.typing, self.rejected = tuple(names), DOWN, False, False
        self.editor = None                                 # 最近開啟的輸入框
        self.capped = -1                                   # 寬度有上限的欄（派工格式的主要工作項目）；其餘空間給備註
        self.setItemDelegate(CellDelegate(self))
        self.setTabKeyNavigation(False)
        trigger = QAbstractItemView.EditTrigger
        self.setEditTriggers(trigger.DoubleClicked | trigger.AnyKeyPressed | trigger.EditKeyPressed)
        self.currentCellChanged.connect(lambda *_: self.entered.emit())
        self.cellClicked.connect(lambda *_: self.entered.emit())
        self.verticalScrollBar().valueChanged.connect(lambda _=0: self.left.emit())
        self.horizontalScrollBar().valueChanged.connect(lambda _=0: self.left.emit())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        """有上限的欄取剩餘空間的六成，介於 260～460。"""
        if 0 <= self.capped < self.columnCount():
            others = sum(self.columnWidth(c) for c in range(self.columnCount() - 1) if c != self.capped)
            width = max(260, min(460, (self.viewport().width() - others) * 6 // 10))
            if width != self.columnWidth(self.capped):
                self.setColumnWidth(self.capped, width)
                self.resizeRowsToContents()

    # ---------------------------------------------------------------- 儲存格
    def key_at(self, row, column):
        item = self.item(row, column)
        return item.data(KEY_ROLE) if item is not None else None

    def name_at(self, row, column) -> str:
        key = self.key_at(row, column)
        return key[1] if key else ''

    def edit(self, index, *how):
        if how and not self.editing():                     # how：觸發方式與事件；直接打字時取代原內容
            self.typing = how[0] == QAbstractItemView.EditTrigger.AnyKeyPressed
        return super().edit(index, *how)

    def editing(self) -> bool:
        return self.state() == QAbstractItemView.State.EditingState

    # ---------------------------------------------------------------- 移動
    def go(self, row, column):
        if self.key_at(row, column):
            self.setCurrentCell(row, column)
            self.scrollToItem(self.item(row, column))

    def move(self, down, right):
        self.go(self.currentRow() + down, self.currentColumn() + right)

    def next_cell(self, row, column, back=False) -> tuple[int, int]:
        """Enter 之後的下一格（row, column）；back：Shift+Enter 往回。"""
        step, name = (-1 if back else 1), self.name_at(row, column)
        if self.direction == PEOPLE and name in ('am', 'pm'):
            other = self.names.index('am' if name == 'pm' else 'pm')
            return (row, other) if (name == 'am') != back else (row + step, other)
        if self.direction == RIGHT:
            order = [i for i, n in enumerate(self.names) if n in MANUAL]
            rest = [c for c in order if (c - column) * step > 0]
            if rest:
                return row, min(rest, key=lambda c: abs(c - column))
            return row + step, order[-1] if back else order[0]
        return row + step, column

    def advance(self, back=False):
        """存入後換格；內容不合格時停在原處。"""
        if self.rejected:
            self.rejected = False
            return
        self.go(*self.next_cell(self.currentRow(), self.currentColumn(), back))

    # ---------------------------------------------------------------- 按鍵
    def keyPressEvent(self, event):
        key, shift = event.key(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if self.editing() or not self.key_at(self.currentRow(), self.currentColumn()):
            super().keyPressEvent(event)
        elif key in ENTER:
            self.rejected = False
            self.advance(shift)
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.move(0, -1 if shift or key == Qt.Key.Key_Backtab else 1)
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.cleared.emit()
        elif key == Qt.Key.Key_Escape:
            self.left.emit()
        else:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, _next):
        return False                                       # Tab 用來換格，不跳到別的按鈕

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        QTimer.singleShot(0, self._check_focus)

    def _check_focus(self):
        focus = QApplication.focusWidget()
        if focus is not None and focus is not self and not self.isAncestorOf(focus):
            self.left.emit()


class TagPopup(QFrame):
    """快速標籤：浮在儲存格旁邊、不搶輸入焦點，點選後交給頁面填入。"""
    picked = Signal(object)

    def __init__(self, page: QWidget):
        super().__init__(page)
        self.setObjectName('ToolbarCard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body, self.buttons = None, []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.hide()

    def show_tags(self, tags, chosen, table: ReportTable):
        """tags：monthly_tags.Tag；chosen：目前已填的行。放在同一列、不蓋住正在填的欄。"""
        if self.body is not None:
            self.body.hide()
            self.layout().removeWidget(self.body)
            self.body.deleteLater()
        self.body, self.buttons = QWidget(self), []
        flow = theme.FlowLayout(self.body, margin=8, hspacing=5, vspacing=5)
        short = all(len(tag.label) <= 2 for tag in tags)
        for tag in tags:
            text = tag.label if len(tag.label) <= 30 else tag.label[:29] + '…'
            button = QPushButton(text.replace('&', '&&'))
            button.setToolTip(tag.label)
            button.setCheckable(True)
            button.setChecked(all(line in chosen for line in tag.text.split('\n')))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if short:
                button.setFixedWidth(42)
            button.clicked.connect(lambda _=False, t=tag: self.picked.emit(t))
            flow.addWidget(button)
            self.buttons.append(button)
        self.layout().addWidget(self.body)
        width = min(TEXT_WIDTH, 16 + 47 * len(tags)) if short else TEXT_WIDTH
        self.setFixedSize(width, flow.heightForWidth(width))
        self._place(table)
        self.show()
        self.raise_()

    def _place(self, table):
        page, view = self.parentWidget(), table.viewport()
        row, column = table.currentRow(), table.currentColumn()
        cell = table.visualItemRect(table.item(row, column))
        if table.name_at(row, column) == 'am':             # 不蓋住下午人數
            cell = cell.united(table.visualItemRect(table.item(row, column + 1)))
        start, end = view.mapTo(page, cell.topLeft()), view.mapTo(page, cell.topRight())
        left = end.x() + GAP if end.x() + GAP + self.width() <= page.width() else start.x() - GAP - self.width()
        top = min(start.y(), page.height() - self.height() - GAP)
        super().move(max(0, left), max(0, top))
