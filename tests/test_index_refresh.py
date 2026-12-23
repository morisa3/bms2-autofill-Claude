"""8.7.002：完成檔索引新增二代系統ID 後，舊版留下的索引要重建，同名新橋才不會沿用舊橋的下橋路徑。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from bridgefill.core.scan_index import ScanIndex


class OldIndexTests(unittest.TestCase):
    def test_index_without_ids_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as folder:
            temp, cache = Path(folder) / 'temp', Path(folder) / 'index.json'
            done = temp / '某縣' / '01.甲鎮' / 'now-output' / '2026-12-01-甲橋-完成.json'
            done.parent.mkdir(parents=True)
            done.write_text(json.dumps({'bridge': '甲橋', 'inventory_id': '901', 'current_date': '2026-12-01',
                                        'access': {'access_path': '舊橋路徑'}}, ensure_ascii=False), encoding='utf-8')
            hour_ago = time.time() - 3600
            os.utime(done, (hour_ago, hour_ago))
            index = ScanIndex(cache)
            self.assertEqual(index.find_completed_access('甲橋', temp, '901'), ('舊橋路徑', ''))
            files = {k: {f: v for f, v in r.items() if f != 'inventory_id'} for k, r in index._files.items()}
            cache.write_text(json.dumps({'version': 4, 'files': files}, ensure_ascii=False), encoding='utf-8')   # 8.6 留下的索引
            self.assertEqual(ScanIndex(cache).find_completed_access('甲橋', temp, '902'), ('', ''))
            self.assertEqual(ScanIndex(cache).find_completed_access('甲橋', temp, '901'), ('舊橋路徑', ''))


if __name__ == '__main__':
    unittest.main()
