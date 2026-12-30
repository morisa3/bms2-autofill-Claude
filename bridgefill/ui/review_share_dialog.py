"""核對紀錄共用的設定視窗：每份年度總表配一份「核對紀錄」試算表。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout,
)

from ..core import review_share as share
from ..core.google_sync import script_version_warning
from ..core.local_files import KEYS_DIR
from . import theme
from .progress_ui import run_with_progress
from .review_share import LINKS, PERSON, REMOVED

GUIDE = ('一份年度總表配一份核對紀錄。第一次使用：新增空白 Google 試算表 →「擴充功能 → Apps Script」貼上 templates\\scripts\\ReviewCode.gs、'
         '填入自訂金鑰後部署。\n沒有設定也能照常核對與送出，只是同事看不到您的核對結果。')


class ReviewShareDialog(QDialog):
    def __init__(self, window, shared):
        super().__init__(window)
        self.win, self.shared = window, shared
        self.setWindowTitle('核對紀錄共用')
        self.links = {k: dict(v) for k, v in shared.links().items()}
        self.person = QLineEdit(shared.person())
        self.person.setPlaceholderText('同事會看到這座橋由誰核對')
        self.book = QComboBox()
        active = window.list_book_name()
        self.book.addItems(list(dict.fromkeys([*([active] if active else []), *window.google_profiles(), *self.links])))
        self.url, self.token, self.sheet = QLineEdit(), QLineEdit(), QLineEdit()
        self.url.setPlaceholderText('https://script.google.com/macros/s/.../exec')
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText('ReviewCode.gs 的 SECRET_TOKEN')
        self.sheet.setPlaceholderText('選填：測試連線會自動帶入')
        self.status = QLabel(GUIDE)
        self.status.setWordWrap(True)
        self.test_button = self._button('測試連線', self.test)
        self.remove_button = self._button('移除這組連線', self.remove, '只移除這台電腦的設定，不會刪除雲端的核對紀錄')
        self.old_button = self._button('補傳以前核對過的橋…', self.upload_old, '把這台電腦上這份總表已核對過的橋上傳；已上傳過的會略過')
        self.open_button = self._button('開啟核對紀錄', self.open_sheet)
        form = QGridLayout()
        for row, (text, *widgets) in enumerate((
                ('核對人姓名', self.person), ('橋梁總表', self.book), ('網頁應用程式網址', self.url),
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
        self.resize(780, 330)
        self._shown = ''
        self.book.currentTextChanged.connect(self.show_book)
        self.show_book(self.book.currentText())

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
    def _keep(self):
        """把欄位的內容收進目前選的總表。"""
        name, url = self._shown, self.url.text().strip()
        if not name:
            return
        if url:
            profile = self.win.google_profiles().get(name) or {}
            old = self.links.get(name) or {}
            self.links[name] = {'url': url, 'token': self.token.text().strip(), 'sheet_url': self.sheet.text().strip(),
                                'list_url': str(profile.get('url') or old.get('list_url') or '').strip()}
        else:
            self.links.pop(name, None)

    def show_book(self, name):
        self._keep()
        self._shown = name
        link = self.links.get(name) or {}
        for box, key in ((self.url, 'url'), (self.token, 'token'), (self.sheet, 'sheet_url')):
            box.setText(link.get(key, ''))
        self.old_button.setEnabled(bool(name))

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
        bad = [n for n, v in self.links.items() if not v['url'].lower().startswith('https://') and v['url'] != (self.shared.links().get(n) or {}).get('url')]
        if bad:
            self.say(f'「{"、".join(bad)}」的網址要以 https:// 開頭', good=False)
            return False
        if self.links and not self.person.text().strip():
            self.say('請填核對人姓名，同事才知道是誰核對的', good=False)
            self.person.setFocus()
            return False
        win = self.win
        gone = {*self.shared.links(), *(win.layout_ratios().get(REMOVED) or ())} - set(self.links)
        win.remember_setting(REMOVED, sorted(gone))
        win.remember_setting(LINKS, self.links)
        win.remember_setting(PERSON, self.person.text().strip())
        self.shared.error, self.shared.retry_at = '', 0
        self.shared.refresh_list()
        self.shared.lookup()
        return True

    def save(self):
        if self.store():
            self.accept()

    def upload_old(self):
        book = self.book.currentText()
        if not self.url.text().strip():
            self.say('請先填好這份總表的連線', good=False)
            return
        if not self.store():
            return
        if QMessageBox.question(self, '補傳以前核對過的橋', f'把這台電腦上「{book}」已核對過的橋上傳到核對紀錄？\n\n'
                                '在背景分批上傳，可以繼續作業；雲端已有別人核對結果的橋不會覆蓋。') != QMessageBox.StandardButton.Yes:
            return
        count = self.shared.upload_old(book)
        self.say(f'已排入 {count} 座，在背景上傳中（進度在主視窗下方）' if count else '沒有需要補傳的橋')

    def export(self):
        self._keep()
        if not self.links:
            self.say('還沒有任何連線可以匯出', good=False)
            return
        folder = Path(getattr(self.win, 'keys_dir', None) or KEYS_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        target, _kind = QFileDialog.getSaveFileName(self, '匯出核對紀錄連線', str(folder / '核對紀錄連線設定.json'), '連線設定 (*.json)')
        if target:
            share.write_links(target, self.links)
            self.say(f'已匯出 {len(self.links)} 組連線：{target}\n檔案含金鑰，請只傳給團隊成員。')

    def load(self):
        source, _kind = QFileDialog.getOpenFileName(self, '匯入核對紀錄連線', '', '連線設定 (*.json)')
        if not source:
            return
        try:
            found = share.read_links(source)
        except share.ReviewShareError as error:
            self.say(f'⚠ {error}', good=False)
            return
        self._shown = ''                                       # 欄位內容不要蓋掉匯入的
        self.links.update(found)
        for name in found:
            if self.book.findText(name) < 0:
                self.book.addItem(name)
        first = self.win.list_book_name() if self.win.list_book_name() in found else next(iter(found))
        self.book.setCurrentText(first)
        self.show_book(first)
        self.say(f'已匯入 {len(found)} 組連線，按「儲存」後生效')
