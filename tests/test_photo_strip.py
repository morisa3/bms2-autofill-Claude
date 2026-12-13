"""7.3：網站隱藏時詳細區直接抽出缺失照片（上排本期、下排前期，點照片放大；唯讀抓圖）。"""
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from bridgefill.ui.photo_strip import PhotoGrabber, PhotoStrip   # 先載入 QtWebEngine 再建立 QApplication


def png(color):
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, 'PNG')
    return bytes(data.data())


PAGE = '''<html><body><table><tr><th><div class="h4">損壞照片</div></th></tr><tr><td>
<a data-fancybox="gallery" href="/bms3/upload/inspect/{n}_1_mark.png"><img src="/bms3/upload/inspect/{n}_1_mark.png"></a>
<a href="/bms3/inspect/damage_photo/delete/1/_popup,1/">刪除</a>
<a data-fancybox="gallery" href="/bms3/upload/inspect/{n}_1_real_0_take.png"><img src="x.png"></a>
</td></tr></table></body></html>'''


class Handler(BaseHTTPRequestHandler):
    hits = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        Handler.hits.append(self.path)
        if '/inspect/damage/view_damage/' in self.path:
            n = 'cur' if 'der_id,2' in self.path else 'pri'
            body, kind = PAGE.format(n=n).encode('utf-8'), 'text/html; charset=utf-8'
        elif self.path.endswith('.png'):
            body, kind = png('#2563eb' if 'mark' in self.path else '#16a34a'), 'image/png'
        else:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class PhotoStripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}/bms3/inspect/damage/view_damage/'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def wait(self, check, timeout=8):
        end = time.time() + timeout
        while time.time() < end and not check():
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(check())

    def test_current_on_top_prior_below_thumbs_and_lightbox(self):
        Handler.hits.clear()
        strip = PhotoStrip(None, None, grabber=PhotoGrabber(None))
        strip.resize(800, 600)
        strip.show()
        cur, pri = self.base + 'der_id,2/inspect_id,9/', self.base + 'der_id,1/inspect_id,8/'
        strip.show_photo('current', prior_url=pri, current_url=cur, title='河道 A1')
        lay = strip.layout()
        self.assertLess(lay.indexOf(strip.current_row), lay.indexOf(strip.prior_row))      # 上本期、下前期
        self.wait(lambda: len(strip.current_row.urls) == 2 and len(strip.prior_row.urls) == 2)
        self.assertTrue(all('cur_' in u for u in strip.current_row.urls))
        self.assertEqual(strip.current_row.caption(0), '示意圖')
        self.assertEqual(strip.current_row.caption(1), '照片 1')
        self.wait(lambda: sum(1 for p in Handler.hits if p.endswith('.png')) == 4)
        self.assertFalse(any('delete' in p for p in Handler.hits))                      # 刪除連結不會被開啟
        # 點前期第 1 張放大：本期 2 張之後的第 3 張
        strip.prior_row.opened.emit(strip.prior_row, 0)
        box = strip.lightbox
        self.assertEqual(box.index, 2)
        self.assertEqual(box.items[box.index][0], '前期')
        self.wait(lambda: not box.pixmap.isNull())
        box.step(1)
        self.assertEqual(box.index, 3)
        box.close()
        strip.clear()
        self.assertFalse(strip.has_photos())
        self.assertTrue(strip.current_row.isHidden())
        box.deleteLater()
        strip.deleteLater()
        self.app.processEvents()

    def test_missing_side_and_rejects_non_read_only(self):
        grabber = PhotoGrabber(None)
        strip = PhotoStrip(None, None, grabber=grabber)
        strip.show_photo('current', current_url=self.base + 'der_id,2/inspect_id,9/', title='x')
        self.assertIn('沒有前期照片', strip.prior_row.banner.text())
        got = []
        grabber.photo_urls('http://127.0.0.1/bms3/inspect/damage/delete_damage/1/', lambda u, e: got.append(e))
        grabber.image('http://127.0.0.1/bms3/inspect/damage_photo/delete/1/', lambda d, e: got.append(e))
        self.assertTrue(all(got) and len(got) == 2)
        self.wait(lambda: bool(strip.current_row.urls))            # 等背景連線結束再收掉
        strip.deleteLater()
        self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
