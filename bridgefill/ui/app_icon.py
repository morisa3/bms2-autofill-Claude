"""程式圖示：所有視窗左上角與工作列共用（圖檔由 packaging/make_icon.py 產生，樣式 A 藍底白橋）。"""
from __future__ import annotations

import sys
from pathlib import Path

ICON_PATH = Path(__file__).with_name('app_icon.png')
APP_ID = 'BridgeFill.BridgeInspectionHelper'


def apply_app_icon(app) -> bool:
    """設定整個程式的視窗圖示；Windows 另設 AppUserModelID，工作列才會顯示本程式圖示並正確分組。"""
    if sys.platform == 'win32':
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    if not ICON_PATH.is_file():
        return False
    from PySide6.QtGui import QIcon
    icon = QIcon(str(ICON_PATH))
    if icon.isNull():
        return False
    app.setWindowIcon(icon)
    return True
