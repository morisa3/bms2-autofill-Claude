"""📷 照片核對檢視器：多個捷徑根資料夾 → 資料夾樹＋縮圖＋大圖預覽（可移到副螢幕）。

用途：檢核委外橋梁時，開啟委外廠商的掃描檔／拍攝照片，確認淨高與其他資料是否更改。
僅供檢視：不複製、不改名、不刪除、不修改任何檔案；讀取（列目錄、產生縮圖）都在背景執行緒，網路磁碟慢也不卡畫面。
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core import own_photos
from ..core.county import COUNTIES
from ..core.errors import FILE_ERRORS
from .own_photo_roots import RootsDialog, period_tag
from .second_screen import detach_button, show_detached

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


MAX_PINNED = 12                 # 最多釘選幾個本橋資料夾


class _Canvas(QLabel):
    """放大超過原尺寸時只畫看得到的部分，不產生整張放大圖（大照片放大 8 倍會用掉數 GB 記憶體）。"""

    image, scale = None, 1.0

    def paintEvent(self, event):
        if self.image is None:
            super().paintEvent(event)
            return
        area = QRectF(event.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        z = self.scale
        painter.drawImage(area, self.image, QRectF(area.x() / z, area.y() / z, area.width() / z, area.height() / z))
        painter.end()


class _Preview(QScrollArea):
    """大圖預覽：適合視窗／實際大小、滾輪縮放（以游標位置為中心）、按住左鍵拖曳移動，雙擊切換專注模式。"""

    double_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = _Canvas('選擇左側資料夾後，點縮圖即可在此檢視大圖')
        self._grab = None                                 # 拖曳起點：(滑鼠位置, 左右捲動, 上下捲動)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setStyleSheet('color:#64748b;')
        self.setWidget(self.label)
        self.image = QImage()
        self.zoom = 0.0                                   # 0＝適合視窗

    def show_message(self, text):
        self.image, self.label.image = QImage(), None
        self.viewport().unsetCursor()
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
        self.label.setText('')
        if z > 1:
            self.label.setPixmap(QPixmap())
            self.label.image, self.label.scale = self.image, z
            self.label.resize(size)
            self.label.update()
            self._show_hand()
            return
        self.label.image = None
        pix = QPixmap.fromImage(self.image).scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation)
        self.label.setPixmap(pix)
        self.label.resize(pix.size())
        self._show_hand()

    def _movable(self):
        return not self.image.isNull() and (self.label.width() > self.viewport().width()
                                            or self.label.height() > self.viewport().height())

    def _show_hand(self):
        if self._movable():
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.viewport().unsetCursor()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._movable():
            self._grab = (event.position(), self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._grab is not None:
            start, left, top = self._grab
            moved = event.position() - start
            self.horizontalScrollBar().setValue(round(left - moved.x()))
            self.verticalScrollBar().setValue(round(top - moved.y()))

    def mouseReleaseEvent(self, _event):
        if self._grab is not None:
            self._grab = None
            self._show_hand()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.zoom:
            self.render()

    def wheelEvent(self, event):
        turn = event.angleDelta().y()
        if self.image.isNull() or not turn:
            super().wheelEvent(event)
            return
        before = self.effective_zoom()
        spot = self.label.mapFrom(self.viewport(), event.position().toPoint())
        self.set_zoom(max(0.02, before * (1.15 if turn > 0 else 1 / 1.15)))
        ratio = self.effective_zoom() / before              # 游標指著的地方縮放後仍在游標下
        for bar, at, view in ((self.horizontalScrollBar(), spot.x(), event.position().x()),
                              (self.verticalScrollBar(), spot.y(), event.position().y())):
            bar.setValue(round(at * ratio - view))
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit()
        event.accept()


class OwnPhotoViewer(QWidget):
    """照片核對瀏覽器本體（可放在主視窗分頁，也可整個搬到副螢幕的獨立視窗）。"""

    roots_changed = Signal(list, dict)        # (根資料夾, {根資料夾: 本期／前期})
    detach_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._roots: list[str] = []
        self._periods: dict = {}
        self._counties: dict = {}                         # 使用者指定的縣市；其他依路徑判斷
        self._county = ''                                 # 目前顯示的縣市；空白＝全部
        self._bridge_county = ''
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
        self.bridge_label = QLabel('<b>📷 照片核對</b>（委外掃描檔檢視，僅供檢視不修改檔案）')
        self.bridge_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(self.bridge_label, 1)
        self.county_box = QComboBox()
        self.county_box.setToolTip('只顯示這個縣市（與各縣市共用）的資料夾；開啟橋梁或切換帳號時會自動換')
        self.county_box.activated.connect(lambda i: self.show_county(self.county_box.itemData(i)))
        self.county_box.hide()                            # 兩個以上縣市才需要選
        bl.addWidget(self.county_box)
        self.roots_btn = QPushButton('📁 照片資料夾關聯（0）…')
        self.roots_btn.setToolTip('設定存放委外掃描檔／拍攝照片的資料夾，可加入多個')
        self.roots_btn.clicked.connect(self.edit_roots)
        self.locate_btn = QPushButton('🔎 定位本橋')
        self.locate_btn.setToolTip('依本橋橋名、橋梁編號、二代系統ID，在所有照片資料夾關聯內找本橋的資料夾')
        self.locate_btn.clicked.connect(lambda: self.locate_bridge(interactive=True))
        self.explorer_btn = QPushButton('📂 檔案總管')
        self.explorer_btn.setToolTip('在 Windows 檔案總管開啟目前資料夾')
        self.explorer_btn.clicked.connect(self.open_in_explorer)
        self.detach_btn = detach_button(self.detach_toggled.emit)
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
        self.zoom_in_btn.setToolTip('放大（滾輪；放大後按住左鍵可拖曳移動）')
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

    def counties(self) -> dict:
        return dict(self._counties)

    def county(self) -> str:
        return self._county

    def county_of(self, root) -> str:
        return own_photos.county_of_root(root, self._counties)

    def available_counties(self) -> list[str]:
        found = {self.county_of(r) for r in self._roots}
        return [c for c in COUNTIES if c in found]

    def show_county(self, county=''):
        """只顯示這個縣市的資料夾；沒有關聯這個縣市時顯示全部。"""
        county = county if county in self.available_counties() else ''
        if county == self._county:
            return
        self._county = county
        self.county_box.setCurrentIndex(max(0, self.county_box.findData(county)))
        self._rebuild_tree()

    def _refresh_counties(self):
        found = self.available_counties()
        if self._county not in found:
            self._county = ''
        self.county_box.clear()
        for text, value in (('全部縣市', ''), *((c, c) for c in found)):
            self.county_box.addItem(text, value)
        self.county_box.setCurrentIndex(max(0, self.county_box.findData(self._county)))
        self.county_box.setVisible(len(found) > 1)

    def set_roots(self, roots, *, periods=None, counties=None, emit=False):
        self._counties = own_photos.clean_counties(self._counties if counties is None else counties, roots)
        self._periods = own_photos.clean_periods(self._periods if periods is None else periods, roots)
        self._roots = own_photos.sort_roots(roots, self._periods, self._counties)
        self._refresh_counties()
        self.roots_btn.setText(f'📁 照片資料夾關聯（{len(self._roots)}）…')
        self._rebuild_tree()
        if emit:
            self.roots_changed.emit(self.roots(), self.periods())

    def edit_roots(self):
        dlg = RootsDialog(self._roots, self, self._periods, self._counties, self._county or self._bridge_county)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.set_roots(dlg.roots(), periods=dlg.periods(), counties=dlg.counties(), emit=True)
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
        shown = own_photos.roots_for(self._roots, self._counties, self._county)
        for r in shown:
            base = own_photos.resolve(r)
            tag = f'{period_tag(self._periods[r])} ' if r in self._periods else ''
            place = f'{self.county_of(r) or "共用"}・' if not self._county and len(self.available_counties()) > 1 else ''
            item = self._folder_item(f'📁 {tag}{place}{Path(r).name or r}', base or Path(r), root=True)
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

    def set_bridge(self, name='', code='', inventory='', county=''):
        before = self.bridge_key()
        self._bridge = {'name': str(name or '').strip(), 'code': str(code or '').strip(),
                        'inventory': str(inventory or '').strip()}
        parts = [p for p in (self._bridge['name'], self._bridge['code'] and f"編號 {self._bridge['code']}",
                             self._bridge['inventory'] and f"ID {self._bridge['inventory']}") if p]
        self.bridge_label.setText('<b>📷 照片核對</b>　' + ('本橋：' + '・'.join(parts) if parts else '（尚未開啟橋梁）')
                                  + '　<span style="color:#64748b;">僅供檢視，不修改檔案</span>')
        self._bridge_county = county
        if county and self.bridge_key() != before:         # 換了橋才換縣市；自己選的縣市不會被改回來
            self.show_county(county)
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
                QMessageBox.information(self, '照片核對', '尚未開啟橋梁：請先掃描或開啟一座橋梁，再按「定位本橋」。')
            return None
        self._located_for = self.bridge_key()
        roots = own_photos.roots_for(self._roots, self._counties, self._bridge_county)     # 別縣市的同名橋不混進來
        self.show_county(self._bridge_county or self._county)
        matches = own_photos.find_bridge_folders(roots, periods=self._periods, **self._bridge)
        if not matches:
            self._rebuild_tree()
            where = f'{self._bridge_county}（含共用）的 ' if self._bridge_county and len(roots) < len(self._roots) else ''
            self.preview.show_message(f'在 {where}{len(roots)} 個照片資料夾關聯內找不到「{self._bridge["name"] or self._bridge["code"]}」的資料夾，'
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

    # ── 移到副螢幕 ──
    def set_detached_state(self, detached):
        show_detached(self.detach_btn, detached)

    def shutdown(self):
        """關閉程式前：取消排隊中的讀取並等背景工作結束（避免執行緒回呼已釋放的元件）。"""
        self._gen += 1
        self._preview_gen += 1
        self._pool.clear()
        self._pool.waitForDone(3000)
