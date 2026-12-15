"""⑤ 區塊二「其他自訂項目填寫」、縣市自訂總表編輯器（產出至 sheet\\）與 ④ 照片狀態同步 Mixin。"""
import re
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from .custom_schema_mixin import CustomSchemaMixin
from ..core.errors import FILE_ERRORS
from ..core import bridge_list
from ..core.custom_schema import SheetSchema, load_custom_values, load_schema_store, save_custom_values
from ..core.google_sync import GoogleSyncError
from . import theme
from .ui_constants import run_bg


HEIGHT_KEY_RAILING = '_height_railing'
HEIGHT_KEY_SLAB = '_height_slab'
HEIGHT_KEY_GIRDER = '_height_girder'
HEIGHT_KEY_RTB = '_height_rtb'
HEIGHT_RESERVED_KEYS = (HEIGHT_KEY_RAILING, HEIGHT_KEY_SLAB, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RTB)


class CustomFieldsMixin(CustomSchemaMixin):
    def init_custom_schema(self, base_dir):
        self.schema_path = Path(base_dir) / 'custom_sheet_schemas.json'
        self.schema_store = load_schema_store(self.schema_path)
        self.custom_field_values = {}          # {field_key: str}
        self._active_custom_key = ''
        self._manual_custom_keys = set()       # 目前橋梁被使用者手動編輯過之自訂欄位鍵（避免自動帶入覆蓋）
        self._auto_urgent_keys = set()         # 本次由已確認 U≧3 自動帶入的自訂欄位鍵（供膠囊提示）
        self._memorized_urgent = None          # (bridge_key, members_txt, advice_txt)

    def active_sheet_schema(self):
        store = getattr(self, 'schema_store', None)
        if not store:
            return SheetSchema()
        return store['schemas'].get(store.get('active')) or next(iter(store['schemas'].values()))

    def apply_active_schema(self):
        """切換或修改縣市自訂總表設定後，即時更新 ④ 照片同步開關、⑤ 區塊二膠囊按鈕與 ⑤ 區塊三匯出勾選。"""
        schema = self.active_sheet_schema()
        if hasattr(self, 'photo_panel') and hasattr(self.photo_panel, 'sync_list_check'):
            self.photo_panel.sync_list_check.setVisible(bool(schema.include_photos))
        if hasattr(self, 'custom_schema_badge'):
            u1_txt = '含 U=1' if schema.include_u1 else '不含 U=1'
            self.custom_schema_badge.setText(f'目前表單：{schema.name}（{schema.year} 年｜{u1_txt}｜{len(schema.custom_fields)} 項自訂）')
        self.rebuild_custom_pills()
        self.refresh_export_custom_option()

    def refresh_export_custom_option(self):
        """⑤ 區塊三：偵測到設定有自訂項目或下橋路徑補充備註時，顯示「其他自訂項目」工作表勾選框。"""
        cb = getattr(self, 'export_options', {}).get('其他自訂項目')
        if cb is None:
            return
        schema = self.active_sheet_schema()
        has_height_custom = any(str((getattr(self, 'custom_field_values', None) or {}).get(k) or '').strip()
                                for k in (HEIGHT_KEY_SLAB, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RTB))
        has_custom = bool(schema.custom_fields) or has_height_custom or bool(
            getattr(self, 'access_note', None) and self.access_note.text().strip()
        )
        cb.setVisible(has_custom)

    def build_custom_box(self):
        """⑤ 區塊二：其他自訂項目填寫（緊湊膠囊按鈕列＋點選原地展開單一編輯卡，節省版面消耗）。"""
        box = QGroupBox('二、其他自訂項目填寫（點選下方按鈕原地展開填寫，減少版面消耗；可隨下方匯出或寫入總表）')
        outer = QVBoxLayout(box)
        outer.setContentsMargins(12, 12, 12, 10)
        outer.setSpacing(8)

        # 頂部目前縣市表單摘要 ＋ 統一「單獨寫入總表」按鈕（縣市總表與自訂欄位設定已移至 ⑥ 橋梁總表初始化步驟 1）
        top = QHBoxLayout()
        top.setSpacing(8)
        self.custom_schema_badge = QLabel('')
        self.custom_schema_badge.setStyleSheet('color:#00549e; font-weight:bold; font-size:9pt;')
        btn_write_custom = QPushButton('單獨寫入總表')
        btn_write_custom.setToolTip('將上方下橋路徑、補充備註（其他檢測特殊情形）與目前填寫的自訂項目一併寫入本機 Excel 或 Google 試算表')
        btn_write_custom.clicked.connect(self.write_access_to_list)
        theme.send(btn_write_custom)
        top.addWidget(self.custom_schema_badge, 1)
        top.addWidget(btn_write_custom)
        outer.addLayout(top)

        # 膠囊按鈕容器（FlowLayout 自動換行，每個自訂欄位一顆按鈕即時顯示已填值）
        self.custom_pills_host = QWidget()
        self.custom_pills_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.custom_pills_flow = theme.FlowLayout(self.custom_pills_host, hspacing=6, vspacing=6)
        self.custom_pill_buttons = {}
        outer.addWidget(self.custom_pills_host)

        # 原地展開的單一編輯卡（點選任一膠囊即顯示對應控制項，再點收合）
        self.custom_editor_card = QFrame()
        self.custom_editor_card.setObjectName('BasicBar')
        self.custom_editor_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.custom_editor_layout = QVBoxLayout(self.custom_editor_card)
        self.custom_editor_layout.setContentsMargins(12, 10, 12, 10)
        self.custom_editor_layout.setSpacing(6)
        self.custom_editor_card.hide()
        outer.addWidget(self.custom_editor_card)

        self.apply_active_schema()
        return box

    def build_height_verify_card(self):
        """建立「結構尺寸與淨高回推」可收合卡片（置於 ③ 檢測員意見的目前／前期意見上方）。"""
        class _RtbClickFilter(QObject):
            def __init__(self, on_click, parent=None):
                super().__init__(parent)
                self._on_click = on_click

            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    self._on_click()
                    return True
                return False

        self.height_verify_card = QFrame()
        self.height_verify_card.setObjectName('BasicBar')
        self.height_verify_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        hv_lay = QVBoxLayout(self.height_verify_card)
        hv_lay.setContentsMargins(10, 6, 10, 6)
        hv_lay.setSpacing(6)

        hv_head = QHBoxLayout()
        hv_head.setSpacing(8)
        self.height_card_heading = QLabel('<b>📏 結構尺寸與淨高回推</b>')
        self.height_card_heading.setStyleSheet('color:#00549e; font-size:9pt;')
        self.height_card_heading.setWordWrap(True)

        self.height_fix_opinion_btn = QPushButton('✨ 套用回推淨高至意見')
        self.height_fix_opinion_btn.setToolTip('將回推計算之正確梁下淨高自動套用到 ③ 檢測員意見')
        self.height_fix_opinion_btn.clicked.connect(self.apply_backcalculated_height_to_opinion)
        theme.primary(self.height_fix_opinion_btn)
        self.height_fix_opinion_btn.hide()

        self.height_card_toggle_btn = QToolButton()
        self.height_card_toggle_btn.setText('收合')
        self.height_card_toggle_btn.setCheckable(True)
        self.height_card_toggle_btn.setChecked(True)
        self.height_card_toggle_btn.setArrowType(Qt.ArrowType.DownArrow)
        self.height_card_toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.height_card_toggle_btn.toggled.connect(lambda on: self.set_height_card_collapsed(not on))

        hv_head.addWidget(self.height_card_heading, 1)
        hv_head.addWidget(self.height_fix_opinion_btn)
        hv_head.addWidget(self.height_card_toggle_btn)
        hv_lay.addLayout(hv_head)

        self.height_card_body = QWidget()
        body_lay = QVBoxLayout(self.height_card_body)
        body_lay.setContentsMargins(0, 2, 0, 0)
        body_lay.setSpacing(6)

        self.height_railing_edit = QLineEdit()
        self.height_railing_edit.setPlaceholderText('例 1.10')
        self.height_railing_edit.setFixedWidth(72)
        self.height_railing_edit.setToolTip('護欄／欄杆高度（單位：公尺 m）；會自動嘗試由本期掃描帶入，可手動微調')

        self.height_slab_edit = QLineEdit()
        self.height_slab_edit.setPlaceholderText('例 0.20')
        self.height_slab_edit.setFixedWidth(72)
        self.height_slab_edit.setToolTip('橋面板厚（單位：公尺 m）；填寫後會一併寫入總表「橋面板厚(m)」欄')

        self.height_girder_edit = QLineEdit()
        self.height_girder_edit.setPlaceholderText('例 0.90')
        self.height_girder_edit.setFixedWidth(72)
        self.height_girder_edit.setToolTip('大梁高度（單位：公尺 m）；委外檢測提供時可直接補填並同步寫入總表「大梁高度(m)」欄')

        self.height_rtb_edit = QLineEdit()
        self.height_rtb_edit.setPlaceholderText('點擊開啟單跨(H)／多跨(P1, P2…)填寫視窗（含副螢幕拍攝照片檢核）')
        self.height_rtb_edit.setToolTip('點擊開啟獨立填寫視窗（單跨 H=／多跨 P1=, P2=…，並可於副螢幕開啟拍攝照片檢核）')
        self.height_rtb_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rtb_click_filter = _RtbClickFilter(self.open_rtb_height_dialog, self.height_rtb_edit)
        self.height_rtb_edit.installEventFilter(self._rtb_click_filter)

        for ed in (self.height_railing_edit, self.height_slab_edit, self.height_girder_edit, self.height_rtb_edit):
            ed.textEdited.connect(self._on_height_input_edited)
        for ed in (self.height_railing_edit, self.height_slab_edit, self.height_girder_edit):
            ed.editingFinished.connect(self._maybe_collapse_height_card)

        # 第一列：護欄高度／橋面板厚／大梁高度（標籤緊貼輸入格，右側顯示主梁型式防呆提示）
        hv_row1 = QHBoxLayout()
        hv_row1.setSpacing(4)
        for n, (text, ed) in enumerate((('護欄高度(m)', self.height_railing_edit), ('橋面板厚(m)', self.height_slab_edit),
                                        ('大梁高度(m)', self.height_girder_edit))):
            if n:
                hv_row1.addSpacing(12)
            hv_row1.addWidget(QLabel(text))
            hv_row1.addWidget(ed)
        self.height_girder_type_label = QLabel('')
        self.height_girder_type_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        hv_row1.addSpacing(12)
        hv_row1.addWidget(self.height_girder_type_label, 1)
        body_lay.addLayout(hv_row1)

        # 第二列：欄杆至河床高度（點擊即開啟獨立填寫小窗）
        hv_row2 = QHBoxLayout()
        hv_row2.setSpacing(6)
        hv_row2.addWidget(QLabel('欄杆至河床高度(m)'))
        hv_row2.addWidget(self.height_rtb_edit, 1)
        body_lay.addLayout(hv_row2)

        self.height_verify_label = QLabel('未填欄杆至河床高度：以 ③ 檢測員意見所輸入淨高為主（補填板厚／大梁高度仍會寫入總表）')
        self.height_verify_label.setWordWrap(True)
        self.height_verify_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        body_lay.addWidget(self.height_verify_label)

        hv_lay.addWidget(self.height_card_body)
        self._rtb_height_dialog = None
        return self.height_verify_card

    def _height_fields_complete(self) -> bool:
        """所有必填結構尺寸與欄杆至河床高度皆已有值（實心版梁免填大梁高度）。"""
        if not hasattr(self, 'height_rtb_edit'):
            return False
        railing = self.height_railing_edit.text().strip()
        slab = self.height_slab_edit.text().strip()
        girder = self.height_girder_edit.text().strip()
        rtb = self.height_rtb_edit.text().strip()
        girder_ok = bool(girder) or getattr(self, '_girder_kind', '') == 'slab'
        return bool(railing and slab and rtb and girder_ok)

    def set_height_card_collapsed(self, collapsed: bool):
        """收合／展開 ③ 結構尺寸與淨高回推卡片；收合時於標題列顯示單行摘要。"""
        body = getattr(self, 'height_card_body', None)
        btn = getattr(self, 'height_card_toggle_btn', None)
        if body is None or btn is None:
            return
        expanded = not bool(collapsed)
        body.setVisible(expanded)
        btn.blockSignals(True)
        btn.setChecked(expanded)
        btn.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        btn.setText('收合' if expanded else '展開修改')
        btn.blockSignals(False)
        self._update_height_card_heading()

    def _update_height_card_heading(self):
        head = getattr(self, 'height_card_heading', None)
        body = getattr(self, 'height_card_body', None)
        if head is None or body is None:
            return
        if body.isVisible():
            head.setText('<b>📏 結構尺寸與淨高回推</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#00549e')}; font-size:9pt;")
            return
        parts = []
        r = self.height_railing_edit.text().strip()
        s = self.height_slab_edit.text().strip()
        g = self.height_girder_edit.text().strip()
        rtb = self.height_rtb_edit.text().strip()
        if r:
            parts.append(f'護欄 {r}')
        if s:
            parts.append(f'板厚 {s}')
        if getattr(self, '_girder_kind', '') == 'slab':
            parts.append('實心版(免大梁)')
        elif g:
            parts.append(f'大梁 {g}')
        if rtb:
            parts.append(f'欄杆至河床 {rtb}')
        summary = ' · '.join(parts) if parts else '尚未填寫'
        res = self.current_height_check()
        st = res.get('status')
        if st == 'mismatch':
            head.setText(f'<b>⚠ 結構尺寸｜{summary}（回推與意見不一致）</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#b91c1c')}; font-size:9pt;")
        elif self._height_fields_complete():
            head.setText(f'<b>✓ 結構尺寸｜{summary}</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-size:9pt;")
        else:
            head.setText(f'<b>📏 結構尺寸｜{summary}</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#00549e')}; font-size:9pt;")

    def _maybe_collapse_height_card(self):
        if not self._height_fields_complete():
            return
        card = getattr(self, 'height_verify_card', None)
        fw = card.window().focusWidget() if card is not None and card.window() is not None else None
        if fw is not None and card is not None and card.isAncestorOf(fw):
            return
        self.set_height_card_collapsed(True)

    def _bridge_span_count(self) -> int:
        from ..core.opinion import number as _op_num
        header = getattr(self, 'current_header', None) or {}
        spans = _op_num(header.get('總橋孔數'))
        if spans <= 0:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
            spans = _op_num((basic or {}).get('總橋孔數') or (basic or {}).get('跨數'))
        return spans

    def open_rtb_height_dialog(self):
        """點擊「欄杆至河床高度(m)」開啟獨立小視窗（單跨 H=／多跨 P1=, P2=…，並可副螢幕開啟拍攝照片檢核）。"""
        from .height_dialog import RtbHeightDialog
        existing = getattr(self, '_rtb_height_dialog', None)
        if existing is not None:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    existing.refresh_photo_btn()
                    return existing
            except RuntimeError:
                pass
            self._rtb_height_dialog = None
        header = getattr(self, 'current_header', None) or {}
        bname = str(header.get('橋梁名稱') or '').strip()
        opener = getattr(self, 'open_own_photos_detached', None)
        is_det = (lambda: getattr(self, 'own_photo_window', None) is not None) if opener is not None else None
        dlg = RtbHeightDialog(
            bname,
            spans=self._bridge_span_count(),
            current_text=self.height_rtb_edit.text().strip(),
            railing=self.height_railing_edit.text().strip(),
            slab=self.height_slab_edit.text().strip(),
            girder=self.height_girder_edit.text().strip(),
            girder_required=getattr(self, '_girder_kind', '') != 'slab',
            own_photo_opener=opener,
            is_photo_detached=is_det,
            parent=self,
        )

        def on_applied(text):
            self.height_rtb_edit.setText(text)
            self._on_height_input_edited()
            if self._height_fields_complete():
                self.set_height_card_collapsed(True)

        def on_closed(_=0):
            if getattr(self, '_rtb_height_dialog', None) is dlg:
                self._rtb_height_dialog = None

        dlg.applied.connect(on_applied)
        dlg.finished.connect(on_closed)
        self._rtb_height_dialog = dlg
        dlg.open()
        return dlg

    def _refresh_rtb_dialog_photo_btn(self):
        dlg = getattr(self, '_rtb_height_dialog', None)
        if dlg is not None:
            try:
                dlg.refresh_photo_btn()
            except RuntimeError:
                self._rtb_height_dialog = None

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def rebuild_custom_pills(self):
        if not hasattr(self, 'custom_pills_flow'):
            return
        self._clear_layout(self.custom_pills_flow)
        self.custom_pill_buttons = {}
        schema = self.active_sheet_schema()
        if not schema.custom_fields:
            empty = QLabel('目前表單未設定自訂填寫項目（可至「⑥ 橋梁總表 → 初始化 → 1. 編輯縣市總表與自訂欄位…」新增）。')
            empty.setStyleSheet('color:#64748b;')
            self.custom_pills_flow.addWidget(empty)
            self.custom_editor_card.hide()
            return
        for cf in schema.custom_fields:
            key = cf.get('key') or cf.get('label')
            btn = QPushButton('')
            btn.setCheckable(True)
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _=False, k=key: self.toggle_custom_editor(k))
            self.custom_pills_flow.addWidget(btn)
            self.custom_pill_buttons[key] = (btn, cf)
        self.refresh_custom_pill_labels()
        if self._active_custom_key in self.custom_pill_buttons:
            self._open_custom_editor(self._active_custom_key)
        else:
            self._active_custom_key = ''
            self.custom_editor_card.hide()

    def refresh_custom_pill_labels(self):
        for key, (btn, cf) in getattr(self, 'custom_pill_buttons', {}).items():
            label = str(cf.get('label') or key)
            short = label if len(label) <= 10 else label[:9] + '…'
            val = str(self.custom_field_values.get(key) or '').strip()
            active = (key == self._active_custom_key)
            btn.blockSignals(True)
            btn.setChecked(active)
            if val:
                val_short = val if len(val) <= 12 else val[:11] + '…'
                btn.setText(f'{short}：{val_short} ✓')
                btn.setStyleSheet(
                    'QPushButton { background:#e3f0ff; color:#00549e; border:1.5px solid #0067c0; font-weight:bold; }'
                    if active else
                    'QPushButton { background:#e8f5e9; color:#1b5e20; border:1px solid #81c784; font-weight:bold; }'
                )
            else:
                btn.setText(f'{short}：未填')
                btn.setStyleSheet(
                    'QPushButton { background:#e3f0ff; color:#00549e; border:1.5px solid #0067c0; font-weight:bold; }'
                    if active else ''
                )
            btn.setToolTip(f'{label}\n目前值：{val or "（未填寫）"}\n點選展開或收合編輯區')
            btn.blockSignals(False)
        if hasattr(self, 'custom_pills_flow') and hasattr(self, 'custom_pills_host'):
            self.custom_pills_flow.invalidate()
            self.custom_pills_host.updateGeometry()
            self.custom_pills_host.update()

    def toggle_custom_editor(self, field_key):
        if self._active_custom_key == field_key and self.custom_editor_card.isVisible():
            self._active_custom_key = ''
            self.custom_editor_card.hide()
            self.refresh_custom_pill_labels()
            return
        self._open_custom_editor(field_key)

    def _set_custom_value(self, field_key, value, *, manual=True):
        val = str(value or '').strip()
        if manual:
            if not hasattr(self, '_manual_custom_keys'):
                self._manual_custom_keys = set()
            if not hasattr(self, '_auto_urgent_keys'):
                self._auto_urgent_keys = set()
            self._manual_custom_keys.add(field_key)
            self._auto_urgent_keys.discard(field_key)
        if val:
            self.custom_field_values[field_key] = val
        else:
            self.custom_field_values.pop(field_key, None)
        self.save_custom_for_access()
        self.refresh_custom_pill_labels()
        self.refresh_export_custom_option()

    @staticmethod
    def _urgent_field_role(cf: dict) -> str:
        """辨識自訂欄位是否屬於「應維修構件」('members') 或「應維修處理建議」('advice')。"""
        key = str(cf.get('key') or '').strip()
        label = str(cf.get('label') or cf.get('header') or '').replace('\n', '').strip()
        if key == 'repair_members' or '應維修構件' in label or '待維修構件' in label:
            return 'members'
        if key == 'repair_advice' or '應維修處理建議' in label or '待維修處理建議' in label:
            return 'advice'
        return ''

    def memorize_confirmed_urgent(self) -> tuple[str, str] | None:
        """依 ①② 已確認之本期缺失記憶 U≧3 應維修構件與處理建議（供切入 ⑤ 頁自動帶入）。"""
        pairs = getattr(self, 'pairs', None) or []
        review = getattr(self, 'review', None)
        if not pairs or review is None or not getattr(review, 'bridge', ''):
            return None
        from ..core.list_fields import extract_urgent_summary
        from ..core.opinion import entries_from

        planned = getattr(self, 'planned_values', None)
        entries = entries_from(pairs, review, planned)
        members_txt, advice_txt = extract_urgent_summary(entries)
        bkey = (str(review.bridge or '').strip(), str(review.current_date or '').strip())
        self._memorized_urgent = (bkey, members_txt, advice_txt)
        return members_txt, advice_txt

    def auto_fill_urgent_custom_fields(self, *, force: bool = False) -> bool:
        """將已記憶／已確認之本期 U≧3 構件與建議自動帶入 ⑤ 頁自訂項目（不覆蓋使用者手動修改）。"""
        info = self._effective_access_bridge() if hasattr(self, '_effective_access_bridge') else None
        if not info or info.get('standalone'):
            return False
        review = getattr(self, 'review', None)
        if review is None or not getattr(review, 'bridge', ''):
            return False
        cur_bkey = (str(review.bridge or '').strip(), str(review.current_date or '').strip())
        res = self.memorize_confirmed_urgent()
        if res is None:
            mem = getattr(self, '_memorized_urgent', None)
            if not mem or mem[0] != cur_bkey:
                return False
            members_txt, advice_txt = mem[1], mem[2]
        else:
            members_txt, advice_txt = res

        schema = self.active_sheet_schema()
        if not hasattr(self, '_manual_custom_keys'):
            self._manual_custom_keys = set()
        if not hasattr(self, '_auto_urgent_keys'):
            self._auto_urgent_keys = set()

        changed = False
        for cf in schema.custom_fields or ():
            role = self._urgent_field_role(cf)
            if not role:
                continue
            key = cf.get('key') or cf.get('label')
            if not force:
                if key in self._manual_custom_keys:
                    continue
                # 已有先前存檔（非本次自動帶入）且非空時保留人工既有值
                existing = str(self.custom_field_values.get(key) or '').strip()
                if existing and key not in self._auto_urgent_keys:
                    continue
            no_text = str(cf.get('no_text') or '無')
            target_val = (members_txt if role == 'members' else advice_txt) or no_text
            if str(self.custom_field_values.get(key) or '').strip() != target_val:
                self.custom_field_values[key] = target_val
                changed = True
            self._auto_urgent_keys.add(key)
            if force:
                self._manual_custom_keys.discard(key)

        if changed:
            self.save_custom_for_access()
        self.refresh_custom_pill_labels()
        if self._active_custom_key in getattr(self, 'custom_pill_buttons', {}) and self.custom_editor_card.isVisible():
            self._open_custom_editor(self._active_custom_key)
        self.refresh_export_custom_option()
        return changed

    def save_custom_for_access(self):
        info = self._effective_access_bridge()
        if not info or not info.get('name'):
            return
        save_custom_values(self.review_dir, info['name'], info.get('date', ''), self.custom_field_values)

    def load_custom_for_access(self):
        info = self._effective_access_bridge()
        self._manual_custom_keys = set()
        self._auto_urgent_keys = set()
        if not info or not info.get('name'):
            self.custom_field_values = {}
        else:
            vals = load_custom_values(self.review_dir, info['name'], info.get('date', ''))
            if not vals and info.get('date'):
                vals = load_custom_values(self.review_dir, info['name'], '')
            self.custom_field_values = dict(vals)
            if not info.get('standalone'):
                self.auto_fill_urgent_custom_fields(force=False)
                self._sync_height_inputs_from_values()
                return
        self._sync_height_inputs_from_values()
        self.refresh_custom_pill_labels()
        if self._active_custom_key in getattr(self, 'custom_pill_buttons', {}) and self.custom_editor_card.isVisible():
            self._open_custom_editor(self._active_custom_key)
        self.refresh_export_custom_option()

    def _prefill_known_bridge_heights(self):
        """自動帶入既有護欄高度、橋面板厚與大梁高度（不覆蓋使用者已填的值）：
        先回讀總表這座橋已填的值，沒有再用本期掃描／網站讀到的基本資料（橋面板厚），都沒有才留空給使用者填。"""
        railing_val = ''
        slab_val = ''
        girder_val = ''
        current_scan = getattr(self, 'current_scan', None)
        if isinstance(current_scan, dict):
            railing_val = bridge_list.railing_height(current_scan)
        # 先回讀總表這座橋已有的橋面板厚／大梁高度／欄杆高度（本機 Excel 或 Google 試算表），沒有再用網站讀到的基本資料
        listed = self.list_heights_for_bridge()
        slab_val = listed.get('slab', '')
        girder_val = listed.get('girder', '')
        railing_val = railing_val or listed.get('railing', '')
        basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        if isinstance(basic, dict):
            if not slab_val:
                slab_val = str(basic.get('橋面板厚(m)') or basic.get('橋面板厚') or '').strip()
            if not girder_val:
                girder_val = str(basic.get('大梁高度(m)') or basic.get('大梁高度') or '').strip()
            if not railing_val:
                railing_val = str(basic.get('欄杆高度(m)') or basic.get('護欄高度(m)') or '').strip()
        return railing_val, slab_val, girder_val

    def list_heights_for_bridge(self):
        """這座橋在目前同步的總表裡已填的橋面板厚／大梁高度／欄杆高度（依二代系統ID，其次橋名）；讀不到回傳空 dict。
        本機 Excel 依檔案修改時間快取；Google 試算表沿用一次匯出、快取 10 分鐘（切換橋梁不重複連線）。"""
        from datetime import datetime as _dt
        from ..core.list_fields import heights_index
        header = getattr(self, 'current_header', None) or {}
        ident = str(getattr(self, 'inventory', '') or '').strip()
        name = re.sub(r'\s+', '', str(header.get('橋梁名稱') or ''))
        if not ident and not name:
            return {}
        try:
            cloud = self.list_is_google() if hasattr(self, 'list_is_google') else False
            if cloud:
                client = self.google_client()
                if client is None:
                    return {}
                cache_key = ('google', client.url)
            else:
                path = self.list_path() if hasattr(self, 'list_path') else None
                if not path or not path.is_file():
                    return {}
                cache_key = ('excel', str(path), path.stat().st_mtime)
            cached = getattr(self, '_heights_index_cache', None)
            fresh = cached and cached[0] == cache_key and (cache_key[0] == 'excel' or (_dt.now() - cached[1]).total_seconds() < 600)
            if not fresh:
                if cloud:
                    exported = run_bg(client.export_all) or {}
                    sheets = [(sh.get('headers') or [], sh.get('rows') or []) for sh in exported.get('sheets') or []]
                else:
                    from openpyxl import load_workbook
                    book = load_workbook(path, read_only=True, data_only=True)
                    try:
                        sheets = []
                        for ws in book.worksheets:
                            rows = list(ws.iter_rows(values_only=True))
                            if rows:
                                sheets.append((list(rows[0]), [list(r) for r in rows[1:]]))
                    finally:
                        book.close()
                cached = (cache_key, _dt.now(), heights_index(sheets))
                self._heights_index_cache = cached
        except FILE_ERRORS as error:                         # 讀不到總表不影響填寫，只是不預帶
            if hasattr(self, 'log'):
                self.log(f'⑤ 淨高回推：讀取總表板厚／大梁高度失敗（{error}），請手動填寫')
            return {}
        index = cached[2]
        return dict(index.get(('id', ident)) or index.get(('name', name)) or {})

    def _sync_height_inputs_from_values(self):
        """切換橋梁或重載自訂資料時，同步填入 ⑤ 淨高／板厚／大梁／欄杆至河床高度輸入格並更新檢核。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        vals = getattr(self, 'custom_field_values', None) or {}
        auto_r, auto_s, auto_g = self._prefill_known_bridge_heights()
        mapping = (
            (self.height_railing_edit, str(vals.get(HEIGHT_KEY_RAILING) or auto_r or '').strip()),
            (self.height_slab_edit, str(vals.get(HEIGHT_KEY_SLAB) or auto_s or '').strip()),
            (self.height_girder_edit, str(vals.get(HEIGHT_KEY_GIRDER) or auto_g or '').strip()),
            (self.height_rtb_edit, str(vals.get(HEIGHT_KEY_RTB) or '').strip()),
        )
        for ed, txt in mapping:
            ed.blockSignals(True)
            ed.setText(txt)
            ed.blockSignals(False)
        self.apply_girder_guard()
        self.refresh_height_verification()
        self.set_height_card_collapsed(self._height_fields_complete())

    def main_girder_type(self):
        """本橋主梁型式（網站基本資料；6.9 起基本資料 json 的 cad／site_fields 才有）；讀不到回傳空白。"""
        try:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        except FILE_ERRORS:                                  # 讀不到基本資料不影響填寫
            basic = {}
        basic = basic or {}
        return str((basic.get('cad') or {}).get('主梁型式') or (basic.get('site_fields') or {}).get('主梁型式')
                   or basic.get('主梁型式') or '').strip()

    def apply_girder_guard(self):
        """實心版梁／一般梁橋防呆：實心版梁鎖住大梁高度（版即梁，計算不重複扣）；一般梁橋大梁高度為必填（缺則檢核顯示尚缺）。"""
        from ..core.list_fields import girder_kind
        if not hasattr(self, 'height_girder_edit'):
            return ''
        kind_text = self.main_girder_type()
        kind = girder_kind(kind_text)
        self._girder_kind = kind
        ed, label = self.height_girder_edit, getattr(self, 'height_girder_type_label', None)
        ed.setEnabled(kind != 'slab')
        ed.setPlaceholderText('實心版免填' if kind == 'slab' else '例 0.90')
        if label is not None:
            if kind == 'slab':
                note = f'主梁型式：{kind_text}（版即梁，大梁高度免填，淨高回推只扣護欄高度＋橋面板厚）'
                if ed.text().strip():
                    note += '；已填的大梁高度不列入計算、不寫入總表'
            elif kind == 'girder':
                note = f'主梁型式：{kind_text}（梁式橋，大梁高度必填）'
            elif kind == 'mixed':
                note = f'主梁型式：{kind_text}（含實心版與梁式構件：大梁高度請依量測淨高那一跨的型式填寫）'
            else:
                note = '主梁型式：未讀到（重新比對基本資料後顯示；未判斷前不鎖定）'
            label.setText(note)
            label.setStyleSheet('color:%s; font-size:8.6pt;' % ('#b45309' if kind in ('slab', 'mixed') else '#64748b'))
        return kind

    def _on_height_input_edited(self, *_):
        """使用者編輯護欄高度／板厚／大梁高度／欄杆至河床高度：即時存檔並重新回推檢核 ③ 意見淨高。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        pairs = (
            (HEIGHT_KEY_RAILING, self.height_railing_edit.text().strip()),
            (HEIGHT_KEY_SLAB, self.height_slab_edit.text().strip()),
            (HEIGHT_KEY_GIRDER, self.height_girder_edit.text().strip()),
            (HEIGHT_KEY_RTB, self.height_rtb_edit.text().strip()),
        )
        for k, v in pairs:
            if v:
                self.custom_field_values[k] = v
            else:
                self.custom_field_values.pop(k, None)
        self.save_custom_for_access()
        self.refresh_height_verification()
        self.refresh_export_custom_option()

    def _fill_rtb_multispan_template(self):
        """依本橋跨數自動帶入多跨欄杆至河床高度輸入範本（例：3 跨 → P1=、P2=；單跨 → H=）。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        from ..core.opinion import number as _op_num
        header = getattr(self, 'current_header', None) or {}
        spans = _op_num(header.get('總橋孔數'))
        if spans <= 0:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
            spans = _op_num((basic or {}).get('總橋孔數') or (basic or {}).get('跨數'))
        if spans > 1:
            tpl = '、'.join(f'P{i}=' for i in range(1, spans))
        else:
            tpl = 'H='
        self.height_rtb_edit.setText(tpl)
        self.height_rtb_edit.setFocus()
        self._on_height_input_edited()

    def _current_opinion_text_for_height_check(self):
        """取得目前 ③ 檢測員意見最新文字（優先畫面編輯框，其次 height_line，其次網站現有意見）。"""
        if hasattr(self, 'opinion_edit') and getattr(self, 'opinion_items', None):
            txt = self.opinion_edit.toPlainText().strip()
            if txt:
                return txt
        hl = str(getattr(self, 'height_line', '') or '').strip()
        if hl:
            return hl
        header = getattr(self, 'current_header', None) or {}
        return str(header.get('檢測員意見') or '').strip()

    def current_height_check(self):
        """依目前 ⑤ 欄位與 ③ 檢測員意見執行淨高回推與一致性檢核。"""
        from ..core.list_fields import verify_height_against_opinion
        if hasattr(self, 'height_rtb_edit'):
            rtb = self.height_rtb_edit.text().strip()
            railing = self.height_railing_edit.text().strip()
            slab = self.height_slab_edit.text().strip()
            girder = self.height_girder_edit.text().strip()
        else:
            vals = getattr(self, 'custom_field_values', None) or {}
            rtb = str(vals.get(HEIGHT_KEY_RTB) or '').strip()
            railing = str(vals.get(HEIGHT_KEY_RAILING) or '').strip()
            slab = str(vals.get(HEIGHT_KEY_SLAB) or '').strip()
            girder = str(vals.get(HEIGHT_KEY_GIRDER) or '').strip()
        pairs = getattr(self, 'pairs', None) or []
        has_girder = any(p.current is not None and p.current.component == '主梁' for p in pairs) if pairs else True
        kind = getattr(self, '_girder_kind', '')
        if kind == 'slab':
            has_girder = False                               # 實心版梁：淨高寫「橋下淨高」、不扣大梁高度
        op_txt = self._current_opinion_text_for_height_check()
        return verify_height_against_opinion(rtb, railing, slab, girder, op_txt, has_girder=has_girder,
                                             girder_required=kind != 'slab')

    def refresh_height_verification(self):
        """更新 ⑤ 頁淨高回推檢核狀態列與「修正 ③ 意見淨高並前往確認」按鈕。"""
        if not hasattr(self, 'height_verify_label'):
            return
        res = self.current_height_check()
        st = res['status']
        self.height_verify_label.setText(res['message'])
        if st == 'no_rtb':
            self.height_verify_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        elif st == 'match':
            self.height_verify_label.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.6pt;')
        elif st in ('incomplete', 'invalid'):
            self.height_verify_label.setStyleSheet('color:#b45309; font-weight:bold; font-size:8.6pt;')
        else:  # mismatch
            self.height_verify_label.setStyleSheet('color:#b91c1c; font-weight:bold; font-size:8.8pt;')
        if hasattr(self, 'height_fix_opinion_btn'):
            self.height_fix_opinion_btn.setVisible(st == 'mismatch' and bool(res.get('expected_opinion_line')))
        self._update_height_card_heading()

    def apply_backcalculated_height_to_opinion(self):
        """將由 ⑤ 欄杆至河床高度回推的梁下淨高自動套用到 ③ 檢測員意見並導引使用者確認送出。"""
        res = self.current_height_check()
        new_line = res.get('expected_opinion_line') or ''
        if not new_line:
            return False
        if not getattr(self, 'pairs', None):
            QMessageBox.information(self, '修正檢測員意見淨高', '尚未開啟掃描橋梁，無法套用到 ③ 檢測員意見。')
            return False
        if not getattr(self, 'opinion_items', None) and hasattr(self, 'load_opinion'):
            self.load_opinion()
        # 保留既有標題（梁下淨高 vs 橋下淨高）
        old_line = str(getattr(self, 'height_line', '') or '').strip()
        if old_line.startswith('橋下淨高') and new_line.startswith('梁下淨高'):
            new_line = '橋下淨高' + new_line[4:]
        elif old_line.startswith('梁下淨高') and new_line.startswith('橋下淨高'):
            new_line = '梁下淨高' + new_line[4:]
        self.height_line = new_line
        if hasattr(self, 'recompose'):
            self.recompose(panel=True)
        if hasattr(self, 'tabs') and hasattr(self, 'opinion_tab'):
            self.tabs.setCurrentWidget(self.opinion_tab)
        if hasattr(self, 'opinion_status'):
            self.opinion_status._skip_retheme = True
            self.opinion_status.setText(f'⚠ 已依 ⑤ 欄杆至河床高度自動修正淨高為「{new_line}」，請核對下方意見無誤後按「寫入網站」！')
            self.opinion_status.setStyleSheet(f"color:{theme.adapt_fg('#b45309')}; font-weight:bold;")
        self.refresh_height_verification()
        self.log(f'委外淨高回推修正 ③ 意見淨高：{new_line}')
        theme.show_toast(self, f'✓ 已自動修正 ③ 意見淨高（{new_line}），請於 ③ 核對後按「寫入網站」', kind='info', ms=5200)
        return True

    def guard_height_mismatch_before_write(self, action_label='輸出 Excel'):
        """輸出 Excel 或寫入總表前檢核：若 ⑤ 欄杆至河床高度回推淨高與 ③ 意見不一致，彈出導引視窗。回傳 True 才繼續。"""
        if not self.isVisible():
            return True
        res = self.current_height_check()
        if res['status'] != 'mismatch':
            return True
        detail = '\n'.join(f'・{d}' for d in res['diffs'][:8])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(f'{action_label}前 — 淨高回推檢核不一致')
        box.setText(
            f'偵測到「⑤ 欄杆至河床高度」回推之淨高與「③ 檢測員意見」不一致：\n\n'
            f'{detail}\n\n'
            f'建議修正為：{res["expected_opinion_line"]}\n\n'
            '是否立即自動修正 ③ 檢測員意見並前往確認？'
        )
        btn_fix = box.addButton('✨ 修正 ③ 意見淨高並前往確認（推薦）', QMessageBox.ButtonRole.AcceptRole)
        btn_skip = box.addButton(f'略過，直接{action_label}', QMessageBox.ButtonRole.DestructiveRole)
        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_fix:
            self.apply_backcalculated_height_to_opinion()
            return False
        return clicked is btn_skip

    def export_custom_values_map(self, for_export_bridge=False):
        """回傳 {總表表頭: 填寫值} 供同步總表（本機 Excel／Google 試算表）使用（含板厚、大梁高度、委外欄杆至河床高度）。"""
        schema = self.active_sheet_schema()
        if for_export_bridge and getattr(self, 'access_bridge', None) and self.access_bridge.get('standalone'):
            vals = load_custom_values(self.review_dir, self.review.bridge, self.review.current_date)
            if not vals:
                vals = load_custom_values(self.review_dir, self.review.bridge, '')
        else:
            vals = self.custom_field_values
        out = {}
        for cf in schema.custom_fields or ():
            key = cf.get('key') or cf.get('label')
            head = str(cf.get('header') or cf.get('label') or '').strip()
            val = str(vals.get(key) or '').strip()
            if head and val:
                out[head] = val
        # 補填之橋面板厚、大梁高度與委外欄杆至河床高度同步寫入總表對應標準欄
        slab = str(vals.get(HEIGHT_KEY_SLAB) or '').strip()
        girder = str(vals.get(HEIGHT_KEY_GIRDER) or '').strip()
        rtb_raw = str(vals.get(HEIGHT_KEY_RTB) or '').strip()
        if slab:
            out['橋面板厚(m)'] = slab
        if girder and getattr(self, '_girder_kind', '') != 'slab':     # 實心版梁沒有大梁：不寫大梁高度
            out['大梁高度(m)'] = girder
        if rtb_raw:
            from ..core.list_fields import parse_height_map
            parsed = parse_height_map(rtb_raw)
            if parsed:
                if len(parsed) == 1 and parsed[0][0] == 'H':
                    out['欄杆至河床高度(m)'] = f'{parsed[0][1]:.2f}'
                else:
                    out['欄杆至河床高度(m)'] = '\n'.join(
                        f'P{int(k[1:]):02d}={v:.2f}' if k.startswith('P') and k[1:].isdigit() else f'{k}={v:.2f}'
                        for k, v in parsed
                    )
            else:
                out['欄杆至河床高度(m)'] = rtb_raw
        return out

    def export_custom_sheet_rows(self):
        """⑤ 區塊三輸出比對 Excel 時「其他自訂項目」工作表列清單 [(項目名稱, 內容)]。"""
        rows = []
        note = self.access_note.text().strip() if hasattr(self, 'access_note') else ''
        if note and not (getattr(self, 'access_bridge', None) and self.access_bridge.get('standalone')):
            rows.append(('其他檢測特殊情形', note))
        for head, val in self.export_custom_values_map(for_export_bridge=True).items():
            rows.append((head.replace('\n', ''), val))
        return rows

    def sync_photo_flag_to_list(self, bridge):
        """④ 基本照片六張齊全時自動同步「六張基本照片拍攝 → 是」到本機 Excel 或 Google 試算表；若已為「是」則不重複寫入。"""
        schema = self.active_sheet_schema()
        if not schema.include_photos:
            return False
        if not hasattr(self, 'photo_panel') or not self.photo_panel.sync_list_check.isChecked():
            return False
        inv = str((bridge or {}).get('inventory') or self.inventory or '').strip()
        name = str((bridge or {}).get('name') or '').strip()
        if not (inv or name):
            return False
        # 同一工作階段同一座橋已同步成「是」：不再呼叫；同步進行中（背景執行）也不重入
        synced = self.__dict__.setdefault('_photo_flag_synced', set())
        if (inv, name) in synced or getattr(self, '_photo_flag_syncing', False):
            return False
        self._photo_flag_syncing = True
        try:
            done = self._sync_photo_flag(inv, name)
        finally:
            self._photo_flag_syncing = False
        if done is not None:
            synced.add((inv, name))
        return bool(done)

    def _sync_photo_flag(self, inv, name):
        """寫入總表（Google Apps Script 或本機 Excel）改在背景執行緒，畫面不凍結；
        回傳 True／False＝已同步（有無變更），None＝失敗或無法同步（下次可再試）。"""
        if self.list_is_google():
            client = self.google_client()
            if client is None:
                return None
            try:
                report = run_bg(client.sync_photos_only, inv, name)
            except GoogleSyncError as error:
                self.log(f'基本照片同步 Google 試算表失敗：{error}')
                t_desc = self._current_list_target_desc() if hasattr(self, '_current_list_target_desc') else 'Google 試算表'
                theme.show_toast(self, f'⚠ {t_desc}同步基本照片失敗（{name}）：{error}', kind='warn', ms=6000)
                return None
            self.log('基本照片同步 Google 試算表：' + '；'.join(report))
            theme.show_toast(self, f'✓ 已同步總表「六張基本照片拍攝 → 是」（{name}）', kind='info')
            return True
        list_file = self.list_path()
        if list_file is None or not list_file.is_file():
            return None
        try:
            changed, summary = run_bg(bridge_list.write_photos_only, list_file, inv, '', name,
                                      backup_dir=self.review_dir.parent / 'backup')
        except bridge_list.ListError as error:
            self.log(f'基本照片同步 Excel 總表失敗：{error}')
            theme.show_toast(self, f'⚠ 總表（{list_file.name}）同步基本照片失敗（{name}）：{error}', kind='warn', ms=6000)
            return None
        self.log(f'基本照片同步 Excel 總表：{summary}')
        if changed:
            theme.show_toast(self, f'✓ 已同步總表「六張基本照片拍攝 → 是」（{name}）', kind='info')
        return changed

