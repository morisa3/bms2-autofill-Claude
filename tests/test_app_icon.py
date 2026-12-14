"""7.4.001：程式圖示（exe 檔案圖示＋所有視窗左上角與工作列）。"""
import os
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parents[1]


class AppIconTests(unittest.TestCase):
    def test_icon_files_and_packaging(self):
        from PIL import Image
        ico = Image.open(ROOT / 'packaging' / 'app.ico')
        self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= set(ico.info['sizes']))
        workflow = (ROOT / '.github' / 'workflows' / 'build-windows.yml').read_text(encoding='utf-8')
        self.assertIn('--icon packaging/app.ico', workflow)
        self.assertIn('bridgefill/ui/app_icon.png;bridgefill/ui', workflow)

    def test_apply_sets_window_icon(self):
        from PySide6.QtWidgets import QApplication
        from bridgefill.ui.app_icon import ICON_PATH, apply_app_icon
        app = QApplication.instance() or QApplication([])
        self.assertTrue(ICON_PATH.is_file())
        self.assertTrue(apply_app_icon(app))
        self.assertFalse(app.windowIcon().isNull())


if __name__ == '__main__':
    unittest.main()
