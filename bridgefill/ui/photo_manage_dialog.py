"""④「照片處理」視窗：列出網站照片簿本期全部照片（縮圖、標題、日期、說明），標出對應六張基本照片的格子與多出的照片
（例：多傳的漏電檢測照）。每張可按「刪除這張」：使用者逐張確認後由程式刪除這一張（刪錯可重新上傳），刪完自動重新讀取；
也可按「在網站開啟照片簿」自己在網站刪除。
視窗不鎖住主畫面，可以一邊看清單一邊操作左側網站。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from ..core.bridge_photos import photo_list_url
from ..core.fill import FillLog, fill_log_path
from . import theme
from .fetcher import SessionExpiredError
from .filler import FillError, SiteFiller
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
            '可在不需要的照片按「刪除這張」（確認後只刪這一張，刪完自動重新讀取），或到網站自行刪除。'
            '多出與否依標題判斷，刪除前請看清楚照片內容。')


class PhotoManageDialog(QDialog):
    """roles：bridge_photos.photo_roles() 的結果；files：{照片 id 或標題: 縮圖檔路徑}。
    open_list()：左側網站開啟照片簿；open_photo(photo)：左側網站開啟這張照片的編輯頁；reload()：重新讀取並回傳 (roles, files)；
    delete(photo, slot)：確認後刪除這一張並回傳重新讀取的 (roles, files)，取消或失敗未重讀回傳 None。"""

    def __init__(self, parent, bridge, roles, files, open_list, open_photo, reload, delete=None):
        super().__init__(parent)
        self.setWindowTitle(f'照片處理｜{bridge}')
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(820, 640)
        self._open_photo, self._reload, self._delete = open_photo, reload, delete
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
        self.list_button.setToolTip('左側網站開啟這座橋的照片簿列表，可在網站上自行操作')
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
            button.setToolTip('左側網站開啟這張照片的頁面')
            button.clicked.connect(lambda _=False, p=photo: self._open_photo(p))
            box.addWidget(button)
        if self._delete is not None and photo.get('id') and photo.get('delete_url'):
            remove = QPushButton('🗑 刪除這張')
            remove.setObjectName('PhotoDelete')
            remove.setToolTip('確認後由程式刪除網站照片簿上的這一張（只刪這張，刪完重新讀取核對；刪錯可重新上傳）')
            remove.setStyleSheet(f'QPushButton#PhotoDelete {{ color:{theme.adapt_fg("#b91c1c")}; font-weight:bold; }}')
            remove.clicked.connect(lambda _=False, p=photo, s=slot: self.delete(p, s))
            box.addWidget(remove)
        return card

    def delete(self, photo, slot):
        result = self._delete(photo, slot)
        if result is not None:
            self.show_roles(*result)

    def reload(self):
        result = self._reload()
        if result is not None:
            self.show_roles(*result)


def photo_key(photo):
    return photo.get('id') or f"{photo.get('date', '')}:{photo.get('title', '')}"


def delete_with_confirm(window, bridge, photo, slot, reload):
    """照片處理「刪除這張」：使用者確認這一張（縮圖、標題、日期）後才刪除；刪完重新讀取照片簿。回傳 reload() 的結果或 None。"""
    if window.busy:
        return None
    title, day = photo.get('title', ''), photo.get('date', '')
    warn = (f'這張目前對應六張基本照片的「{slot}」，刪除後這一格會缺照片。\n\n' if slot else '')
    box = QMessageBox(QMessageBox.Icon.Warning, '刪除網站照片',
                      f"{warn}確定要刪除網站照片簿上的這一張？\n\n標題：{title}\n拍照日期：{day}\n"
                      + (f"說明：{photo['note']}\n" if photo.get('note') else '')
                      + '\n只刪除這一張，刪除後會重新讀取照片簿核對；刪錯可以重新上傳。', parent=window)
    yes = box.addButton('刪除這張', QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(box.addButton('取消', QMessageBox.ButtonRole.RejectRole))
    box.exec()
    if box.clickedButton() is not yes:
        return None
    if window.filler is None:
        window.filler = SiteFiller(window.profile, window, delay_ms=window.fetcher.delay_ms, rewrite=window.fetcher.rewrite)
        window.watch_loading(window.filler.page, '填寫')
    log = FillLog(fill_log_path(window.review_dir, bridge.get('name', ''), bridge.get('date') or '照片'))
    item = {'id': photo.get('id', ''), 'title': title, 'date': day}
    window.set_busy(True)
    try:
        result = window.filler.delete_photo(photo_list_url(bridge.get('inventory') or ''), item, log)
    except (FillError, SessionExpiredError) as error:
        window.log(f'照片處理：刪除「{title}」（{day}）失敗：{error}')
        QMessageBox.warning(window, '刪除網站照片', f'「{title}」：{error}')
        result = ''
    finally:
        window.set_busy(False)
    if result:
        window.log(f'照片處理：刪除「{title}」（{day}，照片 ID {item["id"]}）：{result}')
        theme.show_toast(window, f'✓ 已刪除照片「{title}」', kind='success')
    return reload()
