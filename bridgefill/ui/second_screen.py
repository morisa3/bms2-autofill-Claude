"""副螢幕視窗：「並排檢核」與「照片核對」共用一個視窗；兩項都移過去時上方出現分頁可切換，只有一項時不顯示分頁列。

移過去的功能，主視窗頂部滑軌的那一段會先隱藏，收回後恢復。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from ..version import VERSION
from . import theme

COMPARE, PHOTOS = 'compare', 'photos'
TITLES = {COMPARE: '並排檢核', PHOTOS: '照片核對'}       # 順序＝分頁順序
MODES = {COMPARE: 1, PHOTOS: 3}                         # 頂部滑軌的段位
ICONS = {COMPARE: '⇄', PHOTOS: '📷'}
SYNC_DELAY = 500                                         # 連續修改時合併成一次更新（毫秒）


def detach_button(on_toggled):
    """各頁上方的「移到副螢幕／收回主視窗」按鈕。"""
    btn = QPushButton()
    btn.setCheckable(True)
    btn.setToolTip('移到另一個螢幕獨立顯示；並排檢核與照片核對都移過去時，同一個視窗用上方分頁切換（再按一次或關閉視窗即收回）')
    show_detached(btn, False)
    btn.toggled.connect(on_toggled)
    return btn


def show_detached(btn, detached):
    btn.blockSignals(True)
    btn.setChecked(bool(detached))
    btn.setText('⇲ 收回主視窗' if detached else '⇱ 移到副螢幕')
    btn.blockSignals(False)


class SecondWindow(QWidget):
    """副螢幕的獨立視窗：按 × 時裡面的頁面全部收回主視窗。"""

    reattach_requested = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.closing_for_exit = False
        self._pages: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabBarAutoHide(True)
        lay.addWidget(self.tabs)

    def keys(self):
        return [k for k in TITLES if k in self._pages]

    def add_page(self, key, page):
        self._pages[key] = page
        self.tabs.insertTab(self.keys().index(key), page, f'{ICONS[key]} {TITLES[key]}')
        self.show_page(key)
        self._retitle()

    def take_page(self, key):
        self.tabs.removeTab(self.tabs.indexOf(self._pages.pop(key)))
        self._retitle()

    def show_page(self, key):
        self.tabs.setCurrentWidget(self._pages[key])

    def _retitle(self):
        self.setWindowTitle('＋'.join(TITLES[k] for k in self.keys()) + f' — 公路橋梁填報助手 {VERSION}')

    def closeEvent(self, event):
        if not self.closing_for_exit:
            self.reattach_requested.emit()
        super().closeEvent(event)


class SecondScreenMixin:
    """主視窗：頁面移到副螢幕／收回，以及副螢幕內容跟著目前橋梁更新。"""

    second_window = None
    _second_timer = None
    _second_scan = None                                  # 副螢幕並排檢核最後一次同步的本期資料（用來判斷是否換橋）

    def make_second_page(self, key, content):
        """包成可移到副螢幕的頁面；content 需有 set_detached_state(bool)。"""
        page = QStackedWidget(self)
        page.addWidget(content)
        self.second_pages = {**getattr(self, 'second_pages', {}), key: (page, content)}
        return page

    def on_second(self, key):
        return self.second_window is not None and key in self.second_window.keys()

    def move_to_second(self, key, on):
        """on=True 移到副螢幕（已有視窗就多一個分頁），False 收回主視窗；瀏覽狀態不變。"""
        page, content = self.second_pages[key]
        if on and not self.on_second(key):
            opened = self.second_window is None
            if opened:
                self.second_window = SecondWindow()
                self.second_window.reattach_requested.connect(self.reattach_all)
            self.second_window.add_page(key, content)
            self._show_mode_segment(key, False)
            if opened:
                self._place_second_window()
            else:
                self.raise_second(key)
            if key == COMPARE:
                self._second_scan = getattr(self, 'current_scan', None)
                if content.source_mode == 'live':
                    content.sync_from_main(quiet=True)
            self.log(f'{TITLES[key]}已移到副螢幕視窗')
        elif not on and self.on_second(key):
            window = self.second_window
            window.take_page(key)
            page.addWidget(content)
            content.show()
            self._show_mode_segment(key, True)
            if not window.keys():
                self.second_window = None
                window.closing_for_exit = True           # 已全部收回，關視窗時不再觸發收回
                window.close()
                window.deleteLater()
            self.log(f'{TITLES[key]}已收回主視窗')
            theme.show_toast(self, f'✓ {TITLES[key]}已收回主視窗', kind='info')
        content.set_detached_state(self.on_second(key))
        if hasattr(self, '_refresh_rtb_dialog_photo_btn'):
            self._refresh_rtb_dialog_photo_btn()

    def _show_mode_segment(self, key, visible):
        """滑軌的該段隱藏／恢復；主視窗正停在移走的那一頁時切回「填報作業」。"""
        switch = getattr(self, 'mode_switch', None)
        if switch is None:
            return
        if not visible and switch.current_index() == MODES[key]:
            self.set_workspace_mode(0)
        switch.set_segment_visible(MODES[key], visible)

    def reattach_all(self):
        for key in self.second_window.keys() if self.second_window is not None else ():
            self.move_to_second(key, False)

    def _place_second_window(self):
        """放到另一個螢幕並最大化；有三個以上螢幕時避開「網站移至副螢幕」所在的那一個。"""
        window, here = self.second_window, self.screen() or QGuiApplication.primaryScreen()
        others = [s for s in QGuiApplication.screens() if s is not here]
        site = getattr(self, 'site_window', None)
        free = [s for s in others if site is None or s is not site.screen()]
        screen = next(iter(free or others), None)
        if screen is not None:
            window.setGeometry(screen.availableGeometry())
            window.showMaximized()
        else:                                            # 單螢幕：仍可成為獨立視窗，方便與網站並排
            window.resize(1200, 800)
            window.show()

    def raise_second(self, key):
        window = self.second_window
        if window is None:
            return
        window.show_page(key)
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    # ── 跟著目前橋梁更新 ──
    def queue_second_sync(self):
        """換橋或修改後呼叫；沒有使用副螢幕時不做任何事。"""
        if self.second_window is None:
            return
        if self._second_timer is None:
            self._second_timer = QTimer(self)
            self._second_timer.setSingleShot(True)
            self._second_timer.timeout.connect(self.sync_second_screen)
        self._second_timer.start(SYNC_DELAY)

    def sync_second_screen(self):
        if self.second_window is None:
            return
        if getattr(self, 'busy', False):                 # 批次掃描途中不逐座重畫、不逐座找照片資料夾，等作業結束
            self.queue_second_sync()
            return
        if self.on_second(COMPARE):
            view, scan = self.second_pages[COMPARE][1], getattr(self, 'current_scan', None)
            changed = scan is not self._second_scan
            if changed or view.source_mode == 'live':    # 自己載入的其他橋梁，換橋前不覆蓋
                view.sync_from_main(quiet=True)
                if changed:
                    view.browser.verticalScrollBar().setValue(0)
                self._second_scan = scan
        if self.on_second(PHOTOS):
            self.sync_own_photo_bridge()
            self.own_photo_viewer.auto_locate()

    def close_second_window(self):
        """程式關閉：關掉副螢幕視窗（不觸發收回）。"""
        window, self.second_window = self.second_window, None
        if window is not None:
            window.closing_for_exit = True
            window.close()
