"""資料下載頁「現場檢測資料(前期)」專用的選項：下橋路徑來源、僅列缺失、現場核對欄、示意圖（獨立元件）。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from ..core.errors import FILE_ERRORS
from ..core.prior_sheet import load_access_lookup_from_excel, load_access_lookup_from_google, lookup_access_for_scan
from ..core.prior_access import lookup_meta_for_scan
from .ui_constants import run_bg

CACHE_SECONDS = 300
FROM_LIST = '下橋路徑自動取自總表'
CHECKS = (('defects_only', '僅列有缺失的項目', '隱藏良好（D=1）與無法檢測（E=0）', False),
          ('check_col', '附「現場核對」欄', '每筆後面加「□維持 □異動」供現場手寫勾選', False),
          ('include_mark', '照片含示意圖', '網站每筆缺失的第一張多半是構件示意圖（標出位置），多跨橋現場對位用', True))


class PriorOptions(QWidget):
    """本身是「② 內容」裡的三個勾選；source_row 是放在橋梁清單下方的「導入前期總表讀取」。"""
    changed = Signal()

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win, self.lookup, self.picked = win, None, False       # picked：使用者自己導入的 Excel，優先於總表
        self.boxes, row = {}, QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        for key, text, tip, on in CHECKS:
            box = self.boxes[key] = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(on)
            box.clicked.connect(lambda _=False: self.changed.emit())
            row.addWidget(box)
        row.addStretch(1)
        self.source_row = QWidget()
        row = QHBoxLayout(self.source_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.excel_btn = QPushButton('導入前期總表讀取…')
        self.excel_btn.setToolTip('改用前期或其他橋梁總表 Excel 的下橋路徑與輔助設備，依二代系統ID、橋梁編號、橋梁名稱比對')
        self.excel_btn.clicked.connect(self.load_excel)
        self.cancel_btn = QPushButton('取消導入')
        self.cancel_btn.setToolTip('改回使用總表的下橋路徑')
        self.cancel_btn.clicked.connect(self.cancel_excel)
        self.status = QLabel(FROM_LIST)
        self.status.setWordWrap(True)
        row.addWidget(self.excel_btn)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.status, 1)
        self.cancel_btn.hide()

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
    def access(self, scan, basic, job):
        """下橋路徑與輔助設備：導入的 Excel → 選橋那份總表這座橋的那一列 → 目前總表比對。"""
        if self.picked:
            found = lookup_access_for_scan(self.lookup, scan, basic)
            if any(found):
                return found
        own = job.info.get('path', ''), job.info.get('aux', '')
        if any(own) or job.info.get('listed'):             # 總表那一列沒填：不拿別份總表的同名橋
            return own
        return lookup_access_for_scan(self.lookup, scan, basic) if self.lookup else ('', '')

    def access_of(self, job):
        """清單顯示用：還沒下載時用 ID、編號與橋名比對。"""
        scan, basic = job.scans.get('prior') or (
            {'header': {'橋梁名稱': job.name, '橋梁編號': job.code}, 'rows': [{'keys': {'inventory_id': job.inventory_id}}]}, {})
        found = self.access(scan, basic, job)
        return found if any(found) else ((job.local or {}).get('access_path') or '', (job.local or {}).get('access_aux') or '')

    def meta(self, scan, basic, job):
        found = lookup_meta_for_scan(self.lookup, scan, basic) if self.lookup else {}
        other = str(found.get('inventory_id') or '')
        return {} if other and job.inventory_id and other != job.inventory_id else found      # 同名的另一座橋

    def load_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, '導入前期總表（讀取下橋路徑）', '', 'Excel 檔 (*.xlsx *.xlsm)')
        if not path:
            return
        try:
            self.lookup = run_bg(load_access_lookup_from_excel, path)
        except PermissionError:
            QMessageBox.warning(self, '下橋路徑', '無法讀取檔案。若正在 Excel 中開啟，請先關閉再導入。')
            return
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '下橋路徑', f'無法讀取這個檔案：{error}')
            return
        self.picked = True
        self.cancel_btn.show()
        self.status.setText(f"✓ {self.lookup['source']}：{self.lookup['with_access']} 座有下橋路徑")
        self.changed.emit()

    def cancel_excel(self):
        self.lookup, self.picked = None, False
        self.cancel_btn.hide()
        self.status.setText(FROM_LIST)
        self.changed.emit()

    def prepare(self):
        """下載前帶入目前總表（道路等級、橋長等表頭資料也用得到）；讀不到只記錄，不擋下載。"""
        if self.picked:
            return
        try:
            self.lookup = self._current_lookup() or self.lookup
        except FILE_ERRORS as error:
            self.win.log(f'資料下載：沒有帶入總表的下橋路徑（{error}）')

    def _current_lookup(self):
        win = self.win
        if not (hasattr(win, 'list_is_google') and win.list_is_google()):
            path = win.list_path() if hasattr(win, 'list_path') else None
            return run_bg(load_access_lookup_from_excel, path) if path and Path(path).is_file() else None
        client = win.google_client()
        if client is None:
            return None
        cache = win.__dict__.setdefault('_prior_google_lookup_cache', {})
        saved = cache.get(client.url)
        if not saved or (datetime.now() - saved[0]).total_seconds() >= CACHE_SECONDS:
            saved = cache[client.url] = (datetime.now(), run_bg(load_access_lookup_from_google, client))
        return saved[1]
