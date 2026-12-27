"""合約設定的「派工」分頁：每列一次派工，可插入、刪除、換順序；列的順序就是月報的欄位順序。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from ..core.monthly_dispatch import BY_COUNT, BY_HAND, NUMBERS, TITLE_END, default_title, default_word, free_id, next_number, plans, title, word
from ..core.monthly_profile import parse_day

HEADERS = ('月報欄位標題', '工作項目寫法', '進度', '開始日', '結束日', '應檢座數', '外業占比 %')
TITLE, WORD, MODE, START, END, TOTAL, SHARE = range(7)


class DispatchTable(QWidget):
    def __init__(self, profile: dict):
        super().__init__()
        saved = plans(profile)
        self._taken = set(saved)                           # 這次開啟期間刪掉的編號不再使用
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for number, plan in saved.items():
            if plan.get('mode') in (BY_COUNT, BY_HAND):
                self._insert(self.table.rowCount(), number, {**plan, 'title': title(profile, f'p{number}'), 'word': word(profile, f'p{number}')})
        row = QHBoxLayout()
        for text, slot, tip in (('插入派工', self.insert, '在選取的那一列下面加一次派工；沒有選取時加在最後'), ('刪除', self.delete, '刪除選取的派工，月報不再有這一欄'),
                                ('上移', lambda: self.move_row(-1), ''), ('下移', lambda: self.move_row(1), '')):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, run=slot: run())
            row.addWidget(button)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)

    def _insert(self, row: int, number: str, plan: dict):
        self.table.insertRow(row)
        texts = {TITLE: plan['title'], WORD: plan['word'], START: plan.get('start', ''), END: plan.get('end', ''),
                 TOTAL: plan.get('total') or '', SHARE: plan.get('field', 70)}
        for column, text in texts.items():
            self.table.setItem(row, column, QTableWidgetItem(str(text)))
        self.table.item(row, TITLE).setData(Qt.ItemDataRole.UserRole, number)
        mode = QComboBox()
        for value, text in ((BY_COUNT, '依完成座數'), (BY_HAND, '手動')):
            mode.addItem(text, value)
        mode.setCurrentIndex(max(0, mode.findData(plan.get('mode'))))
        self.table.setCellWidget(row, MODE, mode)

    def text(self, row: int, column: int) -> str:
        item = self.table.item(row, column)
        return item.text().strip() if item else ''

    def _plan(self, row: int) -> tuple[str, dict]:
        return self.table.item(row, TITLE).data(Qt.ItemDataRole.UserRole), {
            'mode': self.table.cellWidget(row, MODE).currentData(), 'title': self.text(row, TITLE), 'word': self.text(row, WORD),
            'start': self.text(row, START), 'end': self.text(row, END), 'total': self.text(row, TOTAL), 'field': self.text(row, SHARE)}

    def insert(self):
        row, titles = self.table.currentRow(), [self.text(r, TITLE) for r in range(self.table.rowCount())]
        place = row + 1 if row >= 0 else self.table.rowCount()
        number = next_number(titles, titles[place - 1] if place else '')
        slot = free_id(self._taken, number)
        self._taken.add(slot)
        self._insert(place, slot, {'mode': BY_HAND, 'title': default_title(number), 'word': default_word(number)})
        self.table.setCurrentCell(place, TITLE)

    def delete(self):
        if self.table.currentRow() >= 0:
            self.table.removeRow(self.table.currentRow())

    def move_row(self, step: int):
        row = self.table.currentRow()
        if row < 0 or not 0 <= row + step < self.table.rowCount():
            return
        number, plan = self._plan(row)
        column = self.table.currentColumn()
        self.table.removeRow(row)
        self._insert(row + step, number, plan)
        self.table.setCurrentCell(row + step, column)

    def values(self) -> dict:
        """派工設定；標題、日期或數字不對時拋出 ValueError。"""
        found, titles = {}, set()
        for row in range(self.table.rowCount()):
            number, plan = self._plan(row)
            name = plan['title']
            if not name:
                raise ValueError(f'派工第 {row + 1} 列還沒有填月報欄位標題')
            if ''.join(name.split()) in titles or name in ('備', '備註'):
                raise ValueError(f'派工的月報欄位標題「{name}」重複或不能使用，請改成不一樣的名稱')
            titles.add(''.join(name.split()))
            if any(plan[key] and parse_day(plan[key]) is None for key in ('start', 'end')):
                raise ValueError(f'派工「{name}」的日期請寫成 115.7.1')
            if (plan['total'] and not plan['total'].isdigit()) or (plan['field'] and not (plan['field'].isdigit() and int(plan['field']) <= 100)):
                raise ValueError(f'派工「{name}」的應檢座數請填整數，外業占比請填 0～100')
            counted = NUMBERS.get(name.removesuffix(TITLE_END))
            found[number] = {**plan, 'word': plan['word'] or (default_word(counted) if counted else name),
                             'total': int(plan['total'] or 0), 'field': int(plan['field'] or 70)}
        return found
