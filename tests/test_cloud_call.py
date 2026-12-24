"""8.10.001：試算表連線——讀取瞬斷重試一次；寫入不重送，結果不明時提醒先確認。"""
import http.server
import json
import threading
import time
import unittest
from unittest import mock

from bridgefill.core import cloud_call
from bridgefill.core.google_sync import GoogleSheetClient, GoogleSyncError
from bridgefill.core.rule_cloud import RulesCloudClient, RulesCloudError


class Handler(http.server.BaseHTTPRequestHandler):
    plan, seen = [], []

    def log_message(self, *args):
        pass

    def do_POST(self):
        self.seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length'])))['action'])
        step = self.plan.pop(0) if self.plan else 'ok'
        if step == 'drop':
            self.close_connection = True
        elif step == 'slow':
            time.sleep(1)
        elif step == 'gone':                                # 執行完轉址，取結果時連不上
            self.send_response(302)
            self.send_header('Location', 'http://127.0.0.1:1/')
            self.end_headers()
        else:
            raw = b'<html>' if step == 'html' else json.dumps({'ok': step == 'ok', 'error': '金鑰錯誤', 'bridges': []}).encode()
            self.send_response(step if isinstance(step, int) else 200)
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)


class CloudCallTests(unittest.TestCase):
    def setUp(self):
        Handler.plan, Handler.seen = [], []
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}/'
        patcher = mock.patch.object(cloud_call, 'RETRY_WAIT', 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = GoogleSheetClient(self.url, timeout=0.4)

    def test_read_retried_once(self):
        for step in ('drop', 'slow', 503, 'gone'):
            Handler.plan, Handler.seen[:] = [step], []
            self.assertTrue(self.client.list_bridges()['ok'], step)
            self.assertEqual(len(Handler.seen), 2, step)
        Handler.plan, Handler.seen[:] = ['drop', 'drop', 'drop'], []
        with self.assertRaises(GoogleSyncError) as caught:
            self.client.get_stats()                          # 連不上時不再改用另一種方式重讀
        self.assertEqual(len(Handler.seen), 2)
        self.assertNotIn('可能已經寫入', str(caught.exception))

    def test_refused_answer_not_retried(self):
        Handler.plan = ['no']
        with self.assertRaisesRegex(GoogleSyncError, '金鑰錯誤'):
            self.client.ping()
        self.assertEqual(len(Handler.seen), 1)

    def test_write_never_resent(self):
        rules = RulesCloudClient(self.url, timeout=0.4)
        for step in ('drop', 'slow', 503, 'gone', 'html'):
            Handler.plan, Handler.seen[:] = [step], []
            with self.assertRaisesRegex(GoogleSyncError, '可能已經寫入'):
                self.client._call({'action': 'sync_bridge'})
            self.assertEqual(Handler.seen, ['sync_bridge'])
            Handler.plan, Handler.seen[:] = [step], []
            with self.assertRaisesRegex(RulesCloudError, '可能已經寫入'):
                rules.append_rules([])
            self.assertEqual(Handler.seen, ['append_rules'])

    def test_write_that_never_left_is_not_unclear(self):
        with self.assertRaises(GoogleSyncError) as caught:
            GoogleSheetClient('http://127.0.0.1:1/')._call({'action': 'sync_bridge'})
        self.assertNotIn('可能已經寫入', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
