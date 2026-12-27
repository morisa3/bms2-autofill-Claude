"""方案 B：網站隱藏時的 ① 核對缺失排版。

- 左側「▶ 顯示網站」窄邊；清單與詳細左右並排。
- 狀態數字卡與「確認全部」留在上方；照片／重新掃描／篩選工具列移到清單上方標題列。
網站顯示時工具列放回數字卡下方。
"""
from __future__ import annotations

from PySide6.QtCore import Qt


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
        self._move_check_toolbar(hidden)
        self.update_list_title()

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
