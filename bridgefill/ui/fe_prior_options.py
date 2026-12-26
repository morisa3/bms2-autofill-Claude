"""資料下載頁「現場檢測資料(前期)」專用的選項：下橋路徑來源、僅列缺失、現場核對欄、示意圖（獨立元件）。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ..core.errors import FILE_ERRORS
from ..core.prior_sheet import load_access_lookup_from_excel, load_access_lookup_from_google, lookup_access_for_scan
from ..core.prior_access import lookup_meta_for_scan
from .ui_constants import run_bg

CACHE_SECONDS = 300
NO_LOOKUP = '下載時自動從目前總表帶入'
CHECKS = (('defects_only', '僅列有缺失的項目', '隱藏良好（D=1）與無法檢測（E=0）', False),
          ('check_col', '附「現場核對」欄', '每筆後面加「□維持 □異動」供現場手寫勾選', False),
          ('include_mark', '照片含示意圖', '網站每筆缺失的第一張多半是構件示意圖（標出位置），多跨橋現場對位用', True))


class PriorOptions(QWidget):
    changed = Signal()

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win, self.lookup, self._picked = win, None, False      # _picked：使用者自己匯入的 Excel，不被自動帶入取代
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel('下橋路徑'))
        self.current_btn = QPushButton('重新讀取總表')
        self.current_btn.setToolTip('重新讀取目前總表（Google 試算表或本機 Excel）的下橋路徑與輔助設備')
        self.current_btn.clicked.connect(lambda: self.load_current(silent=False))
        self.excel_btn = QPushButton('改用其他 Excel…')
        self.excel_btn.setToolTip('匯入前期或其他橋梁總表 Excel，依二代系統ID、橋梁編號、橋梁名稱匹配下橋路徑與輔助設備')
        self.excel_btn.clicked.connect(self.load_excel)
        row.addWidget(self.current_btn)
        row.addWidget(self.excel_btn)
        self.status = QLabel(NO_LOOKUP)
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.boxes, row = {}, QHBoxLayout()
        for key, text, tip, on in CHECKS:
            box = self.boxes[key] = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(on)
            box.clicked.connect(lambda _=False: self.changed.emit())
            row.addWidget(box)
        row.addStretch(1)
        lay.addLayout(row)

    # ---- 設定 ----
    def value(self, key) -> bool:
        return self.boxes[key].isChecked()

    def values(self) -> dict:
        return {key: box.isChecked() for key, box in self.boxes.items()}

    def restore(self, saved):
        for key, box in self.boxes.items():
            if isinstance(saved, dict) and isinstance(saved.get(key), bool):
                box.setChecked(saved[key])

    # ---- 下橋路徑 ----
    def access(self, scan, basic):
        return lookup_access_for_scan(self.lookup, scan, basic) if self.lookup else ('', '')

    def meta(self, scan, basic):
        return lookup_meta_for_scan(self.lookup, scan, basic) if self.lookup else {}

    def _use(self, lookup):
        self.lookup = lookup
        self.status.setText(f"✓ {lookup['source']}：{lookup['with_access']} 座有下橋路徑")

    def load_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, '匯入前期總表（匹配下橋路徑）', '', 'Excel 檔 (*.xlsx *.xlsm)')
        if not path:
            return
        try:
            self._use(run_bg(load_access_lookup_from_excel, path))
            self._picked = True
        except PermissionError:
            QMessageBox.warning(self, '下橋路徑', '無法讀取檔案。若正在 Excel 中開啟，請先關閉再匯入。')
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '下橋路徑', f'無法讀取這個檔案：{error}')

    def prepare(self):
        """下載前自動帶入目前總表；已匯入其他 Excel 時沿用。讀不到只記錄，不擋下載。"""
        if not self._picked:
            self.load_current(silent=True)

    def load_current(self, silent=False):
        win, lookup, problem = self.win, None, ''
        try:
            if hasattr(win, 'list_is_google') and win.list_is_google():
                client = win.google_client()
                if client is None:
                    problem = '尚未設定 Google 試算表連線，請到「其他功能 → ⚙ 設定 → 同步設定」設定。'
                else:
                    cache = win.__dict__.setdefault('_prior_google_lookup_cache', {})
                    saved = cache.get(client.url)
                    if silent and saved and (datetime.now() - saved[0]).total_seconds() < CACHE_SECONDS:
                        lookup = saved[1]
                    else:
                        self.status.setText('正在讀取總表的下橋路徑…')
                        lookup = run_bg(load_access_lookup_from_google, client)
                        cache[client.url] = (datetime.now(), lookup)
            else:
                path = win.list_path() if hasattr(win, 'list_path') else None
                if path and Path(path).is_file():
                    lookup = run_bg(load_access_lookup_from_excel, path)
                else:
                    problem = '還沒有選擇總表，請按「改用其他 Excel…」選檔。'
        except FILE_ERRORS as error:
            problem = f'讀不到總表：{error}'
        if lookup is not None:
            self._picked = False
            self._use(lookup)
            return
        self.status.setText('沒有帶入總表的下橋路徑' if self.lookup is None else self.status.text())
        if silent:
            win.log(f'資料下載：沒有帶入總表的下橋路徑（{problem}）')
        else:
            QMessageBox.information(self, '下橋路徑', problem)
