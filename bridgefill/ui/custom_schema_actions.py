"""縣市自訂總表欄位設定視窗的動作。

（由 custom_schema_mixin.py 的 CustomSchemaMixin.custom_schema_dialog 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
import re
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QTableWidgetItem,
)
from ..core.custom_schema import (
    FIELD_TYPE_LABELS, SHEET_DIR, TYPE_BRIDGE_PLATE, TYPE_CHOICE, TYPE_TEXT, TYPE_YES_NO, TYPE_YES_NO_TEXT,
    SheetSchema, generate_custom_bridge_list, save_schema_store, schema_columns,
)
from . import theme


class CustomSchemaActionsMixin:
    def _custom_schema_dialog_active_sc(self, *, cur_name, schemas):
        return schemas[cur_name['v']]

    def _custom_schema_dialog_sync_from_ui(
        self,
        *,
        active_sc,
        cb_access,
        cb_guard,
        cb_photos,
        cb_salt,
        cb_special,
        cb_u1,
        cb_waste,
        loading,
        preview_lbl,
        year_spin,
    ):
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

    def _custom_schema_dialog_refresh_cf_table(self, select_row, *, active_sc, cf_tbl, sync_from_ui):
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

    def _custom_schema_dialog_load_to_ui(
        self,
        name,
        *,
        btn_del_prof,
        cb_access,
        cb_guard,
        cb_photos,
        cb_salt,
        cb_special,
        cb_u1,
        cb_waste,
        cur_name,
        loading,
        profile_combo,
        refresh_cf_table,
        schemas,
        year_spin,
    ):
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

    def _custom_schema_dialog_edit_field_dialog(self, existing, *, active_sc, dlg):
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

    def _custom_schema_dialog_add_cf(self, *, active_sc, edit_field_dialog, refresh_cf_table):
        res = edit_field_dialog()
        if res:
            active_sc().custom_fields.append(res)
            refresh_cf_table(len(active_sc().custom_fields) - 1)

    def _custom_schema_dialog_edit_cf(self, *, active_sc, cf_tbl, edit_field_dialog, refresh_cf_table):
        r = cf_tbl.currentRow()
        sc = active_sc()
        if 0 <= r < len(sc.custom_fields):
            res = edit_field_dialog(sc.custom_fields[r])
            if res:
                sc.custom_fields[r] = res
                refresh_cf_table(r)

    def _custom_schema_dialog_del_cf(self, *, active_sc, cf_tbl, refresh_cf_table):
        r = cf_tbl.currentRow()
        sc = active_sc()
        if 0 <= r < len(sc.custom_fields):
            sc.custom_fields.pop(r)
            refresh_cf_table(min(r, len(sc.custom_fields) - 1))

    def _custom_schema_dialog_move_cf(self, delta, *, active_sc, cf_tbl, refresh_cf_table):
        r = cf_tbl.currentRow()
        sc = active_sc()
        nr = r + delta
        if 0 <= r < len(sc.custom_fields) and 0 <= nr < len(sc.custom_fields):
            sc.custom_fields[r], sc.custom_fields[nr] = sc.custom_fields[nr], sc.custom_fields[r]
            refresh_cf_table(nr)

    def _custom_schema_dialog_new_profile(self, *, active_sc, dlg, load_to_ui, schemas):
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

    def _custom_schema_dialog_del_profile(self, *, cur_name, load_to_ui, schemas):
        if len(schemas) <= 1:
            return
        schemas.pop(cur_name['v'], None)
        load_to_ui(next(iter(schemas)))

    def _custom_schema_dialog_persist(self, *, cur_name, schemas, sync_from_ui):
        sync_from_ui()
        self.schema_store = {'active': cur_name['v'], 'schemas': schemas}
        save_schema_store(self.schema_path, self.schema_store)
        self.apply_active_schema()

    def _custom_schema_dialog_generate_excel(self, *, active_sc, dlg, persist):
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
