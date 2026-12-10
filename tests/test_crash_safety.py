"""6.9.004：偶發閃退防護——背景執行緒不碰 Qt 物件、隱藏頁面防重入、作業中關窗先停止、閃退紀錄。"""
import os
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')         # 無螢幕環境（CI）也能建立 QApplication
if os.name != 'nt':
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

from PySide6.QtWidgets import QApplication  # noqa: E402

from bridgefill.ui.fetcher import FetchError, PageFetcher  # noqa: E402
from bridgefill.ui.ui_constants import run_bg, wait_thread  # noqa: E402

APP = QApplication.instance() or QApplication([])


class WaitThreadTests(unittest.TestCase):
    def test_fast_and_slow_and_error(self):
        for _ in range(200):                                   # 很快完成的工作（以前的競態條件最容易出現的情況）
            self.assertEqual(run_bg(lambda: 1 + 1), 2)
        self.assertEqual(wait_thread(lambda: (time.sleep(0.15), 'ok')[1]), 'ok')
        with self.assertRaises(ValueError):
            run_bg(lambda: (_ for _ in ()).throw(ValueError('x')))

    def test_worker_touches_no_qt_object(self):
        import bridgefill.ui.ui_constants as uc
        import inspect
        src = inspect.getsource(uc.wait_thread)
        self.assertNotIn('emit(', src)
        self.assertNotIn('Signal', src)


class FetcherReentryTests(unittest.TestCase):
    def test_second_read_is_refused_not_nested(self):
        fetcher = PageFetcher.__new__(PageFetcher)               # 只測防重入邏輯，不建立瀏覽器頁面
        fetcher._active = '讀取網頁'
        with self.assertRaises(FetchError) as ctx:
            fetcher.get('https://bms2.iot.gov.tw/bms3/inspect/inspect/search/')
        self.assertIn('正在讀取', str(ctx.exception))
        with self.assertRaises(FetchError):
            fetcher.download_file('https://bms2.iot.gov.tw/bms3/upload/a.jpg', 'x.jpg')
        fetcher._active = ''
        fetcher._enter('測試')
        self.assertEqual(fetcher._active, '測試')
        fetcher._leave()
        self.assertEqual(fetcher._active, '')


class CrashLogTests(unittest.TestCase):
    def test_crash_log_file(self):
        import tempfile
        from pathlib import Path
        from bridgefill.core import local_files
        import bridgefill.ui.main_window as mw
        old_dir, old_log = local_files.LOG_DIR, mw._CRASH_LOG
        with tempfile.TemporaryDirectory() as td:
            try:
                local_files.LOG_DIR = Path(td)
                mw._CRASH_LOG = None
                handle = mw.enable_crash_log()
                self.assertIsNotNone(handle)
                self.assertIn('啟動', (Path(td) / '閃退紀錄.txt').read_text(encoding='utf-8'))
            finally:
                import faulthandler
                from PySide6.QtCore import qInstallMessageHandler
                faulthandler.disable()
                qInstallMessageHandler(None)
                if mw._CRASH_LOG is not None:
                    mw._CRASH_LOG.close()
                local_files.LOG_DIR, mw._CRASH_LOG = old_dir, old_log


if __name__ == '__main__':
    unittest.main()
