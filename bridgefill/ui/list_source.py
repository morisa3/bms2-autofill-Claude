"""選橋視窗的「總表來源」下拉選單：列出已設定的 Google 試算表與本機 Excel 總表，直接切換（獨立元件，不是 Mixin）。

選好橋按確定後才改用這一份（commit）；取消或只供單次選橋（keep_list）時，不影響程式目前使用的總表。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from ..core.google_sync import GoogleSheetClient
from ..core.local_files import SHEETS_DIR


class ListSource:
    """目前選的總表：google 是否為 Google 試算表、name 顯示名稱、client／path 讀取對象。"""

    def __init__(self, win, google, client, path):
        self.win, self.google, self.client, self.path = win, google, client, Path(path) if path else None
        self.name = self._active_name() if google else self.path.name
        self.start = self.key()

    def _active_name(self):
        return self.win.google_active() if hasattr(self.win, 'google_active') else 'Google 試算表'

    def key(self):
        return ('google', self.name) if self.google else ('local', str(self.path))

    def options(self):
        """→ [(顯示文字, key)]：Google 連線、目前本機總表、templates\\sheets 內的 Excel。"""
        win, keys = self.win, []
        for name, profile in (win.google_profiles() if hasattr(win, 'google_profiles') else {}).items():
            if (profile.get('url') or '').strip():
                keys.append((f'☁ {name}（Google 試算表）', ('google', name)))
        paths = [p for p in (self.path, win.list_path() if hasattr(win, 'list_path') else None) if p]
        paths += sorted(SHEETS_DIR.glob('*.xlsx')) if SHEETS_DIR.is_dir() else []
        seen = set()
        for path in map(Path, paths):
            if path.name.startswith('~$') or not path.is_file() or path.resolve() in seen:
                continue
            seen.add(path.resolve())
            keys.append((f'📄 {path.name}（本機 Excel）', ('local', str(path))))
        if self.key() not in [k for _t, k in keys]:
            keys.insert(0, (self.name, self.key()))
        return keys

    def use(self, key):
        kind, value = key
        if kind == 'google':
            profile = self.win.google_profiles()[value]
            self.google, self.name = True, value
            self.client = GoogleSheetClient(profile['url'].strip(), (profile.get('token') or '').strip())
        else:
            self.google, self.path, self.client = False, Path(value), None
            self.name = self.path.name

    def fill(self, box: QComboBox):
        box.blockSignals(True)
        box.clear()
        for row, (text, key) in enumerate(self.options()):
            box.addItem(text, key)
            box.setItemData(row, text, Qt.ItemDataRole.ToolTipRole)
            if key == self.key():
                box.setCurrentIndex(row)
        box.blockSignals(False)
        box.setToolTip(box.currentText())

    def commit(self):
        """選橋完成：程式改用這一份總表（與原本相同時不動）。"""
        if self.key() == self.start:
            return
        if self.google:
            self.win.use_google_profile(self.name)
            self.win.remember_setting('list_mode', 'google')
        else:
            self.win.remember_setting('list_path', str(self.path))
            self.win.remember_setting('list_mode', 'local')
        self.win.refresh_list_status()
