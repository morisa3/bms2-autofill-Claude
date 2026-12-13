"""方案 B：網站隱藏時的 ① 核對缺失排版。

- 左側「▶ 顯示網站」窄邊；清單與詳細左右並排。
- 狀態膠囊與「確認全部」移到步驟列右側（只在 ① 顯示）；照片／重新掃描／篩選工具列移到清單上方標題列。
- 詳細下方顯示缺失照片面板（與浮動小窗同一套，共用已登入的網站工作階段；只在按開照片或勾「自動開啟」時載入）。
網站顯示時全部放回方案 A 的位置。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .ui_constants import OVERALL_CARDS


class SiteHiddenLayoutMixin:
    def site_hidden(self):
        """網站在主視窗內被隱藏（移到副螢幕不算）。"""
        return self.site_window is None and self.site_mode() == 'none'

    def apply_site_hidden_layout(self):
        """依網站是否隱藏切換方案 A／B 排版（7.2 起取代「工作區放右側／放下方」手動切換）。"""
        if not hasattr(self, 'site_rail'):
            return
        hidden = self.site_hidden()
        self.site_rail.setVisible(hidden)
        if hidden == getattr(self, '_site_hidden_layout', False):
            return
        self._site_hidden_layout = hidden
        self.check_parts.setOrientation(Qt.Orientation.Horizontal if hidden else Qt.Orientation.Vertical)
        total = sum(self.check_parts.sizes()) or 800
        self.check_parts.setSizes([int(total * (0.46 if hidden else 0.38)), int(total * (0.54 if hidden else 0.62))])
        self._move_chips(hidden)
        self._move_check_toolbar(hidden)
        self._show_photo_dock(hidden)
        self.update_list_title()

    # ── 狀態膠囊：方案 A 在篩選卡片，方案 B 在步驟列右側 ──
    def _move_chips(self, to_tabs):
        buttons = [self.status_buttons[k] for k in OVERALL_CARDS if k in self.status_buttons]
        if to_tabs:
            line = getattr(self, '_chips_corner', None)
            if line is None:
                line = QWidget()
                lay = QHBoxLayout(line)
                lay.setContentsMargins(0, 0, 4, 4)
                lay.setSpacing(5)
                self._chips_corner = line
            lay = line.layout()
            for b in buttons:
                lay.addWidget(b)
            lay.addSpacing(6)
            lay.addWidget(self.confirm_all_button)
            self.tabs.setCornerWidget(line, Qt.Corner.TopRightCorner)
            self.filter_card.hide()
            self._update_chips_corner()
        else:
            line = getattr(self, '_chips_corner', None)
            for b in buttons:
                self.status_cards_layout.addWidget(b)
                b.show()
            self.chips_row.addWidget(self.confirm_all_button, 0, Qt.AlignmentFlag.AlignTop)
            self.confirm_all_button.show()
            if line is not None:
                lay = line.layout()
                while lay.count():                    # 清掉留下的間距
                    lay.takeAt(0)
                line.hide()
            self.filter_card.show()
        self.status_cards_layout.invalidate()

    def _update_chips_corner(self, *_):
        line = getattr(self, '_chips_corner', None)
        if line is not None:
            line.setVisible(getattr(self, '_site_hidden_layout', False) and self.tabs.currentWidget() is self.check_page)

    # ── 工具列：方案 A 在篩選卡片，方案 B 在清單標題列 ──
    def _move_check_toolbar(self, to_list):
        if to_list:
            self.defect_list_head_box.addWidget(self.check_toolbar)
        else:
            self.filter_card_box.addWidget(self.check_toolbar)
        self.check_toolbar.show()
        self.defect_list_head.setVisible(to_list)

    def update_list_title(self):
        label = getattr(self, 'list_title', None)
        if label is not None:
            label.setText(f"<b>缺失清單</b>　<span style='color:#64748b;'>{self.table.rowCount()} 筆</span>")

    # ── 詳細下方的照片面板 ──
    def _show_photo_dock(self, on):
        if on and self.inline_photos is None:
            from .photo_popup import PhotoPane
            self.inline_photos = PhotoPane(self, self.profile, self.photo_dock, inline=True)
            self.photo_dock_box.addWidget(self.inline_photos, 1)
        self.photo_dock.setVisible(on)
        if on:
            total = sum(self.detail_split.sizes()) or 800
            self.detail_split.setSizes([int(total * 0.55), int(total * 0.45)])

    def show_inline_photos(self, which, *, prior_url='', current_url='', title='', photos_only=None):
        self._show_photo_dock(True)
        self._inline_photo_pair = self.pairs[self.index] if 0 <= self.index < len(self.pairs) else None
        self.inline_photos.show_photo(which, prior_url=prior_url, current_url=current_url, title=title,
                                      photos_only=photos_only)

    def clear_inline_photos(self, pair=None):
        """換到別筆且沒勾「自動開啟」：清掉上一筆的照片，避免看錯（同一筆重新顯示時保留）。"""
        pane = getattr(self, 'inline_photos', None)
        if pane is not None and pane.has_photos() and pair is not getattr(self, '_inline_photo_pair', None):
            pane.clear()
            self._inline_photo_pair = None
