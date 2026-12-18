"""④「照片處理」視窗：列出網站照片簿本期全部照片（縮圖、標題、日期、說明），標出對應六張基本照片的格子與多出的照片
（例：多傳的漏電檢測照）。程式不刪除網站照片：按「在網站開啟照片簿」由使用者自己在網站刪除，刪完按「重新讀取」確認。
視窗不鎖住主畫面，可以一邊看清單一邊操作左側網站。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from . import theme
from .photo_panel import thumbnail

CARD_THUMB = (240, 170)
OK_FG, EXTRA_FG = '#1b5e20', '#b45309'


def summary_text(roles):
    extra = sum(1 for _p, slot, _r in roles if not slot)
    if not roles:
        return '照片簿沒有本期照片。'
    if not extra:
        return f'✓ 本期照片 {len(roles)} 張，都對應到六張基本照片，沒有多出的照片。'
    return (f'⚠ 本期照片 {len(roles)} 張，其中 {extra} 張不在六張基本照片中（橘色標示）。'
            '程式不會刪除網站照片：請按「在網站開啟照片簿」，在左側網站刪除不需要的照片，完成後按「重新讀取照片簿」確認。'
            '多出與否依標題判斷，刪除前請看清楚照片內容。')


class PhotoManageDialog(QDialog):
    """roles：bridge_photos.photo_roles() 的結果；files：{照片 id 或標題: 縮圖檔路徑}。
    open_list()：左側網站開啟照片簿；open_photo(photo)：左側網站開啟這張照片的編輯頁；reload()：重新讀取並回傳 (roles, files)。"""

    def __init__(self, parent, bridge, roles, files, open_list, open_photo, reload):
        super().__init__(parent)
        self.setWindowTitle(f'照片處理｜{bridge}')
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(820, 640)
        self._open_photo, self._reload = open_photo, reload
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.grid_host)
        self.list_button = QPushButton('在網站開啟照片簿')
        self.list_button.setToolTip('左側網站開啟這座橋的照片簿列表，在網站上自行刪除不需要的照片（程式不刪除）')
        self.list_button.clicked.connect(open_list)
        self.reload_button = QPushButton('↻ 重新讀取照片簿')
        self.reload_button.setToolTip('在網站刪除後按此重新讀取，確認剩下的照片')
        self.reload_button.clicked.connect(self.reload)
        close = QPushButton('關閉')
        close.clicked.connect(self.close)
        buttons = QHBoxLayout()
        buttons.addWidget(self.list_button)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(scroll, 1)
        layout.addLayout(buttons)
        self.cards = []
        self.show_roles(roles, files)

    def show_roles(self, roles, files):
        for card in self.cards:
            card.setParent(None)
            card.deleteLater()
        self.cards = []
        self.roles = list(roles)
        extra = any(not slot for _p, slot, _r in self.roles)
        self.summary.setText(summary_text(self.roles))
        self.summary.setStyleSheet(f"color:{theme.adapt_fg(EXTRA_FG if extra else OK_FG)}; font-weight:bold;")
        for n, (photo, slot, reason) in enumerate(self.roles):
            card = self._card(photo, slot, reason, files.get(photo_key(photo), ''))
            self.grid.addWidget(card, n // 3, n % 3, Qt.AlignmentFlag.AlignTop)
            self.cards.append(card)

    def _card(self, photo, slot, reason, path):
        card = QFrame()
        card.setObjectName('PhotoManageCard')
        color = theme.adapt_fg(OK_FG if slot else EXTRA_FG)
        card.setStyleSheet(f'QFrame#PhotoManageCard {{ border:2px solid {color}; border-radius:6px; }}')
        box = QVBoxLayout(card)
        box.setContentsMargins(6, 6, 6, 6)
        picture = QLabel()
        picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture.setMinimumSize(*CARD_THUMB)
        pixmap = thumbnail(path, CARD_THUMB) if path else None
        if pixmap is not None:
            picture.setPixmap(pixmap)
        else:
            picture.setText('（沒有縮圖）')
        title = QLabel(f"<b>{photo.get('title', '')}</b>　{photo.get('date', '')}")
        title.setWordWrap(True)
        role = QLabel(f'✓ 對應：{slot}' if slot else f'⚠ 多出的照片：{reason}')
        role.setWordWrap(True)
        role.setStyleSheet(f'color:{color}; font-weight:bold;')
        box.addWidget(picture)
        box.addWidget(title)
        if photo.get('note'):
            note = QLabel(f"說明：{photo['note']}")
            note.setWordWrap(True)
            box.addWidget(note)
        box.addWidget(role)
        if photo.get('edit_url'):
            button = QPushButton('在網站開啟這張')
            button.setToolTip('左側網站開啟這張照片的頁面（程式不刪除，請自行在網站操作）')
            button.clicked.connect(lambda _=False, p=photo: self._open_photo(p))
            box.addWidget(button)
        return card

    def reload(self):
        result = self._reload()
        if result is not None:
            self.show_roles(*result)


def photo_key(photo):
    return photo.get('id') or f"{photo.get('date', '')}:{photo.get('title', '')}"
