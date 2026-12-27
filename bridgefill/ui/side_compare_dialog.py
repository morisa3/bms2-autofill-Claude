"""前後期並排比對檢核內嵌頁（SideCompareWidget）與頂部滑軌式切換開關（ModeSliderSwitch）。

特色：
- 與主視窗共用同一個程式框架（QStackedWidget 切換，不另外開啟第二個主視窗）。
- 頂部提供平滑動畫滑軌開關「填報作業 ⇄ 並排檢核」，一點即切換並自動帶入目前橋梁最新填寫／修改成果。
- 點擊列尾「[照片]」直接彈出共用登入工作階段的獨立照片預覽小窗（PhotoPopupDialog）。
- 保留 SideCompareDialog 包裝以向下相容既有測試與呼叫端。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from ..core.errors import FILE_ERRORS
from ..core.local_files import REPORTS_DIR
from ..core.matching import match_scans
from ..core.review import Review, saved_sessions
from ..core.side_compare import SideCompareModel, build_side_compare
from ..core.side_compare_html import legend_html, render_side_compare_html
from ..core.side_compare_merged import render_merged_html
from . import icons, theme
from .feedback import mark
from .history_panel import HistoryPanel
from .second_screen import COMPARE, detach_button, show_detached
from .ui_constants import open_photos


class ModeSliderSwitch(QWidget):
    """多段式圓角滑軌切換開關（支援 2～6 段，例：填報作業 | 並排檢核 | 工作進度 | 照片核對 | 資料下載 | 工作月報），依各段字寬緊貼配置、內建平滑滑動動畫與日間／夜間主題。"""

    modeChanged = Signal(int)
    # 六段主滑軌由左到右的頁面編號（資料下載、填報作業、並排檢核、照片核對、工作進度、工作月報）；
    # 只影響顯示位置，modeChanged、current_index 與 set_segment_visible 都使用原本的頁面編號
    DISPLAY_ORDER = (4, 0, 1, 3, 2, 5)
    ICONS = ('edit', 'compare', 'chart', 'image', 'download', 'calendar')      # 依頁面編號
    ICON_ROOM = 18

    def __init__(self, left_label='填報作業', right_label: str = '並排檢核', parent=None):
        # 向下相容：支援 ModeSliderSwitch('A', 'B', parent) 或 ModeSliderSwitch(('A', 'B', 'C'), parent=parent)
        if isinstance(left_label, (tuple, list)):
            labels = tuple(str(x) for x in left_label if str(x))
            if parent is None and isinstance(right_label, QWidget):
                parent = right_label
        else:
            labels = (str(left_label), str(right_label))
        if len(labels) < 2:
            labels = ('填報作業', '並排檢核')
        super().__init__(parent)
        self._labels = labels
        self._left_label = labels[0]
        self._right_label = labels[-1]
        self._order = self.DISPLAY_ORDER if len(labels) == len(self.DISPLAY_ORDER) else tuple(range(len(labels)))
        self._index = 0
        self._offset = float(self._order.index(0))          # 滑塊位置（顯示順序，不是頁面編號）
        self._anim = QPropertyAnimation(self, b'offset', self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        # 依各段文字長度配寬（四字左右緊貼不外擴，較長標籤依字數等比加寬）
        pad_x = 4 if len(labels) >= 6 else 9 if len(labels) >= 5 else 18 if len(labels) >= 3 else 22     # 五段以上收緊，視窗最小寬度不增加
        raw_widths = [max(len(s) * 13 + pad_x, 56 if len(labels) >= 6 else 60) for s in labels]
        self._icons = self.ICONS if len(labels) == len(self.ICONS) else ()
        if self._icons:
            raw_widths = [w + self.ICON_ROOM + 8 for w in raw_widths]
        self._raw_widths, self._hidden = raw_widths, set()
        self._apply_widths()
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def _apply_widths(self):
        self._seg_weights = [0 if i in self._hidden else w for i, w in enumerate(self._raw_widths)]
        self.setFixedSize(160 if len(self._labels) == 2 else int(sum(self._seg_weights) + 8), 30)
        self.setToolTip(f'滑軌切換：{" ⇄ ".join(self.visible_labels())}（共用同一個主視窗，不另開新視窗）')
        self.update()

    def set_segment_visible(self, index, visible):
        """隱藏／恢復一段（內容移到副螢幕時）；其他各段的編號不變。"""
        (self._hidden.discard if visible else self._hidden.add)(index)
        self._apply_widths()

    def visible_labels(self):
        return tuple(self._labels[i] for i in self._visible_order())

    def _visible_order(self):
        """由左到右、目前看得到的頁面編號。"""
        return [i for i in self._order if i not in self._hidden]

    def _segment_bounds(self, left: float, usable_w: float) -> list[tuple[float, float]]:
        """回傳各頁的 (x, width)：以頁面編號為索引，位置依顯示順序、寬度依字數比例配置。"""
        total = float(sum(self._seg_weights)) or 1.0
        out, cur = [(left, 0.0)] * len(self._labels), left
        for i in self._order:
            sw = usable_w * (self._seg_weights[i] / total)
            out[i] = (cur, sw)
            cur += sw
        return out

    def count(self) -> int:
        return len(self._labels)

    def labels(self) -> tuple[str, ...]:
        return self._labels

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float):
        self._offset = float(value)
        self.update()

    offset = Property(float, get_offset, set_offset)

    def current_index(self) -> int:
        return self._index

    def set_index(self, index: int, *, animate: bool = True, emit: bool = False):
        idx = max(0, min(len(self._labels) - 1, int(index)))
        changed = idx != self._index
        self._index = idx
        target = float(self._order.index(idx))
        self._anim.stop()
        if animate and self.isVisible():
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._offset = target
            self.update()
        if emit and changed:
            self.modeChanged.emit(idx)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            n = len(self._labels)
            x = event.position().x()
            bounds = self._segment_bounds(3.5, max(1.0, self.width() - 7.0))
            shown = self._visible_order()
            clicked = next((i for i in shown if x < sum(bounds[i])), shown[-1])
            if n == 2:
                next_idx = clicked if clicked != self._index else (1 - self._index)
            else:
                next_idx = clicked
            self.set_index(next_idx, animate=True, emit=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, _event):
        t = theme.tokens()
        dark = theme.is_dark()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        n = len(self._labels)
        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        radius = 7.0                                # 與旁邊的方形按鈕（圓角 6）一致，不做成膠囊

        track_bg = QColor(t['nav_track'])           # 與頂欄同色系、略深一階
        track_bd = QColor(t['topbar_bd'])
        thumb_bg = QColor(t['accent'])

        track_path = QPainterPath()
        track_path.addRoundedRect(rect, radius, radius)
        p.fillPath(track_path, track_bg)
        p.setPen(QPen(track_bd, 1.0))
        p.drawPath(track_path)

        pad = 2.5
        bounds = self._segment_bounds(rect.left() + pad, rect.width() - pad * 2)

        # 三段以上時在非選中格間畫淡色分隔線，提升段位辨識度
        if n >= 3:
            div_color = QColor('#334155' if dark else '#a9c6e0')
            p.setPen(QPen(div_color, 1.0))
            shown = self._visible_order()
            for before, i in zip(shown, shown[1:]):
                if any(abs(self._offset - self._order.index(k)) < 0.6 for k in (before, i)):
                    continue
                dx = bounds[i][0]
                p.drawLine(int(dx), int(rect.top() + 7), int(dx), int(rect.bottom() - 7))

        lo = max(0, min(n - 1, int(self._offset)))
        hi = max(0, min(n - 1, lo + 1))
        frac = max(0.0, min(1.0, self._offset - lo))
        (lo_x, lo_w), (hi_x, hi_w) = bounds[self._order[lo]], bounds[self._order[hi]]
        thumb_x = lo_x + (hi_x - lo_x) * frac
        thumb_w = lo_w + (hi_w - lo_w) * frac
        thumb_rect = QRectF(thumb_x, rect.top() + pad, thumb_w, rect.height() - pad * 2)
        thumb_r = radius - pad + 0.5
        thumb_path = QPainterPath()
        thumb_path.addRoundedRect(thumb_rect, thumb_r, thumb_r)
        p.fillPath(thumb_path, thumb_bg)

        font = QFont(self.font())
        font.setPointSizeF(8.8 if n >= 3 else 9.0)
        active_fg = QColor('#ffffff')
        inactive_fg = QColor('#cbd5e1' if dark else '#334155')

        for i, lbl in enumerate(self._labels):
            if i in self._hidden:
                continue
            sx, sw = bounds[i]
            seg_rect = QRectF(sx, rect.top(), sw, rect.height())
            is_active = abs(self._offset - self._order.index(i)) < 0.5
            font.setBold(self._index == i)
            p.setFont(font)
            p.setPen(active_fg if is_active else inactive_fg)
            if self._icons:
                words = p.fontMetrics().horizontalAdvance(lbl)
                left = sx + (sw - words - self.ICON_ROOM) / 2
                icons.draw(p, self._icons[i], QRectF(left, rect.center().y() - 7, 14, 14), p.pen().color().name())
                seg_rect = QRectF(left + self.ICON_ROOM, rect.top(), words + 4, rect.height())
                p.drawText(seg_rect, Qt.AlignmentFlag.AlignVCenter, lbl)
                continue
            p.drawText(seg_rect, Qt.AlignmentFlag.AlignCenter, lbl)
        p.end()


VIEW_KEY = 'compare_view'                 # 並排檢核的檢視方式：A 左右雙表（預設）、B 合併差異表


class SideCompareWidget(QWidget):
    """前期 vs 本期填寫完成 並排比對檢核內嵌頁（直接嵌入主視窗 QStackedWidget）。"""

    def __init__(self, main_window, model: SideCompareModel | None = None, *, source_mode: str = 'live', embedded: bool = True):
        super().__init__(main_window)
        self.main_window = main_window
        self.model = model
        self.source_mode = source_mode
        self.embedded = embedded

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 6)
        root.setSpacing(6)

        # ── 頂部資訊與動作條 ──
        top_card = QFrame()
        top_card.setObjectName('BasicBar')
        top_lay = QHBoxLayout(top_card)
        top_lay.setContentsMargins(10, 6, 10, 6)
        top_lay.setSpacing(8)

        self.info_label = QLabel('')
        self.info_label.setWordWrap(True)
        self.info_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top_lay.addWidget(self.info_label, 1)

        if embedded:
            self.back_btn = QPushButton('← 返回填報作業')
            self.back_btn.setToolTip('滑回原本的網站與 ①～⑥ 填報作業畫面')
            self.back_btn.clicked.connect(self._go_back)
            top_lay.addWidget(self.back_btn)
            if hasattr(main_window, 'open_own_photos'):
                self.own_photos_btn = QPushButton('📂 本橋照片核對')
                self.own_photos_btn.setToolTip('切到「照片核對」並定位本橋資料夾，對照委外掃描檔（兩者都可移到副螢幕）')
                self.own_photos_btn.clicked.connect(main_window.open_own_photos)
                top_lay.addWidget(self.own_photos_btn)
        else:
            self.back_btn = None

        self.refresh_btn = QPushButton('↻ 重新整理（同步最新修改）')
        self.refresh_btn.setToolTip('重新讀取主視窗目前的填寫與修改內容，立即更新並排檢核畫面')
        self.refresh_btn.clicked.connect(self.reload_from_main)

        self.load_other_btn = QPushButton('📂 載入其他橋梁…')
        self.load_other_btn.setToolTip('從本機已掃描的歷史紀錄選擇另一座橋梁進行前後期並排檢核')
        self.load_other_btn.clicked.connect(self.pick_other_bridge)

        self.export_btn = QPushButton('📄 匯出檢核報表 (.html)…')
        self.export_btn.setToolTip('存成獨立 HTML 檔，可用瀏覽器開啟或直接列印成 PDF 存查')
        self.export_btn.clicked.connect(self.export_html)
        theme.primary(self.export_btn)

        for btn in (self.refresh_btn, self.load_other_btn, self.export_btn):
            top_lay.addWidget(btn)
        self.detach_btn = None
        if embedded and hasattr(main_window, 'move_to_second'):
            self.detach_btn = detach_button(lambda on: main_window.move_to_second(COMPARE, on))
            top_lay.addWidget(self.detach_btn)
        root.addWidget(top_card)

        # ── 篩選、跳轉與圖例列 ──
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.view_switch = ModeSliderSwitch('左右雙表', '合併差異')
        self.view_switch.setToolTip('左右雙表：前期在左、本期在右，同一列對齊\n合併差異：每個缺失一列，直接列出原值 → 新值\n（匯出報表固定用左右雙表；選擇會記住）')
        saved = main_window.layout_ratios().get(VIEW_KEY) if hasattr(main_window, 'layout_ratios') else ''
        self.view_switch.set_index(1 if saved == 'B' else 0, animate=False, emit=False)
        self.view_switch.modeChanged.connect(self._view_changed)
        filter_row.addWidget(self.view_switch)
        filter_row.addWidget(QLabel('跳至構件'))
        self.comp_combo = QComboBox()
        self.comp_combo.setMinimumWidth(190)
        self.comp_combo.activated.connect(self._jump_to_component)
        filter_row.addWidget(self.comp_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('搜尋位置（A1/P1/S1）、劣化類型、工法或備註…')
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(240)
        self.search_edit.textChanged.connect(self.render_view)
        filter_row.addWidget(self.search_edit, 1)

        self.only_diff_cb = QCheckBox('只看有差異構件')
        self.only_diff_cb.toggled.connect(self.render_view)
        self.show_good_cb = QCheckBox('顯示良好／無法檢測列')
        self.show_good_cb.setChecked(True)
        self.show_good_cb.toggled.connect(self.render_view)
        self.highlight_cb = QCheckBox('差異高亮標示')
        self.highlight_cb.setChecked(True)
        self.highlight_cb.toggled.connect(self.render_view)

        for cb in (self.only_diff_cb, self.show_good_cb, self.highlight_cb):
            filter_row.addWidget(cb)
        root.addLayout(filter_row)

        self.legend_label = QLabel()
        self.legend_label.setTextFormat(Qt.TextFormat.RichText)
        self.legend_label.setToolTip('數量一致、只依規則修正寫法（補句號、括號、長寬對調）不算變動')
        self.legend_label.setWordWrap(True)
        self.legend_label.setStyleSheet('color:#475569; font-size:8.6pt;')
        root.addWidget(self.legend_label)

        # ── 主並排檢核檢視區 ──
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self._on_anchor_clicked)
        self.browser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.browser.customContextMenuRequested.connect(self._cell_menu)
        root.addWidget(self.browser, 1)

        self._sync_header_and_combo()
        self.render_view()

    def _view_changed(self, index):
        if hasattr(self.main_window, 'remember_setting'):
            self.main_window.remember_setting(VIEW_KEY, 'B' if index else 'A')
        self.browser.verticalScrollBar().setValue(0)         # 兩種檢視的高度不同，從頭看起
        self.render_view()

    def _go_back(self):
        if self.main_window is not None and hasattr(self.main_window, 'set_workspace_mode'):
            self.main_window.set_workspace_mode(0)

    def set_detached_state(self, detached):
        show_detached(self.detach_btn, detached)
        self.back_btn.setVisible(not detached)            # 在副螢幕時主視窗本來就能繼續填報

    def set_model(self, model: SideCompareModel | None, *, source_mode: str = 'live'):
        self.model = model
        self.source_mode = source_mode
        self._sync_header_and_combo()
        self.render_view()

    def _sync_header_and_combo(self):
        m = self.model
        self.comp_combo.blockSignals(True)
        self.comp_combo.clear()
        if m is None:
            self.info_label.setText(
                '<b>前後期並排比對檢核</b>　｜　目前尚未開啟已掃描橋梁（可點右側「📂 載入其他橋梁…」或切回「填報作業」掃描）'
            )
            self.export_btn.setEnabled(False)
            self.comp_combo.addItem('（尚未載入橋梁）', '')
            self.comp_combo.blockSignals(False)
            return

        self.export_btn.setEnabled(True)
        st = m.stats or {}
        inv_txt = f'（ID {m.inventory_id}）' if m.inventory_id else ''
        mode_note = '目前作業橋梁（含最新修改）' if self.source_mode == 'live' else '已載入歷史紀錄'
        self.info_label.setText(
            f'<b>{m.bridge}</b>{inv_txt}　｜　{mode_note}<br>'
            f'構件 {st.get("sections", 0)} 項（異動 {st.get("diff_sections", 0)} 項）　｜　'
            f'前期缺失 {st.get("prior_defects", 0)} 筆 → 本期缺失 {st.get("current_defects", 0)} 筆　｜　'
            f'新增 {st.get("added", 0)}、變動 {st.get("changed", 0)}、已維修 {st.get("repaired", 0)}、前期獨有 {st.get("removed", 0)}'
        )
        self.comp_combo.addItem('（全部構件 — 回到頂部）', '')
        for idx, sec in enumerate(m.sections):
            badge, kind = sec.badge_text()
            mark = '' if kind == 'same' else f' [{badge}]'
            self.comp_combo.addItem(f'{idx + 1}. {sec.display_name}{mark}', f'comp-{idx}')
        self.comp_combo.blockSignals(False)

    def _jump_to_component(self, index: int):
        anchor = self.comp_combo.itemData(index)
        if not anchor:
            self.browser.verticalScrollBar().setValue(0)
            return
        self.browser.scrollToAnchor(str(anchor))

    def cell_text(self, pos):
        """滑鼠位置那一格的文字（不含「[新增]」標記、▲▼ 與「[照片]」連結）；不在表格內回傳空白。"""
        cursor = self.browser.cursorForPosition(pos)
        table = cursor.currentTable()
        if table is None:
            return ''
        cell = table.cellAt(cursor)
        picked = cell.firstCursorPosition()
        picked.setPosition(cell.lastCursorPosition().position(), picked.MoveMode.KeepAnchor)
        text = re.sub(r'^\[(?:新增|已維修|已消失|前期獨有)\]\s*|\s*\[照片\]$|[\u2028\u2029\n]+[▲▼]$', '', picked.selectedText().strip())
        return re.sub(r'[\u2028\u2029]', '\n', text).strip()

    def _cell_menu(self, pos):
        """儲存格右鍵：複製這一格、或目前選取的文字。"""
        menu = QMenu(self)
        text = self.cell_text(pos)
        if text:
            menu.addAction('複製儲存格', lambda: QApplication.clipboard().setText(text))
        if self.browser.textCursor().hasSelection():
            menu.addAction('複製選取文字', self.browser.copy)
        if menu.actions():
            menu.exec(self.browser.viewport().mapToGlobal(pos))

    def render_view(self):
        self.legend_label.setText(legend_html(theme.is_dark(), '儲存格右鍵可複製；點 [照片] 開啟詳情'))
        if self.model is None:
            t = theme.tokens()
            self.browser.setHtml(
                f'<html><body style="background:{t["bg"]}; color:{t["text_muted"]}; font-family:Microsoft JhengHei; '
                f'text-align:center; padding-top:80px; font-size:10.5pt;">'
                f'目前尚未載入已掃描的前後期橋梁。<br><br>'
                f'請點上方「<b>📂 載入其他橋梁…</b>」挑選歷史紀錄，或透過頂部滑軌切回「<b>填報作業</b>」開啟／掃描橋梁。'
                f'</body></html>'
            )
            return
        vscroll = self.browser.verticalScrollBar().value()
        merged = self.view_switch.current_index() == 1
        html_doc = (render_merged_html if merged else render_side_compare_html)(
            self.model,
            only_diff=self.only_diff_cb.isChecked(),
            show_good_unable=self.show_good_cb.isChecked(),
            highlight_diff=self.highlight_cb.isChecked(),
            search=self.search_edit.text(),
            dark=theme.is_dark(),
        )
        self.browser.setHtml(html_doc)
        self.browser.verticalScrollBar().setValue(min(vscroll, self.browser.verticalScrollBar().maximum()))

    def sync_from_main(self, *, quiet: bool = False) -> bool:
        mw = self.main_window
        if mw is None or not getattr(mw, 'prior_scan', None) or not getattr(mw, 'current_scan', None):
            if not quiet:
                QMessageBox.information(self, '重新整理', '主視窗目前尚未載入已掃描的前後期橋梁。')
            return False
        planned = getattr(mw, 'planned_values', None)
        model = build_side_compare(
            mw.prior_scan, mw.current_scan,
            pairs=getattr(mw, 'pairs', None),
            review=getattr(mw, 'review', None),
            planned=planned,
        )
        if not quiet or model != self.model or self.source_mode != 'live':   # 內容沒變就不重畫，保留選取與捲動位置
            self.set_model(model, source_mode='live')
        return True

    def reload_from_main(self):
        if self.sync_from_main(quiet=False):
            mark(self.refresh_btn, 'done')

    def pick_other_bridge(self):
        mw = self.main_window
        if mw is None:
            return
        sessions = saved_sessions(mw.scan_dir, mw.review_dir)
        if not sessions:
            QMessageBox.information(self, '載入其他橋梁', '目前本機還沒有其他已掃描的前後期橋梁紀錄。')
            return
        chosen = []
        panel = HistoryPanel(self, lambda picked: (chosen.append(picked), panel.accept()), title='選擇要並排比對的橋梁', open_text='載入比對')
        sessions, current = mw.history_sessions() if hasattr(mw, 'history_sessions') else (sessions, '')
        panel.load(sessions, current, mw.layout_ratios().get('recent_bridges') or [] if hasattr(mw, 'layout_ratios') else [])
        panel.exec()
        if not chosen:
            return
        item = chosen[0]
        try:
            current_path = Path(item['path'])
            current_scan = json.loads(current_path.read_text(encoding='utf-8'))
            head = current_scan.get('header') or {}
            bridge = str(head.get('橋梁名稱') or item.get('bridge') or '').strip()
            prior_scan = mw.prior_for_current(current_path, current_scan)   # 第一次檢測：空白前期（不存檔）
            if prior_scan is None:
                QMessageBox.warning(self, '找不到前期檔', f'找不到「{bridge}」的前期掃描檔（*-{bridge}-前期.json）。')
                return
            review_obj = None
            rev_path = item.get('review')
            if rev_path and Path(rev_path).is_file():
                review_obj = Review.load(rev_path)
            pairs = match_scans(prior_scan, current_scan).pairs
            model = build_side_compare(prior_scan, current_scan, pairs=pairs, review=review_obj)
            self.set_model(model, source_mode='file')
        except FILE_ERRORS as err:
            QMessageBox.warning(self, '載入失敗', f'無法讀取該橋梁比對資料：{err}')

    def export_html(self):
        m = self.model
        if m is None:
            return
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        safe = ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in f'{m.current_date}-{m.bridge}-前後期並排檢核.html')
        target, _ = QFileDialog.getSaveFileName(
            self, '匯出前後期並排檢核報表', str(REPORTS_DIR / safe), 'HTML 網頁報表 (*.html)',
        )
        if not target:
            return
        html_doc = render_side_compare_html(
            m,
            only_diff=self.only_diff_cb.isChecked(),
            show_good_unable=self.show_good_cb.isChecked(),
            highlight_diff=self.highlight_cb.isChecked(),
            search=self.search_edit.text(),
            dark=False,
            with_photo_links=False,
        )
        try:
            Path(target).write_text(html_doc, encoding='utf-8')
        except OSError as err:
            QMessageBox.warning(self, '匯出失敗', str(err))
            return
        if QMessageBox.question(
            self, '匯出完成',
            f'已匯出前後期並排檢核報表：\n{target}\n\n要立即以瀏覽器開啟檢視（可按 Ctrl+P 列印成 PDF）嗎？',
        ) == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _on_anchor_clicked(self, url: QUrl):
        raw = url.toString()
        if not raw.startswith('photo://'):
            return
        parsed = urlparse(raw)
        side = parsed.netloc or 'current'
        qs = parse_qs(parsed.query)
        p_url = unquote((qs.get('p') or [''])[0])
        c_url = unquote((qs.get('c') or [''])[0])
        title = unquote((qs.get('t') or [''])[0])
        if not p_url and not c_url:
            legacy = unquote(parsed.path.lstrip('/'))
            if side == 'prior':
                p_url = legacy
            else:
                c_url = legacy
        if not (p_url or c_url):
            return
        mw = self.main_window
        if mw is not None and hasattr(mw, 'open_photo_popup'):
            mw.open_photo_popup(side, prior_url=p_url, current_url=c_url, title=title, photos_only=True)
            mw.log(f'並排檢核彈窗開啟{"前期" if side == "prior" else "本期"}照片：{title or p_url or c_url}')
        elif mw is not None:
            target_url = p_url if side == 'prior' else c_url
            mw.set_sites(prior=(side == 'prior'), current=(side != 'prior'), open_default=False)
            open_photos(mw.prior_view if side == 'prior' else mw.view, target_url, photos_only=True)
            mw.raise_()
            mw.activateWindow()


class SideCompareDialog(QDialog):
    """向下相容獨立視窗包裝（內嵌 SideCompareWidget）。"""

    def __init__(self, main_window, model: SideCompareModel, *, source_mode: str = 'live'):
        super().__init__(main_window)
        self.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setWindowTitle(f'前後期並排比對檢核 — {model.bridge}')
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(1520, max(1160, avail.width() - 80)), min(900, max(700, avail.height() - 80)))
        else:
            self.resize(1380, 840)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.widget = SideCompareWidget(main_window, model, source_mode=source_mode, embedded=False)
        lay.addWidget(self.widget)
        # 轉接常用屬性以維持既有呼叫端與測試相容
        self.browser = self.widget.browser
        self.only_diff_cb = self.widget.only_diff_cb
        self.show_good_cb = self.widget.show_good_cb
        self.highlight_cb = self.widget.highlight_cb
        self.search_edit = self.widget.search_edit
        self.comp_combo = self.widget.comp_combo

    @property
    def main_window(self):
        return self.widget.main_window

    @main_window.setter
    def main_window(self, value):
        self.widget.main_window = value

    def set_model(self, model: SideCompareModel, *, source_mode: str = 'live'):
        self.setWindowTitle(f'前後期並排比對檢核 — {model.bridge}')
        self.widget.set_model(model, source_mode=source_mode)

    def render_view(self):
        self.widget.render_view()

    def _on_anchor_clicked(self, url: QUrl):
        self.widget._on_anchor_clicked(url)
