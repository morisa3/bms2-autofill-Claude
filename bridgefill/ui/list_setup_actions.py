"""導入前期總表流程的動作（欄位對應、預覽、寫入）。

（由 list_setup_mixin.py 的 ListSetupMixin.import_prior_list 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QMessageBox, QTableWidgetItem
from ..core.errors import FILE_ERRORS
from ..core import list_template
from ..core.local_files import EXPORTED_LISTS_DIR, SHEETS_DIR
from .progress_ui import run_with_progress


class ListSetupActionsMixin:
    def _import_prior_list_refresh_mode_ui(
        self,
        *,
        btn_pick_target,
        cb_key_code,
        cb_key_id,
        cb_key_name,
        cb_overwrite,
        key_lbl,
        rb_to_target,
        target_edit,
    ):
        to_tgt = rb_to_target.isChecked()
        target_edit.setEnabled(to_tgt)
        btn_pick_target.setEnabled(to_tgt)
        for w in (key_lbl, cb_key_id, cb_key_code, cb_key_name, cb_overwrite):
            w.setEnabled(to_tgt)

    def _import_prior_list_rebuild_mapping_table(self, *, map_table, schema_heads, state):
        t_heads = list(state['target_heads'] or schema_heads)
        p_info = state['prior_info']
        src_heads = list(p_info['all_headers']) if p_info else []
        suggested = list_template.suggest_column_mapping(t_heads, src_heads) if src_heads else {}

        map_table.setRowCount(len(t_heads))
        combo_items = ['（不導入）'] + src_heads
        for r, th in enumerate(t_heads):
            clean_th = str(th).replace('\n', ' ')
            chk_item = QTableWidgetItem('')
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            sug = suggested.get(th, '')
            chk_item.setCheckState(Qt.CheckState.Checked if sug else Qt.CheckState.Unchecked)
            chk_item.setData(Qt.ItemDataRole.UserRole, th)
            map_table.setItem(r, 0, chk_item)

            lbl_item = QTableWidgetItem(clean_th)
            lbl_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            map_table.setItem(r, 1, lbl_item)

            combo = QComboBox()
            combo.addItems(combo_items)
            if sug and sug in src_heads:
                combo.setCurrentText(sug)
            else:
                combo.setCurrentIndex(0)

            def _on_combo_changed(text, row_idx=r):
                it = map_table.item(row_idx, 0)
                if it is not None:
                    it.setCheckState(
                        Qt.CheckState.Unchecked if text == '（不導入）' else Qt.CheckState.Checked
                    )

            combo.currentTextChanged.connect(_on_combo_changed)
            map_table.setCellWidget(r, 2, combo)

    def _import_prior_list_load_prior_file(self, path_str, *, dlg, rebuild_mapping_table, sheets_host, state):
        from PySide6.QtWidgets import QListWidgetItem
        if not path_str or not Path(path_str).is_file():
            return
        try:
            info = run_with_progress(
                dlg, '讀取前期總表欄位', f'正在分析「{Path(path_str).name}」的工作表與欄位…',
                list_template.inspect_excel_sheets, path_str,
            )
        except FILE_ERRORS as err:
            QMessageBox.warning(dlg, '讀取失敗', f'無法讀取前期總表：{err}')
            return
        state['prior_info'] = info
        sheets_host.clear()
        for sname in info['sheets']:
            it = QListWidgetItem(sname)
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            it.setCheckState(Qt.CheckState.Checked)
            sheets_host.addItem(it)
        rebuild_mapping_table()

    def _import_prior_list_load_target_file(self, path_str, *, dlg, rebuild_mapping_table, schema_heads, state):
        if not path_str or not Path(path_str).is_file():
            state['target_heads'] = list(schema_heads)
            rebuild_mapping_table()
            return
        try:
            info = run_with_progress(
                dlg, '讀取目標總表欄位', f'正在讀取「{Path(path_str).name}」的表頭欄位…',
                list_template.inspect_excel_sheets, path_str,
            )
        except FILE_ERRORS as err:
            QMessageBox.warning(dlg, '讀取失敗', f'無法讀取目標總表：{err}')
            return
        if info['all_headers']:
            state['target_heads'] = info['all_headers']
        rebuild_mapping_table()

    def _import_prior_list_pick_prior(self, *, dlg, load_prior_file, prior_edit):
        start = str(self.list_path().parent if self.list_path() else SHEETS_DIR)
        chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇前期總表 Excel', start, 'Excel 檔 (*.xlsx)')
        if chosen:
            prior_edit.setText(chosen)
            load_prior_file(chosen)

    def _import_prior_list_pick_target(self, *, dlg, load_target_file, rb_to_target, target_edit):
        start = str(Path(target_edit.text()).parent if target_edit.text().strip() else EXPORTED_LISTS_DIR)
        chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇新建目標總表 Excel', start, 'Excel 檔 (*.xlsx)')
        if chosen:
            target_edit.setText(chosen)
            rb_to_target.setChecked(True)
            load_target_file(chosen)

    def _import_prior_list_check_matched(self, *, map_table):
        for r in range(map_table.rowCount()):
            combo = map_table.cellWidget(r, 2)
            it = map_table.item(r, 0)
            if it is not None and combo is not None:
                it.setCheckState(Qt.CheckState.Checked if combo.currentIndex() > 0 else Qt.CheckState.Unchecked)

    def _import_prior_list_uncheck_all(self, *, map_table):
        for r in range(map_table.rowCount()):
            it = map_table.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.CheckState.Unchecked)

    def _import_prior_list_check_basic_only(self, *, map_table):
        keep_words = ('序號', '二代系統', '橋梁編號', '橋梁名稱', '道路等級', '路線', '跨數', '橋長', '淨寬', '跨越', '下橋路徑', '輔助設備', '淨高')
        for r in range(map_table.rowCount()):
            combo = map_table.cellWidget(r, 2)
            it = map_table.item(r, 0)
            if it is None or combo is None:
                continue
            th = str(it.data(Qt.ItemDataRole.UserRole) or '')
            ok = combo.currentIndex() > 0 and any(w in th for w in keep_words) and '本期' not in th
            it.setCheckState(Qt.CheckState.Checked if ok else Qt.CheckState.Unchecked)

    def _import_prior_list_do_import(
        self,
        *,
        cb_key_code,
        cb_key_id,
        cb_key_name,
        cb_overwrite,
        dlg,
        map_table,
        prior_edit,
        rb_to_target,
        sheets_host,
        state,
        target_edit,
        year,
    ):
        prior_path = prior_edit.text().strip()
        if not prior_path or not Path(prior_path).is_file():
            QMessageBox.information(dlg, '導入前期總表資料', '請先選擇前期來源總表 Excel。')
            return
        to_tgt = rb_to_target.isChecked()
        tgt_path = target_edit.text().strip() if to_tgt else ''
        if to_tgt and (not tgt_path or not Path(tgt_path).is_file()):
            QMessageBox.information(dlg, '導入前期總表資料', '請選擇步驟 2 建立的目標總表 Excel，或改選「依目前縣市總表結構直接建立新檔」。')
            return

        sel_sheets = [
            sheets_host.item(i).text()
            for i in range(sheets_host.count())
            if sheets_host.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not sel_sheets:
            QMessageBox.information(dlg, '導入前期總表資料', '請至少勾選一個要導入的工作表。')
            return

        col_map = {}
        for r in range(map_table.rowCount()):
            it = map_table.item(r, 0)
            combo = map_table.cellWidget(r, 2)
            if it is not None and combo is not None and it.checkState() == Qt.CheckState.Checked and combo.currentIndex() > 0:
                th = str(it.data(Qt.ItemDataRole.UserRole) or '')
                col_map[th] = combo.currentText()
        if not col_map:
            QMessageBox.information(dlg, '導入前期總表資料', '請至少勾選並連結一個前期來源欄位。')
            return

        mkeys = tuple(
            name for name, cb in (('二代系統ID', cb_key_id), ('橋梁編號', cb_key_code), ('橋梁名稱', cb_key_name))
            if cb.isChecked()
        ) or ('二代系統ID', '橋梁名稱')

        default_out = str(
            Path(tgt_path) if tgt_path else Path(prior_path).with_name(f'{year}年度橋梁總表.xlsx')
        )
        out_path, _ = QFileDialog.getSaveFileName(dlg, '另存導入後的新總表', default_out, 'Excel 檔 (*.xlsx)')
        if not out_path:
            return
        if Path(out_path).resolve() == Path(prior_path).resolve():
            QMessageBox.information(dlg, '導入前期總表資料', '請另存成新檔，不要覆蓋原始前期總表。')
            return

        try:
            report = run_with_progress(
                dlg, '導入前期總表資料', '正在依連結欄位匹配並寫入新總表…',
                list_template.import_prior_mapped,
                prior_path, out_path, state['target_heads'], col_map,
                target_template_path=tgt_path or None,
                selected_sheets=sel_sheets,
                match_keys=mkeys,
                year=year,
                overwrite_existing=cb_overwrite.isChecked(),
                detail=f'已連結 {len(col_map)} 個欄位，請稍候',
            )
        except FILE_ERRORS as err:
            QMessageBox.warning(dlg, '導入前期總表資料', f'導入失敗：{err}')
            return

        for line in report:
            self.log(f'導入前期總表：{line}')
        self.use_list_file(out_path)
        QMessageBox.information(
            dlg, '導入前期總表資料完成',
            f'已儲存至：{out_path}\n\n' + '\n'.join(report)
            + '\n\n下一步：步驟二「建立新一期檢測總表資料」（檢核橋名與橋梁 ID 並掃描寫入前期劣化資料）。',
        )
        dlg.accept()
