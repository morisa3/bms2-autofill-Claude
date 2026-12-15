"""📷 拍攝照片檢核檢視器：多個捷徑根資料夾 → 資料夾樹＋縮圖＋大圖預覽（可分離到副螢幕）。

用途：檢核委外橋梁時，開啟委外廠商的掃描檔／拍攝照片，確認淨高與其他資料是否更改。
僅供檢視：不複製、不改名、不刪除、不修改任何檔案；讀取（列目錄、產生縮圖）都在背景執行緒，網路磁碟慢也不卡畫面。
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget,
    QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core import own_photos
from ..core.errors import FILE_ERRORS
from . import theme

THUMB = 148
CACHE_LIMIT = 800
PATH_ROLE = Qt.ItemDataRole.UserRole
LOADED_ROLE = Qt.ItemDataRole.UserRole + 1
ROOT_ROLE = Qt.ItemDataRole.UserRole + 2


class _Signals(QObject):
    listed = Signal(int, str, list, int)       # 世代、資料夾、[圖片路徑]、子資料夾數
    thumb = Signal(int, str, QImage)           # 世代、圖片路徑、縮圖
    preview = Signal(int, str, QImage, str)    # 世代、圖片路徑、影像、錯誤訊息


class _ListWorker(QRunnable):
    def __init__(self, signals, gen, folder):
        super().__init__()
        self.signals, self.gen, self.folder = signals, gen, folder

    def run(self):
        try:
            files = [str(p) for p in own_photos.list_images(self.folder)]
            subs = 0 if files else len(own_photos.subfolders(self.folder))
        except FILE_ERRORS:                                # 背景執行緒不能讓例外漏出
            files, subs = [], 0
        self.signals.listed.emit(self.gen, str(self.folder), files, subs)


def _read(path, size=None) -> tuple[QImage, str]:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)                          # 依 EXIF 方向轉正（手機直拍照片）
    if size:
        full = reader.size()
        if full.isValid() and (full.width() > size or full.height() > size):
            reader.setScaledSize(full.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return image, ('' if not image.isNull() else (reader.errorString() or '無法讀取'))


class _ThumbWorker(QRunnable):
    def __init__(self, signals, gen, path):
        super().__init__()
        self.signals, self.gen, self.path = signals, gen, path

    def run(self):
        try:
            image, _err = _read(self.path, THUMB)
        except FILE_ERRORS:
            image = QImage()
        self.signals.thumb.emit(self.gen, self.path, image)


class _PreviewWorker(QRunnable):
    def __init__(self, signals, gen, path):
        super().__init__()
        self.signals, self.gen, self.path = signals, gen, path

    def run(self):
        try:
            image, err = _read(self.path, 6000)
        except FILE_ERRORS as error:
            image, err = QImage(), str(error)
        self.signals.preview.emit(self.gen, self.path, image, err)


def period_tag(period):
    return f'【{period}】' if period else '【不分期】'


MAX_PINNED = 12                 # 最多釘選幾個本橋資料夾


class RootsDialog(QDialog):
    """管理捷徑根資料夾（可多個）：新增、移除、上下移動、標記本期／前期。只記錄路徑，不動資料夾內容。"""

    def __init__(self, roots, parent=None, periods=None):
        super().__init__(parent)
        self.setWindowTitle('拍攝照片檢核：照片資料夾關聯')
        self.resize(640, 360)
        lay = QVBoxLayout(self)
        tip = QLabel('加入存放委外掃描檔／拍攝照片的資料夾（可多個，例如各鄉鎮或各委外廠商的照片資料夾關聯）。'
                     '可把資料夾標為「本期」或「前期」：定位本橋時兩期的本橋資料夾都會釘在左側最上方，點一下切換。'
                     '程式只讀取，不會修改或刪除裡面的檔案。')
        tip.setWordWrap(True)
        lay.addWidget(tip)
        self.listing = QListWidget()
        periods = own_photos.clean_periods(periods, roots)
        for r in own_photos.clean_roots(roots):
            self._append(r, periods.get(r, ''))
        lay.addWidget(self.listing, 1)
        row = QHBoxLayout()
        for text, slot in (('＋ 新增資料夾…', self._add), ('移除選取', self._remove), ('上移', lambda: self._move(-1)),
                           ('下移', lambda: self._move(1)), ('設為本期', lambda: self._mark('本期')),
                           ('設為前期', lambda: self._mark('前期')), ('不分期', lambda: self._mark(''))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def _append(self, root, period=''):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, root)
        self._set_period(item, period)
        self.listing.addItem(item)
        return item

    @staticmethod
    def _set_period(item, period):
        item.setData(Qt.ItemDataRole.UserRole + 1, period)
        item.setText(f'{period_tag(period)} {item.data(Qt.ItemDataRole.UserRole)}')

    def _mark(self, period):
        item = self.listing.currentItem()
        if item is not None:
            self._set_period(item, period)

    def roots(self) -> list[str]:
        return own_photos.clean_roots(self.listing.item(i).data(Qt.ItemDataRole.UserRole)
                                      for i in range(self.listing.count()))

    def periods(self) -> dict:
        items = (self.listing.item(i) for i in range(self.listing.count()))
        return own_photos.clean_periods({it.data(Qt.ItemDataRole.UserRole): it.data(Qt.ItemDataRole.UserRole + 1)
                                         for it in items})

    def _add(self):
        start = self.listing.currentItem().data(Qt.ItemDataRole.UserRole) if self.listing.currentItem() else ''
        folder = QFileDialog.getExistingDirectory(self, '選擇照片資料夾關聯', start)
        if folder and str(Path(folder)) not in self.roots():
            self.listing.setCurrentItem(self._append(str(Path(folder))))

    def _remove(self):
        row = self.listing.currentRow()
        if row >= 0:
            self.listing.takeItem(row)

    def _move(self, step):
        row = self.listing.currentRow()
        to = row + step
        if row < 0 or not (0 <= to < self.listing.count()):
            return
        item = self.listing.takeItem(row)
        self.listing.insertItem(to, item)
        self.listing.setCurrentRow(to)


class _Preview(QScrollArea):
    """大圖預覽：適合視窗／實際大小、滾輪＋Ctrl 縮放，雙擊切換專注模式。"""

    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = QLabel('選擇左側資料夾後，點縮圖即可在此檢視大圖')
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet('color:#64748b;')
        self.setWidget(self.label)
        self.image = QImage()
        self.zoom = 0.0                                   # 0＝適合視窗

    def show_message(self, text):
        self.image = QImage()
        self.label.setPixmap(QPixmap())
        self.label.setText(text)
        self.label.adjustSize()

    def set_image(self, image: QImage):
        self.image = image
        self.zoom = 0.0
        self.render()

    def set_zoom(self, zoom):
        self.zoom = max(0.0, min(8.0, float(zoom)))
        self.render()

    def effective_zoom(self) -> float:
        if self.image.isNull():
            return 1.0
        if self.zoom:
            return self.zoom
        vp = self.viewport().size()
        return max(0.02, min(vp.width() / max(1, self.image.width()), vp.height() / max(1, self.image.height()), 1.0))

    def render(self):
        if self.image.isNull():
            return
        z = self.effective_zoom()
        size = QSize(max(1, int(self.image.width() * z)), max(1, int(self.image.height() * z)))
        pix = QPixmap.fromImage(self.image).scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation)
        self.label.setText('')
        self.label.setPixmap(pix)
        self.label.resize(pix.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.zoom:
            self.render()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and not self.image.isNull():
            step = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
            self.set_zoom(self.effective_zoom() * step)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit()
        event.accept()


class OwnPhotoViewer(QWidget):
    """拍攝照片檢核瀏覽器本體（可放在主視窗分頁，也可整個搬到副螢幕的獨立視窗）。"""

    roots_changed = Signal(list, dict)        # (根資料夾, {根資料夾: 本期／前期})
    detach_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._roots: list[str] = []
        self._periods: dict = {}
        self._bridge = {'name': '', 'code': '', 'inventory': ''}
        self._located_for = None                          # 已自動定位過的橋（同一座橋不重複詢問）
        self._gen = 0
        self._preview_gen = 0
        self._folder = ''
        self._files: list[str] = []
        self._items: dict[str, QListWidgetItem] = {}
        self._cache: OrderedDict[str, QIcon] = OrderedDict()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(4)
        self._signals = _Signals(self)
        self._signals.listed.connect(self._on_listed)
        self._signals.thumb.connect(self._on_thumb)
        self._signals.preview.connect(self._on_preview)
        self._focus = False
        self._build()

    # ── 版面 ──
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)
        root.setSpacing(6)

        bar = QFrame()
        bar.setObjectName('BasicBar')
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 6, 10, 6)
        bl.setSpacing(8)
        self.bridge_label = QLabel('<b>📷 拍攝照片檢核</b>（委外掃描檔檢視，僅供檢視不修改檔案）')
        self.bridge_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.bridge_label, 1)
        self.roots_btn = QPushButton('📁 照片資料夾關聯（0）…')
        self.roots_btn.setToolTip('設定存放委外掃描檔／拍攝照片的資料夾，可加入多個')
        self.roots_btn.clicked.connect(self.edit_roots)
        self.locate_btn = QPushButton('🔎 定位本橋')
        self.locate_btn.setToolTip('依本橋橋名、橋梁編號、二代系統ID，在所有照片資料夾關聯內找本橋的資料夾')
        self.locate_btn.clicked.connect(lambda: self.locate_bridge(interactive=True))
        self.explorer_btn = QPushButton('📂 檔案總管')
        self.explorer_btn.setToolTip('在 Windows 檔案總管開啟目前資料夾')
        self.explorer_btn.clicked.connect(self.open_in_explorer)
        self.detach_btn = QPushButton('⇱ 分離到副螢幕')
        self.detach_btn.setCheckable(True)
        self.detach_btn.setToolTip('把照片檢視器移到另一個螢幕獨立顯示（關閉該視窗或再按一次即收回）')
        self.detach_btn.toggled.connect(self.detach_toggled.emit)
        for b in (self.roots_btn, self.locate_btn, self.explorer_btn, self.detach_btn):
            bl.addWidget(b)
        root.addWidget(bar)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(180)
        self.tree.itemExpanded.connect(self._on_expand)
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._on_folder(cur))

        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumbs.setIconSize(QSize(THUMB, THUMB))
        self.thumbs.setGridSize(QSize(THUMB + 16, THUMB + 34))
        self.thumbs.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumbs.setMovement(QListWidget.Movement.Static)
        self.thumbs.setWordWrap(True)
        self.thumbs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.thumbs.setMinimumWidth(THUMB + 40)
        self.thumbs.currentRowChanged.connect(self._on_pick)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.prev_btn = QToolButton()
        self.prev_btn.setText('◀')
        self.prev_btn.setToolTip('上一張（←）')
        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn = QToolButton()
        self.next_btn.setText('▶')
        self.next_btn.setToolTip('下一張（→）')
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.fit_btn = QToolButton()
        self.fit_btn.setText('適合視窗')
        self.fit_btn.clicked.connect(lambda: self.preview.set_zoom(0))
        self.actual_btn = QToolButton()
        self.actual_btn.setText('100%')
        self.actual_btn.clicked.connect(lambda: self.preview.set_zoom(1))
        self.zoom_in_btn = QToolButton()
        self.zoom_in_btn.setText('＋')
        self.zoom_in_btn.setToolTip('放大（Ctrl＋滾輪）')
        self.zoom_in_btn.clicked.connect(lambda: self.preview.set_zoom(self.preview.effective_zoom() * 1.25))
        self.zoom_out_btn = QToolButton()
        self.zoom_out_btn.setText('－')
        self.zoom_out_btn.clicked.connect(lambda: self.preview.set_zoom(self.preview.effective_zoom() / 1.25))
        self.focus_btn = QToolButton()
        self.focus_btn.setText('⛶ 專注')
        self.focus_btn.setCheckable(True)
        self.focus_btn.setToolTip('隱藏資料夾與縮圖，只看大圖（雙擊大圖也可切換）')
        self.focus_btn.toggled.connect(self.set_focus_mode)
        self.info_label = QLabel('')
        self.info_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        self.info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for w in (self.prev_btn, self.next_btn, self.fit_btn, self.actual_btn, self.zoom_in_btn, self.zoom_out_btn,
                  self.focus_btn):
            tools.addWidget(w)
        tools.addWidget(self.info_label, 1)
        rl.addLayout(tools)
        self.preview = _Preview()
        self.preview.double_clicked.connect(lambda: self.focus_btn.toggle())
        rl.addWidget(self.preview, 1)

        self.split.addWidget(self.tree)
        self.split.addWidget(self.thumbs)
        self.split.addWidget(right)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 3)
        self.split.setSizes([240, 360, 900])
        root.addWidget(self.split, 1)

        for key, step in ((Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1), (Qt.Key.Key_PageUp, -1), (Qt.Key.Key_PageDown, 1)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(lambda s=step: self.step(s))
        self._refresh_buttons()

    # ── 根資料夾 ──
    def roots(self) -> list[str]:
        return list(self._roots)

    def periods(self) -> dict:
        return dict(self._periods)

    def set_roots(self, roots, *, periods=None, emit=False):
        self._roots = own_photos.clean_roots(roots)
        self._periods = own_photos.clean_periods(self._periods if periods is None else periods, self._roots)
        self.roots_btn.setText(f'📁 照片資料夾關聯（{len(self._roots)}）…')
        self._rebuild_tree()
        if emit:
            self.roots_changed.emit(self.roots(), self.periods())

    def edit_roots(self):
        dlg = RootsDialog(self._roots, self, self._periods)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_roots(dlg.roots(), periods=dlg.periods(), emit=True)
            self._located_for = None
            if self._bridge_known():
                self.locate_bridge(interactive=False)

    def _rebuild_tree(self, pinned=()):
        """pinned：本橋資料夾（Match 清單，本期 → 前期 → 不分期），釘在最上方。"""
        self.tree.blockSignals(True)
        self.tree.clear()
        period_counts = {}
        for m in pinned or ():
            period_counts[m.period] = period_counts.get(m.period, 0) + 1
        for m in pinned or ():
            rname = Path(m.root).name or m.root
            display = f'{rname} › {m.trail}' if period_counts.get(m.period, 0) > 1 and rname else m.trail
            item = self._folder_item(f"📌 {m.period or '本橋'}：{display}", m.entry.path)
            item.setToolTip(0, f'{period_tag(m.period)} {m.root} › {m.trail}\n{m.entry.path}')
            if m.period == '前期':
                item.setForeground(0, QBrush(QColor('#b45309')))
            elif m.period == '本期':
                item.setForeground(0, QBrush(QColor('#0369a1')))
            self.tree.addTopLevelItem(item)
        for r in self._roots:
            base = own_photos.resolve(r)
            tag = f'{period_tag(self._periods[r])} ' if r in self._periods else ''
            item = self._folder_item(f'📁 {tag}{Path(r).name or r}', base or Path(r), root=True)
            item.setToolTip(0, r if base else f'{r}\n（找不到這個資料夾：可能是網路磁碟未連線）')
            if base is None:
                item.setForeground(0, QBrush(QColor('#94a3b8')))
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        if not self._roots and not pinned:
            self._clear_thumbs()
            self.preview.show_message('尚未設定照片資料夾關聯：按右上角「📁 照片資料夾關聯…」加入（可多個）')

    def _folder_item(self, text, path, root=False) -> QTreeWidgetItem:
        item = QTreeWidgetItem([text])
        item.setData(0, PATH_ROLE, str(path))
        item.setData(0, LOADED_ROLE, False)
        item.setData(0, ROOT_ROLE, root)
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _on_expand(self, item):
        if item.data(0, LOADED_ROLE):
            return
        item.setData(0, LOADED_ROLE, True)
        subs = own_photos.subfolders(item.data(0, PATH_ROLE))
        for e in subs:
            child = self._folder_item(('🔗 ' if e.via_link else '') + e.name, e.path)
            child.setToolTip(0, str(e.path))
            item.addChild(child)
        if not subs:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    # ── 本橋定位 ──
    def _bridge_known(self) -> bool:
        return any(self._bridge.values())

    def set_bridge(self, name='', code='', inventory=''):
        self._bridge = {'name': str(name or '').strip(), 'code': str(code or '').strip(),
                        'inventory': str(inventory or '').strip()}
        parts = [p for p in (self._bridge['name'], self._bridge['code'] and f"編號 {self._bridge['code']}",
                             self._bridge['inventory'] and f"ID {self._bridge['inventory']}") if p]
        self.bridge_label.setText('<b>📷 拍攝照片檢核</b>　' + ('本橋：' + '・'.join(parts) if parts else '（尚未開啟橋梁）')
                                  + '　<span style="color:#64748b;">僅供檢視，不修改檔案</span>')
        self._refresh_buttons()

    def bridge_key(self):
        return tuple(self._bridge.values())

    def auto_locate(self):
        """切到本分頁時：同一座橋只自動定位一次。"""
        if self._bridge_known() and self._located_for != self.bridge_key():
            self.locate_bridge(interactive=False)

    def locate_bridge(self, *, interactive=True):
        """在所有根資料夾內找本橋資料夾：找到的全部釘在左側最上方（本期 → 前期 → 不分期）並開啟第一個；找不到 → 停在根資料夾並說明。"""
        if not self._roots:
            if interactive:
                self.edit_roots()
            return None
        if not self._bridge_known():
            if interactive:
                QMessageBox.information(self, '拍攝照片檢核', '尚未開啟橋梁：請先掃描或開啟一座橋梁，再按「定位本橋」。')
            return None
        self._located_for = self.bridge_key()
        matches = own_photos.find_bridge_folders(self._roots, periods=self._periods, **self._bridge)
        if not matches:
            self._rebuild_tree()
            self.preview.show_message(f'在 {len(self._roots)} 個照片資料夾關聯內找不到「{self._bridge["name"] or self._bridge["code"]}」的資料夾，'
                                      '請在左側資料夾樹手動選擇。')
            return None
        self.open_match(matches[:MAX_PINNED])
        return matches[0]

    def open_match(self, matches, index=0):
        """所有本橋資料夾釘在最上方（本期 → 前期 → 不分期），開啟第 index 個（預設本期）。"""
        matches = list(matches) if isinstance(matches, (list, tuple)) else [matches]
        self._rebuild_tree(pinned=matches)
        top = self.tree.topLevelItem(index)
        self.tree.setCurrentItem(top)
        top.setExpanded(True)

    # ── 資料夾 → 縮圖 ──
    def current_folder(self) -> str:
        return self._folder

    def _on_folder(self, item):
        if item is None:
            return
        self.open_folder(item.data(0, PATH_ROLE))

    def open_folder(self, folder):
        self._gen += 1
        self._pool.clear()                                # 丟掉上一個資料夾尚未開始的縮圖工作
        self._folder = str(folder or '')
        self._clear_thumbs()
        self.preview.show_message('讀取中…')
        self._pool.start(_ListWorker(self._signals, self._gen, self._folder))
        self._refresh_buttons()

    def _clear_thumbs(self):
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        self.thumbs.blockSignals(False)
        self._files, self._items = [], {}
        self.info_label.setText('')

    def _on_listed(self, gen, folder, files, subs):
        if gen != self._gen:
            return
        self._files = list(files)
        self.thumbs.blockSignals(True)
        placeholder = self._placeholder()
        for f in self._files:
            item = QListWidgetItem(self._cache.get(f, placeholder), Path(f).name)
            item.setToolTip(f)
            item.setData(PATH_ROLE, f)
            self.thumbs.addItem(item)
            self._items[f] = item
        self.thumbs.blockSignals(False)
        for f in self._files:
            if f in self._cache:
                self._cache.move_to_end(f)
            else:
                self._pool.start(_ThumbWorker(self._signals, gen, f))
        if self._files:
            self.thumbs.setCurrentRow(0)
        else:
            self.preview.show_message('這個資料夾沒有圖片' + (f'（有 {subs} 個子資料夾，請在左側展開選擇）' if subs else ''))
        self._refresh_buttons()

    def _placeholder(self) -> QIcon:
        if getattr(self, '_blank', None) is None:
            pix = QPixmap(THUMB, THUMB * 3 // 4)
            pix.fill(QColor('#e2e8f0'))
            self._blank = QIcon(pix)
        return self._blank

    def _on_thumb(self, gen, path, image):
        if image.isNull():
            return
        icon = QIcon(QPixmap.fromImage(image))
        self._cache[path] = icon
        self._cache.move_to_end(path)
        while len(self._cache) > CACHE_LIMIT:
            self._cache.popitem(last=False)
        item = self._items.get(path) if gen == self._gen else None
        if item is not None:
            item.setIcon(icon)

    # ── 大圖 ──
    def _on_pick(self, row):
        if not (0 <= row < len(self._files)):
            return
        path = self._files[row]
        self._preview_gen += 1
        self.info_label.setText(f'{row + 1} / {len(self._files)}　{Path(path).name}')
        self._pool.start(_PreviewWorker(self._signals, self._preview_gen, path))
        self._refresh_buttons()

    def _on_preview(self, gen, path, image, err):
        if gen != self._preview_gen:
            return
        if image.isNull():
            self.preview.show_message(f'無法開啟 {Path(path).name}：{err}')
        else:
            self.preview.set_image(image)
            self.info_label.setText(f'{self.thumbs.currentRow() + 1} / {len(self._files)}　{Path(path).name}'
                                    f'　{image.width()}×{image.height()}')

    def step(self, delta):
        if not self._files:
            return
        row = max(0, min(len(self._files) - 1, self.thumbs.currentRow() + delta))
        self.thumbs.setCurrentRow(row)

    def set_focus_mode(self, on):
        self._focus = bool(on)
        self.tree.setVisible(not on)
        self.thumbs.setVisible(not on)
        if self.focus_btn.isChecked() != bool(on):
            self.focus_btn.blockSignals(True)
            self.focus_btn.setChecked(bool(on))
            self.focus_btn.blockSignals(False)
        QTimer.singleShot(0, self.preview.render)

    def open_in_explorer(self):
        if self._folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._folder))

    def _refresh_buttons(self):
        has = bool(self._files)
        for b in (self.prev_btn, self.next_btn, self.fit_btn, self.actual_btn, self.zoom_in_btn, self.zoom_out_btn):
            b.setEnabled(has)
        self.explorer_btn.setEnabled(bool(self._folder))

    # ── 分離到副螢幕 ──
    def set_detached_state(self, detached):
        self.detach_btn.blockSignals(True)
        self.detach_btn.setChecked(bool(detached))
        self.detach_btn.setText('⇲ 收回主視窗' if detached else '⇱ 分離到副螢幕')
        self.detach_btn.blockSignals(False)

    def shutdown(self):
        """關閉程式前：取消排隊中的讀取並等背景工作結束（避免執行緒回呼已釋放的元件）。"""
        self._gen += 1
        self._preview_gen += 1
        self._pool.clear()
        self._pool.waitForDone(3000)


class DetachedPhotoWindow(QWidget):
    """分離到副螢幕的獨立視窗：按 × 自動收回主視窗分頁，不遺失瀏覽狀態。"""

    reattach_requested = Signal()

    def __init__(self, title):
        super().__init__(None, Qt.WindowType.Window)
        self.closing_for_exit = False
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(0)
        self.content_layout = lay

    def closeEvent(self, event):
        if not self.closing_for_exit:
            self.reattach_requested.emit()
        super().closeEvent(event)


class OwnPhotoPage(QStackedWidget):
    """主視窗第 4 段頁面：平常放檢視器；分離到副螢幕時顯示提示頁。"""

    def __init__(self, viewer: OwnPhotoViewer, parent=None):
        super().__init__(parent)
        self.viewer = viewer
        self.addWidget(viewer)
        self.placeholder = QWidget()
        pl = QVBoxLayout(self.placeholder)
        pl.addStretch(1)
        msg = QLabel('📷 拍攝照片檢核已分離到副螢幕顯示\n關閉該視窗或按下方按鈕即可收回')
        msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        msg.setStyleSheet('font-size:11pt; color:#475569;')
        pl.addWidget(msg)
        row = QHBoxLayout()
        row.addStretch(1)
        self.show_btn = QPushButton('顯示副螢幕視窗')
        self.reattach_btn = QPushButton('⇲ 收回主視窗')
        theme.primary(self.reattach_btn)
        row.addWidget(self.show_btn)
        row.addWidget(self.reattach_btn)
        row.addStretch(1)
        pl.addLayout(row)
        pl.addStretch(1)
        self.addWidget(self.placeholder)
