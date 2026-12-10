"""6.10.001：隱藏讀取頁防重入涵蓋查詢、日期查詢分頁與列表呼叫；流程內部的讀取不算重入。"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if os.name != 'nt':
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

from bridgefill.ui.fetcher import FetchError, PageFetcher  # noqa: E402


def bare():
    fetcher = PageFetcher.__new__(PageFetcher)                  # 只測防重入，不建立瀏覽器頁面
    fetcher._in_use = False
    return fetcher


class FetcherExclusiveTests(unittest.TestCase):
    def test_busy_refuses_every_entry(self):
        f = bare()
        f._in_use = True
        for call in (lambda: f.get('https://bms2.iot.gov.tw/bms3/inspect/inspect/search/'),
                     lambda: f.search('測試橋'),
                     lambda: f.search_by_date_range('2026-01-01', '2026-01-31'),
                     lambda: f.call('https://bms2.iot.gov.tw/bms3/basic/member/list/extended_id,1/',
                                    'baisc/span/list/extended_id,1/member_action,/', '橋孔編號')):
            with self.assertRaises(FetchError):
                call()

    def test_internal_get_allowed_and_flag_restored(self):
        f = bare()
        seen = []

        def flow():
            f.load = lambda url: (url, '<html></html>')            # 假讀取
            f.remember = lambda *a: None
            f.pause = lambda ms: None
            f.requests = []
            f.delay_ms = 0
            seen.append(f.get('https://bms2.iot.gov.tw/bms3/inspect/inspect/search/', _internal=True))
            self.assertTrue(f._in_use)                              # 內部讀取結束後仍由外層佔用
            with self.assertRaises(FetchError):                     # 外部（介面）重入仍擋下
                f.get('https://bms2.iot.gov.tw/bms3/inspect/inspect/search/')
            return 'done'
        self.assertEqual(f._exclusive(flow), 'done')
        self.assertFalse(f._in_use)
        self.assertEqual(seen, ['<html></html>'])


if __name__ == '__main__':
    unittest.main()
