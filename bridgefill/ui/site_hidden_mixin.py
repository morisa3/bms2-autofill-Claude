"""方案 B：網站隱藏時的 ① 核對缺失排版。

- 左側「▶ 顯示網站」窄邊；清單與詳細左右並排。
- 狀態膠囊與「確認全部」移到步驟列右側（只在 ① 顯示）；照片／重新掃描／篩選工具列移到清單上方標題列。
網站顯示時全部放回方案 A 的位置。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .ui_constants import NOTHING, OVERALL_CARDS, SEND_ISSUE, SENT, U_CHANGE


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
        self.check_parts.setSizes([int(total * (0.52 if hidden else 0.38)), int(total * (0.48 if hidden else 0.62))])
        self.card_fitter.reset()
        self._move_chips(hidden)
        self._move_check_toolbar(hidden)
        self.update_list_title()

    # ── 狀態膠囊：方案 A 在篩選卡片，方案 B 在步驟列右側（視窗太窄時自動退回卡片避免與分頁重疊） ──
    def _move_chips(self, to_tabs):
        buttons = [self.status_buttons[k] for k in OVERALL_CARDS if k in self.status_buttons]
        if to_tabs:
            line = getattr(self, '_chips_corner', None)
            if line is None:
                line = QWidget()
                lay = QHBoxLayout(line)
                lay.setContentsMargins(0, 0, 2, 4)
                lay.setSpacing(4)
                self._chips_corner = line
            lay = line.layout()
            for b in buttons:
                lay.addWidget(b)
            lay.addSpacing(4)
            lay.addWidget(self.confirm_all_button)
            self.tabs.setCornerWidget(line, Qt.Corner.TopRightCorner)
            self.filter_card.hide()
            self._update_chips_corner()
        else:
            line = getattr(self, '_chips_corner', None)
            for b in buttons:
                self.status_cards_layout.addWidget(b)
                if b is not self.status_buttons[U_CHANGE]:       # 這一顆有異動才顯示（refresh_table 決定）
                    b.show()
            self.chips_row.addWidget(self.confirm_all_button, 0, Qt.AlignmentFlag.AlignTop)
            self.confirm_all_button.show()
            if line is not None:
                lay = line.layout()
                while lay.count():                    # 清掉留下的間距
                    lay.takeAt(0)
                line.hide()
            self.filter_card.show()
            self._update_chips_corner()
        self.status_cards_layout.invalidate()

    def _chips_need(self):
        """全部狀態膠囊＋確認全部排成一行（網站隱藏時再加步驟分頁）需要的寬度。"""
        shown = [b for key, b in self.status_buttons.items() if key != U_CHANGE or not b.isHidden()]
        need = sum(b.sizeHint().width() + 5 for b in (*shown, self.confirm_all_button)) + 30
        return need + (self.tabs.tabBar().sizeHint().width() if getattr(self, '_site_hidden_layout', False) else 0)

    def _update_chips_corner(self, *_):
        hidden_layout, on_check = getattr(self, '_site_hidden_layout', False), self.tabs.currentWidget() is self.check_page
        line = getattr(self, '_chips_corner', None)
        if line is not None:
            line.setVisible(hidden_layout and on_check)
        if on_check:
            narrow = self._chips_need() > (self.tabs.width() if hidden_layout else self.filter_card.width())
            for key in (SENT, SEND_ISSUE, NOTHING):
                btn = self.status_buttons.get(key)
                if btn is not None:
                    # 窄視窗且該狀態為 0 件（非選中）時暫時隱藏，避免擠壓 ①～⑤ 步驟分頁或折成第二行
                    zero = btn.text().endswith(' 0')
                    btn.setVisible(not (narrow and zero and not btn.isChecked()))

    # ── 工具列：方案 A 在篩選卡片，方案 B 與清單標題同列 ──
    def _move_check_toolbar(self, to_list):
        if to_list:
            self.defect_list_head_box.addWidget(self.check_toolbar, 1)
        else:
            self.filter_card_box.addWidget(self.check_toolbar)
        self.check_toolbar.show()
        self.defect_list_head.setVisible(to_list)

    def update_list_title(self):
        label = getattr(self, 'list_title', None)
        if label is not None:
            label.setText(f"<b>缺失清單</b> <span style='color:#64748b;'>{self.table.rowCount()} 筆</span>")
