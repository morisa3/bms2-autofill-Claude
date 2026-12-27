"""上方「切換帳號」：選帳號後自動登出、開登入頁並填好帳號密碼；驗證與「確定登入」仍由使用者操作（獨立元件，不是 Mixin）。"""
import json

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton

from ..core.county import county_in
from ..site.session import LOGIN_URL, LOGOUT_URL
from . import credentials

LOGIN_PATH = '/public/public/login'


class AccountSwitch(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.target = ''                        # 正在切換到哪個標籤；登入頁填好後清空
        self._sent_to_login = False
        self.menu = QMenu('切換登入帳號', window)
        self.menu.aboutToShow.connect(self.fill_menu)
        self.button = QPushButton('切換帳號')
        self.button.setToolTip('選擇帳號：自動登出目前帳號、開登入頁並填好帳號密碼；也可以只登出')
        self.button.setStyleSheet('QPushButton { padding-left: 6px; padding-right: 6px; }')     # 有下拉箭頭：收窄邊距，工具列不變寬
        self.button.setMenu(self.menu)

    def at_login_page(self):
        return LOGIN_PATH in self.win.view.url().toString()

    def fill_menu(self):
        self.menu.clear()
        found, chosen = credentials.accounts(), credentials.default_label()
        if not found:
            self.menu.addAction('（尚未記住帳號，請先按下方「記住帳號密碼…」新增）').setEnabled(False)
        for name, account in found:
            text = name if name == account else f'{name}（{account}）'
            self.menu.addAction(text + ('　★上次使用' if name == chosen else ''), lambda n=name: self.switch(n))
        self.menu.addSeparator()
        self.menu.addAction('記住帳號密碼…', self.win.login_dialog)
        self.menu.addAction('只登出網站', self.win.logout_site)

    def switch(self, label):
        """換成這個帳號；已經在登入頁時直接填入。回傳有沒有開始切換。"""
        win = self.win
        if win.busy:
            QMessageBox.information(win, '切換帳號', '目前有作業進行中（掃描、送出或寫入），請等完成或按停止後再切換。')
            return False
        if not self.at_login_page():
            if not win.unsent.allow('切換帳號'):
                return False
            if win.watching() and QMessageBox.question(
                    win, '切換帳號', '監看排程正在進行，切換帳號後會暫停；剩下的橋保留在「排程掃描」。\n\n要切換嗎？'
            ) != QMessageBox.StandardButton.Yes:
                return False
        credentials.set_default(label)
        self.target, self._sent_to_login = label, False
        win.show_site(True)
        if self.at_login_page():
            self.page_loaded()
            return True
        win.pause_watch()
        win.log(f'切換帳號：登出目前帳號，準備改用「{label}」')
        win.view.open(LOGOUT_URL)
        return True

    def page_loaded(self, _ok=True):
        """左側網站開到登入頁時填入帳號密碼（不勾驗證、不按登入）；切換帳號時會覆蓋網頁上已填的值。"""
        if not self.at_login_page():
            if self.target and not _ok:
                return                                         # 原本的頁面被登出中斷：等登出頁載入完成
            if self.target and not self._sent_to_login:       # 登出後停在別的頁：帶到登入頁（只帶一次）
                self._sent_to_login = True
                self.win.view.open(LOGIN_URL)
            else:
                self.target = ''
            return
        target, self.target = self.target, ''
        saved = credentials.load()
        if not saved:
            return
        self.win.view.page().runJavaScript(credentials.LOGIN_FILL_JS % (
            json.dumps(saved[0]), json.dumps(saved[1]), 'true' if target else 'false'))
        if not target:
            return
        self.win.log(f'登入頁已填入帳號（標籤 {target}），請勾選驗證後按「確定登入」')
        self.win.statusBar().showMessage(f'已填入「{target}」的帳號密碼，請在左側勾選驗證後按「確定登入」', 15000)
        self.win.own_photo_viewer.show_county(county_in(target) or self.win.own_photo_viewer.county())
