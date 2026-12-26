"""從橋梁總表勾選橋梁的視窗（本機 Excel／Google 試算表，自動帶入鄉鎮、跨數與二代系統 ID）。

（由 schedule_mixin.py 拆出；ScheduleMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QVBoxLayout,
)
from .list_picker_actions import ListPickerActionsMixin
from .list_source import ListSource
from ..core.errors import FILE_ERRORS
from ..core.local_files import APP_DIR
from . import theme


class ListPickerMixin(ListPickerActionsMixin):
    def pick_from_bridge_list(self, parent=None, single=False, title=None, keep_list=False):
        """從橋梁總表（本機 .xlsx 或 Google 試算表）依鄉鎮工作表勾選／挑選橋梁（對齊表格版面）。
        single=True：單選模式（用於 ④ 基本照片、⑤ 下橋路徑），點選或雙擊即選取；
        single=False：多選模式（用於排程掃描），點選整列即可切換勾選。
        視窗內可切換試算表：確定後程式改用選到的那份；keep_list=True（資料下載）只影響這次選橋。"""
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

        source = ListSource(self, use_cloud, client, local_path)

        def read_catalog(force_refresh=False):
            return self._read_bridge_catalog(source.google, source.client, source.path, force_refresh=force_refresh,
                                             parent=parent)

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

        source_lbl = QLabel('<b>總表來源</b>')
        source_box = QComboBox()
        source_box.setAccessibleName('總表來源')
        source_box.setMinimumContentsLength(20)
        source_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        source.fill(source_box)
        switch_file = QPushButton('其他 Excel…')
        switch_file.setToolTip('選擇清單以外的本機 Excel 橋梁總表')
        refresh_cloud_btn = QPushButton('🔄 重新整理')
        refresh_cloud_btn.setVisible(use_cloud)
        refresh_cloud_btn.setToolTip('重新向 Google 試算表抓回最新進度與清單（不使用快取）')
        src_row = QHBoxLayout()
        src_row.setSpacing(8)
        src_row.addWidget(source_lbl)
        src_row.addWidget(source_box, 1)
        src_row.addWidget(refresh_cloud_btn)
        src_row.addWidget(switch_file)
        hc_lay.addLayout(src_row)
        source_note = QLabel('切換後已勾選的橋會清空；' + ('只影響這次選橋，不會更改目前同步的總表。' if keep_list
                                                  else '按確定後，程式同步的總表也會改用這一份。'))
        source_note.setWordWrap(True)
        hc_lay.addWidget(source_note)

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
            return self._pick_from_bridge_list_entry_key(entry)

        def populate_sheets():
            return self._pick_from_bridge_list_populate_sheets(sheet_box=sheet_box, state=state)

        def update_counts():
            return self._pick_from_bridge_list_update_counts(
                checked_keys=checked_keys,
                count_label=count_label,
                ok_btn=ok_btn,
                single=single,
                table=table,
                visible_entries=visible_entries,
            )

        def rebuild():
            return self._pick_from_bridge_list_rebuild(
                bold_font=bold_font,
                checked_keys=checked_keys,
                entry_key=entry_key,
                only_undone=only_undone,
                paint_row_checked=paint_row_checked,
                search=search,
                sheet_box=sheet_box,
                single=single,
                state=state,
                table=table,
                update_counts=update_counts,
                visible_entries=visible_entries,
            )

        def paint_row_checked(row_idx, is_checked):
            return self._pick_from_bridge_list_paint_row_checked(row_idx, is_checked, single=single, table=table)

        def refresh_cloud_catalog():
            return self._pick_from_bridge_list_refresh_cloud_catalog(
                dlg=dlg,
                populate_sheets=populate_sheets,
                read_catalog=read_catalog,
                rebuild=rebuild,
                refresh_cloud_btn=refresh_cloud_btn,
                state=state,
            )

        refresh_cloud_btn.clicked.connect(refresh_cloud_catalog)

        def change_source(key):
            return self._pick_from_bridge_list_change_source(
                key,
                checked_keys=checked_keys,
                dlg=dlg,
                populate_sheets=populate_sheets,
                read_catalog=read_catalog,
                rebuild=rebuild,
                refresh_cloud_btn=refresh_cloud_btn,
                source=source,
                source_box=source_box,
                state=state,
            )

        def change_excel():
            start = str(source.path.parent if source.path else APP_DIR)
            chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇橋梁總表 Excel', start, 'Excel 檔 (*.xlsx)')
            if chosen:
                change_source(('local', str(Path(chosen))))

        def on_item_changed(item):
            return self._pick_from_bridge_list_on_item_changed(
                item,
                checked_keys=checked_keys,
                entry_key=entry_key,
                paint_row_checked=paint_row_checked,
                single=single,
                table=table,
                update_counts=update_counts,
                visible_entries=visible_entries,
            )

        def on_cell_clicked(row, col):
            return self._pick_from_bridge_list_on_cell_clicked(
                row,
                col,
                single=single,
                table=table,
                update_counts=update_counts,
            )

        def on_double_clicked(row, _col):
            return self._pick_from_bridge_list_on_double_clicked(
                row,
                _col,
                dlg=dlg,
                single=single,
                table=table,
                visible_entries=visible_entries,
            )

        def select_visible(on):
            return self._pick_from_bridge_list_select_visible(
                on,
                checked_keys=checked_keys,
                entry_key=entry_key,
                paint_row_checked=paint_row_checked,
                single=single,
                table=table,
                update_counts=update_counts,
                visible_entries=visible_entries,
            )

        table.itemChanged.connect(on_item_changed)
        table.cellClicked.connect(on_cell_clicked)
        table.cellDoubleClicked.connect(on_double_clicked)
        table.currentCellChanged.connect(lambda *_: update_counts() if single else None)
        sheet_box.currentIndexChanged.connect(lambda *_: rebuild())
        search.textChanged.connect(lambda *_: rebuild())
        only_undone.toggled.connect(lambda *_: rebuild())
        switch_file.clicked.connect(change_excel)
        source_box.activated.connect(lambda row: change_source(source_box.itemData(row)))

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
            picked = [visible_entries[r]] if 0 <= r < len(visible_entries) else []
        else:
            picked = [entry for entry in state['bridges'] if entry_key(entry) in checked_keys]
        if picked and not keep_list:
            source.commit()
        return picked

