"""主視窗：頂部滑軌第 4 段「拍攝照片檢核」（委外掃描檔檢視）＋分離到副螢幕。"""
from __future__ import annotations

from PySide6.QtGui import QGuiApplication

from ..core import own_photos
from ..version import VERSION
from . import theme
from .own_photo_viewer import DetachedPhotoWindow, OwnPhotoPage, OwnPhotoViewer

OWN_PHOTO_MODE = 3


class OwnPhotosMixin:
    def build_own_photo_page(self):
        self.own_photo_viewer = OwnPhotoViewer(self)
        self.own_photo_page = OwnPhotoPage(self.own_photo_viewer, self)
        self.own_photo_window = None
        settings = self.layout_ratios()
        self.own_photo_viewer.set_roots(own_photos.load_roots(settings), periods=own_photos.load_periods(settings))
        self.own_photo_viewer.roots_changed.connect(self._save_own_photo_roots)
        self.own_photo_viewer.detach_toggled.connect(self.detach_own_photos)
        self.own_photo_page.reattach_btn.clicked.connect(lambda: self.detach_own_photos(False))
        self.own_photo_page.show_btn.clicked.connect(self._raise_own_photo_window)
        return self.own_photo_page

    def _save_own_photo_roots(self, roots, periods=None):
        self.remember_setting(own_photos.SETTINGS_KEY, own_photos.clean_roots(roots))
        self.remember_setting(own_photos.PERIODS_KEY, own_photos.clean_periods(periods, roots))

    def own_photo_bridge(self):
        header = getattr(self, 'current_header', None) or {}
        return (str(header.get('橋梁名稱') or '').strip(), str(header.get('橋梁編號') or '').strip(),
                str(getattr(self, 'inventory', '') or '').strip())

    def sync_own_photo_bridge(self):
        viewer = getattr(self, 'own_photo_viewer', None)
        if viewer is None:
            return
        name, code, inventory = self.own_photo_bridge()
        viewer.set_bridge(name, code, inventory)

    def show_own_photos(self):
        """切到第 4 段時：帶入目前橋梁並自動定位（同一座橋只自動定位一次）。"""
        self.sync_own_photo_bridge()
        if self.own_photo_window is not None:
            self._raise_own_photo_window()
        self.own_photo_viewer.auto_locate()

    def open_own_photos(self):
        """並排檢核等處的「📂 本橋拍攝照片檢核」：切到照片頁並定位本橋資料夾。"""
        self.set_workspace_mode(OWN_PHOTO_MODE)
        self.sync_own_photo_bridge()
        if self.own_photo_viewer.roots():
            self.own_photo_viewer.locate_bridge(interactive=True)
        else:
            self.own_photo_viewer.edit_roots()

    def open_own_photos_detached(self):
        """從「欄杆至河床高度」小窗開啟拍攝照片檢核：預設分離至副螢幕並定位本橋資料夾。"""
        self.sync_own_photo_bridge()
        if self.own_photo_window is None:
            self.detach_own_photos(True)
        else:
            self._raise_own_photo_window()
        if self.own_photo_viewer.roots():
            self.own_photo_viewer.locate_bridge(interactive=False)
        else:
            self.own_photo_viewer.edit_roots()

    def detach_own_photos(self, on):
        """照片檢視器移到另一個螢幕的獨立視窗（最大化）；關閉該視窗或再按一次即收回，瀏覽狀態不變。"""
        viewer = self.own_photo_viewer
        if on and self.own_photo_window is None:
            here = self.screen() or QGuiApplication.primaryScreen()
            screen = next((s for s in QGuiApplication.screens() if s is not here), None)
            window = DetachedPhotoWindow(f'📷 拍攝照片檢核 — 公路橋梁填報助手 {VERSION}')
            window.reattach_requested.connect(lambda: self.detach_own_photos(False))
            window.content_layout.addWidget(viewer)
            self.own_photo_page.setCurrentWidget(self.own_photo_page.placeholder)
            self.own_photo_window = window
            viewer.set_detached_state(True)
            if screen is not None:
                window.setGeometry(screen.availableGeometry())
                window.showMaximized()
                self.log(f'拍攝照片檢核已分離到另一個螢幕（{screen.name()}）')
            else:                                      # 單螢幕：仍可分離成獨立視窗，方便與網站並排
                window.resize(1200, 800)
                window.show()
                self.log('拍攝照片檢核已分離成獨立視窗（只偵測到一個螢幕）')
            viewer.show()
        elif not on and self.own_photo_window is not None:
            window, self.own_photo_window = self.own_photo_window, None
            window.closing_for_exit = True             # 收回時關視窗，不再觸發收回
            self.own_photo_page.insertWidget(0, viewer)
            self.own_photo_page.setCurrentWidget(viewer)
            viewer.show()
            viewer.set_detached_state(False)
            window.close()
            window.deleteLater()
            self.log('拍攝照片檢核已收回主視窗')
            theme.show_toast(self, '✓ 拍攝照片檢核已收回主視窗', kind='info')
        else:
            viewer.set_detached_state(self.own_photo_window is not None)
        if hasattr(self, '_refresh_rtb_dialog_photo_btn'):
            self._refresh_rtb_dialog_photo_btn()

    def _raise_own_photo_window(self):
        if self.own_photo_window is not None:
            if self.own_photo_window.isMinimized():
                self.own_photo_window.showNormal()
            self.own_photo_window.raise_()
            self.own_photo_window.activateWindow()

    def close_own_photos(self):
        """程式關閉：停止背景讀取並關掉副螢幕視窗（不觸發收回）。"""
        viewer = getattr(self, 'own_photo_viewer', None)
        if viewer is not None:
            viewer.shutdown()
        window, self.own_photo_window = getattr(self, 'own_photo_window', None), None
        if window is not None:
            window.closing_for_exit = True
            window.close()
