"""劣化規則與維修單價管理視窗（規則表總覽、雲端同步設定、直接新增規則）。

（由 rules_mixin.py 拆出；RulesMixin 繼承本類別，方法名稱與用法不變。）
"""
from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QTableWidget, QTabWidget, QVBoxLayout, QWidget,
)
from .rules_dialog_actions import RulesDialogActionsMixin
from ..core.local_files import RULES_DIR
from . import theme
from .progress_ui import InlineProgressBanner


class RulesDialogMixin(RulesDialogActionsMixin):
    def rules_dialog(self):
        """其他功能 → 設定與管理 → 規則表（v4.9 雙分頁升級版）：
        - 分頁 1：規則表總覽（清晰摘要卡＋工作表條數表）＋ Google 試算表雲端新規則同步設定與範本產生；
        - 分頁 2：直接於程式輸入必要欄位寫入本機規則表（自動備份重載，並透過 Apps Script 自動匯入 Google 規則表）。"""
        from openpyxl import load_workbook
        from ..core.data import repair_components
        from ..core.rule_add import rule_sheets

        dialog = QDialog(self)
        dialog.setWindowTitle('劣化規則與維修單價管理')
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            '正式規則由管理員發佈到 Google 試算表，其他電腦確認雲端較新才更新本機檔，本機較新或分不出新舊時不會覆蓋。'
            '規則表沒有的劣化或相似寫法，確認後才會以確認的內容記錄到雲端「新增規則清單／既有規則擴建」並共用。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color:#334155;')
        outer.addWidget(intro)

        tabs = QTabWidget()

        # ════════════════════════════════ 分頁 1：總覽與雲端同步 ════════════════════════════════
        tab_info = QWidget()
        ti_lay = QVBoxLayout(tab_info)
        ti_lay.setContentsMargins(10, 10, 10, 10)
        ti_lay.setSpacing(8)

        summary_card = QFrame()
        summary_card.setObjectName('BasicBar')
        sc_lay = QVBoxLayout(summary_card)
        sc_lay.setContentsMargins(12, 8, 12, 8)
        sc_lay.setSpacing(3)
        sum_lbl = QLabel('')
        sum_lbl.setWordWrap(True)
        sum_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sc_lay.addWidget(sum_lbl)
        ti_lay.addWidget(summary_card)

        sheet_table = QTableWidget(0, 2)
        sheet_table.setHorizontalHeaderLabels(('規則工作表', '規則條數'))
        sheet_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sheet_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        sheet_table.setAlternatingRowColors(True)
        sheet_table.verticalHeader().setVisible(False)
        sheet_table.verticalHeader().setDefaultSectionSize(25)
        sh_h = sheet_table.horizontalHeader()
        sh_h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        sh_h.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        sheet_table.setColumnWidth(1, 96)
        ti_lay.addWidget(sheet_table, 1)

        # Google 試算表雲端規則管理區
        cloud_box = QGroupBox('Google 試算表雲端規則管理')
        cb_lay = QGridLayout(cloud_box)
        cb_lay.setContentsMargins(10, 10, 10, 8)
        cb_lay.setHorizontalSpacing(8)
        cb_lay.setVerticalSpacing(6)
        cfg = self.rules_cloud_config()
        cloud_url = QLineEdit(str(cfg.get('url') or ''))
        cloud_url.setPlaceholderText('貼上 RulesCode.gs 部署後的網頁應用程式網址（https://script.google.com/macros/s/.../exec）')
        cloud_token = QLineEdit(str(cfg.get('token') or ''))
        cloud_token.setPlaceholderText('對應 RulesCode.gs 的 SECRET_TOKEN 金鑰')
        cloud_token.setEchoMode(QLineEdit.EchoMode.Password)
        cloud_auto = QCheckBox('啟動與檢核時自動同步（雲端正式規則較新時更新本機，並記錄新劣化／相似寫法）')
        cloud_auto.setChecked(bool(cfg.get('auto', True)))
        admin_token = QLineEdit(self.rules_admin())
        admin_token.setPlaceholderText('只有負責發佈正式規則的人填寫（RulesCode.gs 的 ADMIN_TOKEN），其他人留空')
        admin_token.setEchoMode(QLineEdit.EchoMode.Password)
        cloud_status = QLabel('')
        cloud_status.setWordWrap(True)
        cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
        cloud_progress = InlineProgressBanner(cloud_box, compact=True)
        missing_vault = set(self.missing_vault_tokens()) if hasattr(self, 'missing_vault_tokens') else set()
        if cfg.get('url') and not str(cfg.get('token') or '').strip() and 'Google 規則管理表' in missing_vault:
            cloud_status.setText('⚠ 金鑰儲存於原電腦的 Windows 認證管理員，本機尚未建立；請按「匯入連線…」或重新貼上金鑰')
            cloud_status.setStyleSheet('color:#b45309; font-weight:bold; font-size:8.5pt;')
        elif cfg.get('url'):
            last_sync = str(cfg.get('last_sync_at') or '').strip()
            sync_hint = f'（上次同步：{last_sync}）' if last_sync else ''
            cloud_status.setText(f'已設定雲端連線網址{sync_hint}（可按「測試連線」、「從雲端更新」或「開啟雲端規則表」）')

        btn_test_cloud = QPushButton('儲存並測試連線')
        btn_open_cloud = QPushButton('開啟雲端規則表')
        btn_open_cloud.setEnabled(bool(cfg.get('sheet_url')))
        btn_sync_cloud = QPushButton('☁ 從雲端更新')
        btn_sync_cloud.setToolTip('雲端正式規則較新時更新本機（先備份舊檔）；本機較新時會先問你要不要取代')
        btn_push_cloud = QPushButton('⬆ 發佈到雲端…')
        btn_push_cloud.setToolTip('管理員專用：把本機規則表發佈成雲端正式規則並加上新版號，同事下次開啟程式時更新')
        btn_gen_tpl = QPushButton('📤 另存完整表 (.xlsx)…')
        btn_gen_tpl.setToolTip('若要另建新表，可將目前本機劣化說明與維修單價v3.xlsx 加上「新增規則清單／既有規則擴建」另存成一份 Excel')
        btn_export_cfg = QPushButton('匯出連線…')
        btn_export_cfg.setToolTip('將 Google 規則管理表的 Apps Script 網址與一般金鑰匯出成 JSON 檔（預設存至 user_data\\keys\\），供團隊成員匯入或自動讀取\n不含管理員金鑰：匯入的人是一般使用者，只能新增劣化，不能發佈正式規則')
        btn_import_cfg = QPushButton('匯入連線…')
        btn_import_cfg.setToolTip('匯入團隊共用的 Google 規則管理表連線設定檔（.json）')
        btn_keys_folder = QPushButton('金鑰資料夾')
        btn_keys_folder.setToolTip('開啟 user_data\\keys\\：將規則管理表或總表連線 .json 放進此資料夾，開啟程式就會自動讀取匹配')

        def save_cloud_cfg():
            return self._rules_dialog_save_cloud_cfg(
                cloud_auto=cloud_auto,
                cloud_token=cloud_token,
                cloud_url=cloud_url,
            )

        def test_cloud():
            return self._rules_dialog_test_cloud(
                btn_open_cloud=btn_open_cloud,
                cloud_progress=cloud_progress,
                cloud_status=cloud_status,
                save_cloud_cfg=save_cloud_cfg,
            )

        def sync_cloud_now():
            return self._rules_dialog_sync_cloud_now(
                cloud_progress=cloud_progress,
                cloud_status=cloud_status,
                dialog=dialog,
                refresh_overview=refresh_overview,
                save_cloud_cfg=save_cloud_cfg,
            )

        def push_local_to_existing_cloud():
            return self._rules_dialog_push_local_to_existing_cloud(
                btn_open_cloud=btn_open_cloud,
                cloud_progress=cloud_progress,
                cloud_status=cloud_status,
                dialog=dialog,
                save_cloud_cfg=save_cloud_cfg,
            )

        def generate_cloud_tpl():
            return self._rules_dialog_generate_cloud_tpl(cloud_status=cloud_status, dialog=dialog)

        def open_cloud_sheet():
            return self._rules_dialog_open_cloud_sheet()

        def export_cloud_cfg():
            return self._rules_dialog_export_cloud_cfg(
                cloud_status=cloud_status,
                dialog=dialog,
                save_cloud_cfg=save_cloud_cfg,
            )

        def import_cloud_cfg():
            return self._rules_dialog_import_cloud_cfg(
                btn_open_cloud=btn_open_cloud,
                cloud_auto=cloud_auto,
                cloud_status=cloud_status,
                cloud_token=cloud_token,
                cloud_url=cloud_url,
                dialog=dialog,
            )

        def apply_lock():
            locked = self.rules_locked()
            btn_write_rule.setText('✓ 寫入雲端新增規則清單' if locked else '✓ 寫入新規則（本機＋自動同步雲端）')
            add_tip.setText('正式規則已鎖定。填好必要欄位後寫入雲端「新增規則清單」，立即生效並與團隊共用，由管理員審核後併入正式規則。' if locked else
                            '輸入以下必要欄位後按「寫入新規則」，程式會自動編號（劣化ID）、備份並寫入對應工作表，立即生效並同步至雲端規則管理表。')

        def save_admin():
            return self._rules_dialog_save_admin(admin_token=admin_token, btn_push_cloud=btn_push_cloud, apply_lock=apply_lock)

        admin_token.editingFinished.connect(save_admin)
        btn_push_cloud.setVisible(bool(self.rules_admin()))
        cloud_url.editingFinished.connect(lambda: (save_cloud_cfg(), apply_lock()))
        cloud_token.editingFinished.connect(save_cloud_cfg)
        cloud_auto.toggled.connect(lambda *_: save_cloud_cfg())
        btn_test_cloud.clicked.connect(test_cloud)
        btn_open_cloud.clicked.connect(open_cloud_sheet)
        btn_sync_cloud.clicked.connect(sync_cloud_now)
        btn_push_cloud.clicked.connect(push_local_to_existing_cloud)
        btn_gen_tpl.clicked.connect(generate_cloud_tpl)
        btn_export_cfg.clicked.connect(export_cloud_cfg)
        btn_import_cfg.clicked.connect(import_cloud_cfg)
        btn_keys_folder.clicked.connect(self.open_keys_folder)

        cb_lay.addWidget(QLabel('Apps Script 網址'), 0, 0)
        cb_lay.addWidget(cloud_url, 0, 1, 1, 3)
        cb_lay.addWidget(QLabel('金鑰'), 1, 0)
        cb_lay.addWidget(cloud_token, 1, 1)
        cb_lay.addWidget(btn_test_cloud, 1, 2)
        cb_lay.addWidget(btn_open_cloud, 1, 3)
        cb_lay.addWidget(QLabel('管理員金鑰'), 2, 0)
        cb_lay.addWidget(admin_token, 2, 1, 1, 3)
        cb_lay.addWidget(cloud_auto, 3, 0, 1, 4)
        cloud_tools_row = QHBoxLayout()
        cloud_tools_row.setSpacing(6)
        cloud_tools_row.addWidget(btn_sync_cloud)
        cloud_tools_row.addWidget(btn_push_cloud)
        cloud_tools_row.addWidget(btn_gen_tpl)
        cloud_tools_row.addStretch()
        cloud_tools_row.addWidget(btn_export_cfg)
        cloud_tools_row.addWidget(btn_import_cfg)
        cloud_tools_row.addWidget(btn_keys_folder)
        cb_lay.addLayout(cloud_tools_row, 4, 0, 1, 4)
        cb_lay.addWidget(cloud_progress, 5, 0, 1, 4)
        cb_lay.addWidget(cloud_status, 6, 0, 1, 4)
        cb_lay.setColumnStretch(1, 1)
        ti_lay.addWidget(cloud_box)

        # ════════════════════════════════ 分頁 2：直接新增新規則 ════════════════════════════════
        tab_add = QWidget()
        ta_lay = QVBoxLayout(tab_add)
        ta_lay.setContentsMargins(12, 10, 12, 10)
        ta_lay.setSpacing(8)

        add_tip = QLabel('')
        add_tip.setWordWrap(True)
        add_tip.setStyleSheet('color:#475569;')
        ta_lay.addWidget(add_tip)

        # 收集規則表中所有可用構件、各構件劣化類型、常用維修工法
        all_components = []
        comp_dets = {}
        all_methods = []
        sheet_map_preview = {}
        try:
            if self.rules_path and Path(self.rules_path).is_file():
                wb_ro = load_workbook(self.rules_path, read_only=True)
                for ws in rule_sheets(wb_ro):
                    if ws.title == '通用規則':
                        continue
                    for c in repair_components(ws.title):
                        if c not in all_components:
                            all_components.append(c)
                            sheet_map_preview[c] = ws.title
                wb_ro.close()
        except (OSError, ValueError, KeyError) as error:   # 規則表開啟中：構件清單改用已讀入的規則
            self.log(f'規則表：讀取工作表清單失敗，改用已讀入的規則：{error}')
        for r in self.rules or ():
            for c in r.get('components') or ():
                if c not in all_components:
                    all_components.append(c)
                det = str(r.get('deterioration') or '').strip()
                if det:
                    comp_dets.setdefault(c, [])
                    if det not in comp_dets[c]:
                        comp_dets[c].append(det)
            m = str(r.get('method') or '').strip()
            if m and m not in all_methods:
                all_methods.append(m)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(7)

        f_comp = QComboBox()
        f_comp.setEditable(True)
        f_comp.addItems(all_components)
        f_sheet_lbl = QLabel('')
        f_sheet_lbl.setStyleSheet('color:#00549e; font-weight:bold; font-size:8.5pt;')

        f_det = QComboBox()
        f_det.setEditable(True)
        f_det.lineEdit().setPlaceholderText('選擇或輸入網站劣化類型（必填）')

        f_pattern = QLineEdit()
        f_pattern.setPlaceholderText('例：混凝土局部剝落、AC表面網狀龜裂（必填）')

        f_method = QComboBox()
        f_method.setEditable(True)
        f_method.addItems([''] + sorted(all_methods))
        f_method.lineEdit().setPlaceholderText('選擇或輸入建議維修工法（必填）')

        f_unit = QComboBox()
        f_unit.setEditable(True)
        f_unit.addItems(['平方公尺', '公尺', '立方公尺', '處', '式', '個', '支', '組', '座', '塊', '根', '條', '片'])

        f_price = QLineEdit()
        f_price.setPlaceholderText('數字，例：350 或 4500（必填）')

        f_mode = QComboBox()
        f_mode.addItems(['自動', '需確認'])

        f_any_kw = QLineEdit()
        f_any_kw.setPlaceholderText('預設同劣化樣態；多關鍵字可用頓號「、」分隔')
        f_req_kw = QLineEdit()
        f_req_kw.setPlaceholderText('選填：備註必須同時包含的字詞')
        f_exc_kw = QLineEdit()
        f_exc_kw.setPlaceholderText('選填：備註含此字詞時不套用本規則')

        f_tpl = QLineEdit()
        f_tpl.setPlaceholderText('自動依單位與樣態產生，例：{位置} {樣態}。(m*m)*1')
        f_note = QLineEdit()
        f_note.setPlaceholderText('選填：補充來源橋梁或單價依據（寫入說明欄並標黃底）')

        def on_comp_changed(text):
            return self._rules_dialog_on_comp_changed(
                text,
                comp_dets=comp_dets,
                f_det=f_det,
                f_sheet_lbl=f_sheet_lbl,
                sheet_map_preview=sheet_map_preview,
            )

        auto_sync_kw = {'kw': True, 'tpl': True}

        def on_pattern_or_unit_changed(*_):
            return self._rules_dialog_on_pattern_or_unit_changed(
                *_,
                auto_sync_kw=auto_sync_kw,
                f_any_kw=f_any_kw,
                f_pattern=f_pattern,
                f_tpl=f_tpl,
                f_unit=f_unit,
            )

        f_comp.currentTextChanged.connect(on_comp_changed)
        f_pattern.textChanged.connect(on_pattern_or_unit_changed)
        f_unit.currentTextChanged.connect(on_pattern_or_unit_changed)
        f_any_kw.textEdited.connect(lambda *_: auto_sync_kw.__setitem__('kw', False))
        f_tpl.textEdited.connect(lambda *_: auto_sync_kw.__setitem__('tpl', False))
        if all_components:
            on_comp_changed(all_components[0])

        form.addWidget(QLabel('適用構件 *'), 0, 0)
        form.addWidget(f_comp, 0, 1)
        form.addWidget(f_sheet_lbl, 0, 2, 1, 2)
        form.addWidget(QLabel('劣化類型 *'), 1, 0)
        form.addWidget(f_det, 1, 1, 1, 3)
        form.addWidget(QLabel('劣化樣態 *'), 2, 0)
        form.addWidget(f_pattern, 2, 1, 1, 3)
        form.addWidget(QLabel('維修工法 *'), 3, 0)
        form.addWidget(f_method, 3, 1, 1, 3)

        u_row = QHBoxLayout()
        u_row.setSpacing(8)
        u_row.addWidget(f_unit, 1)
        u_row.addWidget(QLabel('單價（元）*'))
        u_row.addWidget(f_price, 1)
        u_row.addWidget(QLabel('處理方式'))
        u_row.addWidget(f_mode)
        form.addWidget(QLabel('維修單位 *'), 4, 0)
        form.addLayout(u_row, 4, 1, 1, 3)

        form.addWidget(QLabel('任一關鍵字'), 5, 0)
        form.addWidget(f_any_kw, 5, 1, 1, 3)
        form.addWidget(QLabel('必要關鍵字'), 6, 0)
        form.addWidget(f_req_kw, 6, 1)
        form.addWidget(QLabel('排除關鍵字'), 6, 2)
        form.addWidget(f_exc_kw, 6, 3)
        form.addWidget(QLabel('備註範本'), 7, 0)
        form.addWidget(f_tpl, 7, 1, 1, 3)
        form.addWidget(QLabel('補充說明'), 8, 0)
        form.addWidget(f_note, 8, 1, 1, 3)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        ta_lay.addLayout(form)

        add_status = QLabel('')
        add_status.setWordWrap(True)
        btn_write_rule = QPushButton('✓ 寫入新規則（本機＋自動同步雲端）')
        theme.send(btn_write_rule)
        btn_clear_form = QPushButton('清空欄位')

        def clear_form():
            return self._rules_dialog_clear_form(
                auto_sync_kw=auto_sync_kw,
                f_any_kw=f_any_kw,
                f_exc_kw=f_exc_kw,
                f_method=f_method,
                f_note=f_note,
                f_pattern=f_pattern,
                f_price=f_price,
                f_req_kw=f_req_kw,
                f_tpl=f_tpl,
            )

        def submit_new_rule():
            return self._rules_dialog_submit_new_rule(
                add_status=add_status,
                clear_form=clear_form,
                dialog=dialog,
                f_any_kw=f_any_kw,
                f_comp=f_comp,
                f_det=f_det,
                f_exc_kw=f_exc_kw,
                f_method=f_method,
                f_mode=f_mode,
                f_note=f_note,
                f_pattern=f_pattern,
                f_price=f_price,
                f_req_kw=f_req_kw,
                f_tpl=f_tpl,
                f_unit=f_unit,
                refresh_overview=refresh_overview,
            )

        btn_write_rule.clicked.connect(submit_new_rule)
        btn_clear_form.clicked.connect(clear_form)
        add_btn_row = QHBoxLayout()
        add_btn_row.addWidget(btn_clear_form)
        add_btn_row.addStretch()
        add_btn_row.addWidget(btn_write_rule)
        ta_lay.addLayout(add_btn_row)
        ta_lay.addWidget(add_status)
        ta_lay.addStretch()

        tabs.addTab(tab_info, '📋 規則表總覽與雲端同步')
        tabs.addTab(tab_add, '＋ 新增新規則（直接寫入）')
        outer.addWidget(tabs, 1)

        def refresh_overview():
            return self._rules_dialog_refresh_overview(sheet_table=sheet_table, sum_lbl=sum_lbl)

        # ── 底部單一整合操作列 ──
        again = QPushButton('重新讀取')
        theme.primary(again)
        open_xl = QPushButton('開啟本機 Excel')
        choose = QPushButton('選擇規則表…')
        folder = QPushButton('開啟所在資料夾')
        close_btn = QPushButton('關閉')

        def reload(path=None):
            return self._rules_dialog_reload(path, refresh_overview=refresh_overview)

        def pick():
            return self._rules_dialog_pick(dialog=dialog, reload=reload)

        again.clicked.connect(lambda: reload())
        open_xl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.rules_path)))
                                if self.rules_path and Path(self.rules_path).is_file() else None)
        choose.clicked.connect(pick)
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
            str(Path(self.rules_path).parent if self.rules_path else RULES_DIR))))
        close_btn.clicked.connect(dialog.reject)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(again)
        footer.addWidget(open_xl)
        footer.addWidget(choose)
        footer.addWidget(folder)
        footer.addStretch()
        footer.addWidget(close_btn)
        outer.addLayout(footer)

        apply_lock()
        refresh_overview()
        dialog.resize(780, 600)
        dialog.exec()

