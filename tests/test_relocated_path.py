"""8.2.001：設定裡的路徑搬到新版程式資料夾後仍可用（例：把 8.0 版的 layout.json 搬到新版，資料下載仍輸出到舊版 output）。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bridgefill.core import local_files


class RelocatedPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.app, self.old = root / 'v8.2', root / 'v8.0'
        for base in (self.app, self.old):
            (base / 'output' / 'FE_output').mkdir(parents=True)
            (base / 'templates' / 'sheets').mkdir(parents=True)
        patcher = mock.patch.object(local_files, 'APP_DIR', self.app)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_old_version_output_moves_to_current(self):
        old_out = self.old / 'output' / 'FE_output'
        self.assertEqual(local_files.relocated_path(str(old_out), prefer_current=True), self.app / 'output' / 'FE_output')
        self.assertEqual(local_files.relocated_path(r'C:\bms\v8.0\output\FE_output', prefer_current=True),
                         self.app / 'output' / 'FE_output')            # Windows 路徑、舊版資料夾已刪
        self.assertEqual(local_files.relocated_path(str(old_out)), old_out)   # 舊檔仍在且不要求換：保留

    def test_missing_old_file_uses_current_copy(self):
        (self.app / 'templates' / 'sheets' / '總表.xlsx').write_text('x')
        old = self.old / 'templates' / 'sheets' / '總表.xlsx'
        self.assertEqual(local_files.relocated_path(str(old)), self.app / 'templates' / 'sheets' / '總表.xlsx')

    def test_portable_and_outside_paths(self):
        stored = local_files.stored_path(self.app / 'output' / 'FE_output')
        self.assertEqual(stored, '@app/output/FE_output')
        self.assertEqual(local_files.relocated_path(stored), self.app / 'output' / 'FE_output')
        self.assertEqual(local_files.relocated_path('D:/我的資料/輸出', prefer_current=True), Path('D:/我的資料/輸出'))
        self.assertIsNone(local_files.relocated_path(''))


if __name__ == '__main__':
    unittest.main()
