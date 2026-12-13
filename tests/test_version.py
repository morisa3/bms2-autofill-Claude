"""版本號檔案不可為空，且與版本紀錄、操作說明一致（4.5.001.0 曾因 version.py 被清空而無法啟動）。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import bump_version  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_version_matches_docs(self):
        from bridgefill.version import VERSION
        self.assertRegex(VERSION, r'^[56]\.\d+\.\d{3}\.0$')
        log = (ROOT / 'templates' / 'docs' / '版本紀錄.md').read_text(encoding='utf-8')
        self.assertEqual(re.search(r'^\| (\d+\.\d+\.\d{3}\.0) \|', log, re.M)[1], VERSION)
        guide = (ROOT / 'templates' / 'docs' / '操作說明.md').read_text(encoding='utf-8')
        self.assertIn(f'適用版本：{VERSION}', guide)

    def test_all_files_carry_same_version(self):
        """README、version_info.txt（含 FileVersion 字串）等所有版本字串都要和 version.py 一致。"""
        from bridgefill.version import VERSION
        self.assertEqual(bump_version.sync(VERSION, write=False), [])

    def test_bump_updates_every_file(self):
        """在複本上改版：所有檔案換成新版號、版本紀錄最上面加一列，且換行格式不變。"""
        import shutil
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for rel in ('bridgefill/version.py', 'packaging/version_info.txt', 'README.md'):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / rel, root / rel)
            shutil.copytree(ROOT / 'templates' / 'docs', root / 'templates' / 'docs')
            before = (root / 'README.md').read_bytes().count(b'\r\n')
            self.assertTrue(bump_version.add_log_row('6.99.001.0', '修正', '測試', root))
            bump_version.sync('6.99.001.0', root)
            self.assertEqual(bump_version.sync('6.99.001.0', root, write=False), [])
            self.assertEqual(bump_version.current_version(root), '6.99.001.0')
            self.assertIn("filevers=(6, 99, 1, 0)", (root / 'packaging/version_info.txt').read_text(encoding='utf-8'))
            self.assertEqual((root / 'README.md').read_bytes().count(b'\r\n'), before)

    def test_main_window_imports(self):
        from bridgefill.ui import main_window
        self.assertTrue(main_window.APP_RELEASE)


class AdviceOptionTests(unittest.TestCase):
    """建議選項：「列入颱洪期間應注意橋梁」排第一；舊草稿載入時換成新選項（2026-11-27）。"""

    def test_order_and_upgrade(self):
        from bridgefill.core.opinion import ADVICE, TEMPLATES, choices, upgrade_saved
        self.assertTrue(ADVICE.startswith('【列入颱洪期間應注意橋梁／一年內維修'))
        self.assertTrue(any(ADVICE in t for t in TEMPLATES))
        old = '建議【一年內維修並於維修前列入颱洪期間應注意橋梁／辦理詳細檢測／定期觀測河床變化】。'
        items, values = upgrade_saved([{'text': old, 'custom': ''}], {old[2:-1]: '辦理詳細檢測'})
        self.assertEqual(items[0]['text'], f'建議{ADVICE}。')
        self.assertEqual(values, {ADVICE: '辦理詳細檢測'})
