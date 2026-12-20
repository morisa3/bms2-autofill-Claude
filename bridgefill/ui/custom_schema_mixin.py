"""縣市表單組態：總表欄位開關、自訂填寫項目編輯與單一欄位設定視窗。

（由 custom_fields_mixin.py 拆出；CustomFieldsMixin 繼承本類別，方法名稱與用法不變。）
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QSpinBox, QTableWidget, QVBoxLayout, QWidget,
)
from .custom_schema_actions import CustomSchemaActionsMixin
from ..core.custom_schema import (
    TYPE_BRIDGE_PLATE, TYPE_CHOICE, TYPE_TEXT, TYPE_YES_NO, TYPE_YES_NO_TEXT, SheetSchema,
    default_custom_fields, format_bridge_plate, load_schema_store, parse_bridge_plate,
)
from . import theme


# 「是／否＋說明」填寫視窗的常用句（＿ 為待填處，插入後自動選取第一個 ＿ 直接輸入）；欄位設定有 phrases 時優先
CUSTOM_PHRASES = {
    'basic_change': (
        ('橋長', '橋長：原 ＿ m，實測 ＿ m'),
        ('跨數', '跨數：原 ＿ 跨，實測 ＿ 跨'),
        ('橋寬', '橋寬：原 ＿ m，實測 ＿ m'),
        ('構造型式', '構造型式：原 ＿，現況 ＿'),
        ('管理機關', '管理機關：原 ＿，現為 ＿'),
        ('橋名', '橋名：原 ＿，橋名牌為 ＿'),
        ('改建／拓寬', '已於 ＿ 年改建／拓寬，基本資料待更新'),
    ),
}
PLACEHOLDER_MARK = '＿'


def custom_phrases(cf):
    """欄位的常用句 [(按鈕文字, 插入文字)]：欄位設定的 phrases（字串或 [按鈕, 文字]）優先，否則用內建。"""
    own = cf.get('phrases') if isinstance(cf, dict) else None
    if own:
        return [tuple(p) if isinstance(p, (list, tuple)) and len(p) == 2 else (str(p).split('：')[0][:6], str(p))
                for p in own if p]
    return list(CUSTOM_PHRASES.get(str((cf or {}).get('key') or ''), ()))


def insert_phrase(edit, phrase):
    """在多行文字框游標處另起一行插入常用句，並選取第一個 ＿（直接打字取代）。"""
    cursor = edit.textCursor()
    before = edit.toPlainText()[:cursor.position()]
    start = cursor.position() + (1 if before and not before.endswith('\n') else 0)
    cursor.insertText(('\n' if start > cursor.position() else '') + phrase)
    mark = edit.toPlainText().find(PLACEHOLDER_MARK, start)
    if mark >= 0:
        cursor.setPosition(mark)
        cursor.setPosition(mark + 1, cursor.MoveMode.KeepAnchor)
    edit.setTextCursor(cursor)
    edit.setFocus()


class CustomSchemaMixin(CustomSchemaActionsMixin):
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

            placeholder = str(cf.get('placeholder') or f'請輸入「{label}」內容…')
            detail_row = QWidget()
            dr = QHBoxLayout(detail_row)
            dr.setContentsMargins(0, 0, 0, 0)
            detail_view = QLabel()
            detail_view.setWordWrap(True)
            detail_view.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            detail_view.setStyleSheet('color:#334155; border:1px solid #cbd5e1; border-radius:4px; padding:4px 6px;')
            btn_edit = QPushButton('編輯內容…')
            dr.addWidget(detail_view, 1)
            dr.addWidget(btn_edit, 0, Qt.AlignmentFlag.AlignTop)
            self.custom_editor_layout.addWidget(detail_row)

            def show_detail():
                text = str(self.custom_field_values.get(field_key) or '').strip()
                yes_on = rb_yes.isChecked()
                detail_row.setVisible(yes_on)
                detail_view.setText(text if yes_on and text not in ('', '是') else f'（尚未填寫：{placeholder}）')

            def edit_detail(previous):
                """選「是」或按「編輯內容…」：跳出多行文字視窗；取消時維持原本的選擇與內容。"""
                current = str(self.custom_field_values.get(field_key) or '').strip()
                start = current if current not in ('', '是', '否', no_text) else ''
                text = self._ask_custom_text(label, start, placeholder, phrases=custom_phrases(cf))
                if text is None:
                    if previous is not None:              # 從「否／未填」按「是」後取消：回到原本的選擇
                        grp.setExclusive(False)
                        rb_yes.setChecked(False)
                        rb_no.setChecked(previous in ('否', no_text))
                        grp.setExclusive(True)
                else:
                    text = '\n'.join(line.rstrip() for line in str(text).strip().splitlines() if line.strip())
                    self._set_custom_value(field_key, text or '是')
                show_detail()

            def sync_ynt(*_):
                if rb_yes.isChecked():
                    before = str(self.custom_field_values.get(field_key) or '').strip()
                    was_yes = bool(before) and before not in ('否', '無', no_text)
                    edit_detail(None if was_yes else before)
                elif rb_no.isChecked():
                    self._set_custom_value(field_key, no_text)
                    show_detail()

            grp.idClicked.connect(sync_ynt)
            btn_edit.clicked.connect(lambda: edit_detail(None))
            show_detail()

        else:
            edit = QLineEdit(cur_val)
            edit.setPlaceholderText(str(cf.get('placeholder') or f'輸入「{label}」內容…'))
            edit.textEdited.connect(lambda t: self._set_custom_value(field_key, t))
            self.custom_editor_layout.addWidget(edit)

        self.custom_editor_card.show()
        self.refresh_custom_pill_labels()

    def _ask_custom_text(self, label, text, placeholder='', phrases=()):
        """多行文字填寫視窗（基本資料變動等「是／否＋說明」欄位選「是」時）：回傳文字，取消回傳 None。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(f'{label}：填寫內容')
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(f'<b>{label}</b>（可換行；寫入總表時保留換行）'))
        edit = QPlainTextEdit(text or '')
        edit.setPlaceholderText(placeholder)
        if phrases:
            lay.addWidget(QLabel('常用句（按一下插入新的一行，＿ 處直接輸入）：'))
            host = QWidget()
            flow = theme.FlowLayout(host, hspacing=6, vspacing=6)
            for title, phrase in phrases:
                button = QPushButton(f'＋ {title}')
                button.setAutoDefault(False)
                button.setToolTip(phrase)
                button.clicked.connect(lambda _=False, p=phrase: insert_phrase(edit, p))
                flow.addWidget(button)
            lay.addWidget(host)
        lay.addWidget(edit, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('確定')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        dlg.resize(520, 300)
        edit.setFocus()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return edit.toPlainText()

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
            return self._custom_schema_dialog_active_sc(cur_name=cur_name, schemas=schemas)

        def sync_from_ui():
            return self._custom_schema_dialog_sync_from_ui(
                active_sc=active_sc,
                cb_access=cb_access,
                cb_guard=cb_guard,
                cb_photos=cb_photos,
                cb_salt=cb_salt,
                cb_special=cb_special,
                cb_u1=cb_u1,
                cb_waste=cb_waste,
                loading=loading,
                preview_lbl=preview_lbl,
                year_spin=year_spin,
            )

        def refresh_cf_table(select_row=-1):
            return self._custom_schema_dialog_refresh_cf_table(
                select_row,
                active_sc=active_sc,
                cf_tbl=cf_tbl,
                sync_from_ui=sync_from_ui,
            )

        def load_to_ui(name):
            return self._custom_schema_dialog_load_to_ui(
                name,
                btn_del_prof=btn_del_prof,
                cb_access=cb_access,
                cb_guard=cb_guard,
                cb_photos=cb_photos,
                cb_salt=cb_salt,
                cb_special=cb_special,
                cb_u1=cb_u1,
                cb_waste=cb_waste,
                cur_name=cur_name,
                loading=loading,
                profile_combo=profile_combo,
                refresh_cf_table=refresh_cf_table,
                schemas=schemas,
                year_spin=year_spin,
            )

        def edit_field_dialog(existing=None):
            return self._custom_schema_dialog_edit_field_dialog(existing, active_sc=active_sc, dlg=dlg)

        def add_cf():
            return self._custom_schema_dialog_add_cf(
                active_sc=active_sc,
                edit_field_dialog=edit_field_dialog,
                refresh_cf_table=refresh_cf_table,
            )

        def edit_cf():
            return self._custom_schema_dialog_edit_cf(
                active_sc=active_sc,
                cf_tbl=cf_tbl,
                edit_field_dialog=edit_field_dialog,
                refresh_cf_table=refresh_cf_table,
            )

        def del_cf():
            return self._custom_schema_dialog_del_cf(
                active_sc=active_sc,
                cf_tbl=cf_tbl,
                refresh_cf_table=refresh_cf_table,
            )

        def move_cf(delta):
            return self._custom_schema_dialog_move_cf(
                delta,
                active_sc=active_sc,
                cf_tbl=cf_tbl,
                refresh_cf_table=refresh_cf_table,
            )

        def new_profile():
            return self._custom_schema_dialog_new_profile(
                active_sc=active_sc,
                dlg=dlg,
                load_to_ui=load_to_ui,
                schemas=schemas,
            )

        def del_profile():
            return self._custom_schema_dialog_del_profile(cur_name=cur_name, load_to_ui=load_to_ui, schemas=schemas)

        def persist():
            return self._custom_schema_dialog_persist(cur_name=cur_name, schemas=schemas, sync_from_ui=sync_from_ui)

        def generate_excel():
            return self._custom_schema_dialog_generate_excel(active_sc=active_sc, dlg=dlg, persist=persist)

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

