"""劣化規則與維修單價管理視窗（規則表總覽、雲端同步設定、直接新增規則）。

（由 rules_mixin.py 拆出；RulesMixin 繼承本類別，方法名稱與用法不變。）
"""
import json
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
    QWidget,
)
from ..core.errors import FILE_ERRORS
from ..core.local_files import APP_DIR, KEYS_DIR, RULES_DIR, USER_DATA_DIR
from . import theme
from .progress_ui import InlineProgressBanner
from .ui_constants import run_bg


class RulesDialogMixin:
    def rules_dialog(self):
        """其他功能 → ⚙ 設定 → 規則表（v4.9 雙分頁升級版）：
        - 分頁 1：規則表總覽（清晰摘要卡＋工作表條數表）＋ Google 試算表雲端新規則同步設定與範本產生；
        - 分頁 2：直接於程式輸入必要欄位寫入本機規則表（自動備份重載，並透過 Apps Script 自動匯入 Google 規則表）。"""
        from openpyxl import load_workbook
        from ..core.data import repair_components
        from ..core.rule_add import add_rules, remark_template, rule_sheets, sheet_for, writable_rules_file
        from ..core.rule_cloud import (
            RulesCloudClient, RulesCloudError, export_full_rules_upload_package,
            generate_rules_cloud_template, read_local_rules_workbook_for_upload,
        )
        from ..core.synonyms import read_tables

        dialog = QDialog(self)
        dialog.setWindowTitle('劣化規則與維修單價管理')
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            '劣化規則表支援以 Google 試算表作為團隊共用主表，本機規則檔（劣化說明與維修單價v3.xlsx）作為離線備份；'
            '執行雲端同步時會自動備份舊檔並將最新完整規則寫回本機檔案（含同義詞與所有設定工作表）。'
            '掃描遇未收錄新劣化／相似寫法時，亦自動靜默記錄至雲端「新增規則清單／既有規則擴建」。'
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
        cloud_box = QGroupBox('Google 試算表雲端規則管理（雲端為主表，同步時自動備份並更新本機規則檔）')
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
        cloud_auto = QCheckBox('啟動與檢核時自動同步雲端規則（雲端為完整規則表時自動更新本機備份檔，並靜默記錄新劣化／相似寫法）')
        cloud_auto.setChecked(bool(cfg.get('auto', True)))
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
            cloud_status.setText(f'已設定雲端連線網址{sync_hint}（可按「測試連線」、「同步雲端規則」或「開啟雲端規則表」）')

        btn_test_cloud = QPushButton('儲存並測試連線')
        btn_open_cloud = QPushButton('開啟雲端規則表')
        btn_open_cloud.setEnabled(bool(cfg.get('sheet_url')))
        btn_sync_cloud = QPushButton('☁ 從雲端同步（更新本機）')
        btn_sync_cloud.setToolTip('從 Google 試算表下載最新完整規則表，自動備份舊檔並覆寫本機 v3.xlsx 備份檔後立即重載生效')
        btn_push_cloud = QPushButton('⬆ 導入本機表到原雲端…')
        btn_push_cloud.setToolTip('不更換試算表與網址！直接將目前本機劣化說明與維修單價v3.xlsx 全部分頁導入原 Google 規則管理表，保留「新增規則清單／既有規則擴建」且舊版程式同仁照常運作')
        btn_gen_tpl = QPushButton('📤 另存完整表 (.xlsx)…')
        btn_gen_tpl.setToolTip('若要另建新表，可將目前本機劣化說明與維修單價v3.xlsx 加上「新增規則清單／既有規則擴建」另存成一份 Excel')
        btn_export_cfg = QPushButton('匯出連線…')
        btn_export_cfg.setToolTip('將 Google 規則管理表的 Apps Script 網址與金鑰匯出成 JSON 檔（預設存至 user_data\\keys\\），供團隊成員匯入或自動讀取')
        btn_import_cfg = QPushButton('匯入連線…')
        btn_import_cfg.setToolTip('匯入團隊共用的 Google 規則管理表連線設定檔（.json）')
        btn_keys_folder = QPushButton('金鑰資料夾')
        btn_keys_folder.setToolTip('開啟 user_data\\keys\\：將規則管理表或總表連線 .json 放進此資料夾，開啟程式就會自動讀取匹配')

        def save_cloud_cfg():
            c = self.rules_cloud_config()
            c['url'] = cloud_url.text().strip()
            c['token'] = cloud_token.text().strip()
            c['auto'] = cloud_auto.isChecked()
            self.remember_setting('rules_cloud', c)
            return c

        def test_cloud():
            c = save_cloud_cfg()
            if not c['url']:
                cloud_status.setText('請先貼入 Apps Script 網頁應用程式網址。')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            cloud_status.setText('⏳ 測試連線中…')
            cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
            cloud_progress.start('☁ 正在連線 Google 規則管理表測試…')
            try:
                res = run_bg(RulesCloudClient(c['url'], c['token']).ping)
            except RulesCloudError as error:
                cloud_status.setText(f'連線失敗：{error}')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            finally:
                cloud_progress.finish()
            if res.get('sheet_url'):
                c['sheet_url'] = res['sheet_url']
                self.remember_setting('rules_cloud', c)
                btn_open_cloud.setEnabled(True)
            from ..core.google_sync import script_version_warning
            warn = script_version_warning(res, 'RulesCode.gs')
            exp_part = f"｜「{res.get('expand_sheet', '既有規則擴建')}」{res.get('expand_count', 0)} 條" if 'expand_count' in res else ''
            mode_tag = (
                f"完整規則表：{res.get('master_sheet_count', res.get('sheet_count', 0))} 個主工作表｜"
                if res.get('has_full_rules')
                else '僅新規則管理表｜'
            )
            cloud_status.setText(
                f"✓ 連線成功：{res.get('title', 'Google 試算表')}（{mode_tag}"
                f"「{res.get('sheet', '新增規則清單')}」{res.get('count', 0)} 條{exp_part}）"
                + (f'\n⚠ {warn}' if warn else '')
            )
            cloud_status.setStyleSheet(('color:#b45309;' if warn else 'color:#1b5e20;') + ' font-weight:bold; font-size:8.5pt;')

        def sync_cloud_now():
            c = save_cloud_cfg()
            if not c['url']:
                cloud_status.setText('請先貼入 Apps Script 網頁應用程式網址。')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            cloud_status.setText('⏳ 正在從 Google 試算表同步劣化規則並更新本機檔…')
            cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
            cloud_progress.start('☁ 正在下載 Google 規則表並備份覆寫本機檔案…')
            try:
                ok, mode, msg = self.sync_cloud_full_rules(force=True, quiet=False)
            finally:
                cloud_progress.finish()
            if not ok:
                cloud_status.setText(f'同步失敗：{msg}')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            refresh_overview()
            cloud_status.setText(f'✓ {msg}')
            cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
            self.log(f'規則表雲端同步：{msg}')
            toast_txt = '☁ 已同步雲端完整規則表並更新本機檔' if mode == 'full_synced' else f'☁ 已同步 {self.cloud_rules_count} 條雲端新規則'
            theme.show_toast(dialog, toast_txt)

        def push_local_to_existing_cloud():
            c = save_cloud_cfg()
            if not c['url']:
                cloud_status.setText('請先貼入原本的 Apps Script 網頁應用程式網址。')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            if not self.rules_path or not Path(self.rules_path).is_file():
                QMessageBox.warning(dialog, '找不到本機規則表', '目前沒有可用的本機規則表檔案，請先選擇本機 v3.xlsx。')
                return
            client = RulesCloudClient(c['url'], c['token'])
            cloud_status.setText('⏳ 正在檢查原 Google 試算表與腳本版本…')
            cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
            cloud_progress.start('☁ 正在連線檢查原 Google 試算表…')
            try:
                ping_res = run_bg(client.ping)
            except RulesCloudError as error:
                cloud_progress.finish()
                cloud_status.setText(f'連線失敗：{error}')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            cloud_progress.finish()

            if ping_res.get('sheet_url'):
                c['sheet_url'] = ping_res['sheet_url']
                self.remember_setting('rules_cloud', c)
                btn_open_cloud.setEnabled(True)

            from ..core.google_sync import script_version_warning
            warn = script_version_warning(ping_res, 'RulesCode.gs')
            if warn:
                QMessageBox.warning(
                    dialog,
                    '請先更新原試算表的 RulesCode.gs（不需更換網址）',
                    f'{warn}\n\n'
                    '提醒：請用「管理部署作業 → 編輯（鉛筆）→ 版本選『新版本』→ 部署」，\n'
                    '原網址與金鑰完全不變，其他未更新程式版本的同仁也能照常使用！',
                )
                return

            try:
                sheets_payload = read_local_rules_workbook_for_upload(self.rules_path)
            except FILE_ERRORS as error:
                QMessageBox.warning(dialog, '讀取本機規則表失敗', str(error))
                return

            target_title = ping_res.get('title') or '目前 Google 試算表'
            already_has = bool(ping_res.get('has_full_rules'))
            overwrite = False
            if already_has:
                box = QMessageBox(dialog)
                box.setWindowTitle('導入本機規則表到原雲端試算表')
                box.setIcon(QMessageBox.Icon.Question)
                box.setText(
                    f'目標試算表：「{target_title}」\n'
                    f'來源本機檔：{Path(self.rules_path).name}（共 {len(sheets_payload)} 個主工作表）\n\n'
                    '此試算表已有部分或全部規則工作表。\n'
                    '請選擇導入方式（原網址與「新增規則清單／既有規則擴建」資料皆完整保留不受影響）：'
                )
                btn_only_missing = box.addButton('只補建缺少的工作表（保留雲端既有）', QMessageBox.ButtonRole.AcceptRole)
                btn_overwrite = box.addButton('以本機規則覆寫同名工作表', QMessageBox.ButtonRole.DestructiveRole)
                btn_cancel = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
                box.setDefaultButton(btn_only_missing)
                box.exec()
                clicked = box.clickedButton()
                if clicked is btn_cancel or clicked is None:
                    return
                overwrite = (clicked is btn_overwrite)
            else:
                ans = QMessageBox.question(
                    dialog,
                    '導入本機規則表到原雲端試算表',
                    f'即將把 {Path(self.rules_path).name} 的全部 {len(sheets_payload)} 個主工作表\n'
                    f'直接導入原本的 Google 試算表「{target_title}」：\n\n'
                    '• 試算表網址與金鑰完全不變，同事不需重新設定\n'
                    '• 既有「新增規則清單」與「既有規則擴建」資料完全不動\n'
                    '• 尚未更新程式版本的同仁仍可照常讀取／寫入新增規則\n\n'
                    '確定開始導入？',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return

            total = len(sheets_payload)
            batch_size = 6
            created, updated, skipped = [], [], []
            cloud_progress.start(f'⬆ 正在導入規則工作表到原雲端（0 / {total}）…')
            try:
                for idx in range(0, total, batch_size):
                    batch = sheets_payload[idx:idx + batch_size]
                    sample_names = '、'.join(s['name'] for s in batch[:2])
                    cloud_status.setText(f'⏳ 正在導入第 {idx + 1}～{min(idx + len(batch), total)} / {total} 個工作表（{sample_names}…）')
                    cloud_progress.start(f'⬆ 正在導入規則工作表（{idx}/{total}）：{sample_names}…')
                    res = run_bg(client.import_full_rules, batch, overwrite)
                    created.extend(res.get('created') or ())
                    updated.extend(res.get('updated') or ())
                    skipped.extend(res.get('skipped') or ())
            except RulesCloudError as error:
                cloud_status.setText(f'導入中斷（已建立 {len(created)}、更新 {len(updated)}）：{error}')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                self.log(f'規則表導入雲端失敗：{error}')
                return
            finally:
                cloud_progress.finish()

            summary_parts = []
            if created:
                summary_parts.append(f'新增 {len(created)} 個工作表')
            if updated:
                summary_parts.append(f'更新 {len(updated)} 個工作表')
            if skipped:
                summary_parts.append(f'略過既有 {len(skipped)} 個')
            detail_txt = '、'.join(summary_parts) or '無須異動'
            msg = f'✓ 已導入「{target_title}」（{detail_txt}；原網址不變，新增規則清單／既有規則擴建完整保留）'
            cloud_status.setText(msg)
            cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
            self.log(f'規則表導入原雲端試算表：{msg}')
            theme.show_toast(dialog, f'⬆ 導入完成（{detail_txt}）')

        def generate_cloud_tpl():
            has_local = bool(self.rules_path and Path(self.rules_path).is_file())
            default_name = '劣化說明與維修單價v3-雲端管理版.xlsx' if has_local else '橋梁劣化新規則管理表範本.xlsx'
            default_out = str(USER_DATA_DIR / default_name)
            title_txt = '另存雲端完整規則表（含全部分頁＋新增／擴建表）' if has_local else '另存 Google 雲端規則管理表範本'
            target, _ = QFileDialog.getSaveFileName(
                dialog, title_txt, default_out, 'Excel 活頁簿 (*.xlsx)'
            )
            if not target:
                return
            try:
                out_path = (
                    export_full_rules_upload_package(self.rules_path, target)
                    if has_local else generate_rules_cloud_template(target)
                )
            except FILE_ERRORS as error:
                QMessageBox.warning(dialog, '產生檔案失敗', str(error))
                return
            cloud_status.setText(
                f'✓ 已產生雲端完整規則表：{out_path.name}（上傳至 Google 雲端硬碟 → 另存為 Google 試算表 → 貼入 RulesCode.gs v6.7.0 部署即可）'
            )
            cloud_status.setStyleSheet('color:#00549e; font-weight:bold; font-size:8.5pt;')
            theme.show_toast(dialog, f'✓ 已產生：{out_path.name}')

        def open_cloud_sheet():
            url = str(self.rules_cloud_config().get('sheet_url') or '').strip()
            if url:
                QDesktopServices.openUrl(QUrl(url))

        def export_cloud_cfg():
            c = save_cloud_cfg()
            if not c.get('url'):
                QMessageBox.information(dialog, '匯出規則雲端連線', '請先填入 Apps Script 網址再匯出。')
                return
            keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
            keys_folder.mkdir(parents=True, exist_ok=True)
            default_out = str(keys_folder / '規則管理表連線設定.json')
            target, _ = QFileDialog.getSaveFileName(dialog, '匯出 Google 規則管理表連線設定', default_out, 'JSON 設定檔 (*.json)')
            if not target:
                return
            payload = {
                'type': 'bridgefill_rules_cloud',
                'url': c.get('url', ''),
                'token': c.get('token', ''),
                'auto': bool(c.get('auto', True)),
                'sheet_url': c.get('sheet_url', ''),
            }
            try:
                from ..core.storage import atomic_write_json
                atomic_write_json(target, payload, indent=2, ensure_ascii=False)
            except OSError as error:
                QMessageBox.warning(dialog, '匯出失敗', str(error))
                return
            cloud_status.setText(f'✓ 已匯出連線設定：{Path(target).name}（放進 user_data\\keys\\ 下次開啟即自動讀取）')
            cloud_status.setStyleSheet('color:#00549e; font-size:8.5pt;')

        def import_cloud_cfg():
            keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
            start_dir = keys_folder if keys_folder.is_dir() and any(keys_folder.glob('*.json')) else APP_DIR
            target, _ = QFileDialog.getOpenFileName(dialog, '匯入 Google 規則管理表連線設定', str(start_dir), 'JSON 設定檔 (*.json)')
            if not target:
                return
            try:
                raw = json.loads(Path(target).read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                QMessageBox.warning(dialog, '匯入失敗', f'無法讀取設定檔：{error}')
                return
            if not isinstance(raw, dict) or not str(raw.get('url') or '').strip():
                QMessageBox.warning(dialog, '格式不符', '這份設定檔沒有有效的 Apps Script 網址。')
                return
            new_cfg = {
                'url': str(raw.get('url') or '').strip(),
                'token': str(raw.get('token') or '').strip(),
                'auto': bool(raw.get('auto', True)),
                'sheet_url': str(raw.get('sheet_url') or '').strip(),
            }
            self.remember_setting('rules_cloud', new_cfg)
            cloud_url.setText(new_cfg['url'])
            cloud_token.setText(new_cfg['token'])
            cloud_auto.setChecked(new_cfg['auto'])
            btn_open_cloud.setEnabled(bool(new_cfg['sheet_url']))
            cloud_status.setText(f'✓ 已匯入連線設定（{Path(target).name}），建議按「儲存並測試連線」確認')
            cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
            self.log(f'規則管理表雲端設定：已匯入 {Path(target).name}')

        cloud_url.editingFinished.connect(save_cloud_cfg)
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
        cb_lay.addWidget(cloud_auto, 2, 0, 1, 4)
        cloud_tools_row = QHBoxLayout()
        cloud_tools_row.setSpacing(6)
        cloud_tools_row.addWidget(btn_sync_cloud)
        cloud_tools_row.addWidget(btn_push_cloud)
        cloud_tools_row.addWidget(btn_gen_tpl)
        cloud_tools_row.addStretch()
        cloud_tools_row.addWidget(btn_export_cfg)
        cloud_tools_row.addWidget(btn_import_cfg)
        cloud_tools_row.addWidget(btn_keys_folder)
        cb_lay.addLayout(cloud_tools_row, 3, 0, 1, 4)
        cb_lay.addWidget(cloud_progress, 4, 0, 1, 4)
        cb_lay.addWidget(cloud_status, 5, 0, 1, 4)
        cb_lay.setColumnStretch(1, 1)
        ti_lay.addWidget(cloud_box)

        # ════════════════════════════════ 分頁 2：直接新增新規則 ════════════════════════════════
        tab_add = QWidget()
        ta_lay = QVBoxLayout(tab_add)
        ta_lay.setContentsMargins(12, 10, 12, 10)
        ta_lay.setSpacing(8)

        add_tip = QLabel('輸入以下必要欄位後按「寫入新規則」，程式會自動編號（劣化ID）、備份並寫入對應工作表，立即生效並同步至雲端規則管理表。')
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
            c = text.strip()
            target_ws = sheet_map_preview.get(c, '自動對應構件工作表')
            f_sheet_lbl.setText(f'目標工作表：{target_ws}')
            cur_det = f_det.currentText().strip()
            f_det.blockSignals(True)
            f_det.clear()
            f_det.addItems(comp_dets.get(c, []))
            if cur_det:
                f_det.setCurrentText(cur_det)
            f_det.blockSignals(False)

        auto_sync_kw = {'kw': True, 'tpl': True}

        def on_pattern_or_unit_changed(*_):
            pat = f_pattern.text().strip()
            unit = f_unit.currentText().strip()
            if auto_sync_kw['kw']:
                f_any_kw.blockSignals(True)
                f_any_kw.setText(pat)
                f_any_kw.blockSignals(False)
            if auto_sync_kw['tpl'] and pat and unit:
                f_tpl.blockSignals(True)
                f_tpl.setText(remark_template(unit, pat))
                f_tpl.blockSignals(False)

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
            f_pattern.clear()
            f_method.setCurrentText('')
            f_price.clear()
            f_any_kw.clear()
            f_req_kw.clear()
            f_exc_kw.clear()
            f_tpl.clear()
            f_note.clear()
            auto_sync_kw['kw'] = True
            auto_sync_kw['tpl'] = True

        def submit_new_rule():
            comp = f_comp.currentText().strip()
            det = f_det.currentText().strip()
            pat = f_pattern.text().strip()
            method = f_method.currentText().strip()
            unit = f_unit.currentText().strip()
            price_raw = f_price.text().strip()
            missing = [lbl for lbl, val in (
                ('適用構件', comp), ('劣化類型', det), ('劣化樣態', pat),
                ('維修工法', method), ('維修單位', unit), ('單價', price_raw),
            ) if not val]
            if missing:
                QMessageBox.warning(dialog, '欄位尚未填寫', f'請先填寫必填欄位：{"、".join(missing)}')
                return
            try:
                price_val = float(price_raw)
                price_num = int(price_val) if price_val.is_integer() else price_val
            except ValueError:
                QMessageBox.warning(dialog, '單價格式錯誤', f'單價請輸入數字（目前為「{price_raw}」）')
                return
            if not self.rules_path or not Path(self.rules_path).is_file():
                QMessageBox.warning(dialog, '找不到規則表', '尚未載入有效的本機規則表 Excel 檔，請先至「總覽」選擇規則表。')
                return
            rule_dict = {
                'component': comp,
                '劣化類型': det,
                '劣化樣態': pat,
                '維修工法': method,
                '維修單位': unit,
                '單價': price_num,
                '處理方式': f_mode.currentText().strip() or '自動',
                '任一關鍵字': f_any_kw.text().strip() or pat,
                '必要關鍵字': f_req_kw.text().strip(),
                '排除關鍵字': f_exc_kw.text().strip(),
                '備註範本': f_tpl.text().strip() or remark_template(unit, pat),
                '說明': f_note.text().strip(),
                'kind': '手動新增',
                'source': '程式手動新增',
            }
            try:
                target = writable_rules_file(self.rules_path)
                added = add_rules(target, [rule_dict])
            except PermissionError:
                QMessageBox.warning(dialog, '無法寫入規則表',
                                    f'{Path(self.rules_path).name} 目前正在 Excel 中開啟，請關閉 Excel 後再試。')
                return
            except FILE_ERRORS as error:
                QMessageBox.warning(dialog, '寫入規則表失敗', str(error))
                return
            if not added:
                QMessageBox.warning(dialog, '無法對應工作表',
                                    f'規則表中找不到構件「{comp}」對應的工作表，請改選既有標準構件名稱。')
                return
            rid, ws_title, _ = added[0]
            self.reload_rules_file(target)
            refresh_overview()
            ok_cloud, cloud_msg = self.sync_rules_to_cloud(added, source_label='程式手動新增')
            detail = f'✓ 已寫入本機規則表「{ws_title}」（劣化ID {rid}）並重新讀取生效！'
            if ok_cloud and cloud_msg:
                detail += f'\n☁ {cloud_msg}'
            elif self.rules_cloud_client() is not None and cloud_msg and '未啟用' not in cloud_msg:
                detail += f'\n⚠ 雲端同步未完成：{cloud_msg}'
            add_status.setText(detail)
            add_status.setStyleSheet('color:#1b5e20; font-weight:bold;')
            self.log(f'規則表手動新增 {rid}（{ws_title}）：{comp}／{det}／{pat} → {method}（{unit} {price_num}）')
            theme.show_toast(dialog, f'✓ 已新增規則 {rid}（{ws_title}）')
            clear_form()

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
            path = self.rules_path
            mtime = datetime.fromtimestamp(Path(path).stat().st_mtime).strftime('%Y-%m-%d %H:%M') \
                if path and Path(path).is_file() else '—'
            if self.rules_error or not self.rules:
                sum_lbl.setText(
                    f'<b>使用中規則表</b>：{path or "（尚未選擇）"}<br>'
                    f'<span style="color:#b91c1c;"><b>⚠ 沒有讀到規則</b>：{self.rules_error or "原因不明"}</span>'
                )
                sheet_table.setRowCount(0)
                return
            sheets = {}
            for rule in self.rules:
                name = str(rule.get('source', '')).split()[0] if rule.get('source') else '（未知）'
                sheets[name] = sheets.get(name, 0) + 1
            tables = read_tables(path) if path else {'patterns': [], 'locations': []}
            cloud_cnt = int(getattr(self, 'cloud_rules_count', 0) or 0)
            local_cnt = max(0, len(self.rules) - cloud_cnt)
            cnt_html = (
                f'✓ 已讀取 {len(self.rules)} 條規則（本機 {local_cnt} 條 ＋ 雲端新規則 {cloud_cnt} 條）'
                if cloud_cnt else f'✓ 已讀取 {len(self.rules)} 條規則（{len(sheets)} 個工作表）'
            )
            last_sync = str(self.rules_cloud_config().get('last_sync_at') or '').strip()
            sync_part = f'　｜　<b>上次雲端同步</b>：{last_sync}' if last_sync else ''
            sum_lbl.setText(
                f'<b>本機規則備份檔</b>：{path}<br>'
                f'<b>修改時間</b>：{mtime}{sync_part}　｜　'
                f'<span style="color:#1b5e20;"><b>{cnt_html}</b></span>'
                f"　｜　樣態同義詞 {len(tables['patterns'])} 筆、位置代碼對照 {len(tables['locations'])} 筆"
            )
            sheet_table.setRowCount(len(sheets))
            for r, (sname, cnt) in enumerate(sheets.items()):
                it0 = QTableWidgetItem(sname)
                it1 = QTableWidgetItem(f'{cnt} 條')
                it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                sheet_table.setItem(r, 0, it0)
                sheet_table.setItem(r, 1, it1)

        # ── 底部單一整合操作列 ──
        again = QPushButton('重新讀取')
        theme.primary(again)
        open_xl = QPushButton('開啟本機 Excel')
        choose = QPushButton('選擇規則表…')
        folder = QPushButton('開啟所在資料夾')
        close_btn = QPushButton('關閉')

        def reload(path=None):
            self.reload_rules_file(path)
            refresh_overview()

        def pick():
            start = str(Path(self.rules_path).parent if self.rules_path else RULES_DIR)
            name, _ = QFileDialog.getOpenFileName(dialog, '選擇規則表', start, 'Excel 檔 (*.xlsx)')
            if name:
                reload(name)
                if self.rules:
                    self.remember_setting('rules_path', name)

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

        refresh_overview()
        dialog.resize(780, 580)
        dialog.exec()

