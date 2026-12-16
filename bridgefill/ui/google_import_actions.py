"""本機 Excel 比對導入 Google 試算表視窗的動作。

（由 google_list_mixin.py 的 GoogleListMixin.import_excel_to_google_dialog 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QTableWidgetItem
from ..core import bridge_list
from ..core.google_sync import GoogleSheetClient, GoogleSyncError
from ..core.local_files import APP_DIR
from . import theme


class GoogleImportActionsMixin:
    def _import_excel_to_google_dialog_item_key(self, d):
        return (d.sheet, d.row, d.inventory_id, d.name)

    def _import_excel_to_google_dialog_active_client(self, *, profile_combo, profiles):
        pname = profile_combo.currentText()
        p = profiles.get(pname) or {}
        url = str(p.get('url') or '').strip()
        return GoogleSheetClient(url, str(p.get('token') or '').strip()) if url else None

    def _import_excel_to_google_dialog_update_counts(self, *, btn_write, count_lbl, item_key, state):
        chosen = [d for d in state['all_diffs'] if item_key(d) in state['checked'] and d.matched_cloud and d.diffs]
        cells = sum(len(d.diffs) for d in chosen)
        count_lbl.setText(f'已勾選 {len(chosen)} 座（共 {cells} 格將寫入）' if state['all_diffs'] else '')
        btn_write.setEnabled(bool(chosen) and not state['running'])

    def _import_excel_to_google_dialog_show_details(self, row_idx, *, bold_font, detail_lbl, detail_tbl, state):
        detail_tbl.setRowCount(0)
        if not 0 <= row_idx < len(state['visible']):
            return
        d = state['visible'][row_idx]
        detail_lbl.setText(f'<b>差異明細預覽</b>：{d.sheet} — {d.name}（ID {d.inventory_id or "—"}，共 {len(d.diffs)} 欄差異）')
        detail_tbl.setRowCount(len(d.diffs))
        for r, (_k, label, cl_v, ex_v) in enumerate(d.diffs):
            c0 = QTableWidgetItem(label)
            c0.setFont(bold_font)
            c1 = QTableWidgetItem(cl_v or '（空白）')
            c1.setForeground(QColor('#64748b'))
            c2 = QTableWidgetItem(ex_v)
            c2.setFont(bold_font)
            c2.setForeground(QColor('#00549e'))
            detail_tbl.setItem(r, 0, c0)
            detail_tbl.setItem(r, 1, c1)
            detail_tbl.setItem(r, 2, c2)

    def _import_excel_to_google_dialog_rebuild_table(
        self,
        *,
        bold_font,
        detail_tbl,
        item_key,
        only_diff_cb,
        only_done_cb,
        sheet_combo,
        show_details,
        state,
        table,
        update_counts,
    ):
        table.blockSignals(True)
        table.setRowCount(0)
        state['visible'] = []
        sel_s = sheet_combo.currentText()
        want_done = only_done_cb.isChecked()
        want_diff = only_diff_cb.isChecked()
        for d in state['all_diffs']:
            if sel_s != '全部工作表' and d.sheet != sel_s:
                continue
            if want_done and not d.has_current_data:
                continue
            if want_diff and d.matched_cloud and not d.diffs:
                continue
            state['visible'].append(d)
        table.setRowCount(len(state['visible']))
        for r, d in enumerate(state['visible']):
            can_import = d.matched_cloud and bool(d.diffs)
            chk = QTableWidgetItem('')
            chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if can_import:
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                chk.setCheckState(Qt.CheckState.Checked if item_key(d) in state['checked'] else Qt.CheckState.Unchecked)
            else:
                chk.setFlags(Qt.ItemFlag.ItemIsSelectable)
            c1 = QTableWidgetItem(d.sheet)
            c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c2 = QTableWidgetItem(d.name)
            c2.setFont(bold_font)
            c3 = QTableWidgetItem(d.inventory_id or '—')
            c3.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c4 = QTableWidgetItem(d.status_tag)
            c4.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c4.setForeground(QColor('#1b5e20') if d.completed else (QColor('#00549e') if d.has_current_data else QColor('#64748b')))
            if not d.matched_cloud:
                summary_txt = '⚠ 雲端試算表查無此橋（未導入）'
                c5 = QTableWidgetItem(summary_txt)
                c5.setForeground(QColor('#b45309'))
            elif not d.diffs:
                c5 = QTableWidgetItem('✓ 兩邊資料已完全一致')
                c5.setForeground(QColor('#64748b'))
            else:
                names = [lbl.split('(')[0] for _, lbl, _, _ in d.diffs]
                preview = '、'.join(names[:4]) + ('…' if len(names) > 4 else '')
                c5 = QTableWidgetItem(f'將更新 {len(d.diffs)} 欄：{preview}')
                c5.setForeground(QColor('#00549e'))
            table.setItem(r, 0, chk)
            table.setItem(r, 1, c1)
            table.setItem(r, 2, c2)
            table.setItem(r, 3, c3)
            table.setItem(r, 4, c4)
            table.setItem(r, 5, c5)
        table.blockSignals(False)
        if state['visible']:
            table.selectRow(0)
            show_details(0)
        else:
            detail_tbl.setRowCount(0)
        update_counts()

    def _import_excel_to_google_dialog_recompute_diffs(
        self,
        *,
        dlg,
        excel_edit,
        item_key,
        rb_blank,
        rebuild_table,
        sheet_combo,
        state,
        status_lbl,
    ):
        from ..core.google_sync import compare_excel_with_cloud
        xl = Path(excel_edit.text().strip())
        if not xl.is_file() or state['cloud_data'] is None:
            return
        try:
            diffs = compare_excel_with_cloud(xl, state['cloud_data'], fill_blank_only=rb_blank.isChecked())
        except bridge_list.ListError as error:
            QMessageBox.warning(dlg, '讀取 Excel 失敗', str(error))
            return
        state['all_diffs'] = diffs
        # 預設自動勾選「已完成／有本期資料且雲端有對應差異」的橋
        state['checked'] = {
            item_key(d) for d in diffs if d.matched_cloud and d.diffs and d.has_current_data
        }
        sheets = list(dict.fromkeys(d.sheet for d in diffs))
        cur_s = sheet_combo.currentText()
        sheet_combo.blockSignals(True)
        sheet_combo.clear()
        sheet_combo.addItem('全部工作表')
        sheet_combo.addItems(sheets)
        if cur_s in sheets:
            sheet_combo.setCurrentText(cur_s)
        sheet_combo.blockSignals(False)
        rebuild_table()
        n_diff = sum(1 for d in diffs if d.matched_cloud and d.diffs)
        n_done = sum(1 for d in diffs if d.matched_cloud and d.diffs and d.has_current_data)
        n_miss = sum(1 for d in diffs if not d.matched_cloud)
        status_lbl.setText(
            f'比對完成：Excel 共 {len(diffs)} 座橋；其中 {n_diff} 座與雲端有差異（已完成／有本期資料 {n_done} 座已預設勾選）'
            + (f'；{n_miss} 座雲端查無對應列。' if n_miss else '。')
        )
        status_lbl.setStyleSheet('color:#00549e; font-weight:bold;')

    def _import_excel_to_google_dialog_run_compare(
        self,
        *,
        active_client,
        dlg,
        excel_edit,
        recompute_diffs,
        state,
        status_lbl,
    ):
        xl = Path(excel_edit.text().strip())
        if not xl.is_file():
            QMessageBox.information(dlg, '選擇 Excel', '請先選擇有效的本機 Excel 橋梁總表檔（.xlsx）。')
            return
        client = active_client()
        if client is None:
            QMessageBox.information(dlg, 'Google 試算表', '選定的 Google 試算表連線無效。')
            return
        status_lbl.setText('正在從 Google 試算表讀取雲端最新資料並逐格比對，請稍候…')
        status_lbl.setStyleSheet('color:#475569;')
        QApplication.processEvents()
        try:
            state['cloud_data'] = client.export_all()
        except GoogleSyncError as error:
            status_lbl.setText(f'讀取 Google 試算表失敗：{error}')
            status_lbl.setStyleSheet('color:#b91c1c;')
            QMessageBox.warning(dlg, '讀取雲端失敗', str(error))
            return
        recompute_diffs()

    def _import_excel_to_google_dialog_pick_excel(self, *, dlg, excel_edit):
        start = str(Path(excel_edit.text()).parent if excel_edit.text().strip() else APP_DIR)
        chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇本機橋梁總表 Excel', start, 'Excel 檔 (*.xlsx)')
        if chosen:
            excel_edit.setText(chosen)

    def _import_excel_to_google_dialog_on_item_changed(self, item, *, item_key, state, update_counts):
        if item.column() != 0:
            return
        r = item.row()
        if 0 <= r < len(state['visible']):
            d = state['visible'][r]
            if item.checkState() == Qt.CheckState.Checked:
                state['checked'].add(item_key(d))
            else:
                state['checked'].discard(item_key(d))
            update_counts()

    def _import_excel_to_google_dialog_select_visible(self, on, *, item_key, state, table, update_counts):
        table.blockSignals(True)
        for r, d in enumerate(state['visible']):
            if not (d.matched_cloud and d.diffs):
                continue
            chk = table.item(r, 0)
            if chk is not None:
                chk.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            if on:
                state['checked'].add(item_key(d))
            else:
                state['checked'].discard(item_key(d))
        table.blockSignals(False)
        update_counts()

    def _import_excel_to_google_dialog_run_write(
        self,
        *,
        active_client,
        btn_compare,
        btn_write,
        dlg,
        item_key,
        profile_combo,
        progress,
        run_compare,
        state,
        status_lbl,
    ):
        chosen = [d for d in state['all_diffs'] if item_key(d) in state['checked'] and d.matched_cloud and d.diffs]
        if not chosen:
            return
        client = active_client()
        if client is None:
            return
        total_cells = sum(len(d.diffs) for d in chosen)
        ans = QMessageBox.question(
            dlg, '確認寫入 Google 試算表',
            f'確定將勾選的 {len(chosen)} 座橋（共 {total_cells} 個差異欄位）寫入 Google 試算表「{profile_combo.currentText()}」？\n\n'
            '（身分識別欄、公式欄與 Excel 空白格均已自動排除；已填「系統填寫完成」或下橋路徑的橋名於 Google 試算表將顯示黃底）',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        state['running'] = True
        btn_write.setEnabled(False)
        btn_compare.setEnabled(False)
        progress.setRange(0, len(chosen))
        progress.setValue(0)
        progress.show()
        ok_cnt, fail_msgs = 0, []
        for idx, d in enumerate(chosen, 1):
            status_lbl.setText(f'正在寫入 ({idx}/{len(chosen)})：{d.sheet} — {d.name}（{len(d.diffs)} 欄）…')
            QApplication.processEvents()
            try:
                client.import_excel_bridge(d)
                ok_cnt += 1
                self.log(f'Excel 導入 Google 試算表：{d.sheet} {d.name}（更新 {len(d.diffs)} 欄）')
            except GoogleSyncError as error:
                fail_msgs.append(f'{d.sheet} {d.name}：{error}')
                self.log(f'Excel 導入 Google 試算表失敗（{d.name}）：{error}')
            progress.setValue(idx)
            QApplication.processEvents()
        state['running'] = False
        btn_compare.setEnabled(True)
        summary = f'✓ 導入完成：成功寫入 {ok_cnt}／{len(chosen)} 座橋至 Google 試算表「{profile_combo.currentText()}」'
        if fail_msgs:
            summary += f'（失敗 {len(fail_msgs)} 座）'
        status_lbl.setText(summary)
        status_lbl.setStyleSheet('color:#1b5e20; font-weight:bold;' if not fail_msgs else 'color:#b45309; font-weight:bold;')
        theme.show_toast(self, summary, kind='success' if not fail_msgs else 'warn', ms=4000)
        if fail_msgs:
            QMessageBox.warning(dlg, '部分橋梁導入失敗', summary + '\n\n' + '\n'.join(fail_msgs[:15]))
        else:
            QMessageBox.information(dlg, '導入完成', summary + '\n\n將自動重新比對確認兩邊已同步。')
            run_compare()
