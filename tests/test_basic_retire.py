"""8.4：重新掃描基本資料後刪掉同一座橋較舊的基本資料檔（同名不同座不刪；舊檔的橋孔結構併進新檔）。"""
import json
import tempfile
import unittest
from pathlib import Path

from bridgefill.core.basic_files import basic_target, pick_basic
from bridgefill.core.scan_index import ScanIndex
from bridgefill.core.storage import BASIC_FOLDER, PRIOR_FOLDER
from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin


class Host(ScanPipelineMixin):
    def __init__(self):
        self.logs = []

    def log(self, message):
        self.logs.append(message)


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


class RetireOldBasicTests(unittest.TestCase):
    def test_keeps_only_newest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old_full = write(folder / '2024-05-01-甲橋-基本資料.json',
                             {'values': {'bridge_name': '甲橋'}, 'structures': [{'extended_id': '7'}], 'inventory_id': '111'})
            old_flat = write(folder / '2025-05-01-甲橋-基本資料.json', {'bridge_name': '甲橋', 'cad': {'系統ID': '111'}})   # 沒記錄 ID，但網頁欄位有
            other = write(folder / '2023-05-01-甲橋-基本資料.json', {'bridge_name': '甲橋', 'inventory_id': '999'})
            near = write(folder / '2024-05-01-甲橋-2-基本資料.json', {'bridge_name': '甲橋-2'})
            new = write(folder / '2026-12-01-甲橋-基本資料.json', {'bridge_name': '甲橋', 'inventory_id': '111'})
            self.assertEqual(Host().retire_old_basic(new, '甲橋'), 2)
            self.assertFalse(old_full.exists() or old_flat.exists())
            self.assertTrue(other.exists() and near.exists())                  # 同名不同座、其他橋名不刪
            data = json.loads(new.read_text(encoding='utf-8'))
            self.assertEqual(data['structures'], [{'extended_id': '7'}])        # 舊檔的橋孔結構併進新檔
            self.assertEqual(data['values']['bridge_name'], '甲橋')
            self.assertEqual(data['inventory_id'], '111')

    def test_full_new_file_not_wrapped(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write(folder / '2025-05-01-乙橋-基本資料.json', {'values': {'total_length': '12', 'distribution': '12'}, 'structures': []})
            new = write(folder / '2026-12-01-乙橋-基本資料.json', {'values': {'total_length': '12', 'distribution': '12'}, 'structures': [1]})
            self.assertEqual(Host().retire_old_basic(new, '乙橋'), 1)
            self.assertEqual(json.loads(new.read_text(encoding='utf-8'))['structures'], [1])

    def test_unknown_old_file_kept(self):
        """舊檔完全沒有系統ID、內容也不同：可能是另一座同名橋，保留並記錄。"""
        with tempfile.TemporaryDirectory() as tmp:
            folder, host = Path(tmp), Host()
            old = write(folder / '2025-05-01-甲橋-基本資料.json', {'total_length': '8', 'distribution': '8'})
            new = write(folder / '2026-12-01-甲橋-基本資料.json', {'total_length': '12', 'distribution': '12', 'inventory_id': '222'})
            self.assertEqual(host.retire_old_basic(new, '甲橋'), 0)
            self.assertTrue(old.exists())
            self.assertIn('先保留', host.logs[-1])


class SameNameTests(unittest.TestCase):
    """同鄉鎮同名的兩座橋（改建換新 ID）：同一天存檔不互相覆蓋，讀取依 ID 取對的那份。"""

    def save(self, folder, ident, length, day='2026-12-20'):
        data = {'bridge_name': '甲橋', 'total_length': length, 'inventory_id': ident}
        path = write(basic_target(folder / f'{day}-甲橋-基本資料.json', data), data)
        Host().retire_old_basic(path, '甲橋')
        return path

    def names(self, folder):
        return sorted(p.name for p in folder.iterdir())

    def test_same_day_two_bridges(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            first, second = self.save(folder, '111', '8'), self.save(folder, '222', '12')
            self.assertEqual(self.names(folder), ['2026-12-20-222-甲橋-基本資料.json', '2026-12-20-甲橋-基本資料.json'])
            self.assertEqual((self.save(folder, '222', '13'), self.save(folder, '111', '9')), (second, first))   # 重掃更新自己的檔
            self.assertEqual(len(self.names(folder)), 2)
            for ident, length in (('111', '9'), ('222', '13')):
                self.assertEqual(pick_basic([first, second], ident)[1]['total_length'], length)
            self.assertEqual(pick_basic([first], '333'), (None, {}))                      # 只有別座橋的：不用

    def test_rescan_later_removes_own_old_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.save(folder, '111', '8')
            self.save(folder, '222', '12')
            self.save(folder, '222', '12', '2026-12-21')
            self.assertEqual(self.names(folder), ['2026-12-20-甲橋-基本資料.json', '2026-12-21-甲橋-基本資料.json'])
            self.save(folder, '111', '8', '2026-12-21')
            self.assertEqual(self.names(folder), ['2026-12-21-111-甲橋-基本資料.json', '2026-12-21-甲橋-基本資料.json'])

    def test_number_prefixed_name_is_another_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            other = write(folder / '2026-12-01-1-甲橋-基本資料.json', {'bridge_name': '1-甲橋', 'inventory_id': '999'})
            self.save(folder, '111', '8')
            self.assertTrue(other.exists())

    def test_scan_index_matches_by_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / 'scan'
            prior, basic = (store / '甲縣' / '乙鄉' / f for f in (PRIOR_FOLDER, BASIC_FOLDER))
            prior.mkdir(parents=True), basic.mkdir(parents=True)
            for ident, date in (('111', '2024-01-01'), ('222', '2024-02-02')):
                write(prior / f'{date}-甲橋-前期.json', {'header': {'橋梁名稱': '甲橋', '檢測日期': date},
                                                      'rows': [{'component': '主梁', 'keys': {'inventory_id': ident}, 'defects': []}]})
            paths = {'111': self.save(basic, '111', '8'), '222': self.save(basic, '222', '12')}
            index = ScanIndex(Path(tmp) / 'index.json')
            entries = index.discover_priors(store, None)
            self.assertEqual({e['inventory_id']: e['basic_path'] for e in entries}, paths)


if __name__ == '__main__':
    unittest.main()
