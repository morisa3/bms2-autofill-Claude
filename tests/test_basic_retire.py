"""8.4：重新掃描基本資料後刪掉同一座橋較舊的基本資料檔（同名不同座不刪；舊檔的橋孔結構併進新檔）。"""
import json
import tempfile
import unittest
from pathlib import Path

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
            old_flat = write(folder / '2025-05-01-甲橋-基本資料.json', {'bridge_name': '甲橋'})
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
            write(folder / '2025-05-01-乙橋-基本資料.json', {'values': {}, 'structures': []})
            new = write(folder / '2026-12-01-乙橋-基本資料.json', {'values': {'bridge_name': '乙橋'}, 'structures': [1]})
            self.assertEqual(Host().retire_old_basic(new, '乙橋'), 1)
            self.assertEqual(json.loads(new.read_text(encoding='utf-8'))['structures'], [1])


if __name__ == '__main__':
    unittest.main()
