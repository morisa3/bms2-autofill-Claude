"""作業中按「×」：安全停止後自動關閉程式，不必等停好再按一次（獨立元件，不是 Mixin）。"""
from PySide6.QtCore import QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

RETRY = 300        # 毫秒；作業剛結束時外層程式還在收尾，稍等再關


class IdleClose(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.waiting = False               # 使用者選了「停止後自動關閉」
        self._asking = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(RETRY)
        self._timer.timeout.connect(self._close)

    def ask(self):
        """作業中按「×」：第一次選擇是否停止並關閉；等待中再按，可強制停止寫入或取消關閉。"""
        if self._asking:
            return
        win = self.win
        writing = getattr(win.filler, 'running', False)
        role = QMessageBox.ButtonRole
        box = QMessageBox(QMessageBox.Icon.Question, '作業進行中', '', parent=win)
        if self.waiting:
            box.setText('正在等目前這一步停止，停好就會自動關閉程式。'
                        + ('\n\n網站一直沒有回應時可以強制停止：這一筆會記為「待確認」，下次請先到網站核對。' if writing else ''))
            stop = box.addButton('強制停止並關閉', role.DestructiveRole) if writing else None
            cancel = box.addButton('不要關閉程式', role.ActionRole)
            keep = box.addButton('繼續等待', role.RejectRole)
        else:
            where = f'正在把「{win.sending["bridge"]}」寫入網站' if win.sending else \
                '正在寫入網站' if writing else '目前有掃描、讀取或輸出作業進行中'
            box.setText(f'{where}。\n\n要停止並關閉程式嗎？'
                        + ('已送出的那一筆會先核對完才關閉。' if writing else '會等目前這一步完成後自動關閉。'))
            stop = box.addButton('停止後自動關閉', role.AcceptRole)
            cancel = None
            keep = box.addButton('繼續作業', role.RejectRole)
        box.setDefaultButton(keep if self.waiting else stop)
        box.setEscapeButton(keep)
        self._asking = True
        try:
            box.exec()
        finally:
            self._asking = False
        clicked = box.clickedButton()
        if cancel is not None and clicked is cancel:
            self.waiting = False
            self._timer.stop()
            win.log('已取消自動關閉（目前的作業仍會停止）')
        elif stop is not None and clicked is stop:
            self.waiting = True
            if win.busy:
                win.stop()
                win.statusBar().showMessage('停止中，停好後會自動關閉程式…')
        self.check()                       # 選擇期間作業已經結束：直接關閉

    def check(self):
        """作業結束時呼叫。"""
        if self.waiting and not self.win.busy:
            self._timer.start()

    def _close(self):
        if not self.waiting or self.win.busy:
            return                         # 又開始下一步：等它結束時再檢查
        # 還有對話框，或外層作業還在等待（巢狀事件迴圈）：現在關閉會讓它用到已釋放的頁面
        if self._asking or QApplication.activeModalWidget() is not None or QThread.currentThread().loopLevel() > 1:
            self._timer.start()
            return
        self.waiting = False
        self.win.close()
