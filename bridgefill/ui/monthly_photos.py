"""工作月報右下角：護欄照片暫存的用量與清理（獨立元件，不是 Mixin）。只動月報自己下載的照片，不碰其他暫存與已產出的文件。"""
from __future__ import annotations

from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from ..core.picture_cache import clean, human_size, monthly_photo_root, stats


class MonthlyPhotoStore(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.button = QPushButton('清理護欄照片')
        self.button.setToolTip('刪除月報下載的護欄照片；已產出的文件不受影響，需要時會重新下載。\n'
                               '自動清理的天數在「其他功能 → 設定 → 照片暫存管理」調整')
        self.button.clicked.connect(self.clean)
        lay.addWidget(self.label)
        lay.addWidget(self.button)

    def root(self):
        return monthly_photo_root(getattr(self.win, 'store_dir', self.win.scan_dir))

    def refresh(self):
        count, size = stats(self.root())
        self.label.setText(f'護欄照片暫存 {count} 張' + (f'（{human_size(size)}）' if count else ''))
        self.button.setEnabled(count > 0)

    def clean(self):
        count, size = stats(self.root())
        if count and QMessageBox.question(
                self, '清理護欄照片', f'刪除月報下載的 {count} 張護欄照片（{human_size(size)}）？\n'
                '已產出的月報與附件都保留；下次產出需要時會重新下載。') == QMessageBox.StandardButton.Yes:
            removed, freed = clean(self.root())
            self.win.log(f'[工作月報] 清理護欄照片 {removed} 張（釋放 {human_size(freed)}）'
                         + (f'，{count - removed} 張正在使用，沒有刪除' if removed < count else ''))
        self.refresh()
