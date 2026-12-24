"""8.9.003：畫面上的網頁還在下載大量照片時占滿連線，背景讀寫會一直逾時；重試前先停掉畫面上的載入。"""
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if sys.platform.startswith('linux') and hasattr(os, 'geteuid') and os.geteuid() == 0:
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

try:
    from PySide6.QtCore import QUrl
    from PySide6.QtWidgets import QApplication, QWidget
    from bridgefill.ui.browser import SiteView, make_profile
    from bridgefill.ui.fetcher import FetchError, PageFetcher
    from bridgefill.ui.window_layout_mixin import WindowLayoutMixin
except ImportError as error:
    raise unittest.SkipTest(f'QtWebEngine 無法載入：{error}')

PAGE = 'https://bms2.iot.gov.tw/bms3/inspect/inspect/der_content/inspect_id,9/inventory_id,8/from,result/'


class Site(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    release = threading.Event()

    def do_GET(self):
        if 'photo' in self.path:
            Site.release.wait(20)                        # 照片一直下載不完
            return
        album = ''.join(f'<img src="/photo{i}.jpg">' for i in range(12)) if 'album' in self.path else 'ok'
        body = album.encode()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Window(WindowLayoutMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.logs = []

    def log(self, text):
        self.logs.append(text)


class FreeSiteTests(unittest.TestCase):
    def test_background_read_recovers_when_photos_hold_all_connections(self):
        app = QApplication.instance() or QApplication([])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Site)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        profile = make_profile(Path(folder.name) / 'profile')
        window = Window()
        view = SiteView(profile, window)
        window.show()
        fetcher = PageFetcher(profile, window, delay_ms=0, timeout_ms=2500,
                              rewrite=lambda url: url.replace('https://bms2.iot.gov.tw', base))
        try:
            view.setUrl(QUrl(base + '/album'))
            fetcher.pause(1200)
            with self.assertRaises(FetchError):
                fetcher.get(PAGE, retries=0)             # 重現：連線被照片占滿
            self.assertIn('ok', fetcher.get(PAGE, retries=1))
            self.assertEqual(len(window.logs), 1)
            self.assertEqual(window.free_site(), 0)      # 沒有載入中的網頁：不動作
        finally:
            Site.release.set()
            fetcher.release()
            view.page().deleteLater()
            window.close()
            app.processEvents()
            server.shutdown()


if __name__ == '__main__':
    unittest.main()
