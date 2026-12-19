"""選錯總表下載：放進其他總表資料夾、ID 相同的檔案，確認後移回目前總表（移動不留副本，本期檔總表名稱一併更正）。"""
import json
import tempfile
import unittest
from pathlib import Path

from bridgefill.core import store_organize as so
from bridgefill.core.storage import scan_bucket, temp_bucket

GOV, RIGHT, WRONG = '雲林縣政府', '115年北雲林自檢橋梁總表', '115年度北雲林待檢核橋梁總表'


def scan(ident, book='', sheet=''):
    return {'header': {'橋梁名稱': '甲橋', '管理機關': GOV, '總表名稱': book, '總表鄉鎮': sheet},
            'rows': [{'keys': {'inventory_id': ident}}]}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


class OtherBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store, self.scan_dir, self.temp = root / 'scan', root / 'temp' / 'scan', root / 'temp'
        self.scan_dir.mkdir(parents=True)
        self.bridges = [{'sheet': '13.莿桐', 'name': '甲橋', 'inventory_id': '111'}]

    def tearDown(self):
        self.tmp.cleanup()

    def wrong(self, kind, folder, name, data):
        base = scan_bucket(self.store, GOV, '待檢核', folder, WRONG) if kind == 'scan' else \
            temp_bucket(self.temp, GOV, '待檢核', folder, WRONG)
        return write(base / name, data)

    def test_moves_back_with_siblings_and_retags(self):
        prior = self.wrong('scan', 'pre-brigdedata', '2024-05-11-甲橋-前期.json', scan('111'))
        basic = self.wrong('scan', 'pre-brigdeFEdata', '2026-03-01-甲橋-基本資料.json', {'county': '雲林縣'})
        now = self.wrong('temp', 'now-brigdedata', '2026-03-01-甲橋-本期.json', scan('111', WRONG, '待檢核'))
        check = self.wrong('temp', 'now-check', '2026-03-01-甲橋-核對.json', {'bridge': '甲橋'})
        fill = self.wrong('temp', 'now-check', '2026-03-01-甲橋-填寫.json', {'filled': 1})
        done = self.wrong('temp', 'now-output', '2026-03-01-甲橋-完成.json', {'ok': True})
        other = self.wrong('temp', 'now-check', '2026-03-01-乙橋-核對.json', {'bridge': '乙橋'})

        self.assertEqual(so.plan(self.bridges, self.store, self.scan_dir, book=RIGHT)[0], [])   # 預設不碰其他總表
        moves = so.plan_other_books(self.bridges, self.store, self.scan_dir, RIGHT)
        self.assertEqual({m[0] for m in moves}, {prior, basic, now, check, fill, done})
        self.assertEqual({m[2] for m in moves}, {WRONG})
        moved, notes = so.apply([(s, t) for s, t, _ in moves], book=RIGHT)
        self.assertEqual((moved, notes), (6, []))
        for path in (prior, basic, now, check, fill, done):
            self.assertFalse(path.exists())                                      # 移動，不留副本
        self.assertTrue(other.exists())
        new_now = temp_bucket(self.temp, GOV, '13.莿桐', 'now-brigdedata', RIGHT) / now.name
        header = json.loads(new_now.read_text(encoding='utf-8'))['header']
        self.assertEqual((header['總表名稱'], header['總表鄉鎮']), (RIGHT, '13.莿桐'))
        self.assertTrue((temp_bucket(self.temp, GOV, '13.莿桐', 'now-output', RIGHT) / done.name).exists())
        self.assertTrue((scan_bucket(self.store, GOV, '13.莿桐', 'pre-brigdeFEdata', RIGHT) / basic.name).exists())

    def test_id_must_match(self):
        """同名但 ID 不同（另一座同名橋）不搬；基本資料沒有 ID 相符的前期或本期也不搬。"""
        self.wrong('scan', 'pre-brigdedata', '2024-05-11-甲橋-前期.json', scan('999'))
        self.wrong('temp', 'now-brigdedata', '2026-03-01-甲橋-本期.json', scan(''))
        self.wrong('scan', 'pre-brigdeFEdata', '2026-03-01-甲橋-基本資料.json', {'county': '雲林縣'})
        self.assertEqual(so.plan_other_books(self.bridges, self.store, self.scan_dir, RIGHT), [])
        self.assertEqual(so.plan_other_books(self.bridges, self.store, self.scan_dir, ''), [])   # 不分總表：不處理

    def test_duplicate_after_retag_is_removed(self):
        """目標已有同一份本期（只差總表名稱）：更正後內容相同，刪掉多的那份。"""
        now = self.wrong('temp', 'now-brigdedata', '2026-03-01-甲橋-本期.json', scan('111', WRONG, '待檢核'))
        target = temp_bucket(self.temp, GOV, '13.莿桐', 'now-brigdedata', RIGHT) / now.name
        target.parent.mkdir(parents=True)
        source_copy = dict(scan('111', RIGHT, '13.莿桐'))
        from bridgefill.core.storage import atomic_write_json
        atomic_write_json(target, source_copy, indent=2, ensure_ascii=False, default=str)
        moves = so.plan_other_books(self.bridges, self.store, self.scan_dir, RIGHT)
        self.assertEqual(so.apply([(s, t) for s, t, _ in moves], book=RIGHT), (1, []))
        self.assertFalse(now.exists())

    def test_same_book_sheet_move_takes_fill_and_done(self):
        """同一份總表內換鄉鎮工作表：本期的填寫、完成檔跟著搬，總表鄉鎮更正。"""
        base = temp_bucket(self.temp, GOV, '待檢核', 'now-brigdedata', RIGHT)
        now = write(base / '2026-03-01-甲橋-本期.json', scan('111', RIGHT, '待檢核'))
        fill = write(base.parent / 'now-check' / '2026-03-01-甲橋-填寫.json', {'filled': 1})
        done = write(base.parent / 'now-output' / '2026-03-01-甲橋-完成.json', {'ok': True})
        moves, _notes = so.plan(self.bridges, self.store, self.scan_dir, GOV, book=RIGHT)
        self.assertEqual({s for s, _ in moves}, {now, fill, done})
        so.apply(moves, book=RIGHT)
        new_now = temp_bucket(self.temp, GOV, '13.莿桐', 'now-brigdedata', RIGHT) / now.name
        self.assertEqual(json.loads(new_now.read_text(encoding='utf-8'))['header']['總表鄉鎮'], '13.莿桐')
        self.assertFalse(fill.exists() or done.exists())


class SessionBookTests(unittest.TestCase):
    def test_folder_wins_over_recorded_book(self):
        """本期檔被搬到別份總表的資料夾（手動或舊版歸類）：歷史紀錄依所在資料夾分組，不再依檔內舊的總表名稱。"""
        from bridgefill.core.review import session_book
        root = Path('temp')
        moved = temp_bucket(root, GOV, '03.虎尾', 'now-brigdedata', RIGHT) / '2026-11-05-甲橋-本期.json'
        self.assertEqual(session_book(moved, root, {'總表名稱': WRONG}), RIGHT)
        self.assertEqual(session_book(moved, root, {'總表名稱': RIGHT}), RIGHT)
        self.assertEqual(session_book(moved, root, {}), RIGHT)
        xlsx = temp_bucket(root, GOV, '03.虎尾', 'now-brigdedata', RIGHT + '.xlsx') / moved.name
        self.assertEqual(session_book(xlsx, root, {'總表名稱': RIGHT + '.xlsx'}), RIGHT + '.xlsx')   # 同一份：保留完整名稱
        legacy = root / GOV / '03.虎尾' / 'now-brigdedata' / moved.name        # 舊版沒有總表層：看檔內記錄
        self.assertEqual(session_book(legacy, root, {'總表名稱': WRONG}), WRONG)


if __name__ == '__main__':
    unittest.main()
