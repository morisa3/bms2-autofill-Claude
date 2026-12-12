"""⑤ 區塊二「其他自訂項目填寫」、縣市自訂總表編輯器（產出至 sheet\\）與 ④ 照片狀態同步 Mixin。"""
import re
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QSizePolicy, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import bridge_list
from ..core.custom_schema import (
    FIELD_TYPE_LABELS, SHEET_DIR, TYPE_BRIDGE_PLATE, TYPE_CHOICE, TYPE_TEXT, TYPE_YES_NO, TYPE_YES_NO_TEXT,
    SheetSchema, default_custom_fields, format_bridge_plate, generate_custom_bridge_list, load_custom_values,
    load_schema_store, parse_bridge_plate, save_custom_values, save_schema_store, schema_columns,
)
from ..core.google_sync import GoogleSyncError
from . import theme
from .ui_constants import run_bg


HEIGHT_KEY_RAILING = '_height_railing'
HEIGHT_KEY_SLAB = '_height_slab'
HEIGHT_KEY_GIRDER = '_height_girder'
HEIGHT_KEY_RTB = '_height_rtb'
HEIGHT_RESERVED_KEYS = (HEIGHT_KEY_RAILING, HEIGHT_KEY_SLAB, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RTB)


class CustomFieldsMixin:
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

        # 淨高與委外尺寸回推檢核區（橋面板厚／大梁高度／欄杆至河床高度＋自動與 ③ 檢測員意見比對導引）
        self.height_verify_card = QFrame()
        self.height_verify_card.setObjectName('BasicBar')
        self.height_verify_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        hv_lay = QVBoxLayout(self.height_verify_card)
        hv_lay.setContentsMargins(10, 8, 10, 8)
        hv_lay.setSpacing(6)

        hv_head = QHBoxLayout()
        hv_head.setSpacing(8)
        hv_title = QLabel('<b>📏 橋面板厚／大梁高度與委外淨高回推檢核</b>')
        hv_title.setStyleSheet('color:#00549e; font-size:9pt;')
        btn_rtb_tpl = QPushButton('多跨輸入範本 (P1, P2…)')
        btn_rtb_tpl.setToolTip('依本橋跨數自動帶入多跨格式（例：P1=、P2=…）至「欄杆至河床高度(m)」欄位')
        btn_rtb_tpl.clicked.connect(self._fill_rtb_multispan_template)
        hv_head.addWidget(hv_title, 1)
        hv_head.addWidget(btn_rtb_tpl)
        hv_lay.addLayout(hv_head)


        self.height_railing_edit = QLineEdit()
        self.height_railing_edit.setPlaceholderText('例 1.10')
        self.height_railing_edit.setFixedWidth(74)
        self.height_railing_edit.setToolTip('護欄／欄杆高度（單位：公尺 m）；會自動嘗試由本期掃描帶入，可手動微調')

        self.height_slab_edit = QLineEdit()
        self.height_slab_edit.setPlaceholderText('例 0.20')
        self.height_slab_edit.setFixedWidth(74)
        self.height_slab_edit.setToolTip('橋面板厚（單位：公尺 m）；填寫後會一併寫入總表「橋面板厚(m)」欄')

        self.height_girder_edit = QLineEdit()
        self.height_girder_edit.setPlaceholderText('例 0.90')
        self.height_girder_edit.setFixedWidth(74)
        self.height_girder_edit.setToolTip('大梁高度（單位：公尺 m）；委外檢測提供時可直接補填並同步寫入總表「大梁高度(m)」欄')

        self.height_rtb_edit = QLineEdit()
        self.height_rtb_edit.setPlaceholderText('委外填寫（留空則以 ③ 意見淨高為主）；單跨如 5.80，多跨如 P1=5.80、P2=5.65')
        self.height_rtb_edit.setToolTip('委外檢測提供之「欄杆至河床高度(m)」：填寫且四項齊全時自動回推梁下淨高並檢核 ③ 檢測員意見；同步總表時將於本期梁下淨高自動導入反推公式')

        for ed in (self.height_railing_edit, self.height_slab_edit, self.height_girder_edit, self.height_rtb_edit):
            ed.textEdited.connect(self._on_height_input_edited)

        # 第一列：護欄高度／橋面板厚／大梁高度（標籤緊貼輸入格，三組之間留間隔，右側顯示主梁型式防呆提示）
        hv_row1 = QHBoxLayout()
        hv_row1.setSpacing(4)
        for n, (text, ed) in enumerate((('護欄高度(m)', self.height_railing_edit), ('橋面板厚(m)', self.height_slab_edit),
                                        ('大梁高度(m)', self.height_girder_edit))):
            if n:
                hv_row1.addSpacing(14)
            hv_row1.addWidget(QLabel(text))
            hv_row1.addWidget(ed)
        self.height_girder_type_label = QLabel('')
        self.height_girder_type_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        hv_row1.addSpacing(14)
        hv_row1.addWidget(self.height_girder_type_label, 1)
        hv_lay.addLayout(hv_row1)
        # 第二列：欄杆至河床高度（較長，獨立一列）
        hv_row2 = QHBoxLayout()
        hv_row2.setSpacing(4)
        hv_row2.addWidget(QLabel('欄杆至河床高度(m)'))
        hv_row2.addWidget(self.height_rtb_edit, 1)
        hv_lay.addLayout(hv_row2)

        hv_res_row = QHBoxLayout()
        hv_res_row.setSpacing(8)
        self.height_verify_label = QLabel('未填欄杆至河床高度：以 ③ 檢測員意見所輸入淨高為主（補填板厚／大梁高度仍會寫入總表）')
        self.height_verify_label.setWordWrap(True)
        self.height_verify_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        self.height_fix_opinion_btn = QPushButton('✨ 修正 ③ 意見淨高並前往確認')
        self.height_fix_opinion_btn.setToolTip('將回推計算之正確梁下淨高自動套用到 ③ 檢測員意見，並切換至 ③ 分頁引導確認送出')
        self.height_fix_opinion_btn.clicked.connect(self.apply_backcalculated_height_to_opinion)
        theme.primary(self.height_fix_opinion_btn)
        self.height_fix_opinion_btn.hide()
        hv_res_row.addWidget(self.height_verify_label, 1)
        hv_res_row.addWidget(self.height_fix_opinion_btn)
        hv_lay.addLayout(hv_res_row)

        outer.addWidget(self.height_verify_card)

        self.apply_active_schema()
        return box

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

    def _open_custom_editor(self, field_key):
        pair = self.custom_pill_buttons.get(field_key)
        if not pair:
            return
        _, cf = pair
        self._active_custom_key = field_key
        self._clear_layout(self.custom_editor_layout)

        label = str(cf.get('label') or field_key)
        kind = cf.get('kind') or TYPE_TEXT
        cur_val = str(self.custom_field_values.get(field_key) or '').strip()

        head = QHBoxLayout()
        role = self._urgent_field_role(cf)
        auto_note = ' <span style="color:#0284c7; font-size:8.3pt;">（由本期 U≧3 自動帶入，可直接微調）</span>' if (
            field_key in getattr(self, '_auto_urgent_keys', set())
        ) else ''
        head.addWidget(QLabel(f'<b style="color:#00549e;">✎ {label}</b>{auto_note}'))
        head.addStretch()
        if role:
            btn_reimport = QPushButton('↻ 重新帶入本期 U≧3')
            btn_reimport.setToolTip('依 ①② 已確認之本期 U≧3 缺失重新帶入應維修構件與處理建議（無 U≧3 則帶入「無」）')
            btn_reimport.clicked.connect(lambda: self.auto_fill_urgent_custom_fields(force=True))
            head.addWidget(btn_reimport)
        btn_clear = QPushButton('清除')
        btn_close = QPushButton('收合')
        btn_clear.clicked.connect(lambda: (self._set_custom_value(field_key, ''), self._open_custom_editor(field_key)))
        btn_close.clicked.connect(lambda: self.toggle_custom_editor(field_key))
        head.addWidget(btn_clear)
        head.addWidget(btn_close)
        self.custom_editor_layout.addLayout(head)

        if kind == TYPE_BRIDGE_PLATE:
            status, has_err, upside = parse_bridge_plate(cur_val)
            row1 = QHBoxLayout()
            row1.setSpacing(12)
            row1.addWidget(QLabel('外觀狀態：'))
            grp_st = QButtonGroup(self.custom_editor_card)
            st_btns = {}
            for i, opt in enumerate(('良好', '遺失', '損壞')):
                rb = QRadioButton(opt)
                rb.setChecked(status == opt)
                grp_st.addButton(rb, i)
                row1.addWidget(rb)
                st_btns[opt] = rb
            cb_err = QCheckBox('內容錯誤')
            cb_err.setChecked(has_err)
            row1.addWidget(cb_err)
            row1.addStretch()
            self.custom_editor_layout.addLayout(row1)

            upside_row_w = QWidget()
            ur = QHBoxLayout(upside_row_w)
            ur.setContentsMargins(0, 0, 0, 0)
            ur.setSpacing(10)
            ur.addWidget(QLabel('內容錯誤細節 — 擺放位置顛倒：'))
            grp_up = QButtonGroup(upside_row_w)
            rb_up_no = QRadioButton('否')
            rb_up_yes = QRadioButton('是（自動加上「擺放位置顛倒」）')
            grp_up.addButton(rb_up_no, 0)
            grp_up.addButton(rb_up_yes, 1)
            rb_up_yes.setChecked(upside)
            rb_up_no.setChecked(not upside)
            ur.addWidget(rb_up_no)
            ur.addWidget(rb_up_yes)
            ur.addStretch()
            upside_row_w.setVisible(has_err)
            self.custom_editor_layout.addWidget(upside_row_w)

            preview_lbl = QLabel(f'輸出字串：<b>{cur_val or "（未選擇）"}</b>')
            preview_lbl.setStyleSheet('color:#334155;')
            self.custom_editor_layout.addWidget(preview_lbl)

            def sync_plate(*_):
                err_on = cb_err.isChecked()
                upside_row_w.setVisible(err_on)
                chosen_st = next((k for k, b in st_btns.items() if b.isChecked()), '')
                out = format_bridge_plate(chosen_st, err_on, rb_up_yes.isChecked() if err_on else False)
                preview_lbl.setText(f'輸出字串：<b>{out or "（未選擇）"}</b>')
                self._set_custom_value(field_key, out)

            grp_st.idClicked.connect(sync_plate)
            cb_err.toggled.connect(sync_plate)
            grp_up.idClicked.connect(sync_plate)

        elif kind in (TYPE_YES_NO, TYPE_CHOICE):
            opts = list(cf.get('options') or (['是', '否'] if kind == TYPE_YES_NO else []))
            row = QHBoxLayout()
            row.setSpacing(12)
            grp = QButtonGroup(self.custom_editor_card)
            for idx, opt in enumerate(opts):
                rb = QRadioButton(opt)
                rb.setChecked(cur_val == opt)
                grp.addButton(rb, idx)
                row.addWidget(rb)
            row.addStretch()
            self.custom_editor_layout.addLayout(row)
            grp.idClicked.connect(lambda i: self._set_custom_value(field_key, opts[i]))

        elif kind == TYPE_YES_NO_TEXT:
            no_text = str(cf.get('no_text') or '無')
            is_no = cur_val in ('否', '無', no_text)
            is_yes = bool(cur_val) and not is_no
            row = QHBoxLayout()
            row.setSpacing(12)
            grp = QButtonGroup(self.custom_editor_card)
            rb_no = QRadioButton(f'否（輸出「{no_text}」）')
            rb_yes = QRadioButton('是（填寫詳細內容）')
            grp.addButton(rb_no, 0)
            grp.addButton(rb_yes, 1)
            rb_no.setChecked(is_no)
            rb_yes.setChecked(is_yes)
            row.addWidget(rb_no)
            row.addWidget(rb_yes)
            row.addStretch()
            self.custom_editor_layout.addLayout(row)

            detail_edit = QLineEdit(cur_val if is_yes else '')
            detail_edit.setPlaceholderText(str(cf.get('placeholder') or f'請輸入「{label}」內容…'))
            detail_edit.setVisible(is_yes)
            self.custom_editor_layout.addWidget(detail_edit)

            def sync_ynt(*_):
                yes_on = rb_yes.isChecked()
                detail_edit.setVisible(yes_on)
                if yes_on:
                    detail_edit.setFocus()
                    self._set_custom_value(field_key, detail_edit.text().strip() or '是')
                elif rb_no.isChecked():
                    self._set_custom_value(field_key, no_text)

            grp.idClicked.connect(sync_ynt)
            detail_edit.textEdited.connect(lambda t: self._set_custom_value(field_key, t.strip() or '是') if rb_yes.isChecked() else None)

        else:
            edit = QLineEdit(cur_val)
            edit.setPlaceholderText(str(cf.get('placeholder') or f'輸入「{label}」內容…'))
            edit.textEdited.connect(lambda t: self._set_custom_value(field_key, t))
            self.custom_editor_layout.addWidget(edit)

        self.custom_editor_card.show()
        self.refresh_custom_pill_labels()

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
        except Exception as error:                         # 讀不到總表不影響填寫，只是不預帶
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

    def main_girder_type(self):
        """本橋主梁型式（網站基本資料；6.9 起基本資料 json 的 cad／site_fields 才有）；讀不到回傳空白。"""
        try:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        except Exception:                                  # 讀不到基本資料不影響填寫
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

    def custom_schema_dialog(self):
        """縣市自訂總表結構編輯器：可依縣市自訂年度、是否含 U=1、系統讀取欄位與自訂填寫項目，並產出新總表至 sheet\\ 資料夾。"""
        store = load_schema_store(self.schema_path)
        schemas = {k: SheetSchema.from_dict(v.to_dict()) for k, v in store['schemas'].items()}
        cur_name = {'v': store['active'] if store['active'] in schemas else next(iter(schemas))}

        dlg = QDialog(self)
        dlg.setWindowTitle('縣市自訂橋梁總表編輯與產生器（輸出至 sheet 資料夾）')
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # ── 頂部：縣市表單組態選擇列 ──
        top_card = QFrame()
        top_card.setObjectName('BasicBar')
        tc = QHBoxLayout(top_card)
        tc.setContentsMargins(10, 7, 10, 7)
        tc.setSpacing(8)
        profile_combo = QComboBox()
        profile_combo.setMinimumWidth(160)
        btn_new_prof = QPushButton('＋ 新增縣市表單…')
        btn_del_prof = QPushButton('刪除組態')
        year_spin = QSpinBox()
        year_spin.setRange(110, 150)
        year_spin.setPrefix('民國 ')
        year_spin.setSuffix(' 年')
        tc.addWidget(QLabel('<b>縣市表單組態</b>'))
        tc.addWidget(profile_combo)
        tc.addWidget(btn_new_prof)
        tc.addWidget(btn_del_prof)
        tc.addStretch()
        tc.addWidget(QLabel('<b>年度</b>'))
        tc.addWidget(year_spin)
        outer.addWidget(top_card)

        # ── 區塊 A：標準欄位與系統自動讀取欄位開關 ──
        sys_box = QGroupBox('一、標準核心與系統讀取欄位開關（A–Z 核心欄位預設產出，以下項目可自由勾選是否輸出）')
        sg = QGridLayout(sys_box)
        sg.setContentsMargins(10, 10, 10, 8)
        sg.setHorizontalSpacing(14)
        sg.setVerticalSpacing(6)
        cb_u1 = QCheckBox('包含 U=1 劣化（前期／新增，預設排除）')
        cb_access = QCheckBox('下橋路徑(ABCD) ＋ 輔助設備(A/B)')
        cb_special = QCheckBox('其他檢測特殊情形（由下橋路徑備註自動同步）')
        cb_guard = QCheckBox('護欄高度不足（系統讀取）')
        cb_waste = QCheckBox('橋下堆積物（系統讀取）')
        cb_salt = QCheckBox('疑似鹽害橋梁（系統讀取）')
        cb_photos = QCheckBox('六張基本照片拍攝（系統讀取；取消時 ④ 隱藏同步總表）')
        sg.addWidget(cb_u1, 0, 0)
        sg.addWidget(cb_access, 0, 1)
        sg.addWidget(cb_special, 0, 2)
        sg.addWidget(cb_guard, 1, 0)
        sg.addWidget(cb_waste, 1, 1)
        sg.addWidget(cb_salt, 1, 2)
        sg.addWidget(cb_photos, 2, 0, 1, 3)
        outer.addWidget(sys_box)

        # ── 區塊 B：自訂填寫項目清單（新增／編輯／刪除／排序） ──
        cf_box = QGroupBox('二、自訂填寫項目（將顯示於「⑤ 下橋路徑／匯出 → 二、其他自訂項目填寫」並輸出為總表欄位）')
        cf_lay = QVBoxLayout(cf_box)
        cf_lay.setContentsMargins(10, 10, 10, 8)
        cf_lay.setSpacing(6)

        cf_tbl = QTableWidget(0, 4)
        cf_tbl.setHorizontalHeaderLabels(('欄位名稱', '填寫類型', '選項／否值設定', '欄寬'))
        cf_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cf_tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        cf_tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        cf_tbl.setAlternatingRowColors(True)
        cf_tbl.verticalHeader().setVisible(False)
        cf_tbl.verticalHeader().setDefaultSectionSize(26)
        ch = cf_tbl.horizontalHeader()
        ch.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        ch.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        ch.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ch.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        cf_tbl.setColumnWidth(3, 56)
        cf_lay.addWidget(cf_tbl, 1)

        cf_btns = QHBoxLayout()
        btn_cf_add = QPushButton('＋ 新增自訂欄位…')
        btn_cf_edit = QPushButton('編輯選定欄位…')
        btn_cf_del = QPushButton('刪除')
        btn_cf_up = QPushButton('↑ 上移')
        btn_cf_down = QPushButton('↓ 下移')
        btn_cf_reset = QPushButton('還原內建預設')
        for b in (btn_cf_add, btn_cf_edit, btn_cf_del, btn_cf_up, btn_cf_down):
            cf_btns.addWidget(b)
        cf_btns.addStretch()
        cf_btns.addWidget(btn_cf_reset)
        cf_lay.addLayout(cf_btns)
        outer.addWidget(cf_box, 1)

        preview_lbl = QLabel('')
        preview_lbl.setWordWrap(True)
        preview_lbl.setStyleSheet('color:#475569; font-size:8.5pt;')
        outer.addWidget(preview_lbl)

        # ── 底部按鈕列 ──
        btn_gen = QPushButton('📄 產出新總表至 sheet 資料夾…')
        theme.send(btn_gen)
        btn_cancel = QPushButton('取消')
        btn_save = QPushButton('✓ 儲存並套用設定')
        theme.primary(btn_save)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(btn_gen)
        footer.addStretch()
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_save)
        outer.addLayout(footer)

        loading = {'on': False}

        def active_sc():
            return schemas[cur_name['v']]

        def sync_from_ui():
            if loading['on']:
                return
            sc = active_sc()
            sc.year = year_spin.value()
            sc.include_u1 = cb_u1.isChecked()
            sc.include_access = cb_access.isChecked()
            sc.include_special_note = cb_special.isChecked()
            sc.include_guard = cb_guard.isChecked()
            sc.include_waste = cb_waste.isChecked()
            sc.include_salt = cb_salt.isChecked()
            sc.include_photos = cb_photos.isChecked()
            cols = schema_columns(sc)
            preview_lbl.setText(f'目前總表共 <b>{len(cols)}</b> 欄（預計存檔：sheet\\{sc.name}-{sc.year}年橋梁總表.xlsx）')

        def refresh_cf_table(select_row=-1):
            sc = active_sc()
            cf_tbl.setRowCount(len(sc.custom_fields))
            for r, cf in enumerate(sc.custom_fields):
                kind = cf.get('kind') or TYPE_TEXT
                if kind == TYPE_BRIDGE_PLATE:
                    opt_txt = '良好/遺失/損壞 ＋ 內容錯誤(顛倒)'
                elif kind == TYPE_YES_NO_TEXT:
                    opt_txt = f"是(展開文字) / 否(「{cf.get('no_text') or '無'}」)"
                elif kind == TYPE_YES_NO:
                    opt_txt = '是 / 否'
                elif kind == TYPE_CHOICE:
                    opt_txt = ' / '.join(cf.get('options') or ())
                else:
                    opt_txt = '自由輸入文字'
                cf_tbl.setItem(r, 0, QTableWidgetItem(str(cf.get('label') or '')))
                cf_tbl.setItem(r, 1, QTableWidgetItem(FIELD_TYPE_LABELS.get(kind, kind)))
                cf_tbl.setItem(r, 2, QTableWidgetItem(opt_txt))
                w_it = QTableWidgetItem(str(cf.get('width') or 18))
                w_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                cf_tbl.setItem(r, 3, w_it)
            if 0 <= select_row < len(sc.custom_fields):
                cf_tbl.selectRow(select_row)
            sync_from_ui()

        def load_to_ui(name):
            loading['on'] = True
            cur_name['v'] = name
            sc = schemas[name]
            profile_combo.blockSignals(True)
            profile_combo.clear()
            profile_combo.addItems(list(schemas.keys()))
            profile_combo.setCurrentText(name)
            profile_combo.blockSignals(False)
            btn_del_prof.setEnabled(len(schemas) > 1)
            year_spin.setValue(sc.year)
            cb_u1.setChecked(sc.include_u1)
            cb_access.setChecked(sc.include_access)
            cb_special.setChecked(sc.include_special_note)
            cb_guard.setChecked(sc.include_guard)
            cb_waste.setChecked(sc.include_waste)
            cb_salt.setChecked(sc.include_salt)
            cb_photos.setChecked(sc.include_photos)
            loading['on'] = False
            refresh_cf_table()

        def edit_field_dialog(existing=None):
            ed = QDialog(dlg)
            ed.setWindowTitle('編輯自訂欄位' if existing else '新增自訂欄位')
            eg = QGridLayout(ed)
            f_label = QLineEdit(str((existing or {}).get('label') or ''))
            f_label.setPlaceholderText('例：是否有限重牌、橋名牌損壞、遺失或內容錯誤')
            f_kind = QComboBox()
            for k, lbl in FIELD_TYPE_LABELS.items():
                f_kind.addItem(lbl, k)
            if existing and existing.get('kind'):
                idx = f_kind.findData(existing['kind'])
                if idx >= 0:
                    f_kind.setCurrentIndex(idx)
            f_opts = QLineEdit('、'.join((existing or {}).get('options') or []))
            f_opts.setPlaceholderText('自訂單選選項時填寫，以頓號分隔（例：良好、損壞、遺失）')
            f_no = QLineEdit(str((existing or {}).get('no_text') or '無'))
            f_no.setPlaceholderText('選「否」時寫入總表的文字（預設：無）')
            f_w = QSpinBox()
            f_w.setRange(8, 50)
            f_w.setValue(int((existing or {}).get('width') or 18))

            def toggle_extra():
                k = f_kind.currentData()
                f_opts.setEnabled(k == TYPE_CHOICE)
                f_no.setEnabled(k == TYPE_YES_NO_TEXT)

            f_kind.currentIndexChanged.connect(toggle_extra)
            toggle_extra()
            eg.addWidget(QLabel('欄位名稱 *'), 0, 0)
            eg.addWidget(f_label, 0, 1)
            eg.addWidget(QLabel('填寫類型'), 1, 0)
            eg.addWidget(f_kind, 1, 1)
            eg.addWidget(QLabel('自訂選項'), 2, 0)
            eg.addWidget(f_opts, 2, 1)
            eg.addWidget(QLabel('選「否」輸出'), 3, 0)
            eg.addWidget(f_no, 3, 1)
            eg.addWidget(QLabel('Excel 欄寬'), 4, 0)
            eg.addWidget(f_w, 4, 1)
            b_ok, b_cancel = QPushButton('確定'), QPushButton('取消')
            theme.primary(b_ok)
            b_ok.clicked.connect(ed.accept)
            b_cancel.clicked.connect(ed.reject)
            br = QHBoxLayout()
            br.addStretch()
            br.addWidget(b_cancel)
            br.addWidget(b_ok)
            eg.addLayout(br, 5, 0, 1, 2)
            ed.resize(460, 230)
            if ed.exec() != QDialog.DialogCode.Accepted:
                return None
            lbl = f_label.text().strip()
            if not lbl:
                QMessageBox.warning(dlg, '欄位名稱空白', '請輸入欄位名稱。')
                return None
            k = f_kind.currentData()
            opts = [w.strip() for w in re.split(r'[,，、/\s]+', f_opts.text()) if w.strip()] if k == TYPE_CHOICE else (
                ['良好', '遺失', '損壞'] if k == TYPE_BRIDGE_PLATE else ['是', '否']
            )
            key_str = (existing or {}).get('key') or f'cf_{len(active_sc().custom_fields) + 1}_{lbl[:6]}'
            return {
                'key': key_str,
                'label': lbl,
                'header': lbl,
                'kind': k,
                'options': opts,
                'no_text': f_no.text().strip() or '無',
                'width': f_w.value(),
            }

        def add_cf():
            res = edit_field_dialog()
            if res:
                active_sc().custom_fields.append(res)
                refresh_cf_table(len(active_sc().custom_fields) - 1)

        def edit_cf():
            r = cf_tbl.currentRow()
            sc = active_sc()
            if 0 <= r < len(sc.custom_fields):
                res = edit_field_dialog(sc.custom_fields[r])
                if res:
                    sc.custom_fields[r] = res
                    refresh_cf_table(r)

        def del_cf():
            r = cf_tbl.currentRow()
            sc = active_sc()
            if 0 <= r < len(sc.custom_fields):
                sc.custom_fields.pop(r)
                refresh_cf_table(min(r, len(sc.custom_fields) - 1))

        def move_cf(delta):
            r = cf_tbl.currentRow()
            sc = active_sc()
            nr = r + delta
            if 0 <= r < len(sc.custom_fields) and 0 <= nr < len(sc.custom_fields):
                sc.custom_fields[r], sc.custom_fields[nr] = sc.custom_fields[nr], sc.custom_fields[r]
                refresh_cf_table(nr)

        def new_profile():
            name, ok = QInputDialog.getText(dlg, '新增縣市表單組態', '輸入縣市或表單名稱（例：雲林縣、嘉義縣）：')
            name = name.strip()
            if not ok or not name:
                return
            if name in schemas:
                load_to_ui(name)
                return
            copy_sc = SheetSchema.from_dict(active_sc().to_dict())
            copy_sc.name = name
            schemas[name] = copy_sc
            load_to_ui(name)

        def del_profile():
            if len(schemas) <= 1:
                return
            schemas.pop(cur_name['v'], None)
            load_to_ui(next(iter(schemas)))

        def persist():
            sync_from_ui()
            self.schema_store = {'active': cur_name['v'], 'schemas': schemas}
            save_schema_store(self.schema_path, self.schema_store)
            self.apply_active_schema()

        def generate_excel():
            persist()
            sc = active_sc()
            sheets_txt, ok = QInputDialog.getText(
                dlg, '工作表名稱（鄉鎮市區）',
                '輸入要建立的工作表名稱（多個鄉鎮請以頓號「、」分隔，例如：西螺、莿桐、崙背）：',
                text='橋梁總表',
            )
            if not ok:
                return
            names = [s.strip() for s in re.split(r'[,，、\s]+', sheets_txt) if s.strip()] or ['橋梁總表']
            SHEET_DIR.mkdir(parents=True, exist_ok=True)
            safe = ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in f'{sc.name}-{sc.year}年橋梁總表.xlsx')
            target = SHEET_DIR / safe
            try:
                out = generate_custom_bridge_list(sc, target, sheet_names=names)
            except OSError as error:
                QMessageBox.warning(dlg, '產出新總表失敗', str(error))
                return
            self.log(f'已產出縣市自訂總表：{out}（{len(schema_columns(sc))} 欄，工作表：{"、".join(names)}）')
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out.parent)))
            QMessageBox.information(
                dlg, '已產出新總表',
                f'已產出自訂橋梁總表至 sheet 資料夾：\n{out}\n\n可直接拖入 Google 雲端硬碟建立 Google 試算表使用！',
            )

        profile_combo.currentTextChanged.connect(lambda t: (sync_from_ui(), load_to_ui(t)) if (not loading['on'] and t in schemas) else None)
        for w in (year_spin,):
            w.valueChanged.connect(lambda *_: sync_from_ui())
        for cb in (cb_u1, cb_access, cb_special, cb_guard, cb_waste, cb_salt, cb_photos):
            cb.toggled.connect(lambda *_: sync_from_ui())
        btn_new_prof.clicked.connect(new_profile)
        btn_del_prof.clicked.connect(del_profile)
        btn_cf_add.clicked.connect(add_cf)
        btn_cf_edit.clicked.connect(edit_cf)
        btn_cf_del.clicked.connect(del_cf)
        btn_cf_up.clicked.connect(lambda: move_cf(-1))
        btn_cf_down.clicked.connect(lambda: move_cf(1))
        btn_cf_reset.clicked.connect(lambda: (setattr(active_sc(), 'custom_fields', default_custom_fields()), refresh_cf_table()))
        cf_tbl.cellDoubleClicked.connect(lambda *_: edit_cf())
        btn_gen.clicked.connect(generate_excel)
        btn_cancel.clicked.connect(dlg.reject)
        btn_save.clicked.connect(lambda: (persist(), dlg.accept()))

        load_to_ui(cur_name['v'])
        dlg.resize(780, 620)
        dlg.exec()
