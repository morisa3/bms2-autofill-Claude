"""6.10.005：切到 ④ 基本照片上傳不卡頓——縮圖解碼降採樣與快取、照片簿延後讀取與 5 分鐘快取、總表同步只做一次。"""
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class ThumbnailCacheTests(unittest.TestCase):
    def test_large_photo_is_decoded_small_and_cached_until_file_changes(self):
        from PySide6.QtGui import QImage
        from bridgefill.ui import photo_panel
        _app()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'big.jpg'
            image = QImage(4000, 3000, QImage.Format.Format_RGB32)
            image.fill(0x336699)
            self.assertTrue(image.save(str(path), 'JPG'))
            first = photo_panel.thumbnail(str(path), size=photo_panel.PREVIEW_MAX)
            self.assertIsNotNone(first)
            self.assertLessEqual(first.width(), 1200)
            self.assertLessEqual(first.height(), 900)
            self.assertIs(photo_panel.thumbnail(str(path), size=photo_panel.PREVIEW_MAX), first)   # 沒變：沿用
            image.fill(0x993366)
            time.sleep(0.02)
            self.assertTrue(image.save(str(path), 'JPG', 50))
            self.assertIsNot(photo_panel.thumbnail(str(path), size=photo_panel.PREVIEW_MAX), first)  # 檔案變了：重讀
            self.assertIsNone(photo_panel.thumbnail(str(Path(td) / 'missing.jpg')))

    def test_portrait_exif_photo_keeps_full_target_size(self):
        """直式照片：以較長邊縮放，轉正後仍填滿預覽，不會被縮得比預期小。"""
        from PySide6.QtGui import QImage
        from bridgefill.ui import photo_panel
        _app()
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'tall.jpg'
            image = QImage(3000, 4000, QImage.Format.Format_RGB32)
            image.fill(0x336699)
            self.assertTrue(image.save(str(path), 'JPG'))
            picture = photo_panel.thumbnail(str(path), size=photo_panel.PREVIEW_MAX)
            self.assertEqual(picture.height(), 900)


class PhotoBookCacheTests(unittest.TestCase):
    def make_host(self, root):
        from PySide6.QtWidgets import QWidget
        from bridgefill.ui.photo_export_mixin import PhotoExportMixin
        from bridgefill.ui.photo_panel import PhotoPanel

        class FakeFetcher:
            def __init__(self):
                self.calls = []

            def get(self, url):
                self.calls.append(url)
                return '<html><body><table></table></body></html>'

        class Host(QWidget, PhotoExportMixin):
            def __init__(self):
                super().__init__()
                self.busy = False
                self.review_dir = root / 'review'
                self.review_dir.mkdir(parents=True, exist_ok=True)
                self.temp_dir = root / 'temp'
                self.photo_panel = PhotoPanel()
                self.fetcher = FakeFetcher()
                self.logs = []
                self.photo_bridge = None

            def log(self, message):
                self.logs.append(message)

            def this_year(self):
                return '2026'

            def update_step_badges(self):
                pass

        return Host()

    def test_tab_switch_defers_reading_and_reuses_cache(self):
        from PySide6.QtCore import QCoreApplication
        app = _app()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            host = self.make_host(Path(td))
            bridge = {'name': '測試橋', 'date': '2026-11-05', 'inventory': '8', 'agency': '', 'river_cross': '是'}
            host.set_photo_bridge(dict(bridge))

            host.schedule_photo_book_check()                  # 切到 ④：先顯示讀取中，不立即讀網站
            self.assertEqual(host.fetcher.calls, [])
            self.assertIn('讀取中', host.photo_panel.book_label.text())
            self.assertFalse(host.photo_panel.upload_button.isEnabled())
            deadline = time.monotonic() + 2
            while not host.fetcher.calls and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            QCoreApplication.processEvents()
            self.assertEqual(len(host.fetcher.calls), 1)
            self.assertIn('讀取）', host.photo_panel.book_label.text())
            self.assertTrue(host.photo_panel.book_reload_button.isEnabled())

            host.set_photo_bridge(dict(bridge))               # 重新掃描同一座橋：book_checked 遺失，但快取仍有效
            host.schedule_photo_book_check()
            self.assertEqual(len(host.fetcher.calls), 1)
            self.assertIn('照片簿', host.photo_panel.book_label.text())

            host.photo_panel.book_reload_button.click()       # 手動重讀：一定讀網站
            self.assertEqual(len(host.fetcher.calls), 1)      # 尚未接上主視窗訊號：直接呼叫
            host.check_photo_book(force=True)
            self.assertEqual(len(host.fetcher.calls), 2)

            host._photo_book_cache['8']['at'] -= host.PHOTO_BOOK_TTL + 1   # 過期：切頁會重讀
            host.set_photo_bridge(dict(bridge))
            host.check_photo_book()
            self.assertEqual(len(host.fetcher.calls), 3)
            host.deleteLater()


    def test_progress_bar_follows_page_load_and_photo_count(self):
        from PySide6.QtCore import QObject, Signal
        _app()

        class Page(QObject):
            loadProgress = Signal(int)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            host = self.make_host(Path(td))
            bar = host.photo_panel.read_progress
            seen = []
            page = Page()
            real_get = host.fetcher.get

            def get(url):
                page.loadProgress.emit(40)                       # 載入途中：顯示實際百分比
                seen.append((bar.isHidden(), bar.value(), bar.text()))
                return real_get(url)
            host.fetcher.page, host.fetcher.get = page, get
            host.set_photo_bridge({'name': '測試橋', 'date': '2026-11-05', 'inventory': '8', 'river_cross': '是'})
            self.assertTrue(bar.isHidden())
            host.check_photo_book(force=True)
            self.assertEqual(seen[0][:2], (False, 40))
            self.assertIn('讀取網站照片簿', seen[0][2])
            self.assertTrue(bar.isHidden())                      # 讀完隱藏
            page.loadProgress.emit(90)                           # 讀完已斷開，不再更新
            self.assertTrue(bar.isHidden())

            host.photo_panel.progress_start('回讀本期照片', total=3)
            host.photo_panel.progress_set(1, '回讀本期照片（橋頭近照）')
            self.assertEqual((bar.minimum(), bar.maximum(), bar.value()), (0, 3, 1))
            self.assertIn('橋頭近照', bar.text())
            host.photo_panel.progress_done()
            self.assertTrue(bar.isHidden())
            host.deleteLater()

class PhotoFlagSyncOnceTests(unittest.TestCase):
    def test_same_bridge_synced_once_per_session(self):
        from bridgefill.ui.custom_fields_mixin import CustomFieldsMixin

        class Host(CustomFieldsMixin):
            inventory = ''

            def __init__(self):
                self.calls = 0
                self.photo_panel = SimpleNamespace(sync_list_check=SimpleNamespace(isChecked=lambda: True))

            def active_sheet_schema(self):
                return SimpleNamespace(include_photos=True)

            def _sync_photo_flag(self, inv, name):
                self.calls += 1
                return None if self.calls == 1 else True     # 第一次失敗（可再試），第二次成功

        host = Host()
        bridge = {'inventory': '8', 'name': '測試橋'}
        self.assertFalse(host.sync_photo_flag_to_list(bridge))
        self.assertTrue(host.sync_photo_flag_to_list(bridge))
        self.assertFalse(host.sync_photo_flag_to_list(bridge))   # 已同步：不再呼叫
        self.assertEqual(host.calls, 2)


if __name__ == '__main__':
    unittest.main()
