"""縣市表單組態：總表欄位開關、自訂填寫項目編輯與單一欄位設定視窗。

（由 custom_fields_mixin.py 拆出；CustomFieldsMixin 繼承本類別，方法名稱與用法不變。）
"""
import re
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from ..core.custom_schema import (
    FIELD_TYPE_LABELS, SHEET_DIR, TYPE_BRIDGE_PLATE, TYPE_CHOICE, TYPE_TEXT, TYPE_YES_NO, TYPE_YES_NO_TEXT,
    SheetSchema, default_custom_fields, format_bridge_plate, generate_custom_bridge_list, load_schema_store,
    parse_bridge_plate, save_schema_store, schema_columns,
)
from . import theme


class CustomSchemaMixin:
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

