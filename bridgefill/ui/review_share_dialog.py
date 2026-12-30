"""核對紀錄共用的設定視窗：一個縣市配一份「核對紀錄」試算表，同縣市的總表自動歸在一起。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout,
)

from ..core import review_share as share
from ..core.county import COUNTIES, county_in
from ..core.google_sync import script_version_warning
from ..core.local_files import KEYS_DIR
from . import theme
from .progress_ui import run_with_progress
from .review_share import LINKS, REMOVED

GUIDE = ('一個縣市配一份核對紀錄，同縣市各年度的總表自動歸在一起。第一次使用：新增空白 Google 試算表 →「擴充功能 → Apps Script」貼上 templates\\scripts\\ReviewCode.gs、'
         '填入自訂金鑰後部署。\n沒有設定也能照常核對與送出，只是同事看不到您的核對結果。')


class ReviewShareDialog(QDialog):
    def __init__(self, window, shared):
        super().__init__(window)
        self.win, self.shared = window, shared
        self.setWindowTitle('核對紀錄共用')
        self.links = share.by_county({k: {**v, 'books': list(v.get('books') or []), 'skip': list(v.get('skip') or [])}
                                      for k, v in shared.links().items()})
        self.person = QLineEdit(shared.person())
        nick = shared.nickname()
        self.person.setPlaceholderText(f'可不填，會顯示暱稱「{nick}」' if nick else '可不填，第一次上傳時自動分派一個暱稱')
        active = window.list_book_name()
        self.books = list(dict.fromkeys(b for b in (active, *window.google_profiles()) if b))
        mine = [c for c in map(county_in, self.books) if c]
        self.group = QComboBox()                               # 用得到的縣市排前面
        self.group.addItems(list(dict.fromkeys([*mine, *self.links, *COUNTIES])))
        self.members = QListWidget()
        self.members.setFixedHeight(96)
        self.members.setToolTip('勾選的總表會上傳到這份核對紀錄；名稱裡有縣市的自動勾選，以後新增的年度總表也一樣')
        self.members.itemChanged.connect(self.tick_book)
        self.url, self.token, self.sheet = QLineEdit(), QLineEdit(), QLineEdit()
        self.url.setPlaceholderText('https://script.google.com/macros/s/.../exec')
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText('ReviewCode.gs 的 SECRET_TOKEN')
        self.sheet.setPlaceholderText('選填：測試連線會自動帶入')
        self.status = QLabel(GUIDE)
        self.status.setWordWrap(True)
        self.test_button = self._button('測試連線', self.test)
        self.remove_button = self._button('移除這組連線', self.remove, '只移除這台電腦的設定，不會刪除雲端的核對紀錄')
        self.old_button = self._button('補傳以前核對過的橋…', self.upload_old, '把這台電腦上這個縣市已核對過的橋上傳；已上傳過的會略過')
        self.open_button = self._button('開啟核對紀錄', self.open_sheet)
        form = QGridLayout()
        for row, (text, *widgets) in enumerate((
                ('核對人姓名', self.person), ('縣市', self.group), ('包含的總表', self.members), ('網頁應用程式網址', self.url),
                ('連線金鑰', self.token, self.test_button), ('試算表網址', self.sheet, self.open_button))):
            form.addWidget(QLabel(text), row, 0)
            form.addWidget(widgets[0], row, 1, 1, 1 if len(widgets) > 1 else 2)
            if len(widgets) > 1:
                form.addWidget(widgets[1], row, 2)
        form.setColumnStretch(1, 1)
        tools = QHBoxLayout()
        for button in (self.old_button, self._button('匯出連線…', self.export, '存成連線檔給同事，放進 user_data\\keys 就會自動載入'),
                       self._button('匯入連線…', self.load), self.remove_button):
            tools.addWidget(button)
        tools.addStretch(1)
        buttons = QDialogButtonBox()
        save = buttons.addButton('儲存', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton('取消', QDialogButtonBox.ButtonRole.RejectRole)
        theme.primary(save)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addLayout(form)
        lay.addLayout(tools)
        lay.addWidget(buttons)
        self.resize(780, 440)
        self._shown = ''
        self.group.currentTextChanged.connect(self.show_group)
        first = share.group_of(self._drafts(), active)
        self.group.setCurrentText(first or self.group.currentText())
        self.show_group(self.group.currentText())

    def _button(self, text, slot, tip=''):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(tip)
        button.clicked.connect(lambda: slot())
        return button

    def say(self, text, good=True):
        self.status.setText(text)
        self.status.setStyleSheet('color:#2e7d32;' if good else 'color:#c00000;')

    # ---------------------------------------------------------------- 欄位
    def _drafts(self):
        """每個縣市都有一組（還沒填網址的也算），用來判斷總表歸到哪裡。"""
        for name in (self.group.itemText(i) for i in range(self.group.count())):
            self.links.setdefault(name, {'url': '', 'token': '', 'sheet_url': '', 'list_url': '', 'books': [], 'skip': []})
        return self.links

    def _keep(self):
        """把欄位的內容收進目前選的縣市。"""
        if self._shown:
            self.links[self._shown].update(url=self.url.text().strip(), token=self.token.text().strip(), sheet_url=self.sheet.text().strip())

    def _filled(self):
        return share.clean_links(self.links)

    def show_group(self, name):
        self._keep()
        self._shown = name
        link = self._drafts()[name]
        for box, key in ((self.url, 'url'), (self.token, 'token'), (self.sheet, 'sheet_url')):
            box.setText(link.get(key, ''))
        self._fill_members()

    def _fill_members(self):
        self.members.blockSignals(True)
        self.members.clear()
        for book in self.books:
            where = share.group_of(self.links, book)
            item = QListWidgetItem(book if where in ('', self._shown) else f'{book}（目前歸在 {where}）')
            item.setData(Qt.ItemDataRole.UserRole, book)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if where == self._shown else Qt.CheckState.Unchecked)
            self.members.addItem(item)
        self.members.blockSignals(False)

    def tick_book(self, item):
        share.assign(self.links, item.data(Qt.ItemDataRole.UserRole), self._shown, item.checkState() == Qt.CheckState.Checked)
        QTimer.singleShot(0, self, self._fill_members)          # 不在自己的通知裡重建清單

    def remove(self):
        for box in (self.url, self.token, self.sheet):
            box.clear()
        self.say('按「儲存」後移除這組連線（雲端的核對紀錄不會刪除）')

    # ---------------------------------------------------------------- 動作
    def test(self):
        client = share.ReviewCloudClient(self.url.text(), self.token.text(), timeout=30)
        try:
            found = run_with_progress(self, '測試連線', '正在連線核對紀錄試算表…', client.ping)
        except share.ReviewShareError as error:
            self.say(f'⚠ 連線失敗：{error}', good=False)
            return False
        if found.get('kind') != 'review':
            self.say('⚠ 這個網址不是核對紀錄（可能貼成橋梁總表或規則表的網址）', good=False)
            return False
        if found.get('sheet_url'):
            self.sheet.setText(str(found['sheet_url']))
        warn = script_version_warning(found, 'ReviewCode.gs', share.REVIEW_SCRIPT_VERSION)
        self.say(f"✅ 連線成功：{found.get('title')}（已有 {found.get('count')} 座）" + (f'\n⚠ {warn}' if warn else ''), good=not warn)
        return True

    def open_sheet(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        url = self.sheet.text().strip()
        if url.lower().startswith('https://'):
            QDesktopServices.openUrl(QUrl(url))
        else:
            self.say('還沒有試算表網址，請先按「測試連線」', good=False)

    def store(self):
        """存設定；回傳是否存好。"""
        self._keep()
        links = self._filled()
        typed = [n for n, v in self.links.items() if v['url'] and n not in links]
        bad = typed + [n for n, v in links.items() if not v['url'].lower().startswith('https://') and v['url'] != (self.shared.links().get(n) or {}).get('url')]
        if bad:
            self.say(f'「{"、".join(bad)}」的網址要以 https:// 開頭', good=False)
            return False
        win = self.win
        gone = {*self.shared.links(), *(win.layout_ratios().get(REMOVED) or ())} - set(links)
        win.remember_setting(REMOVED, sorted(gone))
        win.remember_setting(LINKS, links)
        self.shared.set_person(self.person.text().strip().replace('、', ' '))
        self.shared.error, self.shared.retry_at = '', 0
        self.shared.refresh_list()
        self.shared.lookup()
        return True

    def save(self):
        if self.store():
            self.accept()

    def upload_old(self):
        group = self.group.currentText()
        if not self.url.text().strip():
            self.say('請先填好這個縣市的連線', good=False)
            return
        if not self.store():
            return
        if QMessageBox.question(self, '補傳以前核對過的橋', f'把這台電腦上「{group}」已核對過的橋上傳到核對紀錄？\n\n'
                                '在背景分批上傳，可以繼續作業；雲端已有別人核對結果的橋不會覆蓋。') != QMessageBox.StandardButton.Yes:
            return
        count = self.shared.upload_old(group)
        self.say(f'已排入 {count} 座，在背景上傳中（進度在主視窗下方）' if count else '沒有需要補傳的橋')

    def export(self):
        self._keep()
        links = self._filled()
        if not links:
            self.say('還沒有任何連線可以匯出', good=False)
            return
        folder = Path(getattr(self.win, 'keys_dir', None) or KEYS_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        target, _kind = QFileDialog.getSaveFileName(self, '匯出核對紀錄連線', str(folder / '核對紀錄連線設定.json'), '連線設定 (*.json)')
        if target:
            share.write_links(target, links)
            self.say(f'已匯出 {len(links)} 組連線：{target}\n檔案含金鑰，不含姓名、暱稱與核對內容；請只傳給團隊成員。')

    def load(self):
        source, _kind = QFileDialog.getOpenFileName(self, '匯入核對紀錄連線', '', '連線設定 (*.json)')
        if not source:
            return
        try:
            found = share.read_links(source)
        except share.ReviewShareError as error:
            self.say(f'⚠ {error}', good=False)
            return
        found = share.by_county(found)
        self._keep()
        self._shown = ''                                       # 欄位內容不要蓋掉匯入的
        self.links.update(found)
        for name in found:
            if self.group.findText(name) < 0:
                self.group.addItem(name)
        here = share.group_of(self._drafts(), self.win.list_book_name())
        first = here if here in found else next(iter(found))
        self.group.setCurrentText(first)
        self.show_group(first)
        self.say(f'已匯入 {len(found)} 組連線，按「儲存」後生效')
