"""新年度總表建置流程：建立空白總表範本、導入前期總表資料、比對橋梁 ID 與基本資料。

（由 bridge_list_mixin.py 拆出；BridgeListMixin 繼承本類別，方法名稱與用法不變。）
"""
from datetime import datetime

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget, QVBoxLayout,
)
from .list_setup_actions import ListSetupActionsMixin
from ..core import bridge_list, list_template
from ..core.local_files import EXPORTED_LISTS_DIR
from . import theme, year_list
from .progress_ui import run_with_progress
from .ui_constants import split_names


class ListSetupMixin(ListSetupActionsMixin):
    def open_new_list_workflow_dialog(self):
        """「建立新年度總表」：六個步驟的獨立視窗（year_list.YearListDialog）。"""
        year_list.open_dialog(self)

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
        year = (schema.year if schema and getattr(schema, 'year', None) else None) or datetime.now().year - 1911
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
        from PySide6.QtWidgets import QGridLayout, QLineEdit, QListWidget
        from ..core.custom_schema import schema_columns

        year = datetime.now().year - 1911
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
            return self._import_prior_list_refresh_mode_ui(
                btn_pick_target=btn_pick_target,
                cb_key_code=cb_key_code,
                cb_key_id=cb_key_id,
                cb_key_name=cb_key_name,
                cb_overwrite=cb_overwrite,
                key_lbl=key_lbl,
                rb_to_target=rb_to_target,
                target_edit=target_edit,
            )

        def rebuild_mapping_table():
            return self._import_prior_list_rebuild_mapping_table(
                map_table=map_table,
                schema_heads=schema_heads,
                state=state,
            )

        def load_prior_file(path_str):
            return self._import_prior_list_load_prior_file(
                path_str,
                dlg=dlg,
                rebuild_mapping_table=rebuild_mapping_table,
                sheets_host=sheets_host,
                state=state,
            )

        def load_target_file(path_str):
            return self._import_prior_list_load_target_file(
                path_str,
                dlg=dlg,
                rebuild_mapping_table=rebuild_mapping_table,
                schema_heads=schema_heads,
                state=state,
            )

        def pick_prior():
            return self._import_prior_list_pick_prior(dlg=dlg, load_prior_file=load_prior_file, prior_edit=prior_edit)

        def pick_target():
            return self._import_prior_list_pick_target(
                dlg=dlg,
                load_target_file=load_target_file,
                rb_to_target=rb_to_target,
                target_edit=target_edit,
            )

        def check_matched():
            return self._import_prior_list_check_matched(map_table=map_table)

        def uncheck_all():
            return self._import_prior_list_uncheck_all(map_table=map_table)

        def check_basic_only():
            return self._import_prior_list_check_basic_only(map_table=map_table)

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
            return self._import_prior_list_do_import(
                cb_key_code=cb_key_code,
                cb_key_id=cb_key_id,
                cb_key_name=cb_key_name,
                cb_overwrite=cb_overwrite,
                dlg=dlg,
                map_table=map_table,
                prior_edit=prior_edit,
                rb_to_target=rb_to_target,
                sheets_host=sheets_host,
                state=state,
                target_edit=target_edit,
                year=year,
            )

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

