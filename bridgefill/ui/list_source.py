"""「總表來源」列：列出已設定的 Google 試算表與本機 Excel 總表，直接切換（獨立元件，不是 Mixin）。

選橋視窗（模式 A、B、資料下載）與排程掃描的模式 C、D 共用。選好橋按確定後才改用這一份（commit）；取消或只供單次選橋（keep_list）時，不影響程式目前使用的總表。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from ..core.errors import FILE_ERRORS
from ..core.google_sync import GoogleSheetClient
from ..core.local_files import APP_DIR, SHEETS_DIR

EXEMPT_KEY = 'skip_exempt'


class ListSource:
    """目前選的總表：google 是否為 Google 試算表、name 顯示名稱、client／path 讀取對象。"""

    def __init__(self, win, google, client, path):
        self.win, self.google, self.client, self.path = win, google, client, Path(path) if path else None
        self.name = self._active_name() if google else self.path.name if self.path else ''
        self.start = self.key()

    @classmethod
    def current(cls, win):
        """程式目前使用的總表。"""
        google = getattr(win, 'list_mode_google', None) is not None and win.list_mode_google.isChecked()
        return cls(win, google, win.google_client() if google else None, None if google else win.list_path())

    def ready(self) -> bool:
        return self.client is not None if self.google else bool(self.path and self.path.is_file())

    def book(self) -> str:
        """存放資料夾的「總表」層名稱（與主視窗 list_book_name 相同的取法）。"""
        return self.name if self.google else self.path.stem if self.path else ''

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
            keys.insert(0, (self.name or '（尚未設定總表）', self.key()))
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
        self.start = self.key()


class SourceBar(QWidget):
    """總表來源下拉、重新整理與其他 Excel。讀到新的一份時送出 loaded(目錄, 是否換了總表)；讀不到就維持原本那一份。"""
    loaded = Signal(object, bool)

    def __init__(self, source: ListSource, refresh_text='🔄 重新整理', always_refresh=False):
        super().__init__()
        self.source, self.refresh_text, self.always_refresh = source, refresh_text, always_refresh
        self.box = QComboBox()
        self.box.setAccessibleName('總表來源')
        self.box.setMinimumContentsLength(20)
        self.box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.refresh_btn = QPushButton(refresh_text)
        self.refresh_btn.setToolTip('重新讀取總表的最新進度與清單（不使用快取）')
        other = QPushButton('其他 Excel…')
        other.setToolTip('選擇清單以外的本機 Excel 橋梁總表')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(QLabel('<b>總表來源</b>'))
        row.addWidget(self.box, 1)
        row.addWidget(self.refresh_btn)
        row.addWidget(other)
        self.box.activated.connect(lambda index: self.change(self.box.itemData(index)))
        self.refresh_btn.clicked.connect(lambda: self.reload())
        other.clicked.connect(self._browse)
        self.show_source()

    def show_source(self):
        self.source.fill(self.box)
        self.refresh_btn.setVisible(self.always_refresh or self.source.google)

    def read(self, force=False) -> dict:
        return self.source.win._read_bridge_catalog(self.source.google, self.source.client, self.source.path, force_refresh=force,
                                                    parent=self.window())

    def _try_read(self, force) -> tuple[dict, str]:
        """（目錄, 讀不到的原因）"""
        if not self.source.ready():
            return {}, '還沒有可讀取的總表，請從「總表來源」選一份，或到「工作進度」設定。'
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText('讀取中…')
        try:
            return self.read(force), ''
        except PermissionError:
            return {}, '該檔案正在 Excel 中開啟，請先關閉 Excel 後再試。'
        except FILE_ERRORS as error:
            return {}, f'無法讀取：{error}'
        finally:
            self.refresh_btn.setText(self.refresh_text)
            self.refresh_btn.setEnabled(True)

    def reload(self):
        catalog, problem = self._try_read(True)
        if problem:
            QMessageBox.warning(self.window(), '讀取總表', problem)
            return
        self.loaded.emit(catalog, False)

    def change(self, key):
        key, before = tuple(key), self.source.key()            # Qt 的下拉資料會把 tuple 轉成 list
        if key == before:
            return
        kept = self.source.google, self.source.name, self.source.client, self.source.path
        self.source.use(key)
        catalog, problem = self._try_read(False)
        if not problem and not catalog.get('bridges'):
            problem = '這份總表沒有讀到橋梁（工作表需有「橋梁名稱」欄）。'
        if problem:
            self.source.google, self.source.name, self.source.client, self.source.path = kept
            self.show_source()
            QMessageBox.warning(self.window(), '切換總表', problem + '\n\n已維持原本的總表。')
            return
        self.show_source()
        self.loaded.emit(catalog, True)

    def _browse(self):
        start = str(self.source.path.parent if self.source.path else APP_DIR)
        chosen, _ = QFileDialog.getOpenFileName(self.window(), '選擇橋梁總表 Excel', start, 'Excel 檔 (*.xlsx)')
        if chosen:
            self.change(('local', str(Path(chosen))))


def exempt_check(win, remember=True) -> QCheckBox:
    """「排除異動橋梁」勾選項；remember：記住上次的選擇（預設勾選），各模式共用。"""
    check = QCheckBox('排除異動橋梁')
    check.setToolTip('隱藏總表標示已拆除、已改建、重複建檔、移交、已損毀、解除管養、免檢，或橋名加刪除線的橋')
    saved = win.layout_ratios() if hasattr(win, 'layout_ratios') else {}
    check.setChecked(remember and bool(saved.get(EXEMPT_KEY, True)))
    if remember:
        check.toggled.connect(lambda on: win.remember_setting(EXEMPT_KEY, bool(on)))
    return check
