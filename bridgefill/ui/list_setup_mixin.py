"""新年度總表建置流程：建立空白總表範本、導入前期總表資料、比對橋梁 ID 與基本資料。

（由 bridge_list_mixin.py 拆出；BridgeListMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)
from ..core.errors import FILE_ERRORS
from ..core import bridge_list, list_template
from ..core.local_files import EXPORTED_LISTS_DIR, SHEETS_DIR
from . import theme
from .progress_ui import run_with_progress
from .ui_constants import roc_year_of, split_names


class ListSetupMixin:
    def open_new_list_workflow_dialog(self):
        """「建立新橋梁總表作業」獨立導引彈窗（步驟一初始化 1→2→3；步驟二建檔 1→2→3＋缺 ID 檢視）。"""
        dlg = QDialog(self)
        dlg.setWindowTitle('建立新橋梁總表作業（年度初始化與前期建檔導引）')
        dlg.resize(760, 560)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # ── 頂部流程導覽卡與目前總表檔 ──
        hero = QFrame()
        hero.setObjectName('BasicBar')
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(12, 9, 12, 9)
        hl.setSpacing(6)
        flow_lbl = QLabel(
            '<b style="font-size:10.5pt; color:#0f2c4c;">新年度／新專案橋梁總表建置流程</b><br>'
            '<span style="color:#475569; font-size:9pt;">'
            '<b>步驟一</b>（設定縣市欄位 → 建立空白範本 → 導入前期資料）　➜　'
            '<b>步驟二</b>（1. 比對 ID → 2. 建立前期劣化 → 3. 單筆資料修正）　➜　'
            '完成後即可於「⑤ 下橋路徑／匯出」日常同步</span>'
        )
        flow_lbl.setWordWrap(True)
        hl.addWidget(flow_lbl)

        cur_row = QHBoxLayout()
        cur_row.setSpacing(8)
        cur_lbl = QLabel('')
        cur_lbl.setWordWrap(True)
        cur_lbl.setStyleSheet('color:#00549e; font-weight:bold; font-size:9pt;')
        btn_pick_xl = QPushButton('選擇本機 Excel 總表…')
        cur_row.addWidget(QLabel('目前本機總表：'))
        cur_row.addWidget(cur_lbl, 1)
        cur_row.addWidget(btn_pick_xl)
        hl.addLayout(cur_row)
        outer.addWidget(hero)

        # ── 步驟一卡片 ──
        step1_box = QGroupBox('步驟一、初始化新年度總表（依序 1 → 2 → 3 建立與導入）')
        s1_lay = QVBoxLayout(step1_box)
        s1_lay.setContentsMargins(12, 10, 12, 10)
        s1_lay.setSpacing(8)
        s1_desc = QLabel(
            '1. 先依專案縣市需求設定年度、是否含 U=1 及自訂填寫欄位；<br>'
            '2. 建立符合該縣市格式的空白總表範本（.xlsx）；<br>'
            '3. 若有前期（去年）總表，可自選所需欄位並與新建總表欄位進行連結匹配（例：二代系統ID對ID、橋名對橋名）。'
        )
        s1_desc.setWordWrap(True)
        s1_desc.setStyleSheet('color:#334155; font-size:8.9pt;')
        s1_lay.addWidget(s1_desc)

        s1_btns = QHBoxLayout()
        s1_btns.setSpacing(8)
        b_schema = QPushButton('1. 編輯縣市總表與自訂欄位…')
        b_tpl = QPushButton('2. 建立空白總表範本…')
        b_imp = QPushButton('3. 導入前期總表資料…')
        theme.rule(b_schema)
        theme.primary(b_imp)
        for b in (b_schema, b_tpl, b_imp):
            s1_btns.addWidget(b)
        s1_btns.addStretch()
        s1_lay.addLayout(s1_btns)
        outer.addWidget(step1_box)

        # ── 步驟二卡片 ──
        step2_box = QGroupBox('步驟二、建立新一期檢測總表資料（檢核橋名與橋梁 ID 並掃描寫入前期劣化資料）')
        s2_lay = QVBoxLayout(step2_box)
        s2_lay.setContentsMargins(12, 10, 12, 10)
        s2_lay.setSpacing(8)
        s2_desc = QLabel(
            '1. <b>比對橋梁ID與基本資料</b>：自動查詢並補齊缺漏的二代系統 ID，同時核對橋長、淨寬、歷年意見前期淨高等基本資料；<br>'
            '2. <b>建立前期劣化資料</b>：批次唯讀掃描前期定期檢測與維修紀錄並寫入總表（中斷可接續）；<br>'
            '3. <b>單筆資料修正</b>：若個別橋梁 ID 修正或需重跑前期劣化，可單獨指定該座橋重建。'
        )
        s2_desc.setWordWrap(True)
        s2_desc.setStyleSheet('color:#334155; font-size:8.9pt;')
        s2_lay.addWidget(s2_desc)

        s2_status = QLabel('')
        s2_status.setWordWrap(True)
        s2_status.setStyleSheet('color:#475569; font-size:8.8pt;')
        s2_lay.addWidget(s2_status)

        s2_btns = QHBoxLayout()
        s2_btns.setSpacing(8)
        b_ids = QPushButton('1. 比對橋梁ID與基本資料')
        b_prior = QPushButton('2. 建立前期劣化資料')
        b_fix = QPushButton('3. 單筆資料修正…')
        b_missing = QPushButton('缺 ID 的橋')
        for b in (b_ids, b_prior, b_fix, b_missing):
            s2_btns.addWidget(b)
        s2_btns.addStretch()
        s2_lay.addLayout(s2_btns)
        outer.addWidget(step2_box)

        note_lbl = QLabel(
            '提示：步驟二需以本機 Excel 總表作業並先於主視窗左側登入 BMS2 網站（執行期間請勿以 Excel 開啟該檔案）。'
            '建檔完成後，若團隊採用多人共用 Google 試算表，將此建檔完成的 Excel 上傳並部署 Code.gs 即可。'
        )
        note_lbl.setWordWrap(True)
        note_lbl.setStyleSheet('color:#64748b; font-size:8.5pt;')
        outer.addWidget(note_lbl)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton('關閉')
        btn_close.clicked.connect(dlg.accept)
        footer.addWidget(btn_close)
        outer.addLayout(footer)

        def refresh_dialog_state():
            path = self.list_path()
            cur_lbl.setText(str(path) if (path and path.is_file()) else '尚未選擇本機 Excel 總表（請先執行步驟一或按右側選擇）')
            counts = self.list_status_counts() if (path and path.is_file() and not self.busy) else None
            ready = counts is not None
            if ready:
                total, with_id, built = counts
                missing = total - with_id
                s2_status.setText(f'目前總表統計：共 {total} 座｜已有二代系統ID {with_id} 座｜前期已建檔（序號綠色）{built} 座')
                b_ids.setText('1. 比對橋梁ID與基本資料' + ('（已完成）' if with_id >= total and total else f'（尚缺 {missing} 座）'))
                b_prior.setText('2. 建立前期劣化資料' + ('（已完成）' if built >= total and total else f'（{built}/{total}）'))
                b_missing.setVisible(missing > 0)
                b_missing.setText(f'缺 ID 的橋（{missing} 座）')
            else:
                s2_status.setText('⚠ 請先選擇可讀取的本機 Excel 總表（若檔案開在 Excel 中請先關閉）。' if path else '完成步驟一建立總表後，即可依序執行步驟二。')
                b_ids.setText('1. 比對橋梁ID與基本資料')
                b_prior.setText('2. 建立前期劣化資料')
                b_missing.setVisible(False)
            for b in (b_ids, b_prior, b_fix, b_missing):
                b.setEnabled(ready and not self.busy)

        def _run_and_refresh(fn, close_for_batch=False):
            if close_for_batch:
                dlg.accept()
                fn()
                return
            fn()
            refresh_dialog_state()

        btn_pick_xl.clicked.connect(lambda: _run_and_refresh(self.pick_list_file))
        b_schema.clicked.connect(lambda: _run_and_refresh(self.custom_schema_dialog))
        b_tpl.clicked.connect(lambda: _run_and_refresh(self.create_list_template))
        b_imp.clicked.connect(lambda: _run_and_refresh(self.import_prior_list))
        b_ids.clicked.connect(lambda: _run_and_refresh(lambda: self.batch_basic_ids(), close_for_batch=True))
        b_prior.clicked.connect(lambda: _run_and_refresh(lambda: self.batch_prior_only(), close_for_batch=True))
        b_fix.clicked.connect(lambda: _run_and_refresh(lambda: self.rebuild_prior(), close_for_batch=True))
        b_missing.clicked.connect(lambda: _run_and_refresh(lambda: self.show_missing_ids()))

        refresh_dialog_state()
        dlg.exec()

    def create_list_template(self):
        """步驟 1-2：建立空白總表範本（套用步驟 1 所設定之縣市總表與自訂欄位；工作表名稱可輸入多個）。"""
        if self.list_path() and self.list_path().is_file() and QMessageBox.question(
                self, '建立空白總表範本', f'目前已選擇總表：\n{self.list_path()}\n\n仍要建立新的空白範本嗎？（不會改動目前的總表）') \
                != QMessageBox.StandardButton.Yes:
            return
        schema = self.active_sheet_schema() if hasattr(self, 'active_sheet_schema') else None
        default_sheets = '、'.join(schema.sheets) if (schema and getattr(schema, 'sheets', None)) else '橋梁總表'
        names, ok = QInputDialog.getText(
            self, '建立空白總表範本',
            '工作表名稱（可多個，以、或逗號分隔，例：西螺、莿桐）：',
            text=default_sheets,
        )
        if not ok:
            return
        year = (schema.year if schema and getattr(schema, 'year', None) else None) or roc_year_of(f'{self.this_year()}-01-01')
        default_name = f'{year}年度{schema.name}.xlsx' if (schema and schema.name) else f'{year}年度橋梁總表.xlsx'
        target, _ = QFileDialog.getSaveFileName(self, '儲存空白總表', str(EXPORTED_LISTS_DIR / default_name), 'Excel 檔 (*.xlsx)')
        if not target:
            return
        sheets = split_names(names) or ['橋梁總表']
        if schema is not None:
            from dataclasses import replace
            from ..core.custom_schema import generate_custom_bridge_list
            custom_copy = replace(schema, sheets=sheets, year=year)
            run_with_progress(
                self, '建立空白總表範本', f'正在依「{schema.name}」欄位結構建立空白總表…',
                generate_custom_bridge_list, custom_copy, target,
            )
        else:
            run_with_progress(
                self, '建立空白總表範本', '正在建立標準 38 欄空白總表…',
                list_template.new_template, target, year, sheets,
            )
        self.use_list_file(target)
        QMessageBox.information(
            self, '建立空白總表範本',
            f'已建立：{target}\n\n若有前期總表，請直接按步驟 3「導入前期總表資料…」選定欄位連結匹配導入；\n'
            '或先用 Excel 填入序號／橋梁名稱後，到步驟二檢核橋名與橋梁 ID 並寫入前期劣化資料。',
        )

    def import_prior_list(self):
        """步驟 1-3：導入前期總表資料 — 支援自選要導入的欄位並與新建總表欄位進行連結匹配（如 ID 對 ID、橋名對橋名）。"""
        from PySide6.QtWidgets import QGridLayout, QLineEdit, QListWidget, QListWidgetItem
        from ..core.custom_schema import schema_columns

        year = roc_year_of(f'{self.this_year()}-01-01')
        schema = self.active_sheet_schema() if hasattr(self, 'active_sheet_schema') else None
        schema_heads = [h for h, _w in schema_columns(schema)] if schema is not None else list_template.template_heads(year)

        dlg = QDialog(self)
        dlg.setWindowTitle('導入前期總表資料 — 欄位選擇與連結匹配')
        dlg.resize(900, 680)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            '請選擇前期總表 Excel，並設定要連結匹配到新建總表的欄位（例如：二代系統ID → 二代系統ID、橋梁名稱 → 橋梁名稱）。\n'
            '若目標為步驟 2 剛建立的空白範本，會直接將前期勾選欄位帶入；若目標已有橋梁清單，則依連結鍵精準匹配寫入。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color:#334155; font-size:9pt;')
        outer.addWidget(intro)

        # ── 1. 來源與目標設定 ──
        file_card = QFrame()
        file_card.setObjectName('BasicBar')
        fg = QGridLayout(file_card)
        fg.setContentsMargins(10, 8, 10, 8)
        fg.setHorizontalSpacing(8)
        fg.setVerticalSpacing(6)

        prior_edit = QLineEdit()
        prior_edit.setPlaceholderText('選擇前期（去年）橋梁總表 Excel（.xlsx）…')
        btn_pick_prior = QPushButton('選擇前期總表…')

        rb_to_target = QRadioButton('導入至新建／既有目標總表（依連結鍵匹配寫入）')
        rb_to_schema = QRadioButton(f'依目前縣市總表結構直接建立新檔（{schema.name if schema else "標準 38 欄"}）')
        cur_local = self.list_path() if (not self.list_is_google() and self.list_path() and self.list_path().is_file()) else None
        rb_to_target.setChecked(cur_local is not None)
        rb_to_schema.setChecked(cur_local is None)
        mode_grp = QButtonGroup(dlg)
        mode_grp.addButton(rb_to_target)
        mode_grp.addButton(rb_to_schema)

        target_edit = QLineEdit(str(cur_local) if cur_local else '')
        target_edit.setPlaceholderText('選擇步驟 2 建立的新建總表 Excel（.xlsx）…')
        btn_pick_target = QPushButton('選擇目標總表…')

        fg.addWidget(QLabel('前期來源總表'), 0, 0)
        fg.addWidget(prior_edit, 0, 1)
        fg.addWidget(btn_pick_prior, 0, 2)
        fg.addWidget(rb_to_target, 1, 0, 1, 3)
        fg.addWidget(QLabel('新建目標總表'), 2, 0)
        fg.addWidget(target_edit, 2, 1)
        fg.addWidget(btn_pick_target, 2, 2)
        fg.addWidget(rb_to_schema, 3, 0, 1, 3)
        fg.setColumnStretch(1, 1)
        outer.addWidget(file_card)

        # ── 2. 連結匹配鍵與工作表選擇 ──
        key_row = QHBoxLayout()
        key_row.setSpacing(10)
        key_lbl = QLabel('<b>連結匹配鍵：</b>')
        cb_key_id = QCheckBox('二代系統ID')
        cb_key_id.setChecked(True)
        cb_key_code = QCheckBox('橋梁編號')
        cb_key_code.setChecked(True)
        cb_key_name = QCheckBox('橋梁名稱')
        cb_key_name.setChecked(True)
        cb_overwrite = QCheckBox('覆蓋目標總表已有資料')
        cb_overwrite.setToolTip('不勾選＝僅補齊目標總表空白格，保留新總表已填入內容')
        for w in (key_lbl, cb_key_id, cb_key_code, cb_key_name, cb_overwrite):
            key_row.addWidget(w)
        key_row.addStretch()
        outer.addLayout(key_row)

        sheets_row = QHBoxLayout()
        sheets_row.setSpacing(6)
        sheets_row.addWidget(QLabel('導入工作表：'))
        sheets_host = QListWidget()
        sheets_host.setFlow(QListWidget.Flow.LeftToRight)
        sheets_host.setWrapping(True)
        sheets_host.setMaximumHeight(54)
        sheets_row.addWidget(sheets_host, 1)
        outer.addLayout(sheets_row)

        # ── 3. 欄位連結匹配表 ──
        tool_row = QHBoxLayout()
        tool_row.setSpacing(6)
        tool_row.addWidget(QLabel('<b>欄位連結匹配（左側為新建總表欄位，右側指定前期來源欄位）：</b>'))
        tool_row.addStretch()
        btn_check_matched = QPushButton('全選已配對')
        btn_uncheck_all = QPushButton('全不選')
        btn_basic_only = QPushButton('僅勾選基本資料＋下橋路徑')
        for b in (btn_check_matched, btn_uncheck_all, btn_basic_only):
            tool_row.addWidget(b)
        outer.addLayout(tool_row)

        map_table = QTableWidget(0, 3)
        map_table.setHorizontalHeaderLabels(['導入', '新建總表目標欄位', '對應前期總表來源欄位'])
        map_table.verticalHeader().setVisible(False)
        map_table.verticalHeader().setDefaultSectionSize(28)
        map_table.setAlternatingRowColors(True)
        mh = map_table.horizontalHeader()
        mh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        mh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        mh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        map_table.setColumnWidth(0, 52)
        outer.addWidget(map_table, 1)

        state = {'prior_info': None, 'target_heads': list(schema_heads)}

        def refresh_mode_ui():
            to_tgt = rb_to_target.isChecked()
            target_edit.setEnabled(to_tgt)
            btn_pick_target.setEnabled(to_tgt)
            for w in (key_lbl, cb_key_id, cb_key_code, cb_key_name, cb_overwrite):
                w.setEnabled(to_tgt)

        def rebuild_mapping_table():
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

        def load_prior_file(path_str):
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

        def load_target_file(path_str):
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

        def pick_prior():
            start = str(self.list_path().parent if self.list_path() else SHEETS_DIR)
            chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇前期總表 Excel', start, 'Excel 檔 (*.xlsx)')
            if chosen:
                prior_edit.setText(chosen)
                load_prior_file(chosen)

        def pick_target():
            start = str(Path(target_edit.text()).parent if target_edit.text().strip() else EXPORTED_LISTS_DIR)
            chosen, _ = QFileDialog.getOpenFileName(dlg, '選擇新建目標總表 Excel', start, 'Excel 檔 (*.xlsx)')
            if chosen:
                target_edit.setText(chosen)
                rb_to_target.setChecked(True)
                load_target_file(chosen)

        def check_matched():
            for r in range(map_table.rowCount()):
                combo = map_table.cellWidget(r, 2)
                it = map_table.item(r, 0)
                if it is not None and combo is not None:
                    it.setCheckState(Qt.CheckState.Checked if combo.currentIndex() > 0 else Qt.CheckState.Unchecked)

        def uncheck_all():
            for r in range(map_table.rowCount()):
                it = map_table.item(r, 0)
                if it is not None:
                    it.setCheckState(Qt.CheckState.Unchecked)

        def check_basic_only():
            keep_words = ('序號', '二代系統', '橋梁編號', '橋梁名稱', '道路等級', '路線', '跨數', '橋長', '淨寬', '跨越', '下橋路徑', '輔助設備', '淨高')
            for r in range(map_table.rowCount()):
                combo = map_table.cellWidget(r, 2)
                it = map_table.item(r, 0)
                if it is None or combo is None:
                    continue
                th = str(it.data(Qt.ItemDataRole.UserRole) or '')
                ok = combo.currentIndex() > 0 and any(w in th for w in keep_words) and '本期' not in th
                it.setCheckState(Qt.CheckState.Checked if ok else Qt.CheckState.Unchecked)

        btn_pick_prior.clicked.connect(pick_prior)
        btn_pick_target.clicked.connect(pick_target)
        rb_to_target.toggled.connect(lambda _on: (refresh_mode_ui(), load_target_file(target_edit.text().strip()) if rb_to_target.isChecked() else load_target_file('')))
        btn_check_matched.clicked.connect(check_matched)
        btn_uncheck_all.clicked.connect(uncheck_all)
        btn_basic_only.clicked.connect(check_basic_only)

        # 底部動作按鈕
        footer = QHBoxLayout()
        footer.addStretch()
        btn_cancel = QPushButton('取消')
        btn_run = QPushButton('▶ 開始導入並另存…')
        theme.primary(btn_run)
        btn_cancel.clicked.connect(dlg.reject)
        footer.addWidget(btn_cancel)
        footer.addWidget(btn_run)
        outer.addLayout(footer)

        def do_import():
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

        btn_run.clicked.connect(do_import)
        refresh_mode_ui()
        if cur_local:
            load_target_file(str(cur_local))
        else:
            rebuild_mapping_table()
        dlg.exec()

    def batch_basic_ids(self, sheet_name=None, ask=True, restart=False):
        """步驟 2：比對橋梁ID與基本資料（只讀基本資料）。沒有 ID 的依橋名查詢寫回 ID；同名多座或查無的最後手動配對。"""
        path = self.list_ready(ask)
        if path is None:
            return {}
        try:
            book = bridge_list.open_book(path)
        except bridge_list.ListError as error:
            if ask:
                QMessageBox.warning(self, '橋梁總表', str(error))
            return {}
        if sheet_name is None:
            names = ['（全部工作表）'] + [n for n in book.sheetnames if n != list_template.GUIDE_SHEET]
            sheet_name, ok = QInputDialog.getItem(self, '比對橋梁ID與基本資料', '處理哪個工作表：', names, 0, False)
            if not ok:
                return {}
        sheets = ([n for n in book.sheetnames if n != list_template.GUIDE_SHEET]
                  if sheet_name in ('（全部工作表）', '') else [sheet_name])
        rows = [(sheet, ident, name) for sheet in sheets for _, ident, name in list_template.bridge_rows(book[sheet])]
        missing = [r for r in rows if not r[1]]
        if ask:
            box = QMessageBox(self)
            box.setWindowTitle('比對橋梁ID與基本資料')
            if missing:
                box.setText(f'共 {len(rows)} 座，沒有二代系統ID {len(missing)} 座。\n依橋名查詢並寫回 ID、核對基本資料（唯讀）；'
                            '同名多座或查無的，最後跳出手動配對。期間請勿開啟總表檔。')
                go = box.addButton(f'只處理沒有 ID 的（{len(missing)} 座）', QMessageBox.ButtonRole.AcceptRole)
            else:
                box.setText(f'共 {len(rows)} 座都已有二代系統ID（此步驟已完成）。\n要重新核對全部橋梁的基本資料嗎？')
                go = None
            again = box.addButton(f'全部重新核對（{len(rows)} 座）', QMessageBox.ButtonRole.DestructiveRole)
            box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() not in (go, again) or box.clickedButton() is None:
                return {}
            restart = box.clickedButton() is again
        jobs = [(ident, name) for _, ident, name in rows if restart or not ident]
        only = sheets[0] if len(sheets) == 1 else None
        results = self.run_list_batch(jobs, '比對橋梁ID與基本資料', ask, path, book, only, basic=True) if jobs else {}
        self.refresh_list_status()
        return results

