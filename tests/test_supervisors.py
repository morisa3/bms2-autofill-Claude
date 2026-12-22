"""單位主管對照存在 user_data\\keys：程式內不附名單、換版自動讀取、舊設定搬移。"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from bridgefill.core import supervisors as sup
from bridgefill.core.key_loader import load_keys_from_folder

ONE, TWO = {'王測試': ['甲縣政府', '乙縣政府']}, {'李測試': ['丙縣政府']}


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'keys' / sup.SUPERVISOR_FILE

    def test_no_builtin_names(self):
        self.assertEqual(sup.load(self.path), {})

    def test_save_load_and_any_file_name(self):
        sup.save(self.path, ONE)
        self.assertEqual(sup.load(self.path), ONE)
        other = self.path.with_name('同事給的.json')
        sup.save(other, TWO)
        os.utime(self.path, ns=(1, 1))
        self.assertEqual(sup.load(self.path), TWO)                       # 多份時用最新的
        (self.path.parent / '壞檔.json').write_text('{', encoding='utf-8')
        (self.path.parent / '連線.json').write_text('{"type": "x", "supervisors": {}}', encoding='utf-8')
        self.assertEqual(sup.load(self.path), TWO)
        for bad in ({}, {'': ['甲縣政府']}, {'王測試': []}):
            with self.assertRaises(ValueError):
                sup.save(self.path, bad)

    def test_migrate_old_file_once(self):
        old = self.root / 'supervisors.json'
        old.write_text(json.dumps(ONE, ensure_ascii=False), encoding='utf-8')
        self.assertTrue(sup.migrate(self.path, [self.root / '沒有.json', old]))
        self.assertEqual((sup.load(self.path), old.exists()), (ONE, False))
        old.write_text(json.dumps(TWO, ensure_ascii=False), encoding='utf-8')
        self.assertFalse(sup.migrate(self.path, [old]))                  # 已有新設定：不覆蓋
        self.assertEqual(sup.load(self.path), ONE)

    def test_key_folder_recognizes_file(self):
        sup.save(self.path, ONE)
        settings, result = load_keys_from_folder(self.path.parent, {})
        self.assertEqual((result.supervisors, result.ignored), (1, []))
        self.assertIn('單位主管', result.summary())
        self.assertNotIn('王測試', json.dumps(settings, ensure_ascii=False) + result.summary())
        self.assertEqual(load_keys_from_folder(self.path.parent, settings)[1].summary(), '')   # 沒變動不重複提示


if __name__ == '__main__':
    unittest.main()
