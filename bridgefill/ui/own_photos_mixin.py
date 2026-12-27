"""主視窗：頂部滑軌第 4 段「照片核對」（委外掃描檔檢視）；移到副螢幕的共用部分在 second_screen.py。"""
from __future__ import annotations

from ..core import own_photos
from ..core.county import county_in
from ..core.review import county_of
from .own_photo_viewer import OwnPhotoViewer
from .second_screen import PHOTOS, SecondScreenMixin

OWN_PHOTO_MODE = 3


class OwnPhotosMixin(SecondScreenMixin):
    @property
    def own_photo_window(self):
        """照片核對目前所在的副螢幕視窗；在主視窗內時為 None。"""
        return self.second_window if self.on_second(PHOTOS) else None

    def build_own_photo_page(self):
        self.own_photo_viewer = OwnPhotoViewer(self)
        self.own_photo_page = self.make_second_page(PHOTOS, self.own_photo_viewer)
        settings = self.layout_ratios()
        self.own_photo_viewer.set_roots(own_photos.load_roots(settings), periods=own_photos.load_periods(settings),
                                       counties=own_photos.load_counties(settings))
        self.own_photo_viewer.roots_changed.connect(self._save_own_photo_roots)
        self.own_photo_viewer.detach_toggled.connect(self.detach_own_photos)
        return self.own_photo_page

    def _save_own_photo_roots(self, roots, periods=None):
        self.remember_setting(own_photos.SETTINGS_KEY, own_photos.clean_roots(roots))
        self.remember_setting(own_photos.PERIODS_KEY, own_photos.clean_periods(periods, roots))
        self.remember_setting(own_photos.COUNTIES_KEY, self.own_photo_viewer.counties())

    def own_photo_bridge(self):
        header = getattr(self, 'current_header', None) or {}
        return (str(header.get('橋梁名稱') or '').strip(), str(header.get('橋梁編號') or '').strip(),
                str(getattr(self, 'inventory', '') or '').strip())

    def sync_own_photo_bridge(self):
        viewer = getattr(self, 'own_photo_viewer', None)
        if viewer is None:
            return
        name, code, inventory = self.own_photo_bridge()
        viewer.set_bridge(name, code, inventory, county_in(county_of(getattr(self, 'current_header', None) or {})))

    def show_own_photos(self):
        """切到第 4 段時：帶入目前橋梁並自動定位（同一座橋只自動定位一次）。"""
        self.sync_own_photo_bridge()
        self.own_photo_viewer.auto_locate()

    def open_own_photos(self):
        """並排檢核等處的「📂 本橋照片核對」：切到照片頁（已在副螢幕時切到該分頁）並定位本橋資料夾。"""
        if self.own_photo_window is not None:
            self.raise_second(PHOTOS)
        else:
            self.set_workspace_mode(OWN_PHOTO_MODE)
        self.sync_own_photo_bridge()
        if self.own_photo_viewer.roots():
            self.own_photo_viewer.locate_bridge(interactive=True)
        else:
            self.own_photo_viewer.edit_roots()

    def open_own_photos_detached(self):
        """從「欄杆至河床高度」小窗開啟照片核對：預設分離至副螢幕並定位本橋資料夾。"""
        self.sync_own_photo_bridge()
        if self.own_photo_window is None:
            self.detach_own_photos(True)
        else:
            self.raise_second(PHOTOS)
        if self.own_photo_viewer.roots():
            self.own_photo_viewer.locate_bridge(interactive=False)
        else:
            self.own_photo_viewer.edit_roots()

    def detach_own_photos(self, on):
        self.move_to_second(PHOTOS, on)

    def close_own_photos(self):
        """程式關閉：停止背景讀取並關掉副螢幕視窗（不觸發收回）。"""
        viewer = getattr(self, 'own_photo_viewer', None)
        if viewer is not None:
            viewer.shutdown()
        self.close_second_window()
