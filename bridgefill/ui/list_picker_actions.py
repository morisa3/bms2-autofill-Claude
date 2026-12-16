"""總表選橋視窗的動作（篩選、勾選、確認）。

（由 list_picker_mixin.py 的 ListPickerMixin.pick_from_bridge_list 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTableWidgetItem
from ..core.errors import FILE_ERRORS
from ..core.local_files import APP_DIR
from ..core.scheduler import FILL_DONE, FILL_FIELD_PENDING, FILL_MANUAL, display_township, fill_status
from ..site.scan import inventory_id
from . import theme


class ListPickerActionsMixin:
    def _pick_from_bridge_list_read_catalog(
        self,
        path_override,
        force_refresh,
        *,
        client,
        local_path,
        parent,
        use_cloud,
    ):
        target = path_override if path_override is not None else local_path
        return self._read_bridge_catalog(use_cloud, client, target, force_refresh=force_refresh, parent=parent)

    def _pick_from_bridge_list_entry_key(self, entry):
        return (entry['sheet'], entry['name'], entry['inventory_id'])

    def _pick_from_bridge_list_populate_sheets(self, *, sheet_box, state):
        sheet_box.blockSignals(True)
        sheet_box.clear()
        sheet_box.addItem('全部工作表', '')
        for s in state['sheets']:
            sheet_box.addItem(display_township(s), s)
        if getattr(self, 'list_sheet', '') in state['sheets']:
            idx = sheet_box.findData(self.list_sheet)
            if idx >= 0:
                sheet_box.setCurrentIndex(idx)
        sheet_box.blockSignals(False)

    def _pick_from_bridge_list_update_counts(
        self,
        *,
        checked_keys,
        count_label,
        ok_btn,
        single,
        table,
        visible_entries,
    ):
        total_vis = len(visible_entries)
        if single:
            row = table.currentRow()
            has_sel = 0 <= row < total_vis
            if has_sel:
                e = visible_entries[row]
                town = display_township(e['sheet'])
                count_label.setText(f"已選取：{town}・{e['name']}｜顯示 {total_vis} 座")
            else:
                count_label.setText(f'點選橋梁或雙擊直接選取｜目前顯示 {total_vis} 座')
            ok_btn.setText('確定選擇')
            ok_btn.setEnabled(has_sel)
            return
        n = len(checked_keys)
        count_label.setText(f'已勾選 {n} 座（目前顯示 {total_vis} 座）')
        ok_btn.setText(f'確定加入（{n} 座）' if n else '確定加入')
        ok_btn.setEnabled(n > 0)

    def _pick_from_bridge_list_rebuild(
        self,
        *,
        bold_font,
        checked_keys,
        entry_key,
        only_undone,
        paint_row_checked,
        search,
        sheet_box,
        single,
        state,
        table,
        update_counts,
        visible_entries,
    ):
        table.blockSignals(True)
        table.setRowCount(0)
        visible_entries.clear()
        sel_sheet = sheet_box.currentData() or ''
        kw = search.text().strip().lower()
        undone_only = only_undone.isChecked()
        for entry in state['bridges']:
            if sel_sheet and entry['sheet'] != sel_sheet:
                continue
            if undone_only and (entry.get('done') or entry.get('exempt')):
                continue
            town_text = entry.get('township') or display_township(entry['sheet'])
            serial_text = str(entry.get('serial') or '').strip()
            if kw and kw not in entry['name'].lower() and kw not in entry['inventory_id'].lower() \
                    and kw not in town_text.lower() and kw not in str(entry.get('code') or '').lower() \
                    and kw not in serial_text.lower():
                continue
            visible_entries.append(entry)
        table.setRowCount(len(visible_entries))
        for r, entry in enumerate(visible_entries):
            c0 = 0
            if not single:
                chk = QTableWidgetItem('')
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                chk.setCheckState(Qt.CheckState.Checked if entry_key(entry) in checked_keys else Qt.CheckState.Unchecked)
                chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(r, 0, chk)
                c0 = 1
            town_text = entry.get('township') or display_township(entry['sheet'])
            town_it = QTableWidgetItem(town_text or '—')
            town_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            serial_raw = str(entry.get('serial') or '').strip()
            serial_it = QTableWidgetItem(serial_raw or '—')
            serial_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if not serial_raw:
                serial_it.setForeground(QColor('#94a3b8'))
            name_it = QTableWidgetItem(entry['name'] or '—')
            name_it.setFont(bold_font)
            spans_raw = str(entry.get('spans') or '').strip()
            spans_label = f'{spans_raw} 跨' if spans_raw.isdigit() else (spans_raw or '—')
            spans_it = QTableWidgetItem(spans_label)
            spans_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if not spans_raw:
                spans_it.setForeground(QColor('#94a3b8'))
            id_it = QTableWidgetItem(entry['inventory_id'] or '無 ID')
            id_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if not entry['inventory_id']:
                id_it.setForeground(QColor('#94a3b8'))
            if entry.get('exempt'):
                ex_label = entry.get('exempt_reason') or '免檢'
                status_it = QTableWidgetItem(f'⊘ {ex_label}')
                status_it.setForeground(QColor('#9ca3af'))
                status_it.setToolTip(f'免檢／異動橋梁（{ex_label}）')
            elif fill_status(entry) == FILL_MANUAL:
                status_it = QTableWidgetItem('✓ 手動填寫')
                status_it.setForeground(QColor('#0f766e'))
                reason = entry.get('done_reason') or '已有本期資料'
                status_it.setToolTip(f'手動填寫完成（系統填寫完成未填日期；判定依據：{reason}）')
            elif fill_status(entry) == FILL_DONE:
                status_it = QTableWidgetItem('✓ 已完成')
                status_it.setForeground(QColor('#1b5e20'))
                status_it.setToolTip('程式已上傳完成（「系統填寫完成」已有日期）')
            elif fill_status(entry) == FILL_FIELD_PENDING:
                status_it = QTableWidgetItem('已外業待填')
                status_it.setForeground(QColor('#b45309'))
                status_it.setToolTip(f"系統檢測完成日期 {entry.get('inspect_date')}：已檢測上傳到系統，總表尚未填寫"
                                     '（可用排程「模式 C」下載本期資料）')
            else:
                status_it = QTableWidgetItem('未完成檢測')
                status_it.setForeground(QColor('#64748b'))
                status_it.setToolTip('總表沒有「系統檢測完成日期」（網站還沒有本期檢測，或尚未掃描網站檢測日期）')
            status_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(r, c0, town_it)
            table.setItem(r, c0 + 1, serial_it)
            table.setItem(r, c0 + 2, name_it)
            table.setItem(r, c0 + 3, spans_it)
            table.setItem(r, c0 + 4, id_it)
            table.setItem(r, c0 + 5, status_it)
            if not single:
                paint_row_checked(r, entry_key(entry) in checked_keys)
        if single and visible_entries:
            table.selectRow(0)
        table.blockSignals(False)
        update_counts()

    def _pick_from_bridge_list_paint_row_checked(self, row_idx, is_checked, *, single, table):
        """點選／勾選橋梁列後立即變色高亮，一眼確認已選取。"""
        bg = QColor(theme.adapt_bg('#dbeafe')) if is_checked else QColor(0, 0, 0, 0)
        for c_i in range(table.columnCount()):
            cell_it = table.item(row_idx, c_i)
            if cell_it is not None:
                cell_it.setBackground(bg)
        name_cell = table.item(row_idx, 3 if not single else 2)
        if name_cell is not None:
            name_cell.setForeground(
                QColor(theme.adapt_fg('#00549e') if is_checked else theme.tokens()['text'])
            )

    def _pick_from_bridge_list_refresh_cloud_catalog(
        self,
        *,
        dlg,
        populate_sheets,
        read_catalog,
        rebuild,
        refresh_cloud_btn,
        state,
    ):
        refresh_cloud_btn.setEnabled(False)
        refresh_cloud_btn.setText('讀取中…')
        try:
            new_cat = read_catalog(force_refresh=True)
        except FILE_ERRORS as error:
            QMessageBox.warning(dlg, '重新整理總表', f'無法讀取 Google 試算表：{error}')
            return
        finally:
            refresh_cloud_btn.setText('🔄 重新整理')
            refresh_cloud_btn.setEnabled(True)
        state['bridges'] = new_cat.get('bridges') or []
        state['sheets'] = new_cat.get('sheets') or []
        populate_sheets()
        rebuild()

    def _pick_from_bridge_list_change_excel(
        self,
        *,
        checked_keys,
        dlg,
        local_path,
        populate_sheets,
        read_catalog,
        rebuild,
        source_lbl,
        state,
    ):
        start = str(Path(local_path).parent if local_path else APP_DIR)
        chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇橋梁總表 Excel', start, 'Excel 檔 (*.xlsx)')
        if not chosen:
            return
        try:
            new_cat = read_catalog(Path(chosen))
        except PermissionError:
            QMessageBox.warning(dlg, '換選總表', '該檔案正在 Excel 中開啟，請先關閉 Excel 後再試。')
            return
        except FILE_ERRORS as error:
            QMessageBox.warning(dlg, '換選總表', f'無法讀取：{error}')
            return
        if not new_cat.get('bridges'):
            QMessageBox.information(dlg, '換選總表', '該 Excel 中沒有讀到橋梁名稱欄位。')
            return
        self.remember_setting('list_path', str(chosen))
        self.refresh_list_status()
        state['bridges'] = new_cat['bridges']
        state['sheets'] = new_cat['sheets']
        checked_keys.clear()
        source_lbl.setText(f'<b>總表來源</b>：{Path(chosen).name}')
        populate_sheets()
        rebuild()

    def _pick_from_bridge_list_on_item_changed(
        self,
        item,
        *,
        checked_keys,
        entry_key,
        paint_row_checked,
        single,
        table,
        update_counts,
        visible_entries,
    ):
        if single or item.column() != 0:
            return
        r = item.row()
        if 0 <= r < len(visible_entries):
            k = entry_key(visible_entries[r])
            is_chk = item.checkState() == Qt.CheckState.Checked
            if is_chk:
                checked_keys.add(k)
            else:
                checked_keys.discard(k)
            table.blockSignals(True)
            paint_row_checked(r, is_chk)
            table.blockSignals(False)
            update_counts()

    def _pick_from_bridge_list_on_cell_clicked(self, row, col, *, single, table, update_counts):
        if single:
            update_counts()
            return
        if col == 0:
            table.clearSelection()
            return  # 點勾選框本身已由 Qt 處理，避免雙重切換
        chk = table.item(row, 0)
        if chk is not None:
            chk.setCheckState(Qt.CheckState.Unchecked if chk.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)
        table.clearSelection()

    def _pick_from_bridge_list_on_double_clicked(self, row, _col, *, dlg, single, table, visible_entries):
        if 0 <= row < len(visible_entries):
            if single:
                table.selectRow(row)
                dlg.accept()
            else:
                chk = table.item(row, 0)
                if chk is not None and chk.checkState() != Qt.CheckState.Checked:
                    chk.setCheckState(Qt.CheckState.Checked)

    def _pick_from_bridge_list_select_visible(
        self,
        on,
        *,
        checked_keys,
        entry_key,
        paint_row_checked,
        single,
        table,
        update_counts,
        visible_entries,
    ):
        if single:
            return
        table.blockSignals(True)
        for r, entry in enumerate(visible_entries):
            chk = table.item(r, 0)
            if chk is not None:
                chk.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            if on:
                checked_keys.add(entry_key(entry))
            else:
                checked_keys.discard(entry_key(entry))
            paint_row_checked(r, on)
        table.blockSignals(False)
        table.clearSelection()
        update_counts()
