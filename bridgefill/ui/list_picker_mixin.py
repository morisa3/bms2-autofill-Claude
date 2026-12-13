"""從橋梁總表勾選橋梁的視窗（本機 Excel／Google 試算表，自動帶入鄉鎮、跨數與二代系統 ID）。

（由 schedule_mixin.py 拆出；ScheduleMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
from ..core.errors import FILE_ERRORS
from ..core.local_files import APP_DIR
from ..core.scheduler import FILL_DONE, FILL_FIELD_PENDING, FILL_MANUAL, display_township, fill_status
from ..site.scan import inventory_id
from . import theme


class ListPickerMixin:
    def pick_from_bridge_list(self, parent=None, single=False, title=None):
        """從橋梁總表（本機 .xlsx 或 Google 試算表）依鄉鎮工作表勾選／挑選橋梁（對齊表格版面）。
        single=True：單選模式（用於 ④ 基本照片、⑤ 下橋路徑），點選或雙擊即選取；
        single=False：多選模式（用於排程掃描），點選整列即可切換勾選。"""
        parent = parent or self
        use_cloud = getattr(self, 'list_mode_google', None) is not None and self.list_mode_google.isChecked()
        client = self.google_client() if use_cloud else None
        local_path = None if use_cloud else self.list_path()
        if use_cloud and client is None:
            QMessageBox.information(parent, '從橋梁總表選橋',
                                    '目前選擇「Google 試算表」，請先到「⑥ 橋梁總表」設定 Apps Script 網址與金鑰。')
            return []
        if not use_cloud and (not local_path or not Path(local_path).is_file()):
            chosen, _ = QFileDialog.getOpenFileName(parent, '選擇橋梁總表 Excel', str(APP_DIR), 'Excel 檔 (*.xlsx)')
            if not chosen:
                return []
            local_path = Path(chosen)
            self.remember_setting('list_path', str(local_path))
            self.refresh_list_status()

        def read_catalog(path_override=None, force_refresh=False):
            target = path_override if path_override is not None else local_path
            return self._read_bridge_catalog(use_cloud, client, target, force_refresh=force_refresh, parent=parent)

        try:
            catalog = read_catalog()
        except PermissionError:
            QMessageBox.warning(parent, '從橋梁總表選橋',
                                f'無法讀取總表：{Path(local_path).name}\n\n檔案目前正在 Excel 中開啟，請先關閉 Excel 後再試，'
                                '或到「⑥ 橋梁總表」改用 Google 試算表模式。')
            return []
        except FILE_ERRORS as error:
            QMessageBox.warning(parent, '從橋梁總表選橋', f'無法讀取橋梁總表：{error}')
            return []
        bridges = catalog.get('bridges') or []
        sheets = catalog.get('sheets') or []
        if not bridges:
            QMessageBox.information(parent, '從橋梁總表選橋', '總表中沒有讀到任何橋梁資料（工作表需有「橋梁名稱」欄）。')
            return []

        dlg = QDialog(parent)
        dlg.setWindowTitle(title or ('從橋梁總表選擇橋梁' if single else '從橋梁總表勾選橋梁（含鄉鎮、序號與二代系統ID）'))

        # ── 頂部整合篩選卡（來源＋鄉鎮＋關鍵字＋狀態收成一張卡片） ──
        header_card = QFrame()
        header_card.setObjectName('BasicBar')
        hc_lay = QVBoxLayout(header_card)
        hc_lay.setContentsMargins(12, 9, 12, 9)
        hc_lay.setSpacing(7)

        source_lbl = QLabel(
            '<b>總表來源</b>：Google 試算表（已啟用背景讀取與 5 分鐘快取）' if use_cloud else f'<b>總表來源</b>：{Path(local_path).name}'
        )
        source_lbl.setStyleSheet('color:#334155;')
        switch_file = QPushButton('換選總表…')
        switch_file.setVisible(not use_cloud)
        switch_file.setToolTip('切換其他本機 Excel 橋梁總表檔')
        refresh_cloud_btn = QPushButton('🔄 重新整理')
        refresh_cloud_btn.setVisible(use_cloud)
        refresh_cloud_btn.setToolTip('重新向 Google 試算表抓回最新進度與清單（不使用快取）')
        src_row = QHBoxLayout()
        src_row.setSpacing(8)
        src_row.addWidget(source_lbl, 1)
        src_row.addWidget(refresh_cloud_btn)
        src_row.addWidget(switch_file)
        hc_lay.addLayout(src_row)

        sheet_box = QComboBox()
        sheet_box.setMinimumWidth(130)
        search = QLineEdit()
        search.setPlaceholderText('搜尋序號、橋名、編號或二代系統 ID…')
        search.setClearButtonEnabled(True)
        only_undone = QCheckBox('只顯示尚未完成')
        only_undone.setChecked(not single)  # 排程預設只看未完成；單選照片／下橋路徑預設看全部橋梁
        only_undone.setToolTip('自動隱藏程式已完成、手動填寫完成（橋名綠底／本期淨高／新增劣化）與已拆除／已改建／重複建檔／移交／已損毀或刪除線等免檢橋梁')
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(QLabel('鄉鎮工作表'))
        filter_row.addWidget(sheet_box)
        filter_row.addWidget(search, 1)
        filter_row.addWidget(only_undone)
        hc_lay.addLayout(filter_row)

        # ── 對齊式橋梁表格（鄉鎮｜序號｜橋梁名稱｜跨數｜二代系統 ID｜填報狀態） ──
        cols = (
            ('鄉鎮', '序號', '橋梁名稱', '跨數', '二代系統 ID', '填報狀態')
            if single else
            ('選取', '鄉鎮', '序號', '橋梁名稱', '跨數', '二代系統 ID', '填報狀態')
        )
        table = QTableWidget(0, len(cols))
        table.setHorizontalHeaderLabels(cols)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        hh = table.horizontalHeader()
        hh.setStretchLastSection(False)
        if single:
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(0, 90)
            table.setColumnWidth(1, 58)
            table.setColumnWidth(3, 68)
            table.setColumnWidth(4, 104)
            table.setColumnWidth(5, 104)
        else:
            hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
            hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
            hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(0, 48)
            table.setColumnWidth(1, 90)
            table.setColumnWidth(2, 58)
            table.setColumnWidth(4, 68)
            table.setColumnWidth(5, 104)
            table.setColumnWidth(6, 104)

        checked_keys = set()
        visible_entries = []
        state = {'bridges': bridges, 'sheets': sheets}
        bold_font = QFont()
        bold_font.setBold(True)

        def entry_key(entry):
            return (entry['sheet'], entry['name'], entry['inventory_id'])

        def populate_sheets():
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

        def update_counts():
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

        def rebuild():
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

        def paint_row_checked(row_idx, is_checked):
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

        def refresh_cloud_catalog():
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

        refresh_cloud_btn.clicked.connect(refresh_cloud_catalog)

        def change_excel():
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

        def on_item_changed(item):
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

        def on_cell_clicked(row, col):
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

        def on_double_clicked(row, _col):
            if 0 <= row < len(visible_entries):
                if single:
                    table.selectRow(row)
                    dlg.accept()
                else:
                    chk = table.item(row, 0)
                    if chk is not None and chk.checkState() != Qt.CheckState.Checked:
                        chk.setCheckState(Qt.CheckState.Checked)

        def select_visible(on):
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

        table.itemChanged.connect(on_item_changed)
        table.cellClicked.connect(on_cell_clicked)
        table.cellDoubleClicked.connect(on_double_clicked)
        table.currentCellChanged.connect(lambda *_: update_counts() if single else None)
        sheet_box.currentIndexChanged.connect(lambda *_: rebuild())
        search.textChanged.connect(lambda *_: rebuild())
        only_undone.toggled.connect(lambda *_: rebuild())
        switch_file.clicked.connect(change_excel)

        # ── 單一整合底部動作列（取消雙重底列割裂感） ──
        sel_all, sel_none = QPushButton('全選可見'), QPushButton('取消全選')
        sel_all.clicked.connect(lambda: select_visible(True))
        sel_none.clicked.connect(lambda: select_visible(False))
        sel_all.setVisible(not single)
        sel_none.setVisible(not single)
        count_label = QLabel('')
        count_label.setStyleSheet('color:#00549e; font-weight:bold;')
        cancel_btn = QPushButton('取消')
        ok_btn = QPushButton('確定選擇' if single else '確定加入')
        theme.primary(ok_btn)
        ok_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(sel_all)
        footer.addWidget(sel_none)
        footer.addWidget(count_label, 1)
        footer.addWidget(cancel_btn)
        footer.addWidget(ok_btn)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(header_card)
        layout.addWidget(table, 1)
        layout.addLayout(footer)
        dlg.resize(760, 540)
        populate_sheets()
        rebuild()
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return []
        if single:
            r = table.currentRow()
            return [visible_entries[r]] if 0 <= r < len(visible_entries) else []
        return [entry for entry in state['bridges'] if entry_key(entry) in checked_keys]

