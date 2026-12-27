"""工作月報的合約選單：同一縣市有好幾份合約（例：後續擴充）時切換、新增與移除。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QInputDialog, QMessageBox

from ..core.errors import FILE_ERRORS
from ..core.monthly_profile import add_contract, contracts, remove_contract

ADD, REMOVE = '新增合約…', '移除這份合約…'


class ContractBox(QComboBox):
    """page 要有 folders、county、profile 與 _leave()。"""
    picked = Signal(str, bool)                             # 合約編號、是不是剛新增

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.setToolTip('同一縣市有後續合約時，各合約分開設定，月報存在同一個年度報表的不同工作表')
        self.activated.connect(self._activated)

    def refresh(self, contract: str):
        self.blockSignals(True)
        self.clear()
        for number, name in contracts(self.page.folders['profile'], self.page.county):
            self.addItem('合約：' + name, number)
        self.setCurrentIndex(max(0, self.findData(contract)))
        self.insertSeparator(self.count())
        self.addItem(ADD, ADD)
        if contract:
            self.addItem(REMOVE, REMOVE)
        self.blockSignals(False)

    def names(self) -> list[str]:
        return [name for _number, name in contracts(self.page.folders['profile'], self.page.county)]

    def _activated(self, _index):
        choice, current = self.currentData(), self.page.contract
        self.setCurrentIndex(max(0, self.findData(current)))
        if choice == ADD:
            self.add()
        elif choice == REMOVE:
            self.remove()
        elif choice is not None and choice != current:
            self.picked.emit(choice, False)

    def add(self):
        name, ok = QInputDialog.getText(self, '新增合約', f'{self.page.county}新合約的簡稱（會加在工作表標題後面，例：後擴）：')
        name = name.strip()
        if not ok or not name:
            return
        if name in self.names():
            QMessageBox.information(self, '新增合約', f'已經有「{name}」，請換一個簡稱。')
            return
        if not self.page._leave():
            return
        try:
            number = add_contract(self.page.folders['profile'], self.page.profile, name)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '新增合約', f'沒有新增：{error}')
            return
        self.picked.emit(number, True)

    def remove(self):
        answer = QMessageBox.question(self, '移除合約', f'要移除「{self.page.profile["contract_name"]}」的設定嗎？\n\n年度報表裡已經做好的工作表會留著，但程式不再更新。')
        if answer != QMessageBox.StandardButton.Yes or not self.page._leave():
            return
        try:
            remove_contract(self.page.folders['profile'], self.page.county, self.page.contract)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '移除合約', f'沒有移除：{error}')
            return
        self.picked.emit('', False)
