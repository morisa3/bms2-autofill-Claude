"""網站隱藏時，詳細區下方的「缺失照片」：直接抽出第二級頁的損壞照片顯示成縮圖（上排本期、下排前期），點照片放大。

全程唯讀：
- 沿用網站已登入的工作階段（複製瀏覽器 Cookie 到背景連線，只存在記憶體）。
- 只 GET 第二級缺失頁（唯讀清單內的網址）讀出照片網址，再 GET 圖片檔；不開任何修改／刪除連結，不送出。
- 非同步載入，不佔用掃描用的隱藏網頁，換筆時舊的結果直接丟棄。
"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QBuffer, QByteArray, QEvent, QObject, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkCookieJar, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from ..site.pages import parse_damage_photos, photo_kind
from ..site.scan import is_read_only_url
from .fetcher import is_login_redirect, is_read_only_image_url
from .ui_constants import open_photos

DECODE = QSize(360, 270)    # 縮圖解碼大小（照片區拉高時縮圖放大也清楚）
IMAGE_CACHE = 36            # 記憶體內保留的原圖張數（換回看過的缺失時不必重抓）
LOGIN_EXPIRED = '網站登入已逾時：請按左側「▶ 顯示網站」重新登入後，再按「重新載入」'


class PhotoGrabber(QObject):
    """背景唯讀抓取：第二級頁 → 照片網址、照片網址 → 圖檔位元組。"""

    def __init__(self, profile, parent=None):
        super().__init__(parent)
        self.nam = QNetworkAccessManager(self)
        self.jar = QNetworkCookieJar(self)
        self.nam.setCookieJar(self.jar)
        self.user_agent = ''
        self.pages = {}                       # 第二級頁網址 → [照片網址]
        self.images = OrderedDict()           # 照片網址 → bytes（LRU）
        if profile is not None:
            self.user_agent = profile.httpUserAgent()
            store = profile.cookieStore()
            store.cookieAdded.connect(self.jar.insertCookie)
            store.cookieRemoved.connect(self._forget_cookie)
            store.loadAllCookies()

    def _forget_cookie(self, cookie):
        """瀏覽器登出或過期移除的 Cookie，背景連線的記憶體副本也跟著拿掉（不影響網站）。"""
        self.jar.deleteCookie(cookie)

    def _request(self, url, done):
        req = QNetworkRequest(QUrl(url))
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        req.setTransferTimeout(30000)
        if self.user_agent:
            req.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, self.user_agent)
        reply = self.nam.get(req)

        def finished():
            data = bytes(reply.readAll().data())
            final = reply.url().toString()
            error = '' if reply.error() == QNetworkReply.NetworkError.NoError else reply.errorString()
            reply.deleteLater()
            done(data, final, error)

        reply.finished.connect(finished)

    def photo_urls(self, page_url, callback):
        """callback(urls, error)。"""
        if page_url in self.pages:
            callback(list(self.pages[page_url]), '')
            return
        if not is_read_only_url(page_url):
            callback([], f'不在唯讀清單，未開啟：{page_url}')
            return

        def done(data, final, error):
            if error:
                callback([], error)
                return
            html = data.decode('utf-8', errors='replace')
            if is_login_redirect(final, html, page_url):
                callback([], LOGIN_EXPIRED)
                return
            urls = parse_damage_photos(html, page_url)
            self.pages[page_url] = urls
            callback(list(urls), '')

        self._request(page_url, done)

    def image(self, url, callback):
        """callback(bytes, error)。"""
        if url in self.images:
            self.images.move_to_end(url)
            callback(self.images[url], '')
            return
        if not is_read_only_image_url(url):
            callback(b'', f'不在唯讀照片清單，未下載：{url}')
            return

        def done(data, final, error):
            if error:
                callback(b'', error)
                return
            head = data[:512].lstrip().lower()
            if not data or head.startswith((b'<!doctype', b'<html', b'<head', b'<script')):
                callback(b'', LOGIN_EXPIRED if b'login' in head or b'id="user"' in head else '下載到的不是照片檔')
                return
            self.images[url] = data
            while len(self.images) > IMAGE_CACHE:
                self.images.popitem(last=False)
            callback(data, '')

        self._request(url, done)


def load_pixmap(data, size=None):
    """位元組 → QPixmap；size 時以縮小解碼（JPEG 直接縮小讀，原圖數 MB 也快）。"""
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QBuffer.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    if size is not None:
        full = reader.size()
        if full.isValid():
            reader.setScaledSize(full.scaled(size, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return QPixmap.fromImage(image) if not image.isNull() else QPixmap()


def placeholder():
    pix = QPixmap(DECODE)
    pix.fill(QColor('#e2e8f0'))
    return pix


class PhotoRow(QWidget):
    """一期的照片列：標題列＋單排縮圖（橫向捲動；縮圖大小隨照片區高度自動調整）。"""

    opened = Signal(object, int)          # (PhotoRow, 第幾張)

    def __init__(self, label, color, line, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.banner = QLabel(label)
        self.banner.setStyleSheet(f'background:{color}; color:#1e293b; font-weight:bold; font-size:9pt; '
                                  f'padding:3px 8px; border-left:4px solid {line};')
        self._label = label
        lay.addWidget(self.banner)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(110)
        self.list.installEventFilter(self)
        self._fit_thumbs()
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.list.setToolTip('點照片放大')
        self.list.itemClicked.connect(lambda item: self.opened.emit(self, self.list.row(item)))
        self.list.itemActivated.connect(lambda item: self.opened.emit(self, self.list.row(item)))
        lay.addWidget(self.list, 1)
        self.urls = []

    def eventFilter(self, obj, event):
        if obj is self.list and event.type() == QEvent.Type.Resize:
            self._fit_thumbs()
        return super().eventFilter(obj, event)

    def _fit_thumbs(self):
        """縮圖高度＝清單可用高度扣掉說明文字與捲軸（4:3，90～270 像素）。"""
        bar = self.list.horizontalScrollBar().sizeHint().height()
        h = max(90, min(270, self.list.height() - bar - 34))
        size = QSize(h * 4 // 3, h)
        if size != self.list.iconSize():
            self.list.setIconSize(size)
            self.list.setGridSize(QSize(size.width() + 12, size.height() + 26))

    def set_message(self, text):
        self.urls = []
        self.list.clear()
        self.banner.setText(f'{self._label}　<span style="font-weight:normal;color:#64748b;">{text}</span>')

    def set_urls(self, urls):
        self.urls = list(urls)
        self.list.clear()
        mark = real = 0
        for url in self.urls:
            if photo_kind(url) == 'mark':
                mark += 1
                caption = '示意圖' if mark == 1 else f'示意圖 {mark}'
            else:
                real += 1
                caption = f'照片 {real}'
            item = QListWidgetItem(QIcon(placeholder()), caption)
            item.setToolTip(f'{caption}（點選放大）')
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.list.addItem(item)
        count = f'{len(self.urls)} 張' if self.urls else '網站上沒有損壞照片'
        self.banner.setText(f'{self._label}　<span style="font-weight:normal;color:#64748b;">{count}</span>')

    def set_thumb(self, index, pixmap):
        item = self.list.item(index)
        if item is not None and not pixmap.isNull():
            item.setIcon(QIcon(pixmap))

    def caption(self, index):
        item = self.list.item(index)
        return item.text() if item is not None else ''


class PhotoLightbox(QDialog):
    """放大檢視：可用 ← → 切換同一筆的照片（本期接前期），Esc 關閉。"""

    def __init__(self, strip):
        super().__init__(strip.window())
        self.strip = strip
        self.setWindowTitle('缺失照片')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.items = []
        self.index = 0
        self.pixmap = QPixmap()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.caption = QLabel('')
        self.caption.setStyleSheet('font-weight:bold;')
        self.image = QLabel('載入中…')
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(320, 240)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image.setStyleSheet('background:#0f172a; color:#e2e8f0;')
        bar = QHBoxLayout()
        self.back = QPushButton('◀ 上一張')
        self.forward = QPushButton('下一張 ▶')
        close = QPushButton('關閉')
        self.back.clicked.connect(lambda: self.step(-1))
        self.forward.clicked.connect(lambda: self.step(1))
        close.clicked.connect(self.close)
        bar.addWidget(self.caption, 1)
        for b in (self.back, self.forward, close):
            bar.addWidget(b)
        lay.addLayout(bar)
        lay.addWidget(self.image, 1)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=lambda: self.step(-1))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=lambda: self.step(1))
        screen = self.screen().availableGeometry() if self.screen() else None
        self.resize(int(screen.width() * 0.7), int(screen.height() * 0.8)) if screen else self.resize(1100, 800)

    def show_items(self, items, index):
        """items：[(期別, 說明, 網址)]。"""
        self.items = list(items)
        self.index = max(0, min(index, len(self.items) - 1))
        self._load()
        self.show()
        self.raise_()
        self.activateWindow()

    def step(self, delta):
        if self.items:
            self.index = (self.index + delta) % len(self.items)
            self._load()

    def _load(self):
        period, caption, url = self.items[self.index]
        self.caption.setText(f'{period}　{caption}　（{self.index + 1}／{len(self.items)}）　← → 切換')
        self.back.setEnabled(len(self.items) > 1)
        self.forward.setEnabled(len(self.items) > 1)
        self.pixmap = QPixmap()
        self.image.setText('載入中…')
        self.image.setPixmap(QPixmap())
        want = self.index

        def got(data, error):
            if want != self.index or self.items[want][2] != url:
                return
            self.pixmap = load_pixmap(data) if data else QPixmap()
            if self.pixmap.isNull():
                self.image.setText(error or '無法顯示這張照片')
            self._fit()

        self.strip.grabber.image(url, got)

    def _fit(self):
        if not self.pixmap.isNull():
            self.image.setPixmap(self.pixmap.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class PhotoStrip(QWidget):
    """缺失照片縮圖區（介面與 PhotoPane 相同：show_photo／has_photos／clear／release_views）。"""

    def __init__(self, main_window, profile, parent=None, grabber=None):
        super().__init__(parent)
        self.main_window = main_window
        self.grabber = grabber or PhotoGrabber(profile, self)
        self._prior_url = ''
        self._current_url = ''
        self._token = 0
        self.lightbox = None
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        bar = QFrame()
        bar.setObjectName('BasicBar')
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(8, 3, 8, 3)
        bar_lay.setSpacing(6)
        self.title_label = QLabel('缺失照片')
        self.title_label.setStyleSheet('font-weight:bold;')
        bar_lay.addWidget(self.title_label, 1)
        self.reload_button = QPushButton('重新載入')
        self.reload_button.setToolTip('重新從網站讀取這筆的照片（例如剛在網站上傳或重新登入後）')
        self.reload_button.clicked.connect(self.reload)
        self.btn_to_main = QPushButton('在網站開啟')
        self.btn_to_main.setToolTip('顯示網站並開啟這筆的第二級頁（要刪改照片時使用）')
        self.btn_to_main.clicked.connect(self._open_in_main)
        bar_lay.addWidget(self.reload_button)
        bar_lay.addWidget(self.btn_to_main)
        root.addWidget(bar)
        self.hint = QLabel('點「開啟缺失照片」或勾選「自動開啟」，這筆的照片會直接顯示在這裡（上排本期、下排前期，點照片放大）')
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setStyleSheet('color:#64748b; padding:18px;')
        root.addWidget(self.hint)
        self.current_row = PhotoRow('本期照片', '#e0f2fe', '#38bdf8')
        self.prior_row = PhotoRow('前期照片', '#fef3c7', '#f59e0b')
        for row in (self.current_row, self.prior_row):
            row.opened.connect(self._open)
            row.hide()
            root.addWidget(row, 1)
        self.reload_button.setEnabled(False)
        self.btn_to_main.setEnabled(False)

    # ── 與 PhotoPane 相同的介面 ──
    def show_photo(self, mode='current', *, prior_url='', current_url='', title='', photos_only=None):
        self._prior_url = str(prior_url or '').strip()
        self._current_url = str(current_url or '').strip()
        self.title_label.setText(title or '缺失照片')
        self.hint.hide()
        self.reload_button.setEnabled(True)
        self.btn_to_main.setEnabled(True)
        self._load()

    def has_photos(self):
        return bool(self._prior_url or self._current_url)

    def clear(self):
        self._token += 1
        self._prior_url = self._current_url = ''
        self.title_label.setText('缺失照片')
        for row in (self.current_row, self.prior_row):
            row.set_message('')
            row.hide()
        self.hint.show()
        self.reload_button.setEnabled(False)
        self.btn_to_main.setEnabled(False)

    def release_views(self):
        self._token += 1
        if self.lightbox is not None:
            self.lightbox.close()

    # ── 載入 ──
    def reload(self):
        for url in (self._prior_url, self._current_url):
            self.grabber.pages.pop(url, None)
        self._load()

    def _load(self):
        self._token += 1
        token = self._token
        for row, url, none in ((self.current_row, self._current_url, '這筆本期沒有建立（本期無照片）'),
                               (self.prior_row, self._prior_url, '本期新增，沒有前期照片')):
            row.show()
            if not url:
                row.set_message(none)
                continue
            row.set_message('讀取中…')
            self.grabber.photo_urls(url, lambda urls, error, r=row: self._got_urls(token, r, urls, error))

    def _got_urls(self, token, row, urls, error):
        if token != self._token:
            return
        if error:
            row.set_message(f'⚠ {error}')
            return
        row.set_urls(urls)
        for index, url in enumerate(urls):
            self.grabber.image(url, lambda data, err, r=row, i=index: self._got_image(token, r, i, data, err))

    def _got_image(self, token, row, index, data, error):
        if token != self._token:
            return
        if data:
            row.set_thumb(index, load_pixmap(data, DECODE))
        else:
            item = row.list.item(index)
            if item is not None:
                item.setToolTip(f'無法顯示：{error}')
                item.setText(f'{item.text()}（失敗）')

    # ── 放大 ──
    def _items(self):
        return [('本期', self.current_row.caption(i), u) for i, u in enumerate(self.current_row.urls)] + \
               [('前期', self.prior_row.caption(i), u) for i, u in enumerate(self.prior_row.urls)]

    def _open(self, row, index):
        if row is self.prior_row:
            index += len(self.current_row.urls)
        if self.lightbox is None:
            self.lightbox = PhotoLightbox(self)
        self.lightbox.show_items(self._items(), index)

    def _open_in_main(self):
        mw = self.main_window
        if mw is None or not self.has_photos():
            return
        mw.set_sites(prior=bool(self._prior_url), current=bool(self._current_url), open_default=False)
        if self._prior_url:
            open_photos(mw.prior_view, self._prior_url, photos_only=True)
        if self._current_url:
            open_photos(mw.view, self._current_url, photos_only=True)
