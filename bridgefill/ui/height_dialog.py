"""欄杆至河床高度(m) 獨立填寫視窗：單跨（H=）／多跨（P1=、P2=…）逐格輸入、即時回推淨高預覽，並內建副螢幕開啟「拍攝照片檢核」。"""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from ..core.list_fields import verify_height_against_opinion
from . import theme


_PAIR_RE = re.compile(r'(?i)(P\s*\d+|H)\s*[=＝:：]\s*([0-9]+(?:\.[0-9]+)?)?')


def parse_rtb_entries(text: str, spans: int = 0) -> tuple[bool, list[tuple[str, str]]]:
    """解析既有「欄杆至河床高度(m)」文字為 (是否多跨, [(標籤, 數值), ...])。"""
    raw = str(text or '').strip()
    pairs = []
    for m in _PAIR_RE.finditer(raw):
        tag = re.sub(r'\s+', '', m.group(1)).upper()
        val = (m.group(2) or '').strip()
        pairs.append((tag, val))
    p_pairs = [(t, v) for t, v in pairs if t.startswith('P')]
    if p_pairs:
        return True, p_pairs
    if pairs:
        return False, [('H', pairs[0][1])]
    if raw:
        num = re.search(r'[0-9]+(?:\.[0-9]+)?', raw)
        return False, [('H', num.group(0) if num else raw)]
    if spans and spans > 1:
        return True, [(f'P{i}', '') for i in range(1, spans)]
    return False, [('H', '')]


def format_rtb_entries(is_multi: bool, entries: list[tuple[str, str]]) -> str:
    """將輸入列轉回寫入欄位與總表用的標準字串（單跨如 '5.80'，多跨如 'P1=5.80、P2=5.65'）。"""
    cleaned = [(tag, str(val or '').strip().rstrip('mM公尺 ')) for tag, val in entries]
    if not is_multi:
        return cleaned[0][1] if cleaned and cleaned[0][1] else ''
    filled = [f'{tag}={val}' for tag, val in cleaned if val]
    return '、'.join(filled)


class RtbHeightDialog(QDialog):
    """欄杆至河床高度(m) 獨立填寫小窗（WindowModal：不鎖定副螢幕上的拍攝照片檢核視窗）。"""

    applied = Signal(str)

    def __init__(
        self,
        bridge_name: str,
        *,
        spans: int = 0,
        current_text: str = '',
        railing: str = '',
        slab: str = '',
        girder: str = '',
        girder_required: bool = True,
        own_photo_opener=None,
        is_photo_detached=None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f'欄杆至河床高度(m) — {bridge_name or "目前橋梁"}')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(420)
        self.resize(450, 340)

        self._spans = max(0, int(spans or 0))
        self._railing = str(railing or '').strip()
        self._slab = str(slab or '').strip()
        self._girder = str(girder or '').strip()
        self._girder_required = bool(girder_required)
        self._own_photo_opener = own_photo_opener
        self._is_photo_detached = is_photo_detached
        self.inputs: list[tuple[str, QLineEdit]] = []

        is_multi, entries = parse_rtb_entries(current_text, self._spans)
        self._is_multi = is_multi
        self._single_val = '' if is_multi else (entries[0][1] if entries else '')
        self._multi_entries = list(entries) if is_multi else [
            (f'P{i}', '') for i in range(1, max(3, self._spans or 3))
        ]

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # ── 頂部：模式切換（單跨 / 多跨）＋ 拍攝照片檢核（副螢幕開啟） ──
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        top_row.addWidget(QLabel('<b>格式</b>'))
        self.single_btn = QPushButton('單跨 (H)')
        self.multi_btn = QPushButton('多跨 (P1, P2…)')
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for btn in (self.single_btn, self.multi_btn):
            btn.setCheckable(True)
            self._mode_group.addButton(btn)
            top_row.addWidget(btn)
        self.single_btn.setChecked(not self._is_multi)
        self.multi_btn.setChecked(self._is_multi)
        self.single_btn.clicked.connect(lambda: self._switch_mode(False))
        self.multi_btn.clicked.connect(lambda: self._switch_mode(True))
        top_row.addStretch(1)

        self.photo_btn = QPushButton('📂 拍攝照片檢核（副螢幕開啟）')
        self.photo_btn.setToolTip('預設分離至副螢幕開啟「拍攝照片檢核」並定位本橋；若已在副螢幕開啟則停用')
        self.photo_btn.clicked.connect(self._open_own_photos)
        self.photo_btn.setVisible(self._own_photo_opener is not None)
        top_row.addWidget(self.photo_btn)
        root.addLayout(top_row)

        # ── 中間：逐格輸入區（可捲動，支援多孔橋） ──
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._rows_host = QWidget()
        self._rows_grid = QGridLayout(self._rows_host)
        self._rows_grid.setContentsMargins(2, 4, 2, 4)
        self._rows_grid.setHorizontalSpacing(8)
        self._rows_grid.setVerticalSpacing(8)
        self._rows_grid.setColumnStretch(1, 1)
        self._scroll.setWidget(self._rows_host)
        root.addWidget(self._scroll, 1)

        add_row = QHBoxLayout()
        add_row.addStretch(1)
        self.add_span_btn = QPushButton('＋ 新增一跨')
        self.add_span_btn.clicked.connect(self._add_multi_row)
        add_row.addWidget(self.add_span_btn)
        root.addLayout(add_row)

        # ── 即時回推淨高預覽條 ──
        self.preview_label = QLabel('')
        self.preview_label.setWordWrap(True)
        self.preview_label.setStyleSheet('color:#475569; font-size:8.8pt; padding:6px 8px; border-radius:4px;')
        root.addWidget(self.preview_label)

        # ── 底部按鈕列 ──
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.clear_btn = QPushButton('清除全部')
        self.clear_btn.clicked.connect(self._clear_all)
        self.cancel_btn = QPushButton('取消')
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = QPushButton('確定套用')
        theme.primary(self.ok_btn)
        self.ok_btn.clicked.connect(self._confirm)
        btns.addWidget(self.clear_btn)
        btns.addStretch(1)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.ok_btn)
        root.addLayout(btns)

        self._rebuild_rows()
        self.refresh_photo_btn()
        self._update_preview()
        theme.retheme_tree(self)

    def _snapshot_current(self):
        if self._is_multi:
            self._multi_entries = [(tag, ed.text().strip()) for tag, ed in self.inputs]
        elif self.inputs:
            self._single_val = self.inputs[0][1].text().strip()

    def _switch_mode(self, is_multi: bool):
        if is_multi == self._is_multi:
            return
        self._snapshot_current()
        self._is_multi = is_multi
        self._rebuild_rows()
        self._update_preview()

    def _add_multi_row(self):
        self._snapshot_current()
        next_idx = len(self._multi_entries) + 1
        self._multi_entries.append((f'P{next_idx}', ''))
        self._rebuild_rows()
        if self.inputs:
            self.inputs[-1][1].setFocus()
        self._update_preview()

    def _clear_all(self):
        for _, ed in self.inputs:
            ed.clear()
        self._update_preview()
        if self.inputs:
            self.inputs[0][1].setFocus()

    def _rebuild_rows(self):
        while self._rows_grid.count():
            item = self._rows_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.inputs = []
        entries = self._multi_entries if self._is_multi else [('H', self._single_val)]
        for row_idx, (tag, val) in enumerate(entries):
            lbl = QLabel(f'<b>{tag} =</b>')
            lbl.setMinimumWidth(44)
            ed = QLineEdit(val)
            ed.setPlaceholderText('例 5.80')
            ed.setFixedHeight(28)
            ed.textChanged.connect(self._update_preview)
            ed.returnPressed.connect(lambda i=row_idx: self._focus_next_or_confirm(i))
            unit = QLabel('m')
            self._rows_grid.addWidget(lbl, row_idx, 0)
            self._rows_grid.addWidget(ed, row_idx, 1)
            self._rows_grid.addWidget(unit, row_idx, 2)
            self.inputs.append((tag, ed))
        self.add_span_btn.setVisible(self._is_multi)
        if self.inputs:
            self.inputs[0][1].setFocus()

    def _focus_next_or_confirm(self, idx: int):
        if idx + 1 < len(self.inputs):
            self.inputs[idx + 1][1].setFocus()
            self.inputs[idx + 1][1].selectAll()
        else:
            self._confirm()

    def result_text(self) -> str:
        return format_rtb_entries(self._is_multi, [(tag, ed.text()) for tag, ed in self.inputs])

    def _update_preview(self):
        rtb = self.result_text()
        if not rtb:
            self.preview_label.setText('留空將不填欄杆至河床高度（以 ③ 檢測員意見所輸入淨高為主）。')
            self.preview_label.setStyleSheet(f"color:{theme.tokens()['text_muted']}; font-size:8.8pt;")
            return
        res = verify_height_against_opinion(
            rtb, self._railing, self._slab, self._girder, '',
            has_girder=self._girder_required, girder_required=self._girder_required,
        )
        line = res.get('expected_opinion_line') or ''
        if line:
            self.preview_label.setText(f'✓ 預估回推淨高：{line}')
            self.preview_label.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-weight:bold; font-size:8.8pt;")
        else:
            self.preview_label.setText(res.get('message') or '請確認護欄、板厚與大梁高度是否齊全。')
            self.preview_label.setStyleSheet(f"color:{theme.adapt_fg('#b45309')}; font-size:8.8pt;")

    def _open_own_photos(self):
        if self._own_photo_opener is not None:
            self._own_photo_opener()
        self.refresh_photo_btn()

    def refresh_photo_btn(self):
        if not hasattr(self, 'photo_btn') or self._own_photo_opener is None:
            return
        detached = bool(self._is_photo_detached()) if self._is_photo_detached is not None else False
        self.photo_btn.setEnabled(not detached)
        self.photo_btn.setText('📂 拍攝照片檢核（已在副螢幕開啟）' if detached else '📂 拍攝照片檢核（副螢幕開啟）')

    def _confirm(self):
        self.applied.emit(self.result_text())
        self.accept()
