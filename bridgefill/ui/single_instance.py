"""同一個資料夾只開一個程式：兩個程式同時使用 user_data 會弄壞登入資料、互相覆蓋設定與核對檔。

第二次開啟時叫出原本的視窗並結束自己；程式當掉留下的鎖定檔會自動清除（Qt 依行程是否還在判斷）。
"""
import hashlib
import sys
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CLOSING_WAIT = 8000        # 上一個程式正在關閉：最多等幾毫秒


class SingleInstance(QObject):
    activated = Signal()   # 有人又開了一次：請把視窗叫到最前面

    def __init__(self, folder, parent=None):
        super().__init__(parent)
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.name = 'bridgefill-' + hashlib.sha1(str(folder.resolve()).lower().encode('utf-8')).hexdigest()[:16]
        self.lock = QLockFile(str(folder / 'bridgefill.lock'))
        self.lock.setStaleLockTime(0)              # 不以時間判斷過期（程式會開一整天）
        self.server = None

    def acquire(self, wait=CLOSING_WAIT):
        """'ok'：可以啟動；'shown'：已叫出原本的視窗；'stuck'：原本的程式沒有回應。"""
        if not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockError.LockFailedError:
                return 'ok'                        # 資料夾不能寫入等：無法上鎖，不擋使用者
            if self._show_other():
                return 'shown'
            if not self.lock.tryLock(wait):
                return 'stuck'
        QLocalServer.removeServer(self.name)       # 已取得鎖定，殘留的一定是當掉的舊程式
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._asked)
        self.server.listen(self.name)
        return 'ok'

    def _show_other(self):
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(1000):
            return False
        if sys.platform == 'win32':                # Windows 預設不准背景程式搶到最前面：先授權給原本的程式
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        socket.write(b'show')
        socket.flush()
        answered = socket.bytesAvailable() > 0 or socket.waitForReadyRead(3000)
        socket.disconnectFromServer()
        return answered                            # 沒有回答：原本的程式卡住或正在關閉

    def _asked(self):
        while self.server is not None and self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.disconnected.connect(socket.deleteLater)
            socket.write(b'ok')
            socket.flush()
            self.activated.emit()

    def stop_listening(self):
        """視窗已關閉：不再回應。鎖定留到行程結束，瀏覽器資料寫完前不讓下一個程式啟動。"""
        if self.server is not None:
            self.server.close()
            self.server = None


def raise_window(window):
    if window.isMinimized():
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()
